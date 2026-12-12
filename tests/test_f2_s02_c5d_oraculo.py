# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S02-C5d (sonnet; so o autor edita): recuperar projeto sem nome ao iniciar. Spec F2-S02 §4.5.
Contrato para o implementador (nome publico minimo):
  `MainWindow.oferecer_recuperacao_sem_nome()`, sem argumento, devolve None, em loop sobre
  `novo_projeto.sem_nome_pendentes()`: 1 QMessageBox por pendente, em sequencia, com o texto "... nao foi salvo (criado em
  <data e hora>)" (a data e a hora da modificacao do .ifc, ex. "2021" e "07:08") e botoes Abrir, Apagar, Depois.
  Abrir: `abrir_projeto_ui(ifc)` e para (nao mostra os outros avisos). Apagar: 2a caixa de confirmacao (Apagar/Sim vs
  Cancelar/Nao); so confirmado chama `descartar_sem_nome`. Depois: nada. `main.main` agenda a funcao
  (QTimer.singleShot(0, ...)) so quando NAO ha arquivo no argumento. Escreve so em tmp_path."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QLocale

from openbim_app import main as principal, novo_projeto as NP
from openbim_app.main_window import MainWindow
from openbim_app.trava import TravaProjeto
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _janela_isolada, _responder_dialogo
from test_f2_s02_c5c_oraculo import _restos, _sumiu

_ABRIR, _APAGAR, _DEPOIS = ("abrir", "open"), ("apagar", "delete"), ("depois", "later")


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))


def _pendente(ano, hora="07:08"):
    modelo = next(m for m in NP.listar_modelos() if m.region == "BR")
    ifc = NP.criar_sem_nome(modelo, "pt_BR", "Sem nome")
    h, m = hora.split(":")
    t = __import__("datetime").datetime(ano, 3, 4, int(h), int(m)).timestamp()
    for p in (ifc, ifc.with_suffix(".obim"), ifc.parent):
        os.utime(p, (t, t))
    return ifc, NP._recuperacao_de(ifc)


def _e_aviso(btns):
    return _botao_contendo(btns, *_DEPOIS) is not None


def _responder(aviso, confirmar=None):
    """aviso: trechos do botao do aviso; confirmar: trechos do botao da 2a caixa (None = cancelar)."""
    def escolher(_w, btns):
        if _e_aviso(btns):
            return _botao_contendo(btns, *aviso)
        return _botao_contendo(btns, *(confirmar or ("cancelar", "não", "no", "cancel")))
    return _responder_dialogo(escolher)


def _avisos(vistos):
    return [v for v in vistos if any(b.replace("&", "").casefold() in _DEPOIS for b in v["botoes"])]


def test_01_um_aviso_por_pendente_em_sequencia_com_data_e_tres_botoes(tmp_path, monkeypatch):
    padrao = QLocale()  # guarda: hora 24 h fixa (CI do Windows usa en-US: 7:08 AM)
    QLocale.setDefault(QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil))
    try:
        _corpo_01(tmp_path, monkeypatch)
    finally:
        QLocale.setDefault(padrao)


def _corpo_01(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        a, _ra = _pendente(2021, "07:08")
        b, _rb = _pendente(2022, "09:10")
        ordem = [str(p) for p in NP.sem_nome_pendentes()]
        anos = {str(a): "2021", str(b): "2022"}
        with _responder(_DEPOIS) as vistos:
            w.oferecer_recuperacao_sem_nome()
        avisos = _avisos(vistos)
        assert len(avisos) == 2
        for aviso, caminho in zip(avisos, ordem, strict=True):
            assert anos[caminho] in aviso["texto"]
            assert {x.replace("&", "").casefold() for x in aviso["botoes"]} >= {"abrir", "apagar", "depois"}
        assert "07:08" in avisos[ordem.index(str(a))]["texto"] and "09:10" in avisos[ordem.index(str(b))]["texto"]
        assert a.is_file() and b.is_file()


def test_02_abrir_usa_abrir_projeto_ui_e_o_titulo_fica_sem_nome(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        ifc, rec = _pendente(2021)
        chamadas, original = [], w.abrir_projeto_ui
        monkeypatch.setattr(w, "abrir_projeto_ui", lambda c, *a, **k: chamadas.append(Path(c)) or original(c, *a, **k))
        with _responder(_ABRIR) as vistos:
            w.oferecer_recuperacao_sem_nome()
            assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), 15.0)
        assert len(_avisos(vistos)) == 1 and chamadas == [ifc]
        assert Path(w.projeto.caminho) == ifc and NP.e_sem_nome(ifc)
        assert w.windowTitle().lstrip("*").startswith("Sem nome") and ifc.is_file() and rec.exists()


