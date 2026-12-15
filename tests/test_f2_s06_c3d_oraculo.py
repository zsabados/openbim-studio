# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C3 parte d (rodada 2; lote Opus REV3b, S06-C3 alto 1, médio 2, baixo 3). API: docstring de c3a.
Regra fixada para perfil de tipo IFC4 com Position que não é identidade (deslocada e/ou girada), regra (a):
  a peça fica idêntica no resto, qualquer que seja o mecanismo (perfil próprio da peça com Position (0,0), ou compensação no
  ObjectPlacement). Motivo na spec: R8/R13 aplicam `profile.Position` e deixam a peça "editavel" (C2 aprovado: travar mudaria
  o C2); §2 grava sempre perfil com Position (0,0); §5 mudar mantém centro, base, altura e rotação. Logo:
  - mudar_pilar(altura=...), mudar_viga(deslocamento=...) e trocar para esse tipo: `ler_*` == Geo antigo só com o pedido
      trocado; caixa no mundo bate; XY da peça não anda nem gira; várias edições seguidas não acumulam; mesma contagem de
      entidades em toda edição depois da 1ª; Desfazer/Refazer exatos; validate 0 erros.
  - criar_pilar/criar_viga com esse tipo: peça na posição pedida (`ler_*` == geo pedido), sem herdar o deslocamento.
  - O oráculo NÃO exige que SweptArea seja o perfil do tipo nesse caso. Com Position identidade (ausente, ou (0,0) com
      RefDirection ausente ou (1,0)): como hoje, a peça usa o perfil do tipo (guarda).
  Viga com perfil do tipo girado 90 graus (lida com largura e altura trocadas no mundo): continua igual e "editavel" depois
      de mudar (a Convenção B fixa Y=(0,0,1), então girar o placement não serve; perfil próprio com as medidas da peça no
      mundo e sem trocar a seção que R13 compara). Criar com esse tipo: medidas do geo pedido (= seção do tipo).
  IFC2X3 não tem perfil no tipo (seção em OBIM_Secao): fora deste item.
