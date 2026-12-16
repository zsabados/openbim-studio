# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C6 parte d (Opus, rodada 3 depois da revisão REV12; só o Opus edita): regravar sem perder o que o
arquivo importado pendura na peça, e inteiro gigante no registro. Regras: spec F2-S06 §6; contrato do c6/c6c (importa de
lá); LOTE_OPUS_REV12 itens 1, 2 e 3; emenda do cartão C6 (15/12).
"Camada" aqui é IfcPresentationLayerAssignment (camada de desenho do Revit/ArchiCAD) com o Body e o Axis em AssignedItems.
A emenda do cartão fala em IfcMaterialLayerSet/Usage, mas material não aponta para representação: o defeito do REV12 é
a camada de apresentação.
Contrato novo (metros na API), valendo para o recálculo pelos níveis, para mudar_pilar (altura, rotação) e mudar_viga:
  D1 Peça com camada no Body e no Axis: depois da edição, validate com 0 erros; nenhuma IfcShapeRepresentation sem dono;
     a camada segue uma só e com exatamente as representações Body e Axis atuais da peça (reusadas ou novas, tanto faz);
     geometria (create_shape) na posição nova; Ctrl+Z/Ctrl+Y em 1 passo.
  D2 Peça com cor (IfcStyledItem no sólido do Body) e representação extra "Box": depois da edição o sólido atual do Body
     tem a mesma cor (um IfcStyledItem só no arquivo, sem item solto); a Box segue no produto, mesmo tipo (BoundingBox),
     sem ser recalculada (não exigido); nada a mais nem a menos de representação, sólido ou caixa no arquivo.
  D3 Registro com deslocamento_topo 10**400, -10**400, "x" ou True: registro ruim (como c6c R4): niveis.previa e
     niveis.aplicar não levantam (nem OverflowError), o registro sai, o Depth fica, 1 passo.
Hoje falha: D1 (representação órfã, validate reprova), D2 (cor e Box somem), D3 (OverflowError com 10**400)."""
import math

import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s04_c4a_oraculo import aplicar, nada, novo, passos, um_passo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _verts, valido
from test_f2_s06_c6_oraculo import ESQ2, REGP, _nv, abrir, alt, corpo, forjar, gid, pil, reg, vig

CONTA = ("IfcShapeRepresentation", "IfcExtrudedAreaSolid", "IfcBoundingBox", "IfcStyledItem", "IfcPresentationLayerAssignment")


def _reps(m, g):
    return {r.RepresentationIdentifier: r for r in m.f.by_guid(g).Representation.Representations}


def _importar(m, g, extras):  # como vem de outro programa: camada sempre; cor e Box em "tudo"
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="importado"):
        r = _reps(m, g)
        m.f.createIfcPresentationLayerAssignment("S-ESTR", None, [r["Body"], r["Axis"]], None)
        if extras == "tudo":
            ss = m.f.createIfcSurfaceStyle("Vermelho", "BOTH", [m.f.createIfcSurfaceStyleShading(m.f.createIfcColourRgb(None, 1., 0., 0.))])
            m.f.createIfcStyledItem(r["Body"].Items[0], [ss] if m.f.schema == "IFC4" else [m.f.createIfcPresentationStyleAssignment([ss])], None)
            bb = m.f.createIfcBoundingBox(m.f.createIfcCartesianPoint((0., 0., 0.)), .1 * m.k, .1 * m.k, 3. * m.k)
            pds = m.f.by_guid(g).Representation
            pds.Representations = [*pds.Representations, m.f.createIfcShapeRepresentation(r["Body"].ContextOfItems, "Box", "BoundingBox", [bb])]
    valido(m.f)  # o arquivo nasce válido: o vermelho é só da edição


def _cores(sol):
    out = []
    for si in sol.StyledByItem or ():
        for s in si.Styles:
            out += [x.Name for x in s.Styles] if s.is_a("IfcPresentationStyleAssignment") else [s.Name]
    return out


def _conferir(m, g, extras, cont):
    valido(m.f)
    assert not [r for r in m.f.by_type("IfcShapeRepresentation")
                if not r.OfProductRepresentation and not r.RepresentationMap and not r.OfShapeAspect], "representação sem dono"
    r = _reps(m, g)
    lay = m.f.by_type("IfcPresentationLayerAssignment")
    assert len(lay) == 1 and set(lay[0].AssignedItems) == {r["Body"], r["Axis"]}, "camada não segue o Body e o Axis atuais"
    if extras == "tudo":
        assert set(r) == {"Body", "Axis", "Box"}, f"representação extra sumiu: {set(r)}"
        assert r["Box"].RepresentationType == "BoundingBox" and r["Box"].Items[0].is_a("IfcBoundingBox")
        assert _cores(r["Body"].Items[0]) == ["Vermelho"], "a cor não seguiu o sólido novo"
        assert [s.Item for s in m.f.by_type("IfcStyledItem")] == [r["Body"].Items[0]], "estilo solto ou duplicado"
    assert {c: len(m.f.by_type(c)) for c in CONTA} == cont, "sobrou ou faltou entidade da peça"


def _vaos(m, g):
    v = _verts(m.f.by_guid(g))  # metros, mundo
    return v.max(0) - v.min(0), v.min(0), v.max(0)


VIAS = ["nivel", "altura", "rotacao", "viga"]


@pytest.mark.parametrize("extras", ["camada", "tudo"])
@pytest.mark.parametrize("via", VIAS)
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_regravar_mantem_camada_cor_e_extras(novo, esquema, unidade, via, extras):  # D1 e D2
    E, N, m = _es(), _nv(), abrir(novo, esquema, unidade)
    g = vig(m, lig=False) if via == "viga" else pil(m, preso=via == "nivel")  # base 0,2; altura 2,8 (preso) ou 2,81234567
    _importar(m, g, extras)
    est = "editavel" if via != "viga" else E.reconhecer_editavel_viga(m.f, g).estado
    assert est == "editavel" and (via == "viga" or E.reconhecer_editavel_pilar(m.f, g).estado == "editavel")
    cont = {c: len(m.f.by_type(c)) for c in CONTA}
    vao0 = _vaos(m, g)[0]
    antes = m.foto()
    if via == "nivel":
        aplicar(m, N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False))
        rot = "Editar níveis"
    elif via == "viga":
        E.mudar_viga(m.s, m.h, g, deslocamento=-0.25)
        rot = "Editar viga"
    else:
        E.mudar_pilar(m.s, m.h, g, **({"altura": 3.2} if via == "altura" else {"rotacao": math.pi / 2}))
        rot = "Editar pilar"
    _conferir(m, g, extras, cont)
    vao, lo, hi = _vaos(m, g)
    if via == "viga":
        assert hi[2] == pytest.approx(3.0 - 0.25, abs=1e-6) and vao[2] == pytest.approx(0.40, abs=1e-6)
    else:
        topo = {"nivel": 3.5, "altura": 3.4, "rotacao": 0.2 + 2.81234567}[via]
        assert lo[2] == pytest.approx(0.2, abs=1e-6) and hi[2] == pytest.approx(topo, abs=1e-6), (lo[2], hi[2])
        if via == "nivel":
            alt(m, g, 3.3)
            assert reg(m, g) == REGP(m, "Cobertura")
        if via == "rotacao":
            assert vao[0] == pytest.approx(vao0[1], abs=1e-6) and vao[1] == pytest.approx(vao0[0], abs=1e-6), "não girou"
    um_passo(m, antes, rot)


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_dois_recalculos_seguidos(novo, esquema, unidade):  # D1/D2: a segunda regravação parte do que a primeira deixou
    N, m = _nv(), abrir(novo, esquema, unidade)
    p = pil(m)
    _importar(m, p, "tudo")
    cont = {c: len(m.f.by_type(c)) for c in CONTA}
    for cota in (3.5, 4.0):
        aplicar(m, N.MudarCota(gid(m, "Cobertura"), cota * m.k, False))
        _conferir(m, p, "tudo", cont)
        alt(m, p, cota - 0.2)


def _sem_fim(d):
    return "pos400" if d == 10**400 else "neg400" if d == -10**400 else repr(d)


@pytest.mark.parametrize("d", [10**400, -10**400, "x", True], ids=_sem_fim)
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_registro_inteiro_gigante(novo, esquema, unidade, d):  # D3
    N, m = _nv(), abrir(novo, esquema, unidade)
    p = pil(m)
    forjar(m, p, deslocamento_topo=d)  # o lateral aceita (JSON guarda int grande); se recusar, o caso perde o sentido
    assert reg(m, p)["deslocamento_topo"] == d
    plano = [N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False)]
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)  # não levanta
    assert p not in {x[0] for x in pv.invertidas}
    nada(m, antes, n)
    aplicar(m, *plano)  # não levanta
    um_passo(m, antes, "Editar níveis")
    alt(m, p, 2.8)  # registro ruim: vira fixa, Depth fica
    assert reg(m, p) is None
    aplicar(m, N.MudarCota(gid(m, "Cobertura"), 3.0 * m.k, False))
    alt(m, p, 2.8)
    valido(m.f)
