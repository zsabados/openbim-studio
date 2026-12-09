# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b parte A: Ctrl+S, regra 'confere', D2 pos-'abrir sem .obim', erros, somente leitura e IfcAlteradoNaSessao.

API nova minima esperada (spec secoes 2, 4, 5 e 6):
- `MainWindow.salvar_projeto()`: executa Ctrl+S (somente .obim, regra confere, D2, erros).
- `MainWindow.salvar_projeto_como()`: executa Ctrl+Shift+S (copia IFC, novo SideId, troca diario/trava).
- Contrato do C6a: `MainWindow.abrir_projeto_ui(caminho)`, `MainWindow.projeto`.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.camera_3d import EstadoCamera
from openbim_app.gravacao_atomica import FalhaGravacao
from openbim_app.trava import TravaProjeto
from test_f1_s08_c5_oraculo_a import _app, _criar_ifc
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _janela_isolada,
    _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta
from test_f1_s08_c6a3_oraculo import _texto_completo


@contextmanager
def _janela_c6b(tmp_path: Path, monkeypatch):
    """Abre MainWindow isolada e, no teardown, descarta alteracoes pendentes para nao travar closeEvent."""
    with _janela_isolada(tmp_path, monkeypatch) as (w, aberturas):
        avisos_bar: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos_bar.append(msg))
        try:
            yield w, avisos_bar
        finally:
            if w.isVisible() or getattr(w, "projeto", None) is not None:
                with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "discard")):
                    w.close()
                    _app().processEvents()


def _abrir_e_esperar(w, caminho: Path) -> None:
    assert hasattr(w, "abrir_projeto_ui"), "MainWindow deve expor abrir_projeto_ui (contrato C6a)"
    w.abrir_projeto_ui(str(caminho))
    assert _aguardar(
        lambda: getattr(w, "projeto", None) is not None
        and Path(w.projeto.caminho).resolve() == caminho.resolve(),
        timeout=10.0,
    ), f"projeto nao abriu: {caminho}"


def _acao_menu_arquivo(w, *trechos: str):
    menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions() if a.menu() is not None}
    menu_arq = menus.get("Arquivo")
    assert menu_arq is not None, "Menu Arquivo ausente"
    for trecho in trechos:
        alvo = trecho.casefold()
        for a in menu_arq.actions():
            if alvo in a.text().replace("&", "").casefold():
                return a
    return None


def _texto_barra(w, avisos_bar: list[str]) -> str:
    partes = list(avisos_bar)
    atual = w.statusBar().currentMessage().strip()
    if atual and atual.casefold() != "pronto":
        partes.append(atual)
    if w.last_error:
        partes.append(w.last_error)
    return " ".join(partes)


def test_01_menu_arquivo_salvar_e_ctrl_s_grava_so_obim_sem_tocar_ifc(tmp_path, monkeypatch):
    # Spec §2.2, §5.1, §6: menu Arquivo tem Salvar (Ctrl+S) e Salvar como (Ctrl+Shift+S); Ctrl+S grava so .obim, limpa * e avisa.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    ifc_bytes_antes = casa.read_bytes()
    ifc_mtime_antes = os.stat(casa).st_mtime_ns
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto"), "MainWindow deve expor salvar_projeto (spec §6)"
        assert hasattr(w, "salvar_projeto_como"), "MainWindow deve expor salvar_projeto_como (spec §6)"
        ac_salvar = _acao_menu_arquivo(w, "salvar")
        ac_como = _acao_menu_arquivo(w, "salvar como")
        assert ac_salvar is not None and ac_salvar.shortcut() == QKeySequence(QKeySequence.StandardKey.Save)
        assert ac_como is not None and ac_como.shortcut() in (
            QKeySequence("Ctrl+Shift+S"),
            QKeySequence(QKeySequence.StandardKey.SaveAs),
        )

        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaSalva")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        avisos_bar.clear()

        w.salvar_projeto()
        assert _aguardar(lambda: obim.exists() and "*" not in w.windowTitle(), timeout=10.0)
        assert casa.read_bytes() == ifc_bytes_antes
        assert os.stat(casa).st_mtime_ns == ifc_mtime_antes
        assert not casa.with_name(casa.name + ".tmp").exists()
        assert not casa.with_name(casa.name + ".bak").exists()

        lido = obim_zip.ler(obim)
        assert [p.nome for p in pastas_projeto.carregar_pastas(lido.lateral)] == ["PastaSalva"]
        cam_json = lido.lateral.obter("camera", "atual")
        assert cam_json is not None and "proporcao" not in cam_json
        assert _texto_barra(w, avisos_bar).strip() != ""


def test_02_salvar_regra_confere_nao_reescreve_disco_com_camera_6_casas_e_sem_proporcao(tmp_path, monkeypatch):
    # Spec §2.2: se estado canonico igual ao disco (camera 6 casas sem proporcao, mesmo sha/extras, recuperado=False), nao regrava.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaEstavel")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        w.salvar_projeto()
        assert _aguardar(lambda: obim.exists() and "*" not in w.windowTitle(), timeout=10.0)

        obim_bytes_antes = obim.read_bytes()
        obim_mtime_antes = os.stat(obim).st_mtime_ns

        # Altera apenas proporcao e ruido < 1e-7 na distancia (nao muda canonico a 6 casas)
        cam = w.viewport_3d.estado_camera()
        w.viewport_3d.aplicar_camera(
            EstadoCamera(
                alvo=cam.alvo,
                distancia=cam.distancia + 1e-8,
                azimute=cam.azimute,
                elevacao=cam.elevacao,
                fov=cam.fov,
                proporcao=cam.proporcao * 1.37,
            )
        )

        gravacoes: list[Path] = []
        orig_gravar = GP.gravar_somente_obim
        monkeypatch.setattr(
            GP,
            "gravar_somente_obim",
            lambda *args, **kwargs: (gravacoes.append(Path(args[0])), orig_gravar(*args, **kwargs))[1],
        )
        avisos_bar.clear()

        w.salvar_projeto()
        _app().processEvents()

        assert gravacoes == [], "regra 'confere' nao deve chamar gravar_somente_obim"
        assert obim.read_bytes() == obim_bytes_antes
        assert os.stat(obim).st_mtime_ns == obim_mtime_antes
        assert "*" not in w.windowTitle()
        assert _texto_barra(w, avisos_bar).strip() != ""


def test_03_salvar_apos_d2_abrir_sem_obim_pede_confirmacao_cria_bak_e_oferece_salvar_como(tmp_path, monkeypatch):
    # Spec §2.2, §4: apos D2 'Abrir sem .obim', Ctrl+S pede confirmacao, oferece Salvar como e cria .obim.bak ao confirmar.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaAntiga")
    obim_antigo_bytes = obim.read_bytes()
    obim_bak = obim.with_name(obim.name + ".bak")

    arq = ifcopenshell.open(str(casa))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Externa D2")
    arq.write(str(casa))

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "sem")) as vistos_d2:
            _abrir_e_esperar(w, casa)
        assert len(vistos_d2) >= 1

        w.painel_modelo.sessao_pastas.criar("PastaNovaPosD2")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        # 1) Cancelar na confirmacao preserva o .obim antigo e mantem *
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos_cancel:
            w.salvar_projeto()
            assert _aguardar(lambda: len(vistos_cancel) >= 1, timeout=10.0)
        botoes_txt = " ".join(vistos_cancel[0]["botoes"]).casefold()
        assert "salvar como" in botoes_txt, f"dialogo deve oferecer Salvar como...: {vistos_cancel[0]['botoes']}"
        assert obim.read_bytes() == obim_antigo_bytes
        assert "*" in w.windowTitle()

        # 2) Confirmar substituicao cria Casa.obim.bak com conteudo antigo e grava novo .obim
        avisos_bar.clear()
        with _responder_dialogo(
            lambda _b, btns: _botao_contendo(btns, "substituir", "sobrescrever", "salvar", "sim")
        ) as vistos_ok:
            w.salvar_projeto()
            assert _aguardar(lambda: len(vistos_ok) >= 1 and "*" not in w.windowTitle(), timeout=10.0)

        assert obim_bak.exists(), "substituicao pos-D2 deve criar Casa.obim.bak"
        assert obim_bak.read_bytes() == obim_antigo_bytes
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim).lateral)] == ["PastaNovaPosD2"]
        assert _texto_barra(w, avisos_bar).strip() != ""