Material direto (médio 2): trocar o tipo tira a peça das IfcRelAssociatesMaterial com IfcMaterial direto (o material do tipo
  passa a valer); relação dividida com outra peça: só esta sai, a outra mantém. IFC2X3 vermelho hoje; IFC4 já faz (guarda).
  Mudar sem trocar o tipo não mexe no material direto (guarda)."""
import ifcopenshell.util.element as UE
import numpy
import pytest
from openbim_app import paredes as P
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _verts, geop, geov, valido
from test_f2_s06_c3a_oraculo import abrir, caixa, corpo, ida_e_volta, igual, mats, passo, pilar
from test_f2_s06_c3b_oraculo import conv_b, viga

UN = ["MILLIMETRE", "METRE"]


def _perfil_tipo(f, tp):
    return mats(tp)[0].MaterialProfiles[0].Profile


def _deslocar(m, tp_guid, giro=None, identidade=None):
    """Grava Position no perfil do tipo (o perfil é o mesmo da peça criada antes: ela anda junto, como num importado)."""
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar") as tx:
        f = tx.ifc
        pr = _perfil_tipo(f, f.by_guid(tp_guid))
        if identidade == "sem":
            pr.Position = None
        elif identidade == "explicita":
            pr.Position = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcDirection((1.0, 0.0)))
        else:
            pr.Position = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.1 * m.k, 0.05 * m.k)),
                                                     f.createIfcDirection(giro) if giro else None)


def _tipo(m, e):
    return next(r.RelatingType for r in m.f.by_type("IfcRelDefinesByType") if e in r.RelatedObjects).GlobalId


def _xy(e):
    v = _verts(e)
    return numpy.concatenate([v.min(0)[:2], v.max(0)[:2]])


def _editavel(E, m, gid, viga_=False):
    rec = (E.reconhecer_editavel_viga if viga_ else E.reconhecer_editavel_pilar)(m.f, gid)
    assert rec == ("editavel", None), f"montagem: peça com perfil deslocado deveria ser editável (R8): {rec}"


def _seguidas(m, fn, gid, rotulo, g0, e, pedidos, ler, extra=None):
    """Edições seguidas: só o pedido muda; XY parado; contagem igual a partir da 1ª; Ctrl+Z/Ctrl+Y exatos."""
    xy0, cont = _xy(e), None
    for kw in pedidos:
        antes, depois, _ = passo(m, fn, gid, rotulo, **kw)
        g = g0._replace(**kw)
        igual(ler(m.f, gid), g)
        caixa(m, e, g)
        assert numpy.allclose(_xy(e), xy0, atol=1e-4), f"a peça andou ou girou no plano só por {kw} (Position do perfil herdada)"
        if extra:
            extra(g)
        n = len(list(m.f))
        assert cont is None or n == cont, "editar de novo deixou entidade a mais ou a menos (acumula)"
        cont = n
        ida_e_volta(m, antes, depois)
    valido(m.f)


@pytest.mark.parametrize("caso", ["desloc", "giro", "circular"])
@pytest.mark.parametrize("unidade", UN)
def test_pilar_perfil_tipo_deslocado_nao_anda(novo, unidade, caso):
    E, m = _es(), abrir(novo, "IFC4", unidade)
    gid = pilar(m, forma="circular" if caso == "circular" else "retangular", rotacao=0.0 if caso == "circular" else 0.7)
    col = m.f.by_guid(gid)
    _deslocar(m, _tipo(m, col), giro=(0.0, 1.0) if caso == "giro" else None)
    _editavel(E, m, gid)
    g0 = E.ler_pilar(m.f, gid)
    _seguidas(m, E.mudar_pilar, gid, "Editar pilar", g0, col,
              [dict(altura=g0.altura + 0.5), dict(altura=g0.altura - 0.3, base=g0.base + 0.2), dict(altura=g0.altura, base=g0.base)],
              E.ler_pilar)


@pytest.mark.parametrize("unidade", UN)
def test_pilar_trocar_para_tipo_deslocado(novo, unidade):
    E, m = _es(), abrir(novo, "IFC4", unidade)
    a = pilar(m, rotacao=0.7)
    tp = E.criar_tipo_pilar(m.s, m.h, "P desl", "retangular", "Aço", largura=0.25, profundidade=0.40)
    _deslocar(m, tp, giro=(0.0, 1.0))
    col, ga = m.f.by_guid(a), E.ler_pilar(m.f, a)
    xy0 = _xy(col)
    antes, depois, _ = passo(m, E.mudar_pilar, a, "Editar pilar", tipo=tp)
    g = ga._replace(tipo=tp)
    igual(E.ler_pilar(m.f, a), g)
    caixa(m, col, g)
    assert numpy.allclose(_xy(col), xy0, atol=1e-4), "trocar para tipo com perfil deslocado moveu ou girou o pilar"
    [u] = mats(col)
    assert u.is_a("IfcMaterialProfileSetUsage") and u.ForProfileSet == mats(m.f.by_guid(tp))[0] and u.CardinalPoint == 5
    valido(m.f)
    ida_e_volta(m, antes, depois)
    _seguidas(m, E.mudar_pilar, a, "Editar pilar", g, col, [dict(altura=g.altura + 0.4), dict(altura=g.altura)], E.ler_pilar)


@pytest.mark.parametrize("giro", [None, (0.0, 1.0), (-1.0, 0.0)])
@pytest.mark.parametrize("unidade", UN)
def test_viga_perfil_tipo_deslocado_nao_anda(novo, unidade, giro):
    E, m = _es(), abrir(novo, "IFC4", unidade)
    gid = viga(m)
    beam = m.f.by_guid(gid)
    _deslocar(m, _tipo(m, beam), giro=giro)
    _editavel(E, m, gid, viga_=True)
    g0 = E.ler_viga(m.f, gid)
    z0 = _verts(beam)[:, 2]

    def z_anda(g):
        z = _verts(beam)[:, 2]
        d = g.deslocamento - g0.deslocamento
        assert (z.min(), z.max()) == pytest.approx((z0.min() + d, z0.max() + d), abs=1e-5), "topo e fundo não andaram só o pedido"
        conv_b(m, beam, g)
    _seguidas(m, E.mudar_viga, gid, "Editar viga", g0, beam,
              [dict(deslocamento=g0.deslocamento - 0.1), dict(deslocamento=g0.deslocamento + 0.2), dict(deslocamento=g0.deslocamento)],
              E.ler_viga, z_anda)


@pytest.mark.parametrize("unidade", UN)
def test_criar_com_tipo_deslocado_fica_no_pedido(novo, unidade):
    E, m = _es(), abrir(novo, "IFC4", unidade)
    tp = E.criar_tipo_pilar(m.s, m.h, "P desl", "retangular", "Aço", largura=0.25, profundidade=0.40)
    tv = E.criar_tipo_viga(m.s, m.h, "V desl", 0.20, 0.40, "Aço")
    _deslocar(m, tp, giro=(0.0, 1.0))
    _deslocar(m, tv, giro=(0.0, 1.0))
    for g, criar, ler in ((geop(m, "Cobertura", rotacao=0.7, tipo=tp), E.criar_pilar, E.ler_pilar),
                          (geov(m, "Cobertura", tipo=tv), E.criar_viga, E.ler_viga)):
        gid = criar(m.s, m.h, g)
        e = m.f.by_guid(gid)
        igual(ler(m.f, gid), g)
        caixa(m, e, g)
        assert m.h.rotulo_desfazer in ("Criar pilar", "Criar viga")
    conv_b(m, m.f.by_guid(gid), g)
    valido(m.f)


@pytest.mark.parametrize("identidade", ["sem", "explicita"])
def test_guarda_position_identidade_usa_perfil_do_tipo(novo, identidade):
    E, m = _es(), abrir(novo, "IFC4", "MILLIMETRE")
    gid = pilar(m, rotacao=0.7)
    col = m.f.by_guid(gid)
    tg = _tipo(m, col)
    _deslocar(m, tg, identidade=identidade)
    g0 = E.ler_pilar(m.f, gid)
    passo(m, E.mudar_pilar, gid, "Editar pilar", altura=g0.altura + 0.5)
    igual(E.ler_pilar(m.f, gid), g0._replace(altura=g0.altura + 0.5))
    assert corpo(col).SweptArea == _perfil_tipo(m.f, m.f.by_guid(tg)), "Position identidade: a peça segue no perfil do tipo"
    novo_p = E.criar_pilar(m.s, m.h, geop(m, "Cobertura", ponto=(5., 5.), tipo=tg))
    assert corpo(m.f.by_guid(novo_p)).SweptArea == _perfil_tipo(m.f, m.f.by_guid(tg))


def _diretos(e):
    return [r.RelatingMaterial.Name for r in e.HasAssociations
            if r.is_a("IfcRelAssociatesMaterial") and r.RelatingMaterial.is_a("IfcMaterial")]


def _com_madeira(m, esq):
    a, b = pilar(m, rotacao=0.0), pilar(m, ponto=(5., 5.))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar") as tx:
        ff = tx.ifc
        ca, cb = ff.by_guid(a), ff.by_guid(b)
        if esq == "IFC4":
            for c in (ca, cb):
                for r in list(c.HasAssociations):
                    if r.is_a("IfcRelAssociatesMaterial"):
                        u = r.RelatingMaterial
                        ff.remove(r)
                        ff.remove(u)
        P._rel(ff, "IfcRelAssociatesMaterial", RelatedObjects=[ca, cb], RelatingMaterial=ff.createIfcMaterial("Madeira"))
    return a, b


@pytest.mark.parametrize("unidade", UN)
@pytest.mark.parametrize("esq", ["IFC2X3", "IFC4"])
def test_trocar_tipo_tira_material_direto(novo, esq, unidade):
    E, m = _es(), abrir(novo, esq, unidade)
    a, b = _com_madeira(m, esq)
    ca, cb = m.f.by_guid(a), m.f.by_guid(b)
    _editavel(E, m, a)
    tp = E.criar_tipo_pilar(m.s, m.h, "P aco", "retangular", "Aco", largura=0.3, profundidade=0.3)
    ga = E.ler_pilar(m.f, a)
    passo(m, E.mudar_pilar, a, "Editar pilar", altura=ga.altura + 0.3)
    assert _diretos(ca) == ["Madeira"], "mudar sem trocar o tipo não mexe no material direto"
    antes, depois, _ = passo(m, E.mudar_pilar, a, "Editar pilar", tipo=tp)
    assert "Madeira" not in _diretos(ca), f"{esq}: material direto antigo ficou na peça ao trocar o tipo"
    if esq == "IFC2X3":
        assert UE.get_material(ca, should_inherit=True).Name == "Aco", "o material do tipo novo não vale na peça"
    assert _diretos(cb) == ["Madeira"], "a outra peça da relação perdeu o material"
    assert "Madeira" in [x.Name for x in m.f.by_type("IfcMaterial")]
    valido(m.f)
    ida_e_volta(m, antes, depois)
