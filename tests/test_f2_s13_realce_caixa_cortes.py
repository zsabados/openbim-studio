# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13: com corte e nível na tela, arrastar a caixa não muda o desenho deles (nem a fonte)."""
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest

from openbim_app.planta2d.corte_linha import LinhaCorte
from test_f2_v2d_c6_oraculo import _camada, _caixa, _q, criar, qapp  # noqa: F401


def test_cortes_e_niveis_iguais_durante_a_caixa(criar):
    v = criar(_camada(a=_caixa(-1.0, -0.2, 0.0, 0.2)))
    f = QFont(v.font())
    f.setBold(True)
    f.setItalic(True)
    v.setFont(f)
    v.definir_cortes((LinhaCorte("c", "Corte A", (-2.0, 1.5), (2.0, 1.5), (0.0, 1.0)),))
    v.definir_niveis((("Terreo 0,00", 1.0),), (-2.0, 2.0))
    topo = QRect(0, 0, v.width(), _q(v, 0.0, 0.6).y())  # acima da peça e da caixa: só cortes e níveis
    antes = v.grab().toImage().copy(topo)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, -2.0, -1.0))
    QTest.mouseMove(v, _q(v, 0.5, 0.5))
    assert v.grab().toImage().copy(topo) == antes
    QTest.mouseMove(v, _q(v, 0.5, 0.5) + QPoint(1, 0))
    assert v.grab().toImage().copy(topo) == antes
