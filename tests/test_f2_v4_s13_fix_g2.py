# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-S13 correção: atalhos Alt dos menus, Inverter lado, Selecionar no Ctrl+K e datas traduzíveis."""
from types import SimpleNamespace

from PySide6.QtCore import QTranslator
from PySide6.QtWidgets import QApplication

from openbim_app import tela_inicial
from openbim_app.planta2d.esquadria_ferramenta import FerramentaEsquadria2D
from test_f1_s08_c6a2_oraculo_a import _janela_isolada


def test_menus_alt_e_selecionar_do_comando(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        textos = [a.text() for a in w.menuBar().actions()]
        assert {"&Arquivo", "&Editar", "&Modelo", "&Vista", "A&juda"} <= set(textos)
        w.coluna_ferramentas.definir_ferramenta("parede")
        w._acionar_comando("selecionar")
        assert w.coluna_ferramentas.ferramenta() == "selecionar"


def test_inverter_lado_vale_depois_de_fixar_porta():
    QApplication.instance() or QApplication([])
    lig = SimpleNamespace(widget=SimpleNamespace(update=lambda: None))
    f = FerramentaEsquadria2D(lig, None, None, SimpleNamespace())
    f._fixo = ({"ox": 0.0, "oy": 0.0, "ux": 1.0, "uy": 0.0, "nx": 0.0, "ny": 1.0}, 1.0)
    f.mouse_mover(1.5, 1.0)
    assert f._ab_esq
    f._inverter_lado()
    f.mouse_mover(1.5, 1.0)
    assert not f._ab_esq


def test_datas_da_tela_inicial_traduziveis(tmp_path):
    class Ingles(QTranslator):
        def translate(self, ctx, texto, *_):
            return "today" if texto == "hoje" else ""

    app = QApplication.instance() or QApplication([])
    arq = tmp_path / "a.ifc"
    arq.write_text("x")
    t = Ingles()
    app.installTranslator(t)
    try:
        assert tela_inicial._data_relativa(str(arq)) == "today"
    finally:
        app.removeTranslator(t)
