# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b rodape C1 (motor): IfcCovering de rodape por face de parede, perfis, tipos, vaos e cantos. Mede a geometria gerada."""
import math

import ifcopenshell.geom
import ifcopenshell.util.element as UE
import ifcopenshell.util.shape as US
import pytest
import s05_conteudo_aux as R
from openbim_app import esquadrias as ES, forros, paredes as PA, pisos
from shapely.geometry import Polygon
from shapely.ops import unary_union
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import _casa_2_comodos, _niveis

H, E = 0.07, 0.015
RETO = ("Rodapé reto", "reto", H, E, 0.0, "Madeira")
CASOS = [(e, u) for e in ("IFC4", "IFC2X3") for u in ("MILLIMETRE", "METRE")]
ELE = ((0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4))


def _ro():
    import openbim_app.rodapes as RO
    return RO


def _forma(f, g):
    """(vertices, faces) no mundo, em metros, pelo ifcopenshell (independe de `ler`)."""
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    geo = ifcopenshell.geom.create_shape(st, f.by_guid(g)).geometry
    return US.get_vertices(geo), US.get_faces(geo), geo


def _volume(f, guids):
    return sum(US.get_volume(_forma(f, g)[2]) for g in guids)


def _manchas(f, g):
    """Caixas (x0, y0, x1, y1) dos pedacos separados da peca vista de cima, da esquerda para a direita."""
    v, t, _ = _forma(f, g)
    tris = [Polygon(v[i][:, :2]) for i in t]
    u = unary_union([p.buffer(1e-7) for p in tris if p.area > 1e-12])
    return sorted(p.bounds for p in (u.geoms if hasattr(u, "geoms") else [u]))


def _z(f, g):
    z = _forma(f, g)[0][:, 2]
    return float(z.min()), float(z.max())


def _anel(contorno, esp=E):
    """Area em planta do rodape com meia-esquadria: o comodo menos ele mesmo encolhido."""
    p = Polygon(contorno)
    return p.area - p.buffer(-esp, join_style=2).area


def _rel_cobre(f, g):
    [r] = [r for r in f.by_type("IfcRelCoversBldgElements") if f.by_guid(g) in r.RelatedCoverings]
    return r


def _porta(x, w, pos, larg=0.8):
    return ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, pos, larg, 2.1, 0.0, True, True, None), fabrica=("P", "Madeira"))


def _janela(x, w, pos, peitoril):
    return ES.criar(x.s, x.h, ES.GeoEsquadria("janela", w, pos, 0.6, 1.2, peitoril, None, None, None), fabrica=("J", "Vidro"))


def _desfazer(x):
    with x.s.escrever(espera=0.2) as esc:
        return x.h.desfazer(esc)


def _refazer(x):
    with x.s.escrever(espera=0.2) as esc:
        return x.h.refazer(esc)


def _comodo(novo, ponto=(1.5, 1.5), fabrica=RETO, **kw):
    """Casa de 2 comodos com rodape no comodo do ponto; pecas = {guid da parede: guid do rodape}."""
    RO = _ro()
    x, n0, _tp, ws = _casa_2_comodos(novo, **kw)
    gs = RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, ponto), fabrica=fabrica)
    return RO, x, n0, ws, {RO.ler(x.f, g).parede: g for g in gs}


