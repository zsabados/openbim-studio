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


def _ids_viga(f, gid):
    b = f.by_guid(gid)
    return (b.ObjectPlacement.id(), b.Representation.id())


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_c0_mudar_viga_acompanhar_ida_volta_nao_regrava_e_recusa(novo, esq, un, k):
    f = casa(esq, un)
    x = novo(f, k)
    ns = _niveis(x.f)
    n0, n1 = ns[0].GlobalId, ns[1].GlobalId
    g = E.criar_viga(
        x.s, x.h, E.GeoViga(n0, (0, 0), (4, 0), 0.0, 0.15, 0.40, None),
        vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"),
    )
    assert x.h._lat.obter("estrutura", codificar_guid_id(g)) is None

    for ruim in ("sim", 1, 0):
        with pytest.raises(E.EstruturaInvalida):
            E.mudar_viga(x.s, x.h, g, acompanhar=ruim)

    ids0 = _ids_viga(x.f, g)
    foto0 = x.foto()
    r1 = E.mudar_viga(x.s, x.h, g, acompanhar=True)
    assert r1 is not None
    assert _ids_viga(x.f, g) == ids0  # Ajuste 3: toggle puro nao regrava IFC
    reg = x.h._lat.obter("estrutura", codificar_guid_id(g))
    assert reg["classe"] == "viga" and reg["ref_nivel"] == n0 and reg["deslocamento_topo"] == pytest.approx(0.0)
    assert E.mudar_viga(x.s, x.h, g, acompanhar=True) is None  # idempotente

    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []
    with x.s.escrever() as esc:
        assert x.h.refazer(esc)
    assert x.h._lat.obter("estrutura", codificar_guid_id(g)) is not None

    # toggle puro desligar nao regrava IFC
    r2 = E.mudar_viga(x.s, x.h, g, acompanhar=False)
    assert r2 is not None and _ids_viga(x.f, g) == ids0
    assert x.h._lat.obter("estrutura", codificar_guid_id(g)) is None
    assert E.mudar_viga(x.s, x.h, g, acompanhar=False) is None

    # combinado com nivel e deslocamento
    E.mudar_viga(x.s, x.h, g, nivel=n1, deslocamento=-0.20, acompanhar=True)
    reg2 = x.h._lat.obter("estrutura", codificar_guid_id(g))
    assert reg2["ref_nivel"] == n1 and reg2["deslocamento_topo"] == pytest.approx(-0.20)
    assert E.ler_viga(x.f, g).nivel == n1 and E.ler_viga(x.f, g).deslocamento == pytest.approx(-0.20)
    valido(x.f)


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_c0_d4_viga_sem_vinculo_mantem_cota_mundo_ao_subir_descer_nivel(novo, esq, un, k):
    f = casa(esq, un)
    x = novo(f, k)
    ns = _niveis(x.f)
    n1 = ns[1].GlobalId
    cota1_m = float(U.get_local_placement(ns[1].ObjectPlacement)[2, 3]) / k
    g_presa = E.criar_viga(
        x.s, x.h, E.GeoViga(n1, (0, 0), (4, 0), 0.0, 0.15, 0.40, None),
        vincular_nivel=True, fabrica=("Viga 15x40", "Concreto"),
    )
    g_solta = E.criar_viga(
        x.s, x.h, E.GeoViga(n1, (0, 2), (4, 2), 0.0, 0.15, 0.40, None),
        vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"),
    )
    z_presa0 = _z_topo_viga(x.f, g_presa, k)
    z_solta0 = _z_topo_viga(x.f, g_solta, k)
    foto0 = x.foto()

    N.aplicar(x.s, x.h, [N.MudarCota(n1, (cota1_m + 0.5) * k, False)])
    assert _z_topo_viga(x.f, g_presa, k) == pytest.approx(z_presa0 + 0.5, abs=1e-6)
    assert E.ler_viga(x.f, g_presa).deslocamento == pytest.approx(0.0, abs=1e-6)
    assert _z_topo_viga(x.f, g_solta, k) == pytest.approx(z_solta0, abs=1e-6)
    assert E.ler_viga(x.f, g_solta).deslocamento == pytest.approx(-0.5, abs=1e-6)

    N.aplicar(x.s, x.h, [N.MudarCota(n1, (cota1_m - 0.3) * k, False)])
    assert _z_topo_viga(x.f, g_solta, k) == pytest.approx(z_solta0, abs=1e-6)
    assert E.ler_viga(x.f, g_solta).deslocamento == pytest.approx(0.3, abs=1e-6)
    valido(x.f)

    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []


