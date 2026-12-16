"""F2-V2D-A-C5b: Esc no ramo 'ponto' devolve o campo para distancia (revisao C5, item 1)."""
from openbim_app.viewport.parede_desenho import DesenhoParede
from test_f2_s04_c7b_oraculo import qapp  # noqa: F401  (fixtures)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)


def test_tab_esc_ponto_volta_campo_distancia():
    d = DesenhoParede()
    d.clicar((0, 0, 0))
    d.tab()
    assert d.campo == "angulo"
    assert d.esc() == "ponto"
    assert d.campo == "distancia"
    d.clicar((1, 1, 0))
    d.digitar("5")
    assert d.texto_digitado == "5" and d.texto_angulo == ""
