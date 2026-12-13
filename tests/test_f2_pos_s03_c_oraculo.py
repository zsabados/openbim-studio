# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-POS-S03-C (T3; implementador não edita): apagar_vista tira a planta das relações espaciais. Cartão F2-POS-S03-C.
CONTRATO, para planta contida (IfcRelContainedInSpatialStructure, sozinha ou com outra peça) ou agregada (IfcRelAggregates):
  1. a IfcAnnotation sai do arquivo (by_guid falha) e nenhuma IfcRelationship a referencia;
  2. relação que perde o último objeto sai; relação compartilhada perde só a planta;
  3. nenhuma IfcRelationship com lista vazia ou atributo obrigatório de entidade nulo; ifcopenshell.validate 0 erros;
  4. a outra planta (Cobertura) fica igual: ler_vista e o pavimento que a contém;
  5. um Ctrl+Z (Historico.desfazer) volta o arquivo ao estado de antes (R.diferencas vazio);
  6. gid inexistente: VistaInexistente, arquivo igual e nenhum passo de desfazer (comportamento atual)."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from s06_t04_sessao_aux import Sessao
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, nivel


def _plantas(f):
    return {a.Name: a for a in f.by_type("IfcAnnotation") if a.ObjectType == "DRAWING"}


def _montar(caso):
    import ifcopenshell.api
    import ifcopenshell.guid
    f = casa()
    t, a = nivel(f, "Térreo"), _plantas(f)["Planta Térreo"]
    if caso == "contida_com_parede":
        w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name="Wt")
        ifcopenshell.api.run("spatial.assign_container", f, products=[w], relating_structure=t)
        assert len(a.ContainedInStructure[0].RelatedElements) == 2
    elif caso == "agregada":
        f.remove(a.ContainedInStructure[0])
        f.createIfcRelAggregates(ifcopenshell.guid.new(), None, None, None, t, [a])
    return f, a


def _sem_rel_quebrada(f):
    from ifcopenshell import ifcopenshell_wrapper as W
    for rel in f.by_type("IfcRelationship"):
        for i, v in enumerate(rel):
            if isinstance(v, tuple):
                assert v, f"{rel.is_a()} #{rel.id()} com {rel.attribute_name(i)} vazio"
            elif v is None and not W.schema_by_name(f.schema).declaration_by_name(rel.is_a()).all_attributes()[i].optional():
                pytest.fail(f"{rel.is_a()} #{rel.id()} sem {rel.attribute_name(i)} obrigatório")


@pytest.mark.parametrize("caso", ["contida_sozinha", "contida_com_parede", "agregada"])
def test_apagar_planta_tira_das_relacoes(caso):
    import openbim_app.vistas_ifc as V
    f, a = _montar(caso)
    s, gid, aid = Sessao(f), a.GlobalId, a.id()
    rels = [(r.id(), r.is_a()) for r in f.get_inverse(a) if r.is_a("IfcRelContainedInSpatialStructure") or r.is_a("IfcRelAggregates")]
    outra = f.by_guid(_plantas(f)["Planta Cobertura"].GlobalId)
    outra_antes, cob_antes = V.ler_vista(f, outra.GlobalId), [r.RelatingStructure.Name for r in outra.ContainedInStructure]
    antes = s.foto()
    s.tx(lambda t: V.apagar_vista(t.ifc, gid))
    with pytest.raises(RuntimeError):
        f.by_guid(gid)
    assert "Planta Térreo" not in _plantas(f)
    for rel in f.by_type("IfcRelationship"):
        assert all(getattr(x, "id", lambda: None)() != aid for v in rel if isinstance(v, tuple) for x in v), rel
    for rid, cls in rels:
        sobra = [r for r in f.by_type(cls) if r.id() == rid]
        assert bool(sobra) == (caso == "contida_com_parede"), (caso, rid)
        if sobra:
            assert [e.Name for e in sobra[0].RelatedElements] == ["Wt"]
    _sem_rel_quebrada(f)
    valido(f)
    assert V.ler_vista(f, outra.GlobalId) == outra_antes
    assert [r.RelatingStructure.Name for r in outra.ContainedInStructure] == cob_antes
    assert s.desfazer() is not None and R.diferencas(antes, s.foto()) == []
    s.encerrar()


def test_apagar_inexistente_nao_muda_nada():
    import openbim_app.vistas_ifc as V
    s = Sessao(casa())
    antes = s.foto()
    with pytest.raises(V.VistaInexistente):
        s.tx(lambda t: V.apagar_vista(t.ifc, "0000000000000000000000"))
    assert R.diferencas(antes, s.foto()) == [] and not s.h.pode_desfazer
    s.encerrar()
