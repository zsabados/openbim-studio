# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S06b-UI1: PL/VG, Estrutura v4 (D5), snap C, barras/ferramentas Pilar/Viga (D3/D4), D1/D2."""
import math
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from openbim_app import estrutura as E
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.estado_projeto import codificar_guid_id
from openbim_app.planta2d import (
    estrutura_ferramenta as EF,
    estrutura_opcoes as EO,
    hachura,
    leve,
    ligacao,
    snaps2d,
    vista,
)
from openbim_app.preferencias import ATALHOS_FABRICA
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_ui1_oraculo import _WidgetFalso


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _malha_caixa(x0, y0, z0, x1, y1, z1, nivel, eh_piso=False, eh_viga=False):
    v = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    t = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
                  [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
                  [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], int)
    return leve.Malha(v, t, nivel, (x0, y0, z0, x1, y1, z1), eh_piso, eh_viga)


def test_atalhos_e_botao_estrutura_v4_d5(app):
    assert ATALHOS_FABRICA["pilar"] == "PL" and ATALHOS_FABRICA["viga"] == "VG"
    col = ColunaFerramentas()
    assert len(col._divisorias) == 3 and "estrutura" in col._acoes
    escolhidas = []
    col.ferramenta_escolhida.connect(escolhidas.append)
    col.escolher_ferramenta("viga")
    assert col.modo_estrutura() == "viga" and escolhidas[-1] == "viga"
    col.escolher_ferramenta("pilar")
    assert col.modo_estrutura() == "pilar" and escolhidas[-1] == "pilar"
    for w in (44, 76, 148):
        col.definir_largura(w)
        col.resize(w, col.sizeHint().height())
        col.show()
        app.processEvents()
        assert col.width() == w


def test_snap_centro_c():
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.adicionar({"pilar": _malha_caixa(1.0, 1.0, 0.0, 1.2, 1.2, 2.8, "n0")})
    sn = snaps2d.SnapsPlanta({g: cam.peca(g) for g in cam.guids()})
    assert sn.definir_letra("C")
    res = sn.resolver((1.11, 1.09), 0.01)
    assert res.snap is not None and res.snap.tipo == "centro"
    assert res.ponto == pytest.approx((1.1, 1.1), abs=1e-6)


def test_d3_pilar_ancora_espaco_90_e_xy(app, novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    ns = EO.ler_niveis_validos(x.s)
    b = EO.BarraOpcoesPilar()
    b.recarregar(ns, [], "m")
    b.travar_nivel(ns[0].guid)
    assert b.topo_preso() is True and b.estrutural() is True
    b.definir_ancora("ie")  # canto inferior esquerdo: centro fica em (+0.10, +0.10)
    cam = leve.CamadaLeve(ns[0].guid, 1.2, (0.0, 3.0))
    lig = SimpleNamespace(camada=cam, widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    ferr = EF.FerramentaPilar2D(lig, x.s, x.h, b, on_criado=criados.append)
    ferr.mouse_mover(2.0, 3.0)
    assert ferr.comandos()
    assert ferr.tecla(Qt.Key_Space) and b.rotacao() == pytest.approx(90.0)
    ferr.mouse_clicar(2.0, 3.0)
    assert len(criados) == 1
    gp = E.ler_pilar(x.f, criados[0])
    assert gp.rotacao == pytest.approx(math.pi / 2, abs=1e-6)
    # ie rotacionado 90°: local (+0.10, +0.10) -> (-0.10, +0.10)
    assert gp.ponto == pytest.approx((1.90, 3.10), abs=1e-6)
    g2 = ferr.inserir_em(5.0, 6.0)
    assert g2 is not None and E.ler_pilar(x.f, g2).ponto == pytest.approx((4.90, 6.10), abs=1e-6)
    valido(x.f)


def test_viga_dois_cliques_e_acompanhar_d4(app, novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    ns = EO.ler_niveis_validos(x.s)
    b = EO.BarraOpcoesViga()
    b.recarregar(ns, [], "m")
    b.travar_nivel(ns[1].guid)
    b.definir_acompanhar(False)
    cam = leve.CamadaLeve(ns[1].guid, 1.2, (3.0, 6.0))
    lig = SimpleNamespace(camada=cam, widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    ferr = EF.FerramentaViga2D(lig, x.s, x.h, b, on_criado=criados.append)
    ferr.mouse_clicar(0.0, 0.0)
    ferr.mouse_mover(4.0, 0.0)
    assert ferr.comandos()
    ferr.mouse_clicar(4.0, 0.0)
    assert len(criados) == 1
    assert x.h._lat.obter("estrutura", codificar_guid_id(criados[0])) is None
    b.definir_acompanhar(True)
    ferr.mouse_clicar(0.0, 2.0)
    ferr.mouse_clicar(4.0, 2.0)
    assert len(criados) == 2
    assert x.h._lat.obter("estrutura", codificar_guid_id(criados[1]))["classe"] == "viga"
    valido(x.f)


def test_d1_viga_tracejada_e_projecao_superior_e_d2_hachura(app):
    # D1: viga do nivel de cima some na planta (F2-S13 decisão 7) e segue tracejada no forro (z=[2.6, 3.0], z_c=1.2, faixa=(0, 3))
    m_viga_sup = _malha_caixa(0.0, 0.0, 2.6, 4.0, 0.15, 3.0, "n1", eh_viga=True)
    m_viga_prop = _malha_caixa(0.0, 2.0, -0.4, 4.0, 2.15, 0.0, "n0", eh_viga=True)
    calc = ligacao.LigacaoPlanta._calcular(SimpleNamespace(), {"vs": m_viga_sup, "vp": m_viga_prop}, (), ("n0", 1.2, (0.0, 3.0), 0.0), 0, 0)
    assert "vs" not in calc.preparado and "vs" in calc.remover and "vp" in calc.preparado
    forro = ligacao.LigacaoPlanta._calcular(SimpleNamespace(_tipo="FORRO"), {"vs": m_viga_sup, "vp": m_viga_prop}, (), ("n0", 1.2, (0.0, 3.0), 0.0), 0, 0)
    assert "vs" in forro.preparado and "vp" not in forro.preparado
    cam_f = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam_f.aplicar(forro.preparado)
    vf = vista.VistaPlanta(cam_f)
    vf.resize(400, 300)
    cmds_f = [c for c in vf.comandos_desenho() if c.tipo == "vista" and c.guid == "vs"]
    assert cmds_f and all(c.tracejado for c in cmds_f)
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.aplicar(calc.preparado)
    vp = vista.VistaPlanta(cam)
    vp.resize(400, 300)
    cmds_v = [c for c in vp.comandos_desenho() if c.tipo == "vista" and c.guid in ("vs", "vp")]
    assert {c.guid for c in cmds_v} == {"vp"} and all(c.tracejado for c in cmds_v)
    # D2: pilar cortado usa hachura do material (pontos para concreto)
    assert hachura.categoria_de("Concreto", None) == "concreto"
    assert hachura.PADROES["concreto"].familia == "pontos"