def test_03_apagar_so_com_confirmacao(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _pendente(2021)
        with _responder(_APAGAR, confirmar=None) as vistos:  # responde Nao na confirmacao
            w.oferecer_recuperacao_sem_nome()
        assert len(vistos) == 2 and len(_avisos(vistos)) == 1  # aviso + confirmacao; o aviso nao volta na sessao
        assert ifc.is_file() and rec.exists()
        with _responder(_APAGAR, confirmar=("apagar", "sim", "yes", "delete")) as vistos:
            w.oferecer_recuperacao_sem_nome()
        assert len(vistos) == 2 and _sumiu(ifc, rec)


def test_04_depois_nao_muda_nada_e_o_aviso_volta_na_proxima_abertura(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _pendente(2021)
        antes = sorted(p.name for p in ifc.parent.iterdir())
        for _ in range(2):
            with _responder(_DEPOIS) as vistos:
                w.oferecer_recuperacao_sem_nome()
            assert len(vistos) == 1 and len(_avisos(vistos)) == 1
            assert sorted(p.name for p in ifc.parent.iterdir()) == antes and rec.exists() and w.projeto is None


def test_05_trava_presa_de_outra_instancia_nao_avisa(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _pendente(2021)
        rec.mkdir(parents=True, exist_ok=True)
        externa = TravaProjeto.adquirir(rec)
        try:
            with _responder(_APAGAR, confirmar=("apagar", "sim")) as vistos:
                w.oferecer_recuperacao_sem_nome()
            assert vistos == [] and ifc.is_file()
        finally:
            externa.soltar()


def _rodar_main(monkeypatch, argv):
    """main.main com exec falso; devolve as chamadas a oferecer_recuperacao_sem_nome."""
    _app()
    chamadas, janelas = [], []
    monkeypatch.setattr(MainWindow, "oferecer_recuperacao_sem_nome", lambda self: chamadas.append(self))
    monkeypatch.setattr(MainWindow, "abrir_argumento", lambda self, c: janelas.append(c))
    monkeypatch.setattr(principal.registro, "iniciar", lambda **k: None)
    monkeypatch.setattr(principal.registro, "instalar_qt", lambda: None)
    monkeypatch.setattr(principal, "criar_aplicacao", lambda a: _app())
    monkeypatch.setattr(principal, "preferir_x11_no_wayland", lambda: False)
    monkeypatch.setattr(principal.threading, "enumerate", lambda: [])  # senao o main pode chamar os._exit
    monkeypatch.setattr(type(_app()), "exec", lambda self: [self.processEvents() for _ in range(5)] and 0)
    assert principal.main(argv) == 0
    for w in chamadas:
        w.close()
    return chamadas, janelas


def test_06_so_abre_o_aviso_quando_nao_ha_arquivo_no_argumento(tmp_path, monkeypatch):
    chamadas, _ = _rodar_main(monkeypatch, ["openbim-studio"])
    assert len(chamadas) == 1
    projeto = tmp_path / "Casa.ifc"
    projeto.write_text("x")
    chamadas, abertos = _rodar_main(monkeypatch, ["openbim-studio", str(projeto)])
    assert chamadas == [] and abertos == [str(projeto)]
