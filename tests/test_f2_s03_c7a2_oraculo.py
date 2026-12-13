# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C7a, parte 2 (mesmo contrato do c7a): menu Modelo > Eixos… e abertura pela MainWindow (critério 5)."""
import pytest
from types import SimpleNamespace

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo: fixture)
from test_f2_s03_c7a_oraculo import qapp, _isolar  # noqa: F401  (fixtures)
from openbim_app.lateral import Lateral


@pytest.fixture
def janela(qapp, novo, monkeypatch):
    import openbim_app.main_window as MW
    chamadas = []

    class Falso:
        def __init__(self, *a, **k):
            chamadas.append((a, k))

        def exec(self):
            return 1
    monkeypatch.setattr(MW, "DialogoEixos", Falso, raising=False)
    f = casa()
    m = novo(f, 1)
    w = MW.MainWindow()
    w.projeto = SimpleNamespace(sessao=m.s, historico=m.h, lateral=Lateral(), arquivo=f, somente_leitura=False, autosave=object())
    w._atualizar_menu_editar()
    yield w, m, chamadas
    w.projeto = None
    w.close()


def test_05_menu_modelo_estados_e_abertura(janela, monkeypatch):
    w, m, chamadas = janela
    menu = next(a.menu() for a in w.menuBar().actions() if "Modelo" in a.text())
    assert w.acao_eixos in menu.actions() and w.acao_eixos.text() == "Eixos…" and w.acao_eixos.isEnabled()
    w.acao_eixos.trigger()
    (a, k), = chamadas
    assert a[:4] == (m.s, m.h, "mm", 0.001) and k.get("parent") is w
    w.projeto.somente_leitura = True
    w._atualizar_menu_editar()
    assert not w.acao_eixos.isEnabled()
    w.projeto.somente_leitura = False
    monkeypatch.setattr(w, "abertura_em_curso", lambda: True)
    w._atualizar_menu_editar()
    assert not w.acao_eixos.isEnabled()
    monkeypatch.undo()
    w.projeto = None
    w._atualizar_menu_editar()
    assert not w.acao_eixos.isEnabled()
