# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N5a: coluna de ferramentas (Selecionar e Medir), atalho ME e preferencias de atalhos (T2).

Contrato fixado aqui (spec `docs/state/reports/F1-S07/spec.md`, secao 4 e "Ajuste de 06/12"):
- `openbim_app.coluna_ferramentas.ColunaFerramentas(QToolBar)`, `objectName` "ColunaFerramentas", na `Qt.LeftToolBarArea`
  da `MainWindow` (atributo `MainWindow.coluna_ferramentas`); vertical, nao move, nao flutua, sem menu de esconder.
- Dois botoes marcaveis num grupo exclusivo, achados pelo `objectName` na acao ou no botao: "FerramentaSelecionar"
  (dica com "Selecionar" e "Esc") e "FerramentaMedir" (dica com "Medir" e "ME"). Selecionar vem ligado.
- Sinal `ferramenta_escolhida(str)` ("selecionar" | "medir") so quando o USUARIO escolhe (clique ou ME);
  `definir_ferramenta(str)` troca sem reemitir; `ferramenta()` devolve o nome atual.
- `definir_medir_disponivel(bool)`: falso desativa Medir e poe na dica "A medição precisa do desenho acelerado.".
  Na `MainWindow` em offscreen (reserva qrhi, sem `Cena`) Medir nasce desativada.
- `MainWindow`: coluna -> `viewport_3d.definir_ferramenta(nome)` (chamado so se o painel tiver o metodo: ele nasce na N6a);
  `viewport_3d.ferramenta_mudou(str)` -> `coluna.definir_ferramenta` (sinal nasce na N6a; o caso e pulado ate la).
- `preferencias.ATALHOS_FABRICA["medir"] == "ME"` (15 atalhos, sem duplicata); `MainWindow._acionar_comando("medir")` liga Medir
  na coluna (se disponivel); `M` sozinho nao liga nada e MM, MI continuam valendo.