def test_c0_d4_apagar_destino_e_inserir_novo_no_mesmo_plano(novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    ns = _niveis(x.f)
    n0, n1 = ns[0].GlobalId, ns[1].GlobalId
    cota0 = float(U.get_local_placement(ns[0].ObjectPlacement)[2, 3])
    cota1 = float(U.get_local_placement(ns[1].ObjectPlacement)[2, 3])
    g0 = E.criar_viga(x.s, x.h, E.GeoViga(n0, (0, 0), (3, 0), 0.0, 0.15, 0.40, None),
                      vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"))
    g1 = E.criar_viga(x.s, x.h, E.GeoViga(n1, (0, 2), (3, 2), 0.0, 0.15, 0.40, None),
                      vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"))
    z0, z1 = _z_topo_viga(x.f, g0, 1000.0), _z_topo_viga(x.f, g1, 1000.0)

    # Ordem 1: MudarCota(n1) + Apagar(n1, destino=n0) -> g1 mantem cota, g0 fica parada
    N.aplicar(x.s, x.h, [N.MudarCota(n1, cota1 + 500.0, False), N.Apagar(n1, n0)])
    assert _z_topo_viga(x.f, g0, 1000.0) == pytest.approx(z0, abs=1e-6)
    assert _z_topo_viga(x.f, g1, 1000.0) == pytest.approx(z1, abs=1e-6)
    valido(x.f)

    # Desfaz e testa Ordem 2: MudarCota(n0) + Apagar(n1, destino=n0)
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    N.aplicar(x.s, x.h, [N.MudarCota(n0, cota0 + 400.0, False), N.Apagar(n1, n0)])
    assert _z_topo_viga(x.f, g0, 1000.0) == pytest.approx(z0, abs=1e-6)
    assert _z_topo_viga(x.f, g1, 1000.0) == pytest.approx(z1, abs=1e-6)
    valido(x.f)

    # Desfaz e testa Inserir + Apagar(n1, destino=novo) + MudarCota(novo)
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    N.aplicar(x.s, x.h, [
        N.Inserir(n0, True, "Mezanino", cota0 + 1500.0),
        N.Apagar(n1, ("novo", 0)),
        N.MudarCota(("novo", 0), cota0 + 2000.0, False),
    ])
    assert _z_topo_viga(x.f, g1, 1000.0) == pytest.approx(z1, abs=1e-6)
    valido(x.f)


def test_c0_registro_corrompido_e_borda_1000(novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    n1 = _niveis(x.f)[1].GlobalId
    cota1 = float(U.get_local_placement(_niveis(x.f)[1].ObjectPlacement)[2, 3])
    g_lixo = E.criar_viga(x.s, x.h, E.GeoViga(n1, (0, 0), (3, 0), 0.0, 0.15, 0.40, None),
                          vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"))
    g_borda = E.criar_viga(x.s, x.h, E.GeoViga(n1, (0, 2), (3, 2), -999.5, 0.15, 0.40, None),
                           vincular_nivel=False, fabrica=("Viga 15x40", "Concreto"))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="lixo") as t:
        t.lado.criar("estrutura", codificar_guid_id(g_lixo), {"classe": "corrupto"})
    ids_lixo0 = _ids_viga(x.f, g_lixo)
    N.aplicar(x.s, x.h, [N.MudarCota(n1, cota1 + 500.0, False)])
    # Ajuste 5: limpeza de registro corrompido nao regrava IFC no mesmo passo
    assert x.h._lat.obter("estrutura", codificar_guid_id(g_lixo)) is None
    assert _ids_viga(x.f, g_lixo) == ids_lixo0
    # Ajuste 4: borda -999.5 - 0.5 == -1000.0 clampada
    assert E.ler_viga(x.f, g_borda).deslocamento == pytest.approx(-1000.0, abs=1e-6)
    valido(x.f)
