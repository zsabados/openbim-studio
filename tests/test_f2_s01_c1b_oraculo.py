# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C1b (Opus; só o Opus edita): limpeza de relações ao apagar, além do `remove_product` (spec F2-S01 §4.5:
"nenhuma relação fica com lista obrigatória vazia nem apontando para peça que não existe"; compartilhado fica).
Complementa test_f2_s01_c1_oraculo.py (revisão Opus F2-S01-C1, itens 1 e 2). IFC4 e IFC2X3, OwnerHistory em todo IfcRoot.
Parede A (vão + porta, saliência, camada) e B; relações só de A, compartilhadas A+B, só do vão, só da saliência, só da porta
de distribuição de um equipamento E. Grupo fora de propósito (IFC2X3: pergunta aberta ao PO)."""
import hashlib
import itertools
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

ESQUEMAS = ("IFC4", "IFC2X3")


def montar(esquema, caminho):  # nomes únicos servem de chave
    import ifcopenshell
    import ifcopenshell.api
    import ifcopenshell.guid
    run, cont, novo = ifcopenshell.api.run, itertools.count(1), ifcopenshell.guid.new
    ifcopenshell.guid.new = G = lambda: ifcopenshell.guid.compress("%032x" % next(cont))  # noqa: E731
    try:
        f = ifcopenshell.file(schema=esquema)
        org = f.createIfcOrganization(None, "O")
        app = f.createIfcApplication(org, "1", "App", "App")
        oh = lambda pessoa: f.createIfcOwnerHistory(  # noqa: E731
            f.createIfcPersonAndOrganization(f.createIfcPerson(None, pessoa, None), org), app, None, "ADDED", None, None, None, 0)
        OH = oh("Comum")
        cria = lambda c, n: run("root.create_entity", f, ifc_class=c, name=n)  # noqa: E731
        proj = cria("IfcProject", "Projeto")
        run("unit.assign_unit", f)
        corpo = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW",
                    parent=run("context.add_context", f, context_type="Model"))
        sitio, ed, pav, pav2 = (cria(c, n) for c, n in (("IfcSite", "Terreno"), ("IfcBuilding", "Edificio"),
                                                          ("IfcBuildingStorey", "Terreo"), ("IfcBuildingStorey", "Superior")))
        for filho, mae in ((sitio, proj), (ed, sitio), (pav, ed), (pav2, ed)):
            run("aggregate.assign_object", f, products=[filho], relating_object=mae)
        A, B, cob, eq = cria("IfcWall", "A"), cria("IfcWall", "B"), cria("IfcCovering", "Reboco"), cria("IfcFlowMovingDevice", "E")
        for w in (A, B):
            run("geometry.edit_object_placement", f, product=w)
            run("geometry.assign_representation", f, product=w, representation=run(
                "geometry.add_wall_representation", f, context=corpo, length=4, height=2.8, thickness=0.15))
        run("feature.add_feature", f, feature=(vao := cria("IfcOpeningElement", "Vao")), element=A)
        run("feature.add_filling", f, opening=vao, element=(porta := cria("IfcDoor", "Porta")))
        run("spatial.assign_container", f, products=[A, B, cob, porta, eq], relating_structure=pav)
        sal = cria("IfcProjectionElement", "Saliencia")
        f.createIfcRelProjectsElement(G(), OH, "pj", None, A, sal)
        f.createIfcPresentationLayerAssignment("CamadaA", None, [A.Representation.Representations[0]], None)
        run("material.assign_material", f, products=[A, B], material=run("material.add_material", f, name="Tijolo"))
        porto = run("system.add_port", f, element=eq)
        cl = f.createIfcClassification("x", "1", None, "Sis") if esquema == "IFC2X3" else f.createIfcClassification(None, None, None, "Sis")
        ref = lambda n: f.createIfcClassificationReference(None, n, n, cl)  # noqa: E731
        doc = f.createIfcDocumentReference(None, "d", "Doc")
        rel = {  # nome: (classe, objetos, extra)
            "cAB": ("IfcRelAssociatesClassification", [A, B], ref("AB")), "cA": ("IfcRelAssociatesClassification", [A], ref("A")),
            "dA": ("IfcRelAssociatesDocument", [A], doc), "cVao": ("IfcRelAssociatesClassification", [vao], ref("V")),
            "dVao": ("IfcRelAssociatesDocument", [vao], doc), "cSal": ("IfcRelAssociatesClassification", [sal], ref("S")),
            "dSal": ("IfcRelAssociatesDocument", [sal], doc), "cPorto": ("IfcRelAssociatesClassification", [porto], ref("P")),
        }
        for n, (c, objs, x) in rel.items():
            f.create_entity(c, G(), oh("Unico") if n == "cA" else OH, n, None, objs, x)  # cA: OwnerHistory e pessoa só dele
        f.createIfcRelCoversBldgElements(G(), OH, "cob", None, A, [cob])
        for n, objs in (("rA", [A]), ("rAB", [A, B]), ("rPorta", [porta]), ("rSal", [sal]), ("rVao", [vao])):
            f.createIfcRelReferencedInSpatialStructure(G(), OH, n, None, objs, pav2)
        for e in f.by_type("IfcRoot"):
            e.OwnerHistory = e.OwnerHistory or OH
        f.write(str(caminho))
    finally:
        ifcopenshell.guid.new = novo


def valido(f):
    import ifcopenshell.validate
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    return [x["message"].split("\n")[1].strip() + f" em {x['instance']}"[:160] for x in log.statements if x.get("level") != "info"]


@pytest.fixture(params=ESQUEMAS)
def m(request, tmp_path):  # sessão, Historico com o diário real, apagar A
    R.exigir()
    import ifcopenshell
    import openbim_app.edicao as E
    from openbim_app import diario as D
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    p = tmp_path / "Casa.ifc"
    montar(request.param, p)
    f = ifcopenshell.open(str(p))
    assert not valido(f), "o modelo sintético nasce válido"
    d = D.Diario.abrir(D.lado_id_de(f, hashlib.sha256(p.read_bytes()).hexdigest()), str(p), pasta_base=str(tmp_path / "d"))
    s, lat = SessaoModelo(f), Lateral()
    h = Historico(s, lat, codificar=D.codificar_ifc, anotar=d.anotar)
    x = SimpleNamespace(f=f, s=s, h=h, lat=lat, p=p, d=d, D=D, foto=lambda: R.foto(f, lat))
    x.antes = x.foto()
    x.r = E.apagar(s, h, [next(e.GlobalId for e in f.by_type("IfcWall") if e.Name == "A"),
                          next(e.GlobalId for e in f.by_type("IfcFlowMovingDevice"))])
    yield x
    h.encerrar()


def rels(f):
    return {r.Name: r for r in f.by_type("IfcRelationship") if r.Name}


def test_compartilhado_fica_exclusivo_sai(m):
    assert m.r.contagem_por_classe == {"IfcWall": 1, "IfcDoor": 1, "IfcFlowMovingDevice": 1}
    r = rels(m.f)
    assert [o.Name for o in r["cAB"].RelatedObjects] == ["B"] and [o.Name for o in r["rAB"].RelatedElements] == ["B"]
    b = next(e for e in m.f.by_type("IfcWall") if e.Name == "B")
    assert any(x.is_a("IfcRelAssociatesMaterial") for x in b.HasAssociations), "material compartilhado fica"
    assert not {"cA", "dA", "cob", "rA", "rPorta", "pj"} & r.keys(), "relação só da peça apagada sai"
    assert {p.FamilyName for p in m.f.by_type("IfcPerson")} == {"Comum"}, "OwnerHistory e pessoa só de cA saem; comum fica"
    assert not m.f.by_type("IfcPresentationLayerAssignment") and m.f.by_type("IfcCovering")


def test_relacao_so_do_vao_saliencia_ou_porto_sai(m):  # revisão F2-S01-C1, item 1
    vazias = sorted(n for n, x in rels(m.f).items() if x.is_a() in ("IfcRelAssociatesClassification", "IfcRelAssociatesDocument",
                    "IfcRelReferencedInSpatialStructure") and not (getattr(x, "RelatedObjects", None) or getattr(x, "RelatedElements", None)))
    assert not vazias, f"relação com lista obrigatória vazia: {vazias}"
    assert not m.f.by_type("IfcProjectionElement") and not m.f.by_type("IfcOpeningElement")
    assert not valido(m.f)


def test_desfazer_refazer_e_diario(m):
    depois = m.foto()
    with m.s.escrever() as esc:
        assert m.h.desfazer(esc) is not None and not m.h.pode_desfazer
    assert not R.diferencas(m.foto(), m.antes)
    with m.s.escrever() as esc:
        m.h.refazer(esc)
    assert not R.diferencas(m.foto(), depois)
    arq, lat, avisos = m.D.recuperar(str(m.p), m.d.caminho)
    assert not avisos and not R.diferencas(R.foto(arq, lat), depois)
