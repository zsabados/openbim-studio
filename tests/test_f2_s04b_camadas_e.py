# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra e previa de parede com camadas (F2-S04b-E)."""
import pytest

from openbim_app import paredes
from openbim_app.viewport import parede_opcoes as PO
from test_f2_s04_c8b_oraculo import _limpa, _pastas_isoladas, m, novo, qapp  # noqa: F401


def test_barra_seis_linhas_e_previa_do_nucleo(qapp, m):
    tp = paredes.criar_tipo_camadas(m.s, m.h, "Tres", [("A", 0.02, "acabamento"), ("B", 0.14, "estrutura"), ("C", 0.03, "acabamento")])
    b = PO.BarraOpcoesParede()
    b.recarregar(PO.ler_niveis_validos(m.s), PO.ler_tipos(m.s))
    assert b._cb_l.count() == 6
    b.definir_tipo(tp)
    b.definir_linha("nucleo_direita")
    g = b.molde()
    assert g.espessura == pytest.approx(0.19)
    assert paredes.recuo(paredes.camadas_previa(m.s, g), g.linha) == pytest.approx(-0.02)
    assert paredes.camadas_previa(m.s, g._replace(linha="eixo")) is None