@pytest.mark.parametrize("esq,un", CASOS)
def test_comodo_grava_ifc_valido_em_um_passo(novo, esq, un):
    RO = _ro()
    f = casa(esq, un)
    x = novo(f, 1000.0 if un == "MILLIMETRE" else 1.0)
    n = _niveis(f)[1]  # nivel de cima: cota diferente de zero
    cota = pisos.U.get_local_placement(n.ObjectPlacement)[2, 3] / x.k
    assert cota > 0
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    q = ((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0))
    ws = [PA.criar(x.s, x.h, PA.Geo(n.GlobalId, a, b, 0.0, 2.8, 0.15, "eixo", tp)) for a, b in zip(q, q[1:] + q[:1])]
    foto0 = x.foto()
    faces = RO.faces_do_comodo(f, n.GlobalId, (1.5, 1.5))
    assert {(c.parede, c.lado) for c in faces} == {(w, "esquerda") for w in ws}
    assert R.diferencas(x.foto(), foto0) == []  # so leitura
    gs = RO.criar(x.s, x.h, faces, fabrica=RETO)
    assert len(gs) == 4
    for g in gs:
        c, geo = f.by_guid(g), RO.ler(f, g)
        assert c.is_a() == "IfcCovering" and c.Name == "Rodapé reto" and UE.get_container(c) == n
        t = UE.get_type(c)
        assert t.is_a() == "IfcCoveringType" and geo.tipo == t.GlobalId and geo.nivel == n.GlobalId
        if esq == "IFC4":
            assert c.PredefinedType == t.PredefinedType == "SKIRTINGBOARD"
            [m] = [r.RelatingMaterial for r in t.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
            assert m.is_a("IfcMaterialProfileSet") and m.MaterialProfiles[0].Material.Name == "Madeira"
        else:  # a lista do IFC2X3 nao tem rodape
            assert c.PredefinedType == t.PredefinedType == "USERDEFINED"
            assert c.ObjectType == t.ElementType == "SKIRTINGBOARD"
        assert _rel_cobre(f, g).RelatingBuildingElement.GlobalId == geo.parede  # a parede mora no IFC
        assert RO.reconhecer_editavel(f, g).estado == "editavel"
        assert _z(f, g) == pytest.approx((cota, cota + H), abs=1e-6)
    assert len({UE.get_type(f.by_guid(g)) for g in gs}) == 1  # um tipo so
    assert _volume(f, gs) == pytest.approx(_anel(((0.075, 0.075), (2.925, 0.075), (2.925, 2.925), (0.075, 2.925))) * H, rel=1e-4)
    valido(f)
    foto1 = x.foto()
    assert _desfazer(x) and R.diferencas(x.foto(), foto0) == []  # 1 passo leva pecas e tipo de fabrica
    assert _refazer(x) and R.diferencas(x.foto(), foto1) == []


def test_fica_dentro_do_comodo_e_encostado_na_face(novo):
    RO, x, n0, ws, p = _comodo(novo)
    assert set(p) == {ws[0], ws[2], ws[3], ws[4]}
    assert _manchas(x.f, p[ws[0]]) == [pytest.approx((0.075, 0.075, 2.925, 0.09), abs=1e-5)]
    assert _manchas(x.f, p[ws[4]]) == [pytest.approx((2.91, 0.075, 2.925, 2.925), abs=1e-5)]
    [(a, b)] = RO.ler(x.f, p[ws[0]]).trechos  # na face da parede, no sentido p1 -> p2
    assert a == pytest.approx((0.075, 0.075), abs=1e-6) and b == pytest.approx((2.925, 0.075), abs=1e-6)
    with pytest.raises(RO.RodapeInvalido, match="aberto"):
        RO.faces_do_comodo(x.f, n0, (20.0, 20.0))


def test_parede_por_parede_pega_o_lado_e_o_trecho_do_clique(novo):
    RO = _ro()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    casos = [((1.0, 0.3), "esquerda", 0.075, 2.925, 0.075), ((5.0, 0.3), "esquerda", 3.075, 5.925, 0.075)]
    for ponto, lado, x0, x1, y in casos:
        c = RO.face_da_parede(x.f, ws[0], ponto)
        assert (c.parede, c.lado) == (ws[0], lado)
        assert (*c.p1, *c.p2) == pytest.approx((x0, y, x1, y), abs=1e-6)
    fora = RO.face_da_parede(x.f, ws[0], (1.0, -0.3))  # lado de fora: serve sem comodo fechado
    assert fora.lado == "direita" and fora.p1[1] == pytest.approx(-0.075, abs=1e-6)
    [g] = RO.criar(x.s, x.h, (RO.face_da_parede(x.f, ws[4], (3.4, 1.0)),), fabrica=RETO)
    assert _manchas(x.f, g) == [pytest.approx((3.075, 0.075, 3.09, 2.925), abs=1e-5)]
    # o comodo da direita completa so o que falta; de novo, recusa
    gs = RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (4.5, 1.5)), fabrica=RETO)
    assert {RO.ler(x.f, i).parede for i in gs} == {ws[0], ws[1], ws[2]}
    antes = x.foto()
    with pytest.raises(RO.RodapeInvalido):
        RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (4.5, 1.5)), fabrica=RETO)
    assert R.diferencas(x.foto(), antes) == []


def test_parede_solta_termina_reto_na_ponta(novo):
    RO = _ro()
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    w = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 0.0), (3.0, 0.0), 0.0, 2.8, 0.15, "eixo", tp))
    [g] = RO.criar(x.s, x.h, (RO.face_da_parede(f, w, (1.0, 1.0)),), fabrica=RETO)
    assert _manchas(f, g) == [pytest.approx((0.0, 0.075, 3.0, 0.09), abs=1e-5)]
    assert _volume(f, [g]) == pytest.approx(3.0 * H * E, rel=1e-4)