def test_04_salvar_falha_escrita_arquivo_em_uso_erro_claro_oferece_salvar_como_mantem_memoria(tmp_path, monkeypatch):
    # Spec §2.2, §5.4: pasta somente leitura / arquivo_em_uso exibe erro claro, oferece Salvar como, mantem * e memoria.
    casa, _ = _criar_ifc(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    def falhar_escrita(*_args, **_kwargs):
        raise FalhaGravacao(
            "trocar",
            "arquivo_em_uso",
            obim,
            False,
            f"Não foi possível gravar {obim.name} (trocar): o arquivo está em uso por outro programa.",
        )

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaNaoPerdida")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        monkeypatch.setattr(GP, "gravar_somente_obim", falhar_escrita)
        avisos_bar.clear()

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "fechar", "ok")) as vistos:
            w.salvar_projeto()
            assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)

        info = vistos[0]
        botoes_txt = " ".join(info["botoes"]).casefold()
        assert "salvar como" in botoes_txt, f"erro de gravacao deve oferecer Salvar como...: {info['botoes']}"
        txt = (_texto_completo(info) + " " + _texto_barra(w, avisos_bar)).casefold()
        assert "uso" in txt or "gravar" in txt or "permiss" in txt
        assert "*" in w.windowTitle()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaNaoPerdida"]


def test_05_salvar_somente_leitura_nao_grava_e_avisa(tmp_path, monkeypatch):
    # Spec §2.2, §3: em projeto aberto somente leitura, Ctrl+S nao grava .obim e avisa na barra de estado.
    casa, meta = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    obim = casa.with_suffix(".obim")

    trava_externa = TravaProjeto.adquirir(pasta_proj, ifc_caminho=casa)
    try:
        with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
            assert hasattr(w, "salvar_projeto")
            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "somente leitura")):
                _abrir_e_esperar(w, casa)
            assert w.projeto.somente_leitura is True
            avisos_bar.clear()

            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "ok", "fechar", "cancelar")) as vistos:
                w.salvar_projeto()
                _app().processEvents()

            assert not obim.exists(), "somente leitura nunca deve gravar Casa.obim"
            msg = (_texto_barra(w, avisos_bar) + " " + " ".join(_texto_completo(v) for v in vistos)).casefold()
            assert "leitura" in msg, f"esperado aviso de somente leitura, veio: {msg!r}"
    finally:
        trava_externa.soltar()


def test_06_salvar_ifc_alterado_na_sessao_avisa_ptbr_nao_grava_mantem_asterisco_e_memoria(tmp_path, monkeypatch):
    # Spec §4 (D2 em sessao): IfcAlteradoNaSessao no Ctrl+S avisa em pt-BR sem jargao, nao grava, mantem * e estado.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaInicial")
    obim_bytes_antes = obim.read_bytes()

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaEmMemoria")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        # Altera Casa.ifc no disco durante a sessao
        arq = ifcopenshell.open(str(casa))
        arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Alterada Fora")
        arq.write(str(casa))
        avisos_bar.clear()

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "fechar", "ok")) as vistos:
            w.salvar_projeto()
            assert _aguardar(
                lambda: len(vistos) >= 1 or bool(_texto_barra(w, avisos_bar).strip()),
                timeout=10.0,
            )

        msg = (_texto_barra(w, avisos_bar) + " " + " ".join(_texto_completo(v) for v in vistos)).casefold()
        assert msg.strip() != ""
        for jargao in ("traceback", "ifcalteradonasessao", "sha256", "mtime"):
            assert jargao not in msg, f"aviso de D2 em sessao vazou jargao {jargao!r}: {msg}"
        assert obim.read_bytes() == obim_bytes_antes, "IfcAlteradoNaSessao nao pode sobrescrever Casa.obim"
        assert "*" in w.windowTitle()
        assert "PastaEmMemoria" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
