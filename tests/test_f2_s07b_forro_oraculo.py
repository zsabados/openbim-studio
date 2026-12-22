# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b C1 (motor do forro): IfcCovering CEILING, altura = face de baixo, vinculo, furos, edicao, 1 passo."""
import ifcopenshell.geom
import ifcopenshell.util.element as UE
import pytest
import s05_conteudo_aux as R
from openbim_app import edicao, paredes, pisos
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import LAJE, _caixa, _casa_2_comodos, _niveis

RET = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))
FURO = ((1.0, 1.0), (1.6, 1.0), (1.6, 1.6), (1.0, 1.6))
GESSO = ("Forro de gesso", (("Gesso", 0.0125, "acabamento"),))
CASOS = [(e, u) for e in ("IFC4", "IFC2X3") for u in ("MILLIMETRE", "METRE")]


def _fo():
    import openbim_app.forros as FO
    return FO


def _faixa_z(f, guid):
    """(zmin, zmax) reais no mundo, em metros, pela geometria do ifcopenshell (independe de `ler`)."""
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    zs = ifcopenshell.geom.create_shape(st, f.by_guid(guid)).geometry.verts[2::3]
    return min(zs), max(zs)


def _geo(FO, nivel, altura=2.6, tipo=None, furos=(), contorno=RET):
    return FO.GeoForro(nivel, (pisos.Regiao(contorno, furos),), altura, tipo)


def _desfazer(x):
    with x.s.escrever(espera=0.2) as esc:
        return x.h.desfazer(esc)


def _refazer(x):
    with x.s.escrever(espera=0.2) as esc:
        return x.h.refazer(esc)


def _comodo(novo):
    """Casa de 2 comodos com um forro de gesso vinculado no comodo da esquerda."""
    FO = _fo()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    reg, lig = FO.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    g = FO.criar(x.s, x.h, FO.GeoForro(n0, (reg,), 2.6, None), vinculo=pisos.Vinculo("face_interna", lig, ()), fabrica=GESSO)
    return FO, x, n0, ws, lig, g


