# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C3 parte A: caso extra C1 (slot etapa/produtos reentrante) e casos 1-6.

API nova esperada:
- `MainWindow.cancelar_abertura() -> bool`
- `MainWindow.abertura_em_curso() -> bool`
"""
from __future__ import annotations

import multiprocessing
import sys
import threading
import time
from pathlib import Path

import ifcopenshell
import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QMessageBox

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ / "scripts") not in sys.path:
    sys.path.insert(0, str(RAIZ / "scripts"))

from gerar_modelo_grande import gerar  # noqa: E402
from openbim_app import arvore_painel, autosave as A, diario as D, divergencia as DIV, pastas_projeto  # noqa: E402
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha  # noqa: E402
from openbim_app.viewport.viewport_qrhi import adaptador as adaptador_mod  # noqa: E402
from openbim_app.viewport.viewport_qrhi.adaptador import AdaptadorCarga  # noqa: E402
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga  # noqa: E402
from test_f1_s08_c6a2_oraculo_a import (  # noqa: E402
    _aguardar,
    _criar_ifc_com_parede,
    _janela_isolada,
    _patch_abrir_projeto,
    _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _trava_esta_livre  # noqa: E402
from test_f1_s10_c1_oraculo import _ViewportFalso  # noqa: E402


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _drenar(duracao_s: float = 1.0) -> None:
    fim = time.perf_counter() + duracao_s
    while time.perf_counter() < fim:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def _gerar_ifc_3d(pasta: Path, nome: str = "Obra3D.ifc", paredes: int = 30) -> tuple[Path, str, str]:
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome
    gerar(caminho, paredes=paredes, por_andar=paredes)
    arq = ifcopenshell.open(str(caminho))
    return caminho, arq.by_type("IfcProject")[0].GlobalId, arq.by_type("IfcWall")[0].GlobalId


def _criar_diario_pendente(ifc: Path, base: Path, nome_pasta: str = "NaoSalva") -> tuple[Path, bytes]:
    pr = A.abrir_projeto(ifc, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, nome_pasta)
        caminho_diario = Path(pr.diario.caminho)
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()
    return caminho_diario, caminho_diario.read_bytes()


def _observar_lotes(w):
    estado = {"cancelado": False, "apos": 0}
    orig = w.viewport_3d.adicionar_lote

    def _wrapped(lote):
        if estado["cancelado"]:
            estado["apos"] += 1
        return orig(lote)

    w.viewport_3d.adicionar_lote = _wrapped
    return (lambda: estado.__setitem__("cancelado", True)), (lambda: estado["apos"])


def _verificar_tela_vazia(w) -> None:
    assert w.projeto is None
    assert w.abertura_em_curso() is False
    assert w.windowTitle() == "OpenBIM Studio"
    assert w.painel_modelo.esta_vazio() is True
    assert w.painel_modelo.lbl_vazio.text() == "Nenhum projeto aberto."
    assert w.viewport_3d._caixas == {}
    assert not w.barra_estado._progresso_box.isVisible()
    assert not w.barra_estado._timer_progresso.isActive()
    assert w.action_save.isEnabled() is True
    assert w.action_save_as.isEnabled() is True


def _lote_falso(guid: str = "VELHO_GUID") -> LoteMalha:
    objs = np.zeros(1, dtype=DTYPE_OBJETO)
    objs[0]["guid"] = guid.encode("ascii")[:22].ljust(22, b"\0")
    return LoteMalha(
        indice_lote=0,
        vertices=np.zeros(3, dtype=DTYPE_VERTICE),
        indices=np.array([0, 1, 2], dtype=np.uint32),
        objetos=objs,
        deslocamento=np.zeros(3, dtype=np.float64),
        produtos_feitos=1,
        produtos_total=1,
    )


@pytest.mark.parametrize("sinal_alvo", ["etapa", "produtos"])
@pytest.mark.parametrize("payload_tipo", ["lote", "terminou"])
def test_00_c1_slot_etapa_e_produtos_cancelar_e_abrir_nao_recebe_carga_velha(
    monkeypatch, sinal_alvo, payload_tipo
):
    QApplication.instance() or QApplication([])
    payload = _lote_falso("VELHO_1") if payload_tipo == "lote" else ResumoCarga("concluido", None)

    class _CarFalso:
        def __init__(self, fase, ret):
            self.fase = fase
            self._ret = ret
            self._entregou = False

        def iniciar(self): pass  # noqa: E704
        def produtos(self): return {"VELHO_1": ("IfcWall", "Parede Velha")} if self._ret else {}  # noqa: E704
        def cancelar(self): pass  # noqa: E704
        def aguardar(self, timeout=None): return True  # noqa: E704

        def obter(self, timeout=0.0):
            if self._ret is not None and not self._entregou:
                self._entregou = True
                return self._ret
            return None

    criados = iter([_CarFalso("convertendo", payload), _CarFalso(None, None)])
    monkeypatch.setattr(adaptador_mod, "CarregadorMalhas", lambda *_a, **_kw: next(criados))

    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    fins, reabriu = [], [False]
    ad.terminou.connect(fins.append)

    def _slot_reentrante(*_args):
        if not reabriu[0]:
            reabriu[0] = True
            ad.cancelar_carga()
            ad.abrir("/tmp/nova_carga.ifc")

    (ad.etapa if sinal_alvo == "etapa" else ad.produtos).connect(_slot_reentrante)
    try:
        ad.abrir("/tmp/velha_carga.ifc")
        ad._passo()
        _drenar(0.1)
        assert reabriu[0] is True
        assert vp.lotes == [], "lote da carga velha vazou apos cancelar+abrir no slot"
        assert fins == [], "terminou da carga velha vazou apos cancelar+abrir no slot"
    finally:
        ad.cancelar()


def test_01_cancelar_com_abrir_projeto_parado_tela_vazia_e_trava_livre(tmp_path, monkeypatch):
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra", "Casa.ifc")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")
    iniciou, liberar, terminou = threading.Event(), threading.Event(), threading.Event()
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        iniciou.set()
        liberar.wait(timeout=10.0)
        try:
            return real_abrir(*args, **kwargs)
        finally:
            terminou.set()

    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            marcar_cancelado, lotes_apos = _observar_lotes(w)
            avisos = []
            w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))

            w.abrir_projeto_ui(str(casa))
            assert _aguardar(iniciou.is_set, timeout=10.0)
            assert w.abertura_em_curso() is True

            marcar_cancelado()
            assert w.cancelar_abertura() is True
            _verificar_tela_vazia(w)
            assert any("Abertura cancelada." in a for a in avisos + [w.statusBar().currentMessage()])

            liberar.set()
            assert _aguardar(terminou.is_set, timeout=10.0)
            _drenar(1.0)
            assert lotes_apos() == 0
            _verificar_tela_vazia(w)
            assert _trava_esta_livre(pasta_proj, casa)
    finally:
        liberar.set()


def test_02_cancelar_com_dialogo_recuperacao_aberto_diario_intocado(tmp_path, monkeypatch):
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra", "Rec.ifc")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    caminho_diario, conteudo_antes = _criar_diario_pendente(casa, base)

    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        marcar_cancelado, lotes_apos = _observar_lotes(w)
        with _responder_dialogo(lambda _box, _btns: None, timeout_ms=5000) as vistos:
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
            assert w.abertura_em_curso() is True

            marcar_cancelado()
            assert w.cancelar_abertura() is True
            _drenar(1.0)
            assert [x for x in QApplication.topLevelWidgets() if isinstance(x, QMessageBox) and x.isVisible()] == []
        assert lotes_apos() == 0
        _verificar_tela_vazia(w)
        assert _trava_esta_livre(pasta_proj, casa)
        assert caminho_diario.read_bytes() == conteudo_antes


def test_03_cancelar_no_meio_do_3d_projeto_ligado_sem_autosave_nem_lote(tmp_path, monkeypatch):
    casa, gid_proj, gid_wall = _gerar_ifc_3d(tmp_path / "obra3d", paredes=30)
    pasta_proj = D.pasta_projeto(D.chave_local(casa, gid_proj), pasta_base=tmp_path / "rec")
    monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{gid_wall}=5")

    diario_fechou, hist_encerrou = threading.Event(), threading.Event()
    autosave_iniciou = [0]
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        pr = real_abrir(*args, **kwargs)
        orig_f, orig_h, orig_a = pr.diario.fechar, pr.historico.encerrar, pr.autosave.iniciar
        pr.diario.fechar = lambda: (diario_fechou.set(), orig_f())[1]
        pr.historico.encerrar = lambda: (hist_encerrou.set(), orig_h())[1]
        pr.autosave.iniciar = lambda: (autosave_iniciou.__setitem__(0, autosave_iniciou[0] + 1), orig_a())[1]
        return pr

    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        _patch_abrir_projeto(monkeypatch, fake_abrir)
        marcar_cancelado, lotes_apos = _observar_lotes(w)

        w.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: w.projeto is not None and w.viewport_3d.carga_em_curso(), timeout=20.0)
        assert w.abertura_em_curso() is True
        assert autosave_iniciou[0] == 0

        marcar_cancelado()
        assert w.cancelar_abertura() is True
        _drenar(1.0)

        assert lotes_apos() == 0
        _verificar_tela_vazia(w)
        assert diario_fechou.is_set() and hist_encerrou.is_set() and autosave_iniciou[0] == 0
        assert _trava_esta_livre(pasta_proj, casa)
        assert multiprocessing.active_children() == []


def test_04_cancelar_com_3d_concluido_e_arvore_carregando_nao_reaparece(tmp_path, monkeypatch):
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra", "Arvore.ifc")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")
    arvore_entrou, liberar_arvore, arvore_saiu = threading.Event(), threading.Event(), threading.Event()
    real_construir = arvore_painel.construir_arvore

    def fake_construir(modelo):
        arvore_entrou.set()
        liberar_arvore.wait(timeout=10.0)
        try:
            return real_construir(modelo)
        finally:
            arvore_saiu.set()

    monkeypatch.setattr(arvore_painel, "construir_arvore", fake_construir)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            marcar_cancelado, lotes_apos = _observar_lotes(w)
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            assert _aguardar(arvore_entrou.is_set, timeout=10.0)
            assert w.abertura_em_curso() is True

            marcar_cancelado()
            assert w.cancelar_abertura() is True
            liberar_arvore.set()
            assert _aguardar(arvore_saiu.is_set, timeout=10.0)
            _drenar(1.0)

            assert lotes_apos() == 0
            _verificar_tela_vazia(w)
            assert _trava_esta_livre(pasta_proj, casa)
    finally:
        liberar_arvore.set()


def test_05_resumo_erro_e_carga_erro_desfazem_abertura_com_mensagem(tmp_path, monkeypatch):
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra", "Erro3D.ifc")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")

    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        w.show_error_dialogs = False
        # 5a) ResumoCarga("erro")
        marcar_cancelado, lotes_apos = _observar_lotes(w)
        w.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        marcar_cancelado()
        w.viewport_3d.carga_terminou.emit(ResumoCarga("erro", "detalhe interno"))
        assert _aguardar(lambda: not w.abertura_em_curso(), timeout=5.0)
        _drenar(1.0)
        assert lotes_apos() == 0
        _verificar_tela_vazia(w)
        assert w.last_error == "Não foi possível gerar o desenho 3D deste arquivo."
        assert _trava_esta_livre(pasta_proj, casa)

        # 5b) carga_erro
        w.last_error = None
        marcar_cancelado2, lotes_apos2 = _observar_lotes(w)
        w.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        marcar_cancelado2()
        w.viewport_3d.carga_erro.emit("Falha ao iniciar carga 3D.")
        assert _aguardar(lambda: not w.abertura_em_curso(), timeout=5.0)
        _drenar(1.0)
        assert lotes_apos2() == 0
        _verificar_tela_vazia(w)
        assert w.last_error == "Falha ao iniciar carga 3D."
        assert _trava_esta_livre(pasta_proj, casa)


def test_06_abrir_projeto_falha_com_3d_em_andamento_cancela_3d_e_avisa(tmp_path, monkeypatch):
    casa, _, gid_wall = _gerar_ifc_3d(tmp_path / "obra_err", paredes=30)
    monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{gid_wall}=5")
    pode_falhar = threading.Event()

    def fake_abrir(*_args, **_kwargs):
        pode_falhar.wait(timeout=10.0)
        raise DIV.LateralRecusado("Arquivo .obim corrompido.")

    try:
        with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
            w.show_error_dialogs = False
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            marcar_cancelado, lotes_apos = _observar_lotes(w)

            w.abrir_projeto_ui(str(casa))
            assert _aguardar(w.viewport_3d.carga_em_curso, timeout=15.0)
            marcar_cancelado()
            pode_falhar.set()

            assert _aguardar(lambda: w.last_error is not None and not w.abertura_em_curso(), timeout=15.0)
            _drenar(1.0)
            assert lotes_apos() == 0
            assert not w.viewport_3d.carga_em_curso()
            _verificar_tela_vazia(w)
            assert "corrompido" in w.last_error.casefold()
            assert multiprocessing.active_children() == []
    finally:
        pode_falhar.set()