@pytest.mark.parametrize("avanco", [0.0, 0.075])  # 0: paredes so se tocam na quina; 0,075: quina ja preenchida
def test_canto_para_fora_fecha_em_meia_esquadria(novo, avanco):
    RO = _ro()
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    for a, b in zip(ELE, ELE[1:] + ELE[:1]):
        if b == (2, 2):
            b = (2.0 - avanco, 2.0)
        if a == (2, 2):
            a = (2.0, 2.0 - avanco)
        PA.criar(x.s, x.h, PA.Geo(n0, tuple(map(float, a)), tuple(map(float, b)), 0.0, 2.8, 0.15, "eixo", tp))
    gs = RO.criar(x.s, x.h, RO.faces_do_comodo(f, n0, (1.0, 1.0)), fabrica=RETO)
    assert len(gs) == 6
    dentro = Polygon(ELE).buffer(-0.075, join_style=2)
    assert _volume(f, gs) == pytest.approx(_anel(dentro.exterior.coords) * H, rel=1e-4)
    valido(f)


def test_nasce_aberto_na_porta_e_inteiro_na_janela(novo):
    RO = _ro()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    _porta(x, ws[0], 1.5)
    _janela(x, ws[2], 4.5, 1.0)  # peitoril acima do rodape
    p = {RO.ler(x.f, g).parede: g for g in RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (1.5, 1.5)), fabrica=RETO)}
    assert _manchas(x.f, p[ws[0]]) == [pytest.approx((0.075, 0.075, 1.1, 0.09), abs=1e-5), pytest.approx((1.9, 0.075, 2.925, 0.09), abs=1e-5)]
    assert [b[0] - a[0] for a, b in RO.ler(x.f, p[ws[0]]).trechos] == pytest.approx([1.025, 1.025], abs=1e-6)
    assert len(_manchas(x.f, p[ws[2]])) == 1
    q = Polygon(((0.075, 0.075), (2.925, 0.075), (2.925, 2.925), (0.075, 2.925)))
    assert _volume(x.f, p.values()) == pytest.approx((_anel(q.exterior.coords) - 0.8 * E) * H, rel=1e-4)
    assert not any(x.f.by_guid(g).HasOpenings for g in p.values() if hasattr(x.f.by_guid(g), "HasOpenings"))
    valido(x.f)


def _area_perfil(perfil, h, e, r):
    return h * e - {"reto": 0.0, "chanfrado": r * r / 2, "boleado": (1 - math.pi / 4) * r * r, "friso": r * r}[perfil]


@pytest.mark.parametrize("esq", ["IFC4", "IFC2X3"])
@pytest.mark.parametrize("perfil,h,e,r", [("reto", 0.10, 0.02, 0.0), ("chanfrado", 0.10, 0.02, 0.012), ("boleado", 0.10, 0.02, 0.02), ("friso", 0.10, 0.02, 0.01)])
def test_perfis(novo, esq, perfil, h, e, r):
    RO = _ro()
    f = casa(esq)
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    ta = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    w = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 0.0), (3.0, 0.0), 0.0, 2.8, 0.15, "eixo", ta))
    tp = RO.criar_tipo(x.s, x.h, "Meu", perfil, h, e, r, "MDF")
    [g] = RO.criar(x.s, x.h, (RO.face_da_parede(f, w, (1.0, 1.0)),), tipo=tp)
    v = _forma(f, g)[0]
    assert _z(f, g) == pytest.approx((0.0, h), abs=1e-6)
    assert (v[:, 1].min(), v[:, 1].max()) == pytest.approx((0.075, 0.075 + e), abs=1e-6)  # costas na parede
    assert _volume(f, [g]) == pytest.approx(3.0 * _area_perfil(perfil, h, e, r), rel=5e-3)
    y_topo = v[v[:, 2] > h - 1e-6][:, 1].max() - 0.075  # o detalhe fica na frente, em cima; o friso, abaixo do topo
    assert y_topo == pytest.approx(e if perfil in ("reto", "friso") else e - r, abs=1e-6)
    if perfil == "friso":  # sulco quadrado de lado r, com o topo a r do topo do rodape
        fundo = v[abs(v[:, 1] - (0.075 + e - r)) < 1e-6][:, 2]
        assert (fundo.min(), fundo.max()) == pytest.approx((h - 2 * r, h - r), abs=1e-6)
    [t] = RO.listar_tipos(f)
    assert (t.guid, t.nome, t.perfil, t.material, t.editavel) == (tp, "Meu", perfil, "MDF", True)
    assert (t.altura, t.espessura, t.raio) == pytest.approx((h, e, r), abs=1e-9)
    valido(f)