@pytest.mark.parametrize("esq,un", CASOS)
def test_criar_grava_ifccovering_ceiling_valido_e_um_passo(novo, esq, un):
    FO = _fo()
    f = casa(esq, un)
    x = novo(f, 1000.0 if un == "MILLIMETRE" else 1.0)
    n = _niveis(f)[1]  # nivel de cima: cota diferente de zero
    cota = pisos.U.get_local_placement(n.ObjectPlacement)[2, 3] / x.k
    assert cota > 0
    foto0 = x.foto()
    g = FO.criar(x.s, x.h, _geo(FO, n.GlobalId, furos=(FURO,)), fabrica=GESSO)
    c = f.by_guid(g)
    assert c.is_a() == "IfcCovering" and c.PredefinedType == "CEILING" and c.Name == "Forro de gesso"
    assert UE.get_container(c) == n
    tp = UE.get_type(c)
    assert tp.is_a() == "IfcCoveringType" and tp.PredefinedType == "CEILING"
    [us] = [r.RelatingMaterial for r in c.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    assert us.is_a("IfcMaterialLayerSetUsage")
    assert (us.LayerSetDirection, us.DirectionSense) == ("AXIS3", "POSITIVE")
    assert us.OffsetFromReferenceLine == pytest.approx(0.0, abs=1e-9)
    assert [ly.Material.Name for ly in us.ForLayerSet.MaterialLayers] == ["Gesso"]
    assert not c.HasOpenings  # furo mora no perfil, como no piso
    # altura = face de BAIXO acima do piso do nivel; a espessura sobe
    assert _faixa_z(f, g) == pytest.approx((cota + 2.6, cota + 2.6125), abs=1e-6)
    geo = FO.ler(f, g)
    assert geo.nivel == n.GlobalId and geo.altura == pytest.approx(2.6, abs=1e-6) and geo.tipo == tp.GlobalId
    assert _caixa(geo.regioes[0].contorno) == pytest.approx((0, 0, 4, 3), abs=1e-6)
    assert _caixa(geo.regioes[0].furos[0]) == pytest.approx((1.0, 1.0, 1.6, 1.6), abs=1e-6)
    assert FO.reconhecer_editavel(f, g).estado == "editavel"
    valido(f)
    foto1 = x.foto()
    assert _desfazer(x) and R.diferencas(x.foto(), foto0) == []  # 1 passo leva forro e tipo de fabrica
    assert _refazer(x) and R.diferencas(x.foto(), foto1) == []


def test_tipos_de_fabrica_e_do_usuario(novo):
    FO = _fo()
    f = casa()
    x = novo(f)
    n = _niveis(f)[0].GlobalId
    assert [(nome, [c[0] for c in cs]) for nome, cs in FO.TIPOS_FABRICA] == [
        ("Forro de gesso", ["Gesso"]), ("Forro de PVC", ["PVC"]), ("Forro de madeira", ["Madeira"])]
    for fab in FO.TIPOS_FABRICA:
        FO.criar(x.s, x.h, _geo(FO, n), fabrica=fab)
    FO.criar(x.s, x.h, _geo(FO, n, altura=3.0), fabrica=FO.TIPOS_FABRICA[0])  # segundo uso reaproveita o tipo
    meu = FO.criar_tipo(x.s, x.h, "Meu forro", [("Gesso", 0.0125, "acabamento"), ("Metal", 0.05, "estrutura")])
    # revestimento de piso e tipo de piso nao aparecem na lista de forros
    with x.s.escrever(espera=0.2) as esc, x.h.transacao(esc, rotulo="ceramica"):
        paredes._rel(f, "IfcCoveringType", Name="Ceramica", PredefinedType="FLOORING")
    pisos.criar_tipo(x.s, x.h, "Laje", [LAJE])
    ts = FO.listar_tipos(f)
    assert [t.nome for t in ts] == ["Forro de PVC", "Forro de gesso", "Forro de madeira", "Meu forro"]
    [t] = [t for t in ts if t.guid == meu]
    assert [(c.material, c.funcao) for c in t.camadas] == [("Gesso", "acabamento"), ("Metal", "estrutura")]
    assert [t.nome for t in pisos.listar_tipos(f)] == ["Laje"]
    with pytest.raises(FO.ForroInvalido):
        FO.criar_tipo(x.s, x.h, "Meu forro", [("Gesso", 0.02, "acabamento")])
    valido(f)


def test_recusas_nao_mexem_no_arquivo(novo):
    FO = _fo()
    f = casa()
    x = novo(f)
    n = _niveis(f)[0].GlobalId
    foto0 = x.foto()
    laco = ((0.0, 0.0), (4.0, 3.0), (4.0, 0.0), (0.0, 3.0))
    fora = ((3.5, 1.0), (5.0, 1.0), (5.0, 2.0), (3.5, 2.0))
    ruins = [_geo(FO, n, altura=a) for a in (0.0, -2.6, float("nan"), float("inf"), 1000.1, "2.6", True)]
    ruins += [_geo(FO, n, contorno=laco), _geo(FO, n, furos=(fora,)), _geo(FO, "nao-existe")]
    for geo in ruins:
        with pytest.raises(FO.ForroInvalido):
            FO.criar(x.s, x.h, geo, fabrica=GESSO)
    with pytest.raises(FO.ForroInvalido):
        FO.criar(x.s, x.h, _geo(FO, n))  # sem tipo nem fabrica
    assert R.diferencas(x.foto(), foto0) == [] and not _desfazer(x)


def test_so_ceiling_e_forro_e_piso_nao_confunde(novo):
    FO = _fo()
    f = casa()
    x = novo(f)
    n = _niveis(f)[0].GlobalId
    g = FO.criar(x.s, x.h, _geo(FO, n), fabrica=GESSO)
    tl = pisos.criar_tipo(x.s, x.h, "Laje", [LAJE])
    p = pisos.criar(x.s, x.h, pisos.GeoPiso(n, (pisos.Regiao(RET, ()),), 0.0, tl, False))
    assert pisos.reconhecer_editavel(f, g) == ("travada", "classe")
    assert FO.reconhecer_editavel(f, p) == ("travada", "classe")
    assert FO.reconhecer_editavel(f, "nao-existe") == ("travada", "classe")
    with pytest.raises(FO.ForroInvalido):
        FO.criar(x.s, x.h, _geo(FO, n, tipo=tl))  # tipo de piso nao serve
    with x.s.escrever(espera=0.2) as esc, x.h.transacao(esc, rotulo="vira revestimento"):
        f.by_guid(g).PredefinedType = "FLOORING"
    assert FO.reconhecer_editavel(f, g) == ("travada", "classe")
    with pytest.raises(FO.ForroInvalido):
        FO.mudar(x.s, x.h, g, altura=2.4)


def test_comodo_usa_so_paredes_do_proprio_nivel(novo):
    FO = _fo()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    reg, lig = FO.regiao_por_paredes(x.f, n0, (1.5, 1.5))
    assert _caixa(reg.contorno) == pytest.approx((0.075, 0.075, 2.925, 2.925), abs=1e-6)
    assert set(lig) == {ws[0], ws[2], ws[3], ws[4]}
    n1 = _niveis(x.f)[1].GlobalId
    pisos.regiao_por_paredes(x.f, n1, (1.5, 1.5))  # o piso de cima fecha nas paredes de baixo...
    with pytest.raises(FO.ForroInvalido, match="aberto"):
        FO.regiao_por_paredes(x.f, n1, (1.5, 1.5))  # ...o forro nao


def test_acompanha_parede_junto_com_piso_em_um_passo(novo):
    FO, x, n0, ws, lig, g = _comodo(novo)
    tl = pisos.criar_tipo(x.s, x.h, "Laje", [LAJE])
    rg = FO.ler(x.f, g).regioes[0]
    p = pisos.criar(x.s, x.h, pisos.GeoPiso(n0, (rg,), 0.0, tl, False), vinculo=pisos.Vinculo("face_interna", lig, ()))
    FO.mudar(x.s, x.h, g, furos=((FURO,),))
    assert FO.ler_vinculo(x.h, g).borda == "face_interna"  # furo nao solta
    z0 = _faixa_z(x.f, g)
    antes = x.foto()
    paredes.mover(x.s, x.h, [ws[4]], (0.5, 0.0, 0.0))
    geo = FO.ler(x.f, g)
    assert _caixa(geo.regioes[0].contorno)[2] == pytest.approx(3.425, abs=1e-6)
    assert _caixa(pisos.ler(x.f, p).regioes[0].contorno)[2] == pytest.approx(3.425, abs=1e-6)
    assert len(geo.regioes[0].furos) == 1 and _faixa_z(x.f, g) == pytest.approx(z0, abs=1e-6)
    assert not FO.solto(x.h, g) and x.f.by_guid(g).PredefinedType == "CEILING"
    valido(x.f)
    assert _desfazer(x) and R.diferencas(x.foto(), antes) == []


def test_apagar_parede_solta_e_apagar_forro_limpa_registro(novo):
    FO, x, n0, ws, lig, g = _comodo(novo)
    edicao.apagar(x.s, x.h, [ws[3]])
    assert FO.solto(x.h, g) and _caixa(FO.ler(x.f, g).regioes[0].contorno)[2] == pytest.approx(2.925, abs=1e-6)
    antes = x.foto()
    edicao.apagar(x.s, x.h, [g])
    assert not x.f.by_type("IfcCovering") and FO.ler_vinculo(x.h, g) is None
    valido(x.f)
    assert _desfazer(x) and R.diferencas(x.foto(), antes) == []


def test_mover_sozinho_solta_e_mover_com_as_paredes_mantem(novo):
    FO, x, n0, ws, lig, g = _comodo(novo)
    antes = x.foto()
    edicao.mover(x.s, x.h, [*ws, g], (1.0, 2.0, 0.0))
    assert _caixa(FO.ler(x.f, g).regioes[0].contorno) == pytest.approx((1.075, 2.075, 3.925, 4.925), abs=1e-6)
    assert FO.ler_vinculo(x.h, g).sementes[0] == pytest.approx((2.5, 3.5), abs=0.5)
    paredes.mover(x.s, x.h, [ws[4]], (0.5, 0.0, 0.0))  # continua acompanhando depois da mudanca
    assert _caixa(FO.ler(x.f, g).regioes[0].contorno)[2] == pytest.approx(4.425, abs=1e-6)
    assert _desfazer(x) and _desfazer(x) and R.diferencas(x.foto(), antes) == []
    edicao.mover(x.s, x.h, [g], (0.2, 0.0, 0.0))
    assert FO.ler_vinculo(x.h, g) is None  # igual ao piso: movido sozinho vira contorno livre
    assert _caixa(FO.ler(x.f, g).regioes[0].contorno)[0] == pytest.approx(0.275, abs=1e-6)
    valido(x.f)


def test_mover_paredes_desconectando_solta_o_forro(novo):
    FO, x, n0, ws, lig, g = _comodo(novo)
    edicao.mover(x.s, x.h, [ws[4]], (0.5, 0.0, 0.0), desconectar=True)
    assert FO.solto(x.h, g) and _caixa(FO.ler(x.f, g).regioes[0].contorno)[2] == pytest.approx(2.925, abs=1e-6)


def test_mudar_altura_tipo_furos_e_contorno(novo):
    FO, x, n0, ws, lig, g = _comodo(novo)
    antes = x.foto()
    assert FO.mudar(x.s, x.h, g, altura=2.6) is None and R.diferencas(x.foto(), antes) == []  # nada mudou, sem passo
    FO.mudar(x.s, x.h, g, altura=2.4)
    assert _faixa_z(x.f, g) == pytest.approx((2.4, 2.4125), abs=1e-6)
    assert _desfazer(x) and R.diferencas(x.foto(), antes) == []
    t2 = FO.criar_tipo(x.s, x.h, "Grosso", [("Gesso", 0.03, "acabamento"), ("Metal", 0.07, "estrutura")])
    FO.mudar(x.s, x.h, g, tipo=t2)
    assert _faixa_z(x.f, g) == pytest.approx((2.6, 2.7), abs=1e-6)  # face de baixo parada, cresce para cima
    assert FO.ler_vinculo(x.h, g) is not None
    FO.mudar(x.s, x.h, g, furos=((FURO,),))
    assert len(FO.ler(x.f, g).regioes[0].furos) == 1
    for ruim in (0.0, -1.0, float("nan")):
        with pytest.raises(FO.ForroInvalido):
            FO.mudar(x.s, x.h, g, altura=ruim)
    FO.mudar(x.s, x.h, g, regioes=(pisos.Regiao(RET, ()),))
    assert FO.ler_vinculo(x.h, g) is None  # contorno redesenhado vira livre
    assert _caixa(FO.ler(x.f, g).regioes[0].contorno) == pytest.approx((0, 0, 4, 3), abs=1e-6)
    valido(x.f)


@pytest.mark.parametrize("esq", ["IFC4", "IFC2X3"])
def test_editar_tipo_mantem_a_face_de_baixo(novo, esq):
    FO = _fo()
    f = casa(esq)
    x = novo(f)
    n = _niveis(f)[0].GlobalId
    g = FO.criar(x.s, x.h, _geo(FO, n), fabrica=GESSO)
    tp = FO.ler(f, g).tipo
    antes = x.foto()
    FO.editar_tipo(x.s, x.h, tp, nome="Gesso duplo", camadas=[("Gesso", 0.025, "acabamento")])
    assert _faixa_z(f, g) == pytest.approx((2.6, 2.625), abs=1e-6)
    [t] = FO.listar_tipos(f)
    assert t.nome == "Gesso duplo" and t.guid == tp and f.by_guid(tp).PredefinedType == "CEILING"
    assert FO.reconhecer_editavel(f, g).estado == "editavel"
    valido(f)
    assert _desfazer(x) and R.diferencas(x.foto(), antes) == []
