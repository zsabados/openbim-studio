# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes F1-S08-C6c: submenu Abrir recentes na MainWindow (offscreen)."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

from openbim_app import pastas_projeto
from openbim_app.main_window import MainWindow
from openbim_app.preferencias import (
    MAX_RECENTES,
    arquivo_preferencias,
    carregar_preferencias,
    registrar_recente,
)
from test_f1_s08_c6a2_oraculo_a import _botao_contendo, _criar_ifc_com_parede, _responder_dialogo
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _janela_c6b


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def cfg_tmp(tmp_path, monkeypatch):
    monkeypatch.delenv("OBIM_S05_FALHA_EM", raising=False)
    monkeypatch.delenv("OBIM_S05_MORRER_EM", raising=False)
    pasta = tmp_path / "cfg"
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(pasta))
    return pasta


@pytest.fixture
def window(qapp):
    w = MainWindow()
    yield w
    w.close()


def _acoes_recentes(window: MainWindow):
    acoes = window.menu_recentes.actions()
    itens = []
    limpar = None
    for a in acoes:
        if a.isSeparator():
            continue
        if a.text() == "Limpar recentes":
            limpar = a
        elif a.isEnabled():
            itens.append(a)
    return itens, limpar


def test_submenu_vazio_inicial(window):
    acoes_arquivo = [a for a in window.menuBar().actions() if a.text().replace("&", "") == "Arquivo"]
    assert len(acoes_arquivo) == 1
    submenus = [a.menu() for a in acoes_arquivo[0].menu().actions() if a.menu() is not None]
    assert window.menu_recentes in submenus
    assert window.menu_recentes.title() == "Abrir recentes"

    itens, limpar = _acoes_recentes(window)
    assert itens == []
    assert limpar is not None
    assert not limpar.isEnabled()


def test_submenu_ordem_e_limite_10(window, tmp_path):
    caminhos = [str(tmp_path / f"proj_{i:02d}.ifc") for i in range(12)]
    for c in caminhos:
        registrar_recente(c)

    window.menu_recentes.aboutToShow.emit()
    itens, limpar = _acoes_recentes(window)

    esperado = list(reversed(caminhos[2:]))
    assert len(itens) == MAX_RECENTES == 10
    assert [a.text() for a in itens] == esperado
    assert [a.data() for a in itens] == esperado
    assert limpar is not None and limpar.isEnabled()


def test_limpar_recentes_esvazia_menu_e_preferencias(window, tmp_path):
    registrar_recente(tmp_path / "a.ifc")
    registrar_recente(tmp_path / "b.ifc")
    window.menu_recentes.aboutToShow.emit()

    itens, limpar = _acoes_recentes(window)
    assert len(itens) == 2
    assert limpar is not None and limpar.isEnabled()

    limpar.trigger()

    assert carregar_preferencias().recentes == []
    itens_pos, limpar_pos = _acoes_recentes(window)
    assert itens_pos == []
    assert limpar_pos is not None and not limpar_pos.isEnabled()


def test_arquivo_ausente_avisa_e_oferece_remover(window, tmp_path):
    existente, _, _ = _criar_ifc_com_parede(tmp_path, "existe.ifc")
    ausente = tmp_path / "sumiu.ifc"

    registrar_recente(existente)
    registrar_recente(ausente)
    window.menu_recentes.aboutToShow.emit()

    itens, _ = _acoes_recentes(window)
    assert itens[0].data() == str(ausente)

    # Primeiro: usuario escolhe Manter -> avisa e mantem na lista
    with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "Manter")) as vistos:
        itens[0].trigger()
    assert len(vistos) == 1
    assert vistos[0]["titulo"] == "Arquivo não encontrado"
    assert str(ausente) in carregar_preferencias().recentes

    # Segundo: usuario escolhe Remover da lista -> remove de preferencias.json e do menu
    window.menu_recentes.aboutToShow.emit()
    itens, _ = _acoes_recentes(window)
    with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "Remover")) as vistos2:
        itens[0].trigger()
    assert len(vistos2) == 1
    assert carregar_preferencias().recentes == [str(existente)]
    itens_pos, _ = _acoes_recentes(window)
    assert [a.data() for a in itens_pos] == [str(existente)]


def test_clique_chama_abrir_projeto_ui_e_respeita_pergunta_salvar(tmp_path, monkeypatch):
    alvo, _, _ = _criar_ifc_com_parede(tmp_path, "alvo.ifc")
    registrar_recente(alvo)

    chamados = []
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        w.menu_recentes.aboutToShow.emit()
        itens, _ = _acoes_recentes(w)
        assert len(itens) == 1

        monkeypatch.setattr(w, "abrir_projeto_ui", lambda c: chamados.append(c))
        itens[0].trigger()
        assert chamados == [str(alvo)]


def test_clique_recente_com_projeto_modificado_pergunta_salvar(tmp_path, monkeypatch):
    p1, _, _ = _criar_ifc_com_parede(tmp_path / "d1", "p1.ifc")
    p2, _, _ = _criar_ifc_com_parede(tmp_path / "d2", "p2.ifc")
    registrar_recente(p2)

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, p1)
        with w.projeto.sessao.escrever() as esc, w.projeto.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "PastaTeste")
        w._atualizar_titulo()
        assert "*" in w.windowTitle()

        w.menu_recentes.aboutToShow.emit()
        itens, _ = _acoes_recentes(w)
        acao_p2 = next(a for a in itens if a.data() == str(p2))

        # Cancela na pergunta de salvar -> nao troca de projeto
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "Cancelar")) as vistos:
            acao_p2.trigger()
        assert len(vistos) == 1
        assert vistos[0]["titulo"] == "Alterações não salvas"
        assert str(w.projeto.caminho) == str(p1)


def test_abrir_e_salvar_como_registram_recentes(tmp_path, monkeypatch):
    p1, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "inicial.ifc")
    p2 = tmp_path / "obra" / "copia.ifc"

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, p1)
        assert carregar_preferencias().recentes[0] == str(p1)

        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(p2), "Arquivos IFC (*.ifc)"))
        assert w.salvar_projeto_como() is True

        assert carregar_preferencias().recentes[:2] == [str(p2), str(p1)]
        itens, _ = _acoes_recentes(w)
        assert [a.data() for a in itens[:2]] == [str(p2), str(p1)]
        assert arquivo_preferencias().parent == tmp_path / "cfg"


def test_duas_janelas_simultaneas_ultima_gravacao_vence(qapp, tmp_path):
    p1 = str(tmp_path / "win1.ifc")
    p2 = str(tmp_path / "win2.ifc")

    w1 = MainWindow()
    w2 = MainWindow()
    try:
        w1._registrar_recente(p1)
        w2._registrar_recente(p2)

        assert carregar_preferencias().recentes == [p2, p1]

        w1.menu_recentes.aboutToShow.emit()
        itens_w1, _ = _acoes_recentes(w1)
        assert [a.data() for a in itens_w1] == [p2, p1]
    finally:
        w1.close()
        w2.close()
