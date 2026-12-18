# SPDX-License-Identifier: AGPL-3.0-or-later
"""C4a: abas de vista no design v4 (altura, icones, botao Camadas, botao 'N abas')."""
import pytest
from PySide6.QtWidgets import QApplication, QWidget

from openbim_app.vistas_abas import AbasVistas


@pytest.fixture
def abas():
    app = QApplication.instance() or QApplication([])
    a = AbasVistas(QWidget())
    a.resize(900, 400)
    a.show()
    app.processEvents()
    yield a
    a.close()


def test_altura_e_icones(abas):
    abas.abrir_planta({"gid": "p1", "nome": "Terreo"})
    assert 30 <= abas.barra.tabSizeHint(0).height() <= 32
    assert not abas.barra.tabIcon(0).isNull() and not abas.barra.tabIcon(1).isNull()


def test_camadas_fora_da_pilha_e_emite(abas):
    assert not abas.botao_camadas.geometry().intersects(abas.pilha.geometry())
    visto = []
    abas.camadas_pedido.connect(lambda: visto.append(1))
    abas.botao_camadas.click()
    assert visto == [1]


def test_muitas_abas_mostram_botao_n_abas(abas):
    assert not abas.botao_abas.isVisibleTo(abas)
    for i in range(30):
        abas.abrir_planta({"gid": f"p{i}", "nome": f"Planta numero {i}"})
    assert abas.botao_abas.isVisibleTo(abas)
    assert "31" in abas.botao_abas.text()
    abas.botao_abas.menu().aboutToShow.emit()
    acoes = abas.botao_abas.menu().actions()
    assert len(acoes) == 31
    acoes[0].trigger()
    assert abas.indice_ativo() == 0
    abas.fechar_plantas()
    assert not abas.botao_abas.isVisibleTo(abas)



def test_botao_novo_abre_popover_ancorado():
    from openbim_app.main_window import MainWindow
    QApplication.instance() or QApplication([])
    j = MainWindow()
    j.show_error_dialogs = False
    j.show()
    chamadas = []
    j.controle_visibilidade.abrir_camadas = lambda ancora=None: chamadas.append(ancora)
    j.abas.botao_camadas.click()
    assert chamadas == [j.abas.botao_camadas]
    assert not j.viewport_3d.botao_camadas.isVisible()
    j.close()
