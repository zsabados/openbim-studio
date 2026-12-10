# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C4 parte A: troca de projeto com o anterior vivo ate o fechamento (casos 1-6).

API exigida (spec F1-S10 D4, cartao C4):
- `MainWindow.cancelar_abertura()` devolve True tambem numa troca antes do fechamento e volta ao anterior.
- `MainWindow._projeto_anterior`: o anterior durante a troca; None depois do fechamento.
- A recarga do anterior passa por `viewport_3d.abrir_ifc` (com 3D limpo); Salvar fica desligado ate ela
  terminar (antes do C5: no `concluido`), depois camera, ocultos e corte do anterior voltam.
"""
from __future__ import annotations

import contextlib
import hashlib
import multiprocessing
import threading
import types
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer

from openbim_app import arvore_painel, autosave as A, diario as D
from openbim_app.arvore_painel import mapa_elementos
from openbim_app.camera_3d import EstadoCamera
from openbim_app.trava import TravaProjeto
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _esperar_fechamento,
    _janela_isolada,
    _patch_abrir_projeto,
    _preparar_estado_3d,
    _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _trava_esta_livre
from test_f1_s10_c3_oraculo_a import _drenar

CAM_A = EstadoCamera(alvo=(5.0, 6.0, 7.0), distancia=20.0, azimute=60.0, elevacao=15.0)
CAIXA = ((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
MSG_3D = "Não foi possível gerar o desenho 3D deste arquivo."
MSG_ARVORE = "Não foi possível carregar a árvore do modelo."


def DESCARTAR(_b, btns):
    return _botao_contendo(btns, "descartar", "discard")


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _autosave_rodando(pr) -> bool:
    t = getattr(pr.autosave, "_thread", None)
    return t is not None and t.is_alive()


def _cam_igual(cam, ref) -> bool:
    return (
        all(abs(a - b) < 1e-6 for a, b in zip(cam.alvo, ref.alvo))
        and abs(cam.distancia - ref.distancia) < 1e-6
        and abs(cam.azimute - ref.azimute) < 1e-6
        and abs(cam.elevacao - ref.elevacao) < 1e-6
    )


@contextlib.contextmanager
def _cenario(tmp_path, monkeypatch, *, segurar_b=False, somente_leitura=False, antes_troca=None):
    """A aberto completo (oculto, corte, camera propria, pasta nao salva) e troca para B (Descartar).

    segurar_b: a thread de `abrir_projeto` de B fica presa ate `c.liberar_b`; senao B fica ligado
    com o 3D em curso (o 3D falso so conclui quando o teste emite).
    """
    base = tmp_path / "rec"
    casa_a, meta_a, ga = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, meta_b, gb = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")
    _preparar_estado_3d(casa_a, base, ga)
    c = types.SimpleNamespace(
        casa_a=casa_a, casa_b=casa_b, ga=ga, gb=gb, pr_b=None, amostras=[], soltou_a=[],
        pasta_a=D.pasta_projeto(D.chave_local(casa_a, meta_a["ifc_project_globalid"]), pasta_base=base),
        pasta_b=D.pasta_projeto(D.chave_local(casa_b, meta_b["ifc_project_globalid"]), pasta_base=base),
        b_entrou=threading.Event(), liberar_b=threading.Event(), fechou_a=threading.Event(),
        fechou_b=threading.Event(), trava_ext=None,
    )
    real_abrir = A.abrir_projeto

    def fake_abrir(ifc, *args, **kwargs):
        if Path(ifc).resolve() != casa_b.resolve():
            return real_abrir(ifc, *args, **kwargs)
        c.b_entrou.set()
        if segurar_b:
            c.liberar_b.wait(timeout=10.0)
        pr = real_abrir(ifc, *args, **kwargs)
        orig = pr.diario.fechar
        pr.diario.fechar = lambda: (c.fechou_b.set(), orig())[1]
        c.pr_b = pr
        return pr

    amostrador = QTimer()
    amostrador.setInterval(20)
    amostrador.timeout.connect(lambda: c.amostras.append(_trava_esta_livre(c.pasta_a, casa_a)))
    if somente_leitura:
        c.trava_ext = TravaProjeto.adquirir(c.pasta_a, ifc_caminho=casa_a)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, ab3d):
            w.show_error_dialogs = False
            c.w, c.ab3d = w, ab3d
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            leitura = lambda _b, btns: _botao_contendo(btns, "somente leitura")  # noqa: E731
            with _responder_dialogo(leitura) as vistos_ro:
                w.abrir_projeto_ui(str(casa_a))
                assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            assert bool(vistos_ro) == somente_leitura
            w.viewport_3d._caixas[ga] = CAIXA
            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            _esperar_fechamento(w)
            assert _aguardar(lambda: w.controle_visibilidade.vis is not None and ga in w.viewport_3d._guids_ocultos)
            w.viewport_3d.aplicar_camera(CAM_A)
            c.cam_a = w.viewport_3d.estado_camera()
            assert _cam_igual(c.cam_a, CAM_A)
            c.corte_a = w.viewport_3d.estado_corte_completo()
            assert c.corte_a["ativo"]
            if not somente_leitura:
                w.painel_modelo.sessao_pastas.criar("NaoSalvaA")
                assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
            c.pr_a, c.lat_a = w.projeto, w.projeto.lateral
            if c.pr_a.trava is not None:
                orig_soltar = c.pr_a.trava.soltar
                c.pr_a.trava.soltar = lambda *a, **k: (c.soltou_a.append(1), orig_soltar(*a, **k))[1]
            if c.pr_a.diario is not None:
                orig_fechar = c.pr_a.diario.fechar
                c.pr_a.diario.fechar = lambda: (c.fechou_a.set(), orig_fechar())[1]
            obim_a = casa_a.with_suffix(".obim")
            c.obim_a_antes = _sha(obim_a)
            if antes_troca is not None:
                antes_troca(c)
            c.n3d_antes = len(ab3d)
            amostrador.start()
            with _responder_dialogo(DESCARTAR) as vistos:
                w.abrir_projeto_ui(str(casa_b))
                assert _aguardar(c.b_entrou.is_set, timeout=10.0)
            assert len(vistos) == (0 if somente_leitura else 1), f"pergunta de alteracoes de A: {vistos}"
            if not segurar_b:
                assert _aguardar(
                    lambda: w.projeto is not None and w.projeto is c.pr_b and ab3d[-1].endswith("B.ifc"),
                    timeout=10.0,
                ), "B nao ficou ligado com o 3D em curso"
            yield c
    finally:
        amostrador.stop()
        c.liberar_b.set()
        if c.trava_ext is not None:
            c.trava_ext.soltar()


def _cancelar(c) -> None:
    with _responder_dialogo(DESCARTAR) as vistos:
        assert c.w.cancelar_abertura() is True, "cancelar na troca antes do fechamento deve devolver True"
        _drenar(0.2)
    assert vistos == [], f"cancelar a troca nao pergunta nada: {vistos}"


def _a_sem_soltar(c) -> None:
    assert not any(c.amostras), "trava de A ficou livre durante a troca"
    assert c.soltou_a == [], "trava de A foi solta durante a troca"
    assert not c.fechou_a.is_set(), "diario de A fechado durante a troca"


def _concluir_recarga_a(c) -> None:
    w = c.w
    assert _aguardar(lambda: len(c.ab3d) > c.n3d_antes and c.ab3d[-1].endswith("A.ifc"), timeout=10.0), (
        "A nao foi redesenhado depois de voltar"
    )
    assert not w.action_save.isEnabled(), "Salvar ligado antes de A terminar de redesenhar"
    w.viewport_3d._caixas[c.ga] = CAIXA
    w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
    assert _aguardar(
        lambda: w.action_save.isEnabled() and not w.abertura_em_curso() and c.ga in w.viewport_3d._guids_ocultos,
        timeout=10.0,
    ), "A nao voltou pronto (Salvar, abertura ou ocultos)"


def _voltou_a(c) -> None:
    """Depois de cancelar/erro com B ligado: A volta inteiro, com recarga do 3D."""
    w = c.w
    assert w.projeto is c.pr_a and w.projeto.lateral is c.lat_a
    _concluir_recarga_a(c)
    assert w.projeto is c.pr_a and w.projeto.lateral is c.lat_a
    assert w.windowTitle().startswith("*A.ifc"), w.windowTitle()
    assert "NaoSalvaA" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
    assert c.pr_a.autosave.modificado is True
    assert c.ga in w.controle_visibilidade.vis.ocultos()
    assert w.viewport_3d.estado_corte_completo() == c.corte_a
    assert _cam_igual(w.viewport_3d.estado_camera(), c.cam_a), "camera de A nao voltou"
    assert _autosave_rodando(c.pr_a), "autosave de A nao voltou"
    assert _aguardar(lambda: c.fechou_b.is_set() and _trava_esta_livre(c.pasta_b, c.casa_b), timeout=10.0)
    _a_sem_soltar(c)
    assert not _trava_esta_livre(c.pasta_a, c.casa_a)
    assert getattr(w, "_projeto_anterior", 0) is None
    raiz = w.painel_modelo._raiz_original
    assert raiz is not None and c.ga in mapa_elementos(raiz) and c.gb not in mapa_elementos(raiz)


def test_01_cancelar_com_abrir_projeto_de_b_preso_a_intacto_sem_recarga(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch, segurar_b=True) as c:
        w = c.w
        assert w.abertura_em_curso() is True
        _cancelar(c)
        assert w.projeto is c.pr_a and w.projeto.lateral is c.lat_a
        assert w.abertura_em_curso() is False
        assert len(c.ab3d) == c.n3d_antes, "3D de A nao pode ser recarregado (nunca saiu da tela)"
        assert _cam_igual(w.viewport_3d.estado_camera(), c.cam_a)
        assert w.controle_visibilidade.vis is not None and c.ga in w.controle_visibilidade.vis.ocultos()
        assert "NaoSalvaA" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
        assert w.action_save.isEnabled() and w.windowTitle().startswith("*A.ifc")
        c.liberar_b.set()
        assert _aguardar(lambda: c.pr_b is not None and _trava_esta_livre(c.pasta_b, c.casa_b), timeout=10.0)
        _drenar(0.3)
        assert w.projeto is c.pr_a and len(c.ab3d) == c.n3d_antes
        _a_sem_soltar(c)


def test_02_cancelar_no_3d_de_b_volta_a_inteiro(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        assert getattr(c.w, "_projeto_anterior", None) is c.pr_a
        _a_sem_soltar(c)
        _cancelar(c)
        _voltou_a(c)


def test_03_cancelar_pelo_botao_com_arvore_de_b_carregando(tmp_path, monkeypatch):
    entrou, liberar, segurar = threading.Event(), threading.Event(), [False]
    real = arvore_painel.construir_arvore

    def fake(modelo):
        if segurar[0]:
            entrou.set()
            liberar.wait(timeout=10.0)
        return real(modelo)

    monkeypatch.setattr(arvore_painel, "construir_arvore", fake)
    try:
        with _cenario(tmp_path, monkeypatch) as c:
            w = c.w
            w.show()
            segurar[0] = True
            w.viewport_3d._caixas[c.gb] = CAIXA
            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            assert _aguardar(entrou.is_set, timeout=10.0)
            assert w.abertura_em_curso() is True
            w.barra_estado._relogio.elapsed = lambda: 12000
            w.barra_estado._reavaliar_modo()
            assert w.barra_estado._btn_cancelar.isVisible(), "troca ligada deve mostrar Cancelar (fim do C3 item 9)"
            with _responder_dialogo(DESCARTAR) as vistos:
                w.barra_estado.cancelar_pedido.emit()
                _drenar(0.2)
            assert vistos == []
            segurar[0] = False
            liberar.set()
            _voltou_a(c)
    finally:
        segurar[0] = False
        liberar.set()


@pytest.mark.parametrize("onde", ["resumo", "carga_erro", "arvore"])
def test_04_erro_em_b_volta_a_inteiro_com_mensagem(tmp_path, monkeypatch, onde):
    falhar = [False]
    real = arvore_painel.construir_arvore
    monkeypatch.setattr(arvore_painel, "construir_arvore", lambda m: None if falhar[0] else real(m))
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        w.last_error = None
        if onde == "resumo":
            w.viewport_3d.carga_terminou.emit(ResumoCarga("erro", "detalhe"))
            esperado = MSG_3D
        elif onde == "carga_erro":
            esperado = "Falha ao iniciar carga 3D."
            w.viewport_3d.carga_erro.emit(esperado)
        else:
            falhar[0] = True
            w.viewport_3d._caixas[c.gb] = CAIXA
            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            esperado = MSG_ARVORE
        assert _aguardar(lambda: w.last_error == esperado and w.projeto is c.pr_a, timeout=10.0), (
            f"erro em B ({onde}) nao voltou para A: projeto={getattr(w.projeto, 'caminho', None)} erro={w.last_error!r}"
        )
        falhar[0] = False
        _voltou_a(c)
        assert w.last_error == esperado


def test_05_fechamento_da_troca_so_entao_encerra_a(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        assert getattr(w, "_projeto_anterior", None) is c.pr_a, "anterior deve ficar em _projeto_anterior"
        assert not _trava_esta_livre(c.pasta_a, c.casa_a)
        _drenar(0.2)
        _a_sem_soltar(c)
        w.viewport_3d._caixas[c.gb] = CAIXA
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _esperar_fechamento(w)
        assert w.projeto is c.pr_b and getattr(w, "_projeto_anterior", 0) is None
        assert _aguardar(c.fechou_a.is_set, timeout=5.0), "diario de A nao fechou no fechamento"
        assert c.soltou_a, "trava de A nao foi solta no fechamento"
        assert _trava_esta_livre(c.pasta_a, c.casa_a), "trava de A presa depois do fechamento"
        assert not _trava_esta_livre(c.pasta_b, c.casa_b)


def test_06_autosave_de_a_parado_durante_a_troca(tmp_path, monkeypatch):
    chamadas = []

    def preparar(c):
        au = c.pr_a.autosave
        au.parar()
        au._intervalo_s = 0.05
        for nome in ("salvar", "salvar_somente_obim"):
            orig = getattr(au, nome)
            setattr(au, nome, lambda _o=orig: (chamadas.append(1), _o())[1])
        au.iniciar()
        # 2a chamada = a 1a ja terminou de gravar (o laco e sequencial)
        assert _aguardar(lambda: len(chamadas) >= 2, timeout=3.0), "espiao do autosave nao funcionou"
        c.diario_antes = _sha(Path(c.pr_a.diario.caminho))

    with _cenario(tmp_path, monkeypatch, antes_troca=preparar) as c:
        chamadas.clear()
        for _ in range(5):
            _drenar(0.1)
            assert not _autosave_rodando(c.pr_a), "autosave de A rodando durante a troca"
            assert not _trava_esta_livre(c.pasta_a, c.casa_a), "trava de A livre durante a troca"
        assert chamadas == [], "autosave de A tentou gravar durante a troca"
        assert _sha(c.casa_a.with_suffix(".obim")) == c.obim_a_antes
        assert _sha(Path(c.pr_a.diario.caminho)) == c.diario_antes
        _a_sem_soltar(c)
