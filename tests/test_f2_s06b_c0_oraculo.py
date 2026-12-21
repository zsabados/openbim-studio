# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S06b-C0 (T3): mudar_viga(acompanhar=...) e cota absoluta D4 ao mudar nivel."""
import ifcopenshell.util.placement as U
import pytest
import s05_conteudo_aux as R
from openbim_app import estrutura as E, niveis as N
from openbim_app.estado_projeto import codificar_guid_id
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401


def _niveis(f):
    return sorted(f.by_type("IfcBuildingStorey"), key=lambda s: U.get_local_placement(s.ObjectPlacement)[2, 3])


def _z_topo_viga(f, gid, k):
    b = f.by_guid(gid)
    return float(U.get_local_placement(b.ObjectPlacement)[2, 3]) / k


def test_c0_mudar_viga_acompanhar_ida_volta_e_recusa(novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    n0 = _niveis(x.f)[0].GlobalId
    g = E.criar_viga(
        x.s, x.h, E.GeoViga(n0, (0, 0), (4, 0), 0.0, 0.15, 0.40, None),
        vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"),
    )
    assert x.h._lat.obter("estrutura", codificar_guid_id(g)) is None

    with pytest.raises(E.EstruturaInvalida):
        E.mudar_viga(x.s, x.h, g, acompanhar="sim")

    foto0 = x.foto()
    r1 = E.mudar_viga(x.s, x.h, g, acompanhar=True)
    assert r1 is not None
    reg = x.h._lat.obter("estrutura", codificar_guid_id(g))
    assert reg["classe"] == "viga" and reg["ref_nivel"] == n0 and reg["deslocamento_topo"] == pytest.approx(0.0)
    # idempotente
    assert E.mudar_viga(x.s, x.h, g, acompanhar=True) is None
    # desfazer / refazer
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []
    with x.s.escrever() as esc:
        assert x.h.refazer(esc)
    assert x.h._lat.obter("estrutura", codificar_guid_id(g)) is not None

    # desligar acompanhar apaga o registro .obim
    r2 = E.mudar_viga(x.s, x.h, g, acompanhar=False)
    assert r2 is not None and x.h._lat.obter("estrutura", codificar_guid_id(g)) is None
    assert E.mudar_viga(x.s, x.h, g, acompanhar=False) is None
    valido(x.f)


def test_c0_d4_viga_sem_vinculo_mantem_cota_mundo_ao_subir_nivel(novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    ns = _niveis(x.f)
    n1 = ns[1].GlobalId
    cota1_m = float(U.get_local_placement(ns[1].ObjectPlacement)[2, 3]) / 1000.0
    g_presa = E.criar_viga(
        x.s, x.h, E.GeoViga(n1, (0, 0), (4, 0), 0.0, 0.15, 0.40, None),
        vincular_nivel=True, fabrica=("Viga 15x40", "Concreto"),
    )
    g_solta = E.criar_viga(
        x.s, x.h, E.GeoViga(n1, (0, 2), (4, 2), 0.0, 0.15, 0.40, None),
        vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"),
    )
    z_presa0 = _z_topo_viga(x.f, g_presa, 1000.0)
    z_solta0 = _z_topo_viga(x.f, g_solta, 1000.0)
    foto0 = x.foto()

    N.aplicar(x.s, x.h, [N.MudarCota(n1, (cota1_m + 0.5) * 1000.0, False)])

    assert _z_topo_viga(x.f, g_presa, 1000.0) == pytest.approx(z_presa0 + 0.5, abs=1e-6)
    assert E.ler_viga(x.f, g_presa).deslocamento == pytest.approx(0.0, abs=1e-6)
    # D4: viga sem vinculo fica na mesma cota absoluta no mundo
    assert _z_topo_viga(x.f, g_solta, 1000.0) == pytest.approx(z_solta0, abs=1e-6)
    assert E.ler_viga(x.f, g_solta).deslocamento == pytest.approx(-0.5, abs=1e-6)
    valido(x.f)

    # Ctrl+Z restaura tudo
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []
