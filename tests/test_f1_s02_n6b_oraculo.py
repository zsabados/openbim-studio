# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N6b: JanelaConfiguracoes (Mouse e 3D), Arquivo > Preferencias... e Ctrl+,.

Premissas de interface (alem do cartao): botoes Modo A/B sao QAbstractButton checaveis com "Modo A"/"Modo B"
no texto; a velocidade e um unico QAbstractSpinBox (valueChanged emite o sinal); categorias em um unico
QListWidget; o selo e um QLabel; o ramo lateral (lista ou ancestral dentro da janela) tem largura fixa de 228.
Persistencia lida via carregar_preferencias (schema do JSON nao importa). Ponte: se N6a nao existe, stub.

Mutantes: exigir OK/Aplicar; Ctrl+, nao registrado; nao salvar; nao ressincronizar velocidade (e loop de
re-emissao); selo ausente; abrir duas vezes duplica janelas.
"""
import json
import sys
import types
from dataclasses import dataclass, field

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QDialogButtonBox, QLabel, QListWidget, QPushButton, QWidget,
)

from openbim_app.localidade import criar_aplicacao


def _stub_preferencias():
    m = types.ModuleType("openbim_app.preferencias")

    @dataclass
    class Preferencias:
        modo_mouse: str | None = None
        atalhos: dict = field(default_factory=dict)
        velocidade_voo: float = 5.0
        vista_inicial: tuple = (-45.0, 30.0)

    def arquivo_preferencias():
        from openbim_app import caminhos
        return caminhos.pasta_configuracao() / "preferencias.json"

    def carregar_preferencias():
        try:
            d = json.loads(arquivo_preferencias().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Preferencias()
        p = Preferencias()
        for k in ("modo_mouse", "velocidade_voo"):
            if k in d:
                setattr(p, k, d[k])
        return p

    def salvar_preferencias(pref):
        a = arquivo_preferencias()
        a.parent.mkdir(parents=True, exist_ok=True)
        a.write_text(json.dumps({"modo_mouse": pref.modo_mouse, "velocidade_voo": pref.velocidade_voo}),
                     encoding="utf-8")
        return a

    m.Preferencias, m.arquivo_preferencias = Preferencias, arquivo_preferencias
    m.carregar_preferencias, m.salvar_preferencias = carregar_preferencias, salvar_preferencias
    return m


@pytest.fixture
def qapp():
    return criar_aplicacao([])


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    """Pasta de config isolada; usa o modulo real de N6a se existir, senao um stub."""
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    try:
        import openbim_app.preferencias as mod
    except ImportError:
        mod = _stub_preferencias()
        monkeypatch.setitem(sys.modules, "openbim_app.preferencias", mod)
    return mod


@pytest.fixture
def janela(qapp, prefs):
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
    achados = d.findChildren(QAbstractSpinBox)
    assert len(achados) == 1, "esperava 1 campo numerico (velocidade_voo)"
    return achados[0]


def _textos(d):
    t = [q.text() for q in d.findChildren(QLabel)]
    for lw in d.findChildren(QListWidget):
        t += [lw.item(i).text() for i in range(lw.count())]
    return t


def test_acao_no_menu_arquivo_com_atalho(janela):
    assert janela.action_preferences.text() == "Preferências…"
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


def test_abrir_duas_vezes_nao_duplica(janela):
    janela.abrir_configuracoes()
    janela.abrir_configuracoes()
    assert len(_cfg(janela)) == 1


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


def test_sincronizar_preferencias_direto(janela, prefs):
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
    d.selecionar_secao("Mouse e 3D")
