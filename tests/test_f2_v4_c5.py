# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C5: barra de estado no padrao do design v4 (altura, ordem, snap aceso, X/Y)."""
import pytest
from PySide6.QtWidgets import QApplication, QMainWindow

from openbim_app.barra_estado import BarraEstadoStudio, formatar_xy
from openbim_app.tema import FONTE_MONO, TOKENS


@pytest.fixture
def barra():
    QApplication.instance() or QApplication([])
    j = QMainWindow()
    b = BarraEstadoStudio(j.statusBar(), parent=j)
    j.resize(1000, 300)
    j.show()
    QApplication.processEvents()
    yield j.statusBar(), b
    j.close()


def test_altura_entre_26_e_28(barra):
    sb, _ = barra
    assert 26 <= sb.height() <= 28


def test_ordem_dos_itens(barra):
    sb, b = barra
    x = lambda w: w.mapTo(sb, w.rect().topLeft()).x()  # noqa: E731
    b.definir_dica("Parede: clique")
    b.definir_eco("W")
    snaps = [b._snaps[t] for t in ("final", "meio", "intersecao", "perpendicular")]
    seq = [b._dica_lbl, b._eco, *snaps, b._xy, b._escala, b._unidade]
    xs = [x(w) for w in seq]
    assert xs == sorted(xs) and len(set(xs)) == len(xs), xs
    assert all((w.width(), w.height()) == (20, 20) for w in snaps)
    assert b._xy.font().family() == FONTE_MONO


def test_definir_snap_ativo(barra):
    _, b = barra
    b.definir_snap_ativo("meio", False)
    assert TOKENS["accent-tint"].lower() in b._snaps["meio"].styleSheet().lower()
    assert all(TOKENS["accent-tint"].lower() not in b._snaps[t].styleSheet().lower() for t in ("final", "intersecao", "perpendicular"))
    b.definir_snap_ativo(None, False)
    assert all(TOKENS["accent-tint"].lower() not in w.styleSheet().lower() for w in b._snaps.values())


def test_xy_segue_cursor(barra):
    _, b = barra
    assert b._xy.text() == "X —  Y —"
    b.definir_xy(4.2, 7.1)
    assert b._xy.text() == "X 4,20  Y 7,10" == formatar_xy(4.2, 7.1)
