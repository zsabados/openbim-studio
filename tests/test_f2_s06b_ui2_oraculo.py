# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S06b-UI2: PainelEstrutura e DialogoTipoEstrutura (pilar retangular/circular, viga, travadas)."""
import math

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import estrutura as ES
from openbim_app.dialogo_tipo_estrutura import DialogoTipoEstrutura
from openbim_app.estado_projeto import codificar_guid_id
from openbim_app.painel_estrutura import PainelEstrutura
from openbim_app.planta2d import estrutura_opcoes as EO
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_dialogo_tipo_pilar_retangular_circular_e_viga(app, novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    n0 = EO.ler_niveis_validos(x.s)[0].guid

    # Criar tipo pilar retangular
    dp = DialogoTipoEstrutura(x.s, x.h, "pilar", ("m", 1.0, 2))
    assert dp.valido
    dp.edt_nome.setText("Pilar 25x50")
    dp.edt_larg.setText("0,25")
    dp.edt_prof.setText("0,50")
    assert dp.ok() and dp.guid_tipo is not None

    # Criar tipo pilar circular
    dc = DialogoTipoEstrutura(x.s, x.h, "pilar", ("m", 1.0, 2))
    dc.edt_nome.setText("Pilar D30")
    dc.cmb_forma.setCurrentIndex(1)
    dc.edt_diam.setText("0,30")
    assert dc.ok() and dc.guid_tipo is not None
    with x.s.ler() as arq:
        assert ES._ler_secao_tipo(arq, arq.by_guid(dc.guid_tipo))[:4] == ("circular", None, None, pytest.approx(0.30))

    # Criar tipo viga
    dv = DialogoTipoEstrutura(x.s, x.h, "viga", ("m", 1.0, 2))
    dv.edt_nome.setText("Viga 20x50")
    dv.edt_larg.setText("0,20")
    dv.edt_prof.setText("0,50")
    assert dv.ok() and dv.guid_tipo is not None

    # Editar tipo pilar com instancia travada: cancelar nao muda, confirmar continua
    g_p = ES.criar_pilar(x.s, x.h, ES.GeoPilar(n0, (0, 0), 0.0, 2.8, "retangular", 0.25, 0.50, None, 0.0, True, dp.guid_tipo))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="travar"):
        esc.arquivo.by_guid(g_p).Representation.Representations[0].Items[0].Depth = 1.0
        esc.arquivo.by_guid(g_p).Representation.Representations[0].Items[0].SweptArea.XDim = 999.0  # trava secao
    confirmados = []
    de_canc = DialogoTipoEstrutura(x.s, x.h, "pilar", ("m", 1.0, 2), tipo=dp.guid_tipo,
                                   confirmar=lambda lst: (confirmados.append(lst), False)[1])
    de_canc.edt_larg.setText("0,30")
    assert de_canc.ok() is False and confirmados
    de_ok = DialogoTipoEstrutura(x.s, x.h, "pilar", ("m", 1.0, 2), tipo=dp.guid_tipo, confirmar=lambda _lst: True)
    de_ok.edt_larg.setText("0,30")
    assert de_ok.ok() is True
    valido(x.f)


def test_painel_estrutura_pilar_viga_e_travada(app, novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    ns = EO.ler_niveis_validos(x.s)
    n0, n1 = ns[0].guid, ns[1].guid

    gp = ES.criar_pilar(
        x.s, x.h, ES.GeoPilar(n0, (1, 1), 0.0, 2.8, "retangular", 0.20, 0.20, None, 0.0, True, None),
        topo_preso=False, fabrica=("Pilar 20x20", "Concreto"),
    )
    gv = ES.criar_viga(
        x.s, x.h, ES.GeoViga(n1, (0, 0), (4, 0), 0.0, 0.15, 0.40, None),
        vincular_nivel=True, fabrica=("Viga 15x40", "Concreto"),
    )

    p = PainelEstrutura()
    assert p.mostrar(gp, x.s, x.h, ("m", 1.0, 2))
    assert not p.ck_topo_preso.isChecked()
    p.edt_altura.setText("3,20")
    p._altura_enter()
    p.edt_rotacao.setText("45")
    p._rot_enter()
    p._aplicar(estrutural=False)
    p._aplicar(topo_preso=True)
    lp = ES.ler_pilar(x.f, gp)
    assert lp.rotacao == pytest.approx(math.pi / 4, abs=1e-6) and lp.estrutural is False
    assert x.h._lat.obter("estrutura", codificar_guid_id(gp))["classe"] == "pilar"

    assert p.mostrar(gv, x.s, x.h, ("m", 1.0, 2))
    assert p.ck_acompanhar.isChecked()
    p.edt_topo.setText("-0,10")
    p._topo_enter()
    p._aplicar(acompanhar=False)
    lv = ES.ler_viga(x.f, gv)
    assert lv.deslocamento == pytest.approx(-0.10, abs=1e-6)
    assert x.h._lat.obter("estrutura", codificar_guid_id(gv)) is None

    # travada -> somente leitura
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="travar"):
        esc.arquivo.by_guid(gv).Representation.Representations[0].Items[0].Depth = 1.0
    assert p.mostrar(gv, x.s, x.h, ("m", 1.0, 2))
    assert not p.edt_topo.isEnabled() and "travada" in p.lbl_motivo.text().lower()
    valido(x.f)
