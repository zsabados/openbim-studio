# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-S13-08: faixa única 34 px de opções contextuais, pílula dinâmica e Inverter lado."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.main_window import MainWindow
from openbim_app.planta2d import esquadria_ferramenta as EF, esquadria_opcoes as EO
from openbim_app.tema import FONTE_MONO


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_faixas_34px_e_pilulas_v4(app):
    w = MainWindow()
    try:
        w.resize(1100, 600)
        w.show()
        pares = (
            ("parede", w._barra_parede_visivel, w.barra_parede, "Parede"),
            ("piso", w._barra_piso_visivel, w.barra_piso, "Piso"),
            ("forro", w._barra_forro_visivel, w.barra_forro, "Forro"),
            ("rodape", w._barra_rodape_visivel, w.barra_rodape, "Rodapé"),
            ("pilar", w._barra_pilar_visivel, w.barra_pilar, "Pilar"),
            ("viga", w._barra_viga_visivel, w.barra_viga, "Viga"),
            ("esquadria", w._barra_esquadria_visivel, w.barra_esquadria, "Porta"),
            ("mover", w._barra_mover_visivel, w.barra_mover, "Mover"),
            ("espelhar", w._barra_espelhar_visivel, w.barra_espelhar, "Espelhar"),
            ("desenho2d", w._barra_desenho2d_visivel, w.barra_desenho2d, "Linha"),
        )
        for nome_tb, fn, barra, titulo in pares:
            w._ocultar_barras_opcoes(exceto=nome_tb)
            fn(True)
            app.processEvents()
            tb = getattr(w, f"_tb_{nome_tb}")
            assert tb.height() == 34 and barra.height() == 34
            assert not tb.isMovable() and not tb.isFloatable()
            assert barra._pilula.height() == 24 and barra._pilula._lbl.text() == titulo

        assert w.barra_parede._ed.font().family() == FONTE_MONO
        assert w.barra_esquadria._ed_peit.font().family() == FONTE_MONO
        assert w.barra_piso._ed_topo.font().family() == FONTE_MONO
    finally:
        w.close()


def test_pilulas_dinamicas_e_inverter_lado(app):
    b_esq = EO.BarraOpcoesEsquadria()
    assert b_esq._pilula._lbl.text() == "Porta"
    assert not b_esq._btn_inverter.isHidden()

    lig = SimpleNamespace(camada=SimpleNamespace(nivel="n0", z_c=1.2), widget=SimpleNamespace(update=lambda: None))
    ferr = EF.FerramentaEsquadria2D(lig, None, None, b_esq)
    inicial = ferr._ab_esq
    b_esq._btn_inverter.click()
    assert ferr._ab_esq is (not inicial)

    b_esq.recarregar("janela", [], "m")
    assert b_esq._pilula._lbl.text() == "Janela"
    assert b_esq._btn_inverter.isHidden()

    from openbim_app.planta2d.desenho2d_opcoes import BarraOpcoesDesenho2D
    b_d2 = BarraOpcoesDesenho2D()
    assert b_d2._pilula._lbl.text() == "Linha"
    b_d2.definir_classe("area")
    assert b_d2._pilula._lbl.text() == "Área"
