# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S07b C3a: o ímã do programa (cache da camada) ignora o rodapé; a aba sem planta comum desarma."""
from types import SimpleNamespace

import pytest

from openbim_app.planta2d import leve
from openbim_app.planta2d.ferramentas import PecasDaCamada
from test_f2_s05_ui1_oraculo import _caixa_malha


def test_ima_pela_camada_ignora_o_rodape():
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.adicionar({"parede": _caixa_malha(0, 0, 0.0, 4, 0.15, 2.8, "n0"),
                   "rodape": _caixa_malha(0, 0.15, 0.0, 4, 0.165, 0.07, "n0")._replace(eh_rodape=True)})
    assert PecasDaCamada(cam).segmentos()[:, [1, 3]].max() == pytest.approx(0.15, abs=1e-6)


@pytest.mark.parametrize("lig", [None, SimpleNamespace(_tipo="FORRO", ferramenta=None, camada=SimpleNamespace(nivel="n0"))])
def test_trocar_de_aba_desarma_o_rodape(lig):
    from openbim_app.coluna_ferramentas import ColunaFerramentas
    from openbim_app.main_window import MainWindow
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    coluna, barra, nada = ColunaFerramentas(), [], lambda *_: None
    coluna.definir_ferramenta("rodape")
    travar = SimpleNamespace(travar_nivel=nada)
    fake = SimpleNamespace(
        barra_parede=travar, barra_piso=travar, barra_forro=travar,
        ligacao_ativa=lambda: lig, _sincronizar_nivel_baixo=nada, _atualizar_barra_selecao=nada, coluna_ferramentas=coluna,
        barra_estado=SimpleNamespace(definir_snap_ativo=nada), abas=SimpleNamespace(aba_3d_ativa=lambda: True),
        viewport_3d=SimpleNamespace(parede_ativa=lambda: False), _parar_ferramentas_planta=nada, _barra_rodape_visivel=barra.append)
    MainWindow._ao_mudar_aba_vistas(fake)
    assert barra == [False] and coluna.ferramenta() == "selecionar"