def test_tipos_de_fabrica_e_lista(novo):
    RO = _ro()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    assert RO.TIPOS_FABRICA == (
        ("Rodapé reto", "reto", 0.07, 0.015, 0.0, "Madeira"), ("Rodapé boleado", "boleado", 0.07, 0.015, 0.01, "Madeira"),
        ("Rodapé chanfrado", "chanfrado", 0.07, 0.015, 0.01, "Madeira"), ("Rodapé com friso", "friso", 0.07, 0.015, 0.005, "Madeira"))
    for w, fab in zip(ws[:4], RO.TIPOS_FABRICA):
        RO.criar(x.s, x.h, (RO.face_da_parede(x.f, w, (1.5, 1.5)),), fabrica=fab)
    RO.criar(x.s, x.h, (RO.face_da_parede(x.f, ws[4], (1.5, 1.5)),), fabrica=RO.TIPOS_FABRICA[0])  # reaproveita o tipo
    forros.criar_tipo(x.s, x.h, "Gesso", [("Gesso", 0.0125, "acabamento")])
    assert [t.nome for t in RO.listar_tipos(x.f)] == ["Rodapé boleado", "Rodapé chanfrado", "Rodapé com friso", "Rodapé reto"]
    assert [t.nome for t in forros.listar_tipos(x.f)] == ["Gesso"]
    valido(x.f)


def test_recusas_nao_mexem_no_arquivo(novo):
    RO = _ro()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    face = RO.face_da_parede(x.f, ws[0], (1.0, 1.0))
    tf = forros.criar_tipo(x.s, x.h, "Gesso", [("Gesso", 0.0125, "acabamento")])
    antes = x.foto()
    nan = float("nan")
    for ruim in (("ovalo", H, E, 0.0), ("reto", 0.0, E, 0.0), ("reto", nan, E, 0.0), ("reto", 1.01, E, 0.0), ("reto", H, 0.0, 0.0), ("reto", H, 0.11, 0.0),
                 ("reto", True, E, 0.0), ("boleado", H, E, 0.0), ("chanfrado", H, E, 0.016), ("friso", H, E, 0.015), ("friso", 0.03, 0.02, 0.01)):
        with pytest.raises(RO.RodapeInvalido):
            RO.criar_tipo(x.s, x.h, "Ruim", *ruim, "Madeira")
    for kw in ({}, {"tipo": tf}, {"tipo": "nao-existe"}):
        with pytest.raises(RO.RodapeInvalido):
            RO.criar(x.s, x.h, (face,), **kw)
    with pytest.raises(RO.RodapeInvalido):
        RO.criar(x.s, x.h, (), fabrica=RETO)
    with pytest.raises(RO.RodapeInvalido):
        RO.face_da_parede(x.f, "nao-existe", (1.0, 1.0))
    assert R.diferencas(x.foto(), antes) == []


def test_so_rodape_e_rodape(novo):
    RO, x, n0, ws, p = _comodo(novo)
    g = p[ws[0]]
    fo = forros.criar(x.s, x.h, forros.GeoForro(n0, (pisos.Regiao(((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)), ()),), 2.6, None),
                      fabrica=forros.TIPOS_FABRICA[0])
    for outro in (fo, ws[0], "nao-existe"):
        assert RO.reconhecer_editavel(x.f, outro) == ("travada", "classe")
    assert forros.reconhecer_editavel(x.f, g) == ("travada", "classe")


def test_mudar_e_editar_tipo_regravam_todas_em_um_passo(novo):
    RO, x, n0, ws, p = _comodo(novo)
    gs = list(p.values())
    antes = x.foto()
    assert RO.mudar(x.s, x.h, gs, tipo=RO.ler(x.f, gs[0]).tipo) is None and R.diferencas(x.foto(), antes) == []
    t2 = RO.criar_tipo(x.s, x.h, "Alto", "chanfrado", 0.15, 0.02, 0.01, "MDF")
    meio = x.foto()
    RO.mudar(x.s, x.h, gs, tipo=t2)
    assert all(_z(x.f, g)[1] == pytest.approx(0.15, abs=1e-6) and x.f.by_guid(g).Name == "Alto" for g in gs)
    assert _desfazer(x) and R.diferencas(x.foto(), meio) == [] and _refazer(x)
    antes = x.foto()
    RO.editar_tipo(x.s, x.h, t2, nome="Baixo", perfil="reto", altura=0.05, espessura=0.01, raio=0.0)
    assert all(_z(x.f, g)[1] == pytest.approx(0.05, abs=1e-6) for g in gs)
    q = ((0.075, 0.075), (2.925, 0.075), (2.925, 2.925), (0.075, 2.925))
    assert _volume(x.f, gs) == pytest.approx(_anel(q, 0.01) * 0.05, rel=1e-4)
    [t] = [t for t in RO.listar_tipos(x.f) if t.guid == t2]
    assert (t.nome, t.perfil, t.material) == ("Baixo", "reto", "MDF")
    with pytest.raises(RO.RodapeInvalido):
        RO.editar_tipo(x.s, x.h, t2, nome="Rodapé reto")  # nome repetido
    valido(x.f)
    assert _desfazer(x) and R.diferencas(x.foto(), antes) == []