- Preferencias salvas sem `medir` ganham ME; salvas com ME em outro comando caem no padrao com aviso (sem erro).
- Dialogo de Configuracoes, aba Atalhos, ganha a linha "Medir" (`gravador_medir`, valor "ME").
- Formato padrao: icone + nome, 148 px (os outros formatos sao da N5b).
Mutantes que estes testes matam: Medir fora de ATALHOS_FABRICA ou com outro codigo; "M" sozinho aciona medir; ME nao chega
a coluna; ME liga Medir com ela desativada; coluna na barra errada ou movel/flutuante; ferramentas nao exclusivas;
Selecionar nao nasce ligado; `definir_ferramenta` reemite o sinal (laco coluna <-> painel); clique nao chega ao painel;
Esc do painel nao devolve Selecionar; Medir ativa offscreen sem `Cena`; dica de motivo ausente; ME usado por outro
comando derruba as preferencias com erro ou nao volta ao padrao; preferencia sem `medir` fica sem ME; janela de atalhos
sem a linha Medir; coluna com largura diferente de 148 por padrao; coluna dentro do widget central (janela nativa a cobriria).
"""
import json
import logging

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QToolBar, QToolButton

from obrigatorio import pular
from openbim_app.atalhos import DespachanteAtalhos
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.main_window import MainWindow
from openbim_app.preferencias import (ATALHOS_FABRICA, Preferencias, arquivo_preferencias, carregar_preferencias,
                                      salvar_preferencias)
from openbim_app.viewport.painel_3d import PainelViewport3D

SEM = Qt.KeyboardModifier.NoModifier
MOTIVO = "A medição precisa do desenho acelerado."


def K(letra):
    return Qt.Key(ord(letra))


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def cfg(tmp_path, monkeypatch):
    pasta = tmp_path / "cfg"
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(pasta))
    return pasta


@pytest.fixture
def chamadas(monkeypatch):
    """Grava o que a janela manda ao painel; `raising=False` porque `definir_ferramenta` so nasce na N6a."""
    lista = []
    monkeypatch.setattr(PainelViewport3D, "definir_ferramenta", lambda self, nome: lista.append(nome), raising=False)
    return lista


@pytest.fixture
def nova(qapp, chamadas):
    abertas = []

    def f():
        w = MainWindow()
        w.show_error_dialogs = False
        w.cmds = []
        w.despachante_atalhos.comando_acionado.connect(w.cmds.append)
        abertas.append(w)
        return w
    yield f
    for w in abertas:
        w.close()


def acao(coluna, nome):
    a = coluna.findChild(QAction, nome)
    if a is None:
        b = coluna.findChild(QToolButton, nome)
        a = b.defaultAction() if b is not None else None
    assert a is not None, f"ferramenta {nome} nao encontrada"
    return a


def botao(coluna, nome):
    b = coluna.widgetForAction(acao(coluna, nome))
    assert isinstance(b, QToolButton)
    return b


def teclas(w, texto):
    alvo = w.viewport_3d._superficies[0]
    for c in texto:
        QTest.keyClick(alvo, K(c), SEM)
    QTest.qWait(1)


# ---------- coluna sozinha ----------

def test_coluna_nasce_com_selecionar_ligado(qapp):
    c = ColunaFerramentas()
    assert isinstance(c, QToolBar) and c.objectName() == "ColunaFerramentas"
    sel, med = acao(c, "FerramentaSelecionar"), acao(c, "FerramentaMedir")
    assert sel.isCheckable() and med.isCheckable()
    assert sel.isChecked() and not med.isChecked() and c.ferramenta() == "selecionar"
    assert c.orientation() == Qt.Orientation.Vertical and not c.isMovable() and not c.isFloatable()
    assert c.largura_formato() == 148  # formato padrao: icone e nome
    assert "Selecionar" in sel.toolTip() and "Esc" in sel.toolTip()
    c.definir_medir_disponivel(True)
    assert "Medir" in med.toolTip() and "ME" in med.toolTip()


def test_clicar_medir_liga_e_desliga_selecionar(qapp):
    c = ColunaFerramentas()
    c.definir_medir_disponivel(True)
    escolhidas = []
    c.ferramenta_escolhida.connect(escolhidas.append)
    botao(c, "FerramentaMedir").click()
    assert escolhidas == ["medir"] and c.ferramenta() == "medir"
    assert acao(c, "FerramentaMedir").isChecked() and not acao(c, "FerramentaSelecionar").isChecked()
    botao(c, "FerramentaSelecionar").click()
    assert escolhidas == ["medir", "selecionar"] and c.ferramenta() == "selecionar"
    assert acao(c, "FerramentaSelecionar").isChecked() and not acao(c, "FerramentaMedir").isChecked()


def test_definir_ferramenta_nao_reemite(qapp):
    c = ColunaFerramentas()
    c.definir_medir_disponivel(True)
    escolhidas = []
    c.ferramenta_escolhida.connect(escolhidas.append)
    c.definir_ferramenta("medir")
    assert c.ferramenta() == "medir" and acao(c, "FerramentaMedir").isChecked()
    assert not acao(c, "FerramentaSelecionar").isChecked()
    c.definir_ferramenta("selecionar")
    assert c.ferramenta() == "selecionar" and acao(c, "FerramentaSelecionar").isChecked()
    assert escolhidas == []


def test_medir_desativada_tem_dica_do_motivo_e_nao_liga(qapp):
    c = ColunaFerramentas()
    c.definir_medir_disponivel(False)
    med = acao(c, "FerramentaMedir")
    escolhidas = []
    c.ferramenta_escolhida.connect(escolhidas.append)
    assert not med.isEnabled() and not botao(c, "FerramentaMedir").isEnabled()
    assert MOTIVO in med.toolTip()
    botao(c, "FerramentaMedir").click()
    assert escolhidas == [] and c.ferramenta() == "selecionar" and not med.isChecked()
    c.definir_medir_disponivel(True)
    assert med.isEnabled() and MOTIVO not in med.toolTip()
    # Selecionar nunca fica desativada
    c.definir_medir_disponivel(False)
    assert acao(c, "FerramentaSelecionar").isEnabled()


def test_desativar_medir_ligada_volta_a_selecionar(qapp):
    c = ColunaFerramentas()
    c.definir_medir_disponivel(True)
    c.definir_ferramenta("medir")
    c.definir_medir_disponivel(False)
    assert c.ferramenta() == "selecionar" and acao(c, "FerramentaSelecionar").isChecked()


# ---------- janela principal ----------

def test_janela_coluna_a_esquerda_fora_do_widget_central(nova):
    w = nova()
    cols = w.findChildren(ColunaFerramentas)
    assert len(cols) == 1 and w.coluna_ferramentas is cols[0]
    c = w.coluna_ferramentas
    assert w.toolBarArea(c) == Qt.ToolBarArea.LeftToolBarArea
    assert not w.viewport_3d.isAncestorOf(c) and c.parent() is w
    assert not c.isMovable() and not c.isFloatable()
    menu = w.createPopupMenu()
    if menu is not None:
        assert c.toggleViewAction() not in menu.actions()
    assert c.largura_formato() == 148


def test_janela_offscreen_sem_cena_medir_desativada(nova):
    w = nova()
    assert w.viewport_3d.motor_ativo() == "qrhi"  # offscreen: reserva, sem Cena
    c = w.coluna_ferramentas
    med = acao(c, "FerramentaMedir")
    assert not med.isEnabled() and MOTIVO in med.toolTip()
    assert acao(c, "FerramentaSelecionar").isChecked() and c.ferramenta() == "selecionar"


def test_clique_na_coluna_chega_ao_painel(nova, chamadas):
    w = nova()
    c = w.coluna_ferramentas
    c.definir_medir_disponivel(True)
    botao(c, "FerramentaMedir").click()
    botao(c, "FerramentaSelecionar").click()
    assert chamadas == ["medir", "selecionar"]


def test_me_liga_medir_pelo_despachante(nova, chamadas):
    w = nova()
    c = w.coluna_ferramentas
    c.definir_medir_disponivel(True)
    teclas(w, "M")
    assert w.despachante_atalhos.pendente() == "M" and w.cmds == []
    assert c.ferramenta() == "selecionar" and chamadas == []  # M sozinho nao liga nada
    teclas(w, "E")
    assert w.cmds == ["medir"] and w.despachante_atalhos.pendente() == ""
    assert c.ferramenta() == "medir" and acao(c, "FerramentaMedir").isChecked()
    assert not acao(c, "FerramentaSelecionar").isChecked() and chamadas == ["medir"]


def test_me_com_medir_desativada_nao_faz_nada_nem_quebra(nova, chamadas):
    w = nova()  # offscreen: Medir desativada
    teclas(w, "ME")
    assert w.cmds == ["medir"]
    assert w.coluna_ferramentas.ferramenta() == "selecionar" and chamadas == []


def test_m_sozinho_nao_atrapalha_mm_e_mi(nova):
    w = nova()
    teclas(w, "MM")
    teclas(w, "MI")
    assert w.cmds == ["mover", "espelhar"]
    assert w.coluna_ferramentas.ferramenta() == "selecionar"


def test_esc_na_vista_devolve_selecionar_na_coluna(nova, chamadas):
    w = nova()
    c = w.coluna_ferramentas
    c.definir_medir_disponivel(True)
    teclas(w, "ME")
    assert c.ferramenta() == "medir"
    if not hasattr(PainelViewport3D, "ferramenta_mudou"):
        pular("sinal ferramenta_mudou do painel nasce na N6a", "OBIM_S07_OBRIGATORIO")
    chamadas.clear()
    w.viewport_3d.ferramenta_mudou.emit("selecionar")
    assert c.ferramenta() == "selecionar" and acao(c, "FerramentaSelecionar").isChecked()
    assert chamadas == []  # a coluna so acompanha: nao devolve a ordem ao painel (sem laco)


# ---------- atalho ME: tabela e preferencias ----------

def test_tabela_fabrica_tem_medir_me_e_15_sem_duplicata():
    assert ATALHOS_FABRICA["medir"] == "ME"
    # 19: os 15 mais pilar (PL), viga (VG), porta (PO) e janela (JA), decisoes do PO na F2-S06b e F2-S07
    assert len(ATALHOS_FABRICA) == 21 and len(set(ATALHOS_FABRICA.values())) == 21
    assert Preferencias().atalhos["medir"] == "ME"


def test_despachante_me_aciona_medir_e_m_sozinho_espera(qapp):
    d = DespachanteAtalhos(dict(ATALHOS_FABRICA))
    cmds = []
    d.comando_acionado.connect(cmds.append)
    assert d.alimentar_tecla(K("M"), "M", SEM, foco_editavel=False)
    assert d.pendente() == "M" and cmds == []
    assert d.alimentar_tecla(K("E"), "E", SEM, foco_editavel=False)
    assert cmds == ["medir"] and d.pendente() == ""
    for par, cmd in (("MM", "mover"), ("MI", "espelhar")):
        for ch in par:
            d.alimentar_tecla(K(ch), ch, SEM, foco_editavel=False)
        assert cmds[-1] == cmd


def test_preferencia_salva_sem_medir_ganha_me(cfg):
    cfg.mkdir(parents=True, exist_ok=True)
    arquivo_preferencias().write_text(json.dumps({"atalhos": {"voar": "VA"}}), "utf-8")
    p = carregar_preferencias()
    assert p.atalhos["medir"] == "ME" and p.atalhos["voar"] == "VA"
    assert len(p.atalhos) == 21 and len(set(p.atalhos.values())) == 21


def test_preferencia_antiga_de_14_atalhos_ganha_me(cfg):
    antigos = {k: v for k, v in ATALHOS_FABRICA.items() if k != "medir"}
    assert len(antigos) == 20
    cfg.mkdir(parents=True, exist_ok=True)
    arquivo_preferencias().write_text(json.dumps({"modo_mouse": "B", "atalhos": antigos}), "utf-8")
    p = carregar_preferencias()
    assert p.atalhos == ATALHOS_FABRICA and p.modo_mouse == "B"


def test_me_usado_em_outro_comando_cai_no_padrao_com_aviso(cfg, caplog):
    cfg.mkdir(parents=True, exist_ok=True)
    arquivo_preferencias().write_text(json.dumps({"atalhos": {"voar": "ME"}}), "utf-8")
    with caplog.at_level(logging.WARNING, logger="openbim"):
        p = carregar_preferencias()  # nunca levanta
    assert p.atalhos == ATALHOS_FABRICA
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_ida_e_volta_preserva_medir(cfg):
    p = Preferencias()
    p.atalhos = dict(ATALHOS_FABRICA, medir="MX")
    salvar_preferencias(p)
    assert carregar_preferencias().atalhos["medir"] == "MX"


# ---------- dialogo de atalhos ----------

def test_dialogo_de_atalhos_lista_medir(nova):
    w = nova()
    j = w.abrir_configuracoes("Atalhos")
    ed = j.findChild(QLineEdit, "gravador_medir")
    assert ed is not None and ed.text() == "ME"
    assert any(r.text().replace("&", "") == "Medir" for r in j.findChildren(QLabel))
    ed.setFocus()
    ed.selectAll()
    QTest.keyClicks(ed, "mx")
    QTest.keyClick(ed, Qt.Key_Return)
    assert w.despachante_atalhos.mapa()["medir"] == "MX"
    assert carregar_preferencias().atalhos["medir"] == "MX"
    j.close()
    j.deleteLater()
