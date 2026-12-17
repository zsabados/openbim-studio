"""F2-FIX-S03 itens 3 e 4: rótulos dos eixos no 3D (volta da planta e zoom out)."""
import pytest
from PySide6.QtWidgets import QApplication, QStackedWidget, QWidget

from test_f1_s07_n6a_oraculo import _construir, _fechar, qapp  # noqa: F401  (qapp: fixture)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

SEG = [("A", (0.0, 0.0, 0.0), (0.0, 6.0, 0.0)), ("B", (4.0, 0.0, 0.0), (4.0, 6.0, 0.0))]


@pytest.fixture
def pn(qapp, tmp_path, monkeypatch):
    p = _construir(qapp, tmp_path, monkeypatch, com_lote=False)
    yield p
    _fechar(p)


def visiveis(p):
    return [w for w in p.__dict__.get("_rotulos_w", []) if w.isVisible()]


def test_04_rotulos_voltam_ao_voltar_da_planta(pn):
    pilha = QStackedWidget()
    pilha.addWidget(pn)
    pilha.addWidget(QWidget())
    pilha.resize(600, 400)
    pilha.show()
    pn.definir_eixos(SEG, [0.0])
    QApplication.processEvents()
    assert len(visiveis(pn)) == 2
    pilha.setCurrentIndex(1)
    QApplication.processEvents()
    assert visiveis(pn) == []
    pilha.setCurrentIndex(0)
    QApplication.processEvents()
    assert len(visiveis(pn)) == 2
    pn.setParent(None)
    pilha.close()


def test_04b_volta_com_projecao_ainda_invalida_no_show(pn):
    # no showEvent a projeção real ainda vale NaN: os rótulos precisam ser refeitos logo depois
    import numpy as np
    from PySide6.QtCore import QTimer
    pilha = QStackedWidget()
    pilha.addWidget(pn)
    pilha.addWidget(QWidget())
    pilha.resize(600, 400)
    pilha.show()
    pn.definir_eixos(SEG, [0.0])
    QApplication.processEvents()
    pilha.setCurrentIndex(1)
    QApplication.processEvents()
    boa = pn._cena.projetar
    pn._cena.projetar = lambda p: np.full((len(p), 2), np.nan)
    QTimer.singleShot(0, lambda: setattr(pn._cena, "projetar", boa))  # antes do timer do showEvent
    pilha.setCurrentIndex(0)
    QApplication.processEvents()
    assert len(visiveis(pn)) == 2
    pn.setParent(None)
    pilha.close()
