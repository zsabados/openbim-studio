# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-A-FIX2 (C): o cartao (comprimento e angulo) aparece a cada movimento do mouse, mesmo sem snap (passos 6 e 21)."""
import pytest

from test_f2_v2d_c9_oraculo import K, janela9, mover_mouse, clicar_mundo, tecla, digitar, pos, abrir, esperar, iniciar, enquadrar, _pastas_isoladas  # noqa: F401
from test_f2_v2d_c9_oraculo_b import cena  # noqa: F401


def _tem_cartao(lig):
    """Pixels escuros do texto do cartao (COR_CORTE) na caixa a direita-abaixo do mouse livre."""
    w = lig.widget
    cx, cy = w.mundo_para_tela(*lig.ferramenta.ponto_cursor())
    img = w.grab().toImage()
    return sum(img.pixelColor(int(cx) + dx, int(cy) + dy).lightness() < 60 for dx in range(14, 60) for dy in range(12, 32)) >= 5


def test_cartao_sem_snap_ao_desenhar_e_ao_digitar(cena):
    lig = cena.lig
    clicar_mundo(lig, -4.0, 19.0)
    mover_mouse(lig, -3.0, 19.7)  # longe de qualquer snap
    assert lig.ferramenta.indicador() is None, "premissa: sem snap"
    assert lig.ferramenta.cartao_info()[0]
    assert _tem_cartao(lig), "cartao deve aparecer sem snap"
    digitar(lig, "2")
    assert _tem_cartao(lig), "e enquanto digita"
