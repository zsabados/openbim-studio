# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N6b: JanelaConfiguracoes (Mouse e 3D), Arquivo > Preferencias... e Ctrl+,.

Premissas de interface (alem do cartao): botoes Modo A/B sao QAbstractButton checaveis com "Modo A"/"Modo B"
no texto; a velocidade e um unico QAbstractSpinBox (valueChanged emite o sinal); categorias em um unico
QListWidget; o selo e um QLabel; o ramo lateral (lista ou ancestral dentro da janela) tem largura fixa de 228.
Persistencia lida via carregar_preferencias (schema do JSON nao importa). Ponte: se N6a nao existe, stub.

Mutantes: exigir OK/Aplicar; Ctrl+, nao registrado; nao salvar; nao ressincronizar velocidade (e loop de
re-emissao); selo ausente; abrir duas vezes duplica janelas.
"""
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QDialog, QDialogButtonBox, QLabel, QListWidget, QPushButton, QWidget,
)

import openbim_app.preferencias as mod_prefs
from openbim_app.localidade import criar_aplicacao


@pytest.fixture
def qapp():
    return criar_aplicacao([])


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    """Pasta de config isolada; exige o modulo real openbim_app.preferencias."""
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    return mod_prefs


@pytest.fixture
def janela(qapp, prefs, monkeypatch):
    def _exec_proibido(self, *a, **k):
        raise AssertionError("QDialog.exec() proibido: Configuracoes deve ser nao modal (show)")

    monkeypatch.setattr(QDialog, "exec", _exec_proibido)
    from openbim_app.main_window import MainWindow
    w = MainWindow()
    w.show_error_dialogs = False
    w.show()
    qapp.processEvents()
    yield w
    for d in w.findChildren(QWidget):
        if d.metaObject().className() == "JanelaConfiguracoes":
            d.close()
    w.close()


def _cfg(w):
    from openbim_app.dialogo_preferencias import JanelaConfiguracoes
    return [d for d in w.findChildren(JanelaConfiguracoes) if d.isVisible()]


def _botao(d, rotulo):
    achados = [b for b in d.findChildren(QAbstractButton) if b.isCheckable() and rotulo in b.text()]
    assert len(achados) == 1, f"esperava 1 botao checavel com {rotulo!r}"
    return achados[0]


def _spin(d):
    # guarda: os spins "casas_*" da pagina Unidades (C8b2) nao sao a velocidade
    achados = [s for s in d.findChildren(QAbstractSpinBox) if not s.objectName().startswith("casas_")]
    assert len(achados) == 1, "esperava 1 campo numerico (velocidade_voo)"
    return achados[0]


def _textos(d):
    t = [q.text() for q in d.findChildren(QLabel) if q.isVisibleTo(d)]
    for lw in d.findChildren(QListWidget):
        if lw.isVisibleTo(d):
            t += [lw.item(i).text() for i in range(lw.count())]
    return t


def test_acao_no_menu_arquivo_com_atalho(janela):
    assert janela.action_preferences.text() == "Configurações…"
    assert janela.action_preferences.shortcut() == QKeySequence("Ctrl+,")
    arquivo = next(a.menu() for a in janela.menuBar().actions() if a.text().replace("&", "") == "Arquivo")
    assert janela.action_preferences in arquivo.actions()


def test_trigger_abre_janela_com_selo_e_secao(janela):
    assert _cfg(janela) == []
    janela.action_preferences.trigger()
    (d,) = _cfg(janela)
    t = _textos(d)
    assert any("Vale na hora" in x for x in t)
    assert any(x == "Mouse e 3D" for x in t)
    lista = d.findChild(QListWidget)
    assert lista.currentItem().text() == "Mouse e 3D"
    w = lista
    while w is not None and w is not d and not (w.minimumWidth() == w.maximumWidth() == 228):
        w = w.parentWidget()
    assert w is not None and w is not d, "coluna lateral de 228 px"


def test_sem_botao_aplicar_ou_ok(janela):
    janela.abrir_configuracoes()
    (d,) = _cfg(janela)
    rotulos = {b.text().replace("&", "").strip().lower() for b in d.findChildren(QAbstractButton)}
    assert not rotulos & {"ok", "aplicar", "apply"}
    assert not [b for b in d.findChildren(QDialogButtonBox) if b.button(QDialogButtonBox.Ok)]
    assert not [b for b in d.findChildren(QPushButton) if b.isDefault() and b.text().lower() in ("ok",)]


def test_atalho_ctrl_virgula_abre(janela, qapp):
    janela.activateWindow()
    qapp.processEvents()
    QTest.keyClick(janela, Qt.Key_Comma, Qt.ControlModifier)
    qapp.processEvents()
    assert len(_cfg(janela)) == 1


def test_abrir_nao_bloqueia_e_devolve_janela(janela):
    from openbim_app.dialogo_preferencias import JanelaConfiguracoes
    d = janela.abrir_configuracoes("Mouse e 3D")  # exec() travaria aqui
    assert isinstance(d, JanelaConfiguracoes) and d.isVisible()
    assert not d.isModal() and d.windowModality() == Qt.NonModal


def test_abrir_duas_vezes_nao_duplica(janela, qapp):
    d1 = janela.abrir_configuracoes()
    d2 = janela.abrir_configuracoes()
    assert d1 is d2 and len(_cfg(janela)) == 1
    d1.close()
    d1.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    d3 = janela.abrir_configuracoes()
    assert d3 is not d1 and d3.isVisible() and len(_cfg(janela)) == 1


def test_trigger_vindo_de_atalhos_volta_para_mouse_e_3d(janela):
    d = janela.abrir_configuracoes("Atalhos")
    lista = d.findChild(QListWidget)
    assert lista.currentItem().text() == "Atalhos"
    janela.action_preferences.trigger()
    assert lista.currentItem().text() == "Mouse e 3D"


def test_modo_b_vale_na_hora_e_salva_mesmo_vindo_de_none(janela, prefs):
    assert prefs.carregar_preferencias().modo_mouse is None
    assert janela.viewport_3d.navegacao.modo() == "A"
    d = janela.abrir_configuracoes()
    vistos = []
    d.modo_mouse_escolhido.connect(vistos.append)
    _botao(d, "Modo B").click()
    assert janela.viewport_3d.navegacao.modo() == "B"
    assert vistos == ["B"]
    assert prefs.carregar_preferencias().modo_mouse == "B"
    assert prefs.arquivo_preferencias().exists()
    _botao(d, "Modo A").click()
    assert janela.viewport_3d.navegacao.modo() == "A"
    assert prefs.carregar_preferencias().modo_mouse == "A"


def test_janela_reflete_modo_salvo(janela, prefs):
    p = prefs.carregar_preferencias()
    p.modo_mouse = "B"
    prefs.salvar_preferencias(p)
    d = janela.abrir_configuracoes()
    assert _botao(d, "Modo B").isChecked() and not _botao(d, "Modo A").isChecked()


def test_velocidade_vale_na_hora_e_persiste(janela, prefs):
    d = janela.abrir_configuracoes()
    vistos = []
    d.velocidade_voo_escolhida.connect(vistos.append)
    _spin(d).setValue(7.5)
    assert janela.viewport_3d.navegacao.velocidade_voo() == pytest.approx(7.5)
    assert prefs.carregar_preferencias().velocidade_voo == pytest.approx(7.5)
    assert vistos and vistos[-1] == pytest.approx(7.5)


def test_roda_ressincroniza_campo_sem_reemitir(janela, prefs):
    d = janela.abrir_configuracoes()
    vistos = []
    d.velocidade_voo_escolhida.connect(vistos.append)
    janela.viewport_3d.navegacao.definir_velocidade_voo(9.0)  # como a roda: velocidade_voo_mudou
    assert _spin(d).value() == pytest.approx(9.0)
    assert vistos == []  # sem laco de re-emissao
    assert janela.viewport_3d.navegacao.velocidade_voo() == pytest.approx(9.0)


def test_sincronizar_preferencias_direto(janela, prefs, qapp):
    d = janela.abrir_configuracoes()
    p = prefs.Preferencias()
    p.modo_mouse, p.velocidade_voo = "B", 3.0
    vistos = []
    d.modo_mouse_escolhido.connect(vistos.append)
    d.velocidade_voo_escolhida.connect(vistos.append)
    d.sincronizar_preferencias(p)
    assert _botao(d, "Modo B").isChecked()
    assert _spin(d).value() == pytest.approx(3.0)
    assert vistos == []

    lista = d.findChild(QListWidget)
    grav = d.findChild(QWidget, "gravador_voar")
    spin = _spin(d)
    d.selecionar_secao("Atalhos")
    assert lista.currentItem().text() == "Atalhos" and grav.isVisibleTo(d) and not spin.isVisibleTo(d)
    d.selecionar_secao("Mouse e 3D")
    assert lista.currentItem().text() == "Mouse e 3D" and spin.isVisibleTo(d) and not grav.isVisibleTo(d)


def test_limites_spinbox_esc_sem_reverter_e_close_fecha_cfg(janela, prefs, qapp):
    d = janela.abrir_configuracoes()
    spin = _spin(d)
    assert spin.minimum() == pytest.approx(0.1) and spin.maximum() == pytest.approx(50.0)
    spin.setValue(0.01)
    assert spin.value() == pytest.approx(0.1)
    spin.setValue(99.0)
    assert spin.value() == pytest.approx(50.0)

    _botao(d, "Modo B").click()
    spin.setValue(12.5)
    QTest.keyClick(d, Qt.Key_Escape)
    qapp.processEvents()
    assert not d.isVisible()
    assert janela.viewport_3d.navegacao.modo() == "B"
    assert janela.viewport_3d.navegacao.velocidade_voo() == pytest.approx(12.5)
    salvo = prefs.carregar_preferencias()
    assert salvo.modo_mouse == "B" and salvo.velocidade_voo == pytest.approx(12.5)

    d2 = janela.abrir_configuracoes()
    assert d2.isVisible()
    janela.close()
    qapp.processEvents()
    assert not d2.isVisible()
