# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C1c (Opus; só o Opus edita): grupo que fica vazio ao apagar (PO 2026-12-11, opção a; spec F2-S01 §4.5:
"nenhuma relação fica com lista obrigatória vazia"). Modelo do C1b mais grupos; apaga a parede A (a porta vai junto) e o
equipamento E.
- IfcRelAssignsToGroup.RelatedObjects é SET [1:?] nos dois esquemas: relação de grupo vazia nunca fica.
- IFC2X3: IfcGroup.IsGroupedBy é SET [1:1] (obrigatório). O grupo que perdeu o último membro sai junto, com o que só ele
  usa (pset, IfcRelServicesBuildings, documento). Sai também o grupo que só tinha esse grupo (subida em grupo dentro de grupo).
- IFC4: IsGroupedBy é SET [0:1], grupo sem membro é válido. O grupo FICA: a decisão do PO foi só para o IFC2X3, e apagar
  aqui destruiria dado do usuário (nome, pset, sistema montado antes das peças) que a norma permite. Só a relação vazia sai.
- Grupo que ainda tem outro membro fica, nos dois. Subtipo conta como grupo (IfcSystem).
- IfcZone fora: nos dois esquemas a zona só agrupa ambiente ou zona (regra WR1), e ambiente não se apaga (§4.5).
- contagem_por_classe segue só com peças (§4.5, "Apagado: 1 parede e 2 portas."): grupo não entra.
- Desfazer volta tudo (grupos, relações, pset); refazer e diário iguais pela régua S05."""
import hashlib
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s01_c1b_oraculo import montar

ESQUEMAS = ("IFC4", "IFC2X3")
GRUPOS = {  # nome: (classe, membros); "^x" = o grupo x
    "gSo": ("IfcGroup", ["A"]), "gAB": ("IfcGroup", ["A", "B"]), "gTodos": ("IfcGroup", ["A", "Porta"]),
    "gB": ("IfcGroup", ["B"]), "sis": ("IfcSystem", ["E"]), "gFilho": ("IfcGroup", ["Porta"]),
    "gPai": ("IfcGroup", ["^gFilho"]), "gMae": ("IfcGroup", ["^gFilho", "B"]),
}
FICAM_2X3 = {"gAB": ["B"], "gB": ["B"], "gMae": ["B"]}  # grupo: membros depois
FICAM_4 = {"gAB": ["B"], "gB": ["B"], "gMae": ["B", "gFilho"], "gPai": ["gFilho"],
           "gSo": None, "gTodos": None, "sis": None, "gFilho": None}  # None = fica sem membro e sem relação


def valido(f):
    import ifcopenshell.validate
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    return [f"{x['message']!r:.160} em {x.get('instance')!s:.80}" for x in log.statements if x.get("level") != "info"]


def com_grupos(f):
    import ifcopenshell.guid
    G = ifcopenshell.guid.new
    nomes = {e.Name: e for e in f.by_type("IfcProduct") if e.Name}
    OH = nomes["A"].OwnerHistory
    grupos = {n: f.create_entity(c, G(), OH, n) for n, (c, _) in GRUPOS.items()}
    for n, (_, membros) in GRUPOS.items():
        objs = [grupos[m[1:]] if m[0] == "^" else nomes[m] for m in membros]
        f.createIfcRelAssignsToGroup(G(), OH, "r" + n, None, objs, None, grupos[n])
    ps = f.createIfcPropertySet(G(), OH, "Pset_Sis", None, [f.createIfcPropertySingleValue("x", None, f.createIfcLabel("1"), None)])
    f.createIfcRelDefinesByProperties(G(), OH, "dSis", None, [grupos["sis"]], ps)
    f.createIfcRelServicesBuildings(G(), OH, "srv", None, grupos["sis"], [nomes["Edificio"]])
    f.createIfcRelAssociatesDocument(G(), OH, "docSo", None, [grupos["gSo"]], f.createIfcDocumentReference(None, "g", "DocG"))
    return grupos


@pytest.fixture(params=ESQUEMAS)
def m(request, tmp_path):
    yield from abrir(request.param, tmp_path)


@pytest.fixture(params=ESQUEMAS)
def mq(request, tmp_path):
    yield from abrir(request.param, tmp_path, quebrar=True)


def abrir(esq, tmp_path, quebrar=False):  # como o C1b, com grupos; apaga A e E
    R.exigir()
    import ifcopenshell
    import ifcopenshell.guid
    import openbim_app.edicao as E
    from openbim_app import diario as D
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    p = tmp_path / "Casa.ifc"
    montar(esq, p)
    f = ifcopenshell.open(str(p))
    g = com_grupos(f)
    if quebrar:  # relação de pai já quebrada no arquivo (RelatingGroup nulo) com gFilho: não é nossa, não pode travar o Apagar
        f.createIfcRelAssignsToGroup(ifcopenshell.guid.new(), g["gB"].OwnerHistory, "rNulo", None, [g["gFilho"]], None, None)
    f.write(str(p))
    f = ifcopenshell.open(str(p))
    assert len(valido(f)) == quebrar, "o modelo sintético nasce válido (fora a relação quebrada de propósito)"
    d = D.Diario.abrir(D.lado_id_de(f, hashlib.sha256(p.read_bytes()).hexdigest()), str(p), pasta_base=str(tmp_path / "d"))
    s, lat = SessaoModelo(f), Lateral()
    h = Historico(s, lat, codificar=D.codificar_ifc, anotar=d.anotar)
    x = SimpleNamespace(f=f, s=s, h=h, lat=lat, p=p, d=d, D=D, esq=esq, foto=lambda: R.foto(f, lat))
    x.antes = x.foto()
    x.r = E.apagar(s, h, [next(e.GlobalId for e in f.by_type("IfcWall") if e.Name == "A"),
                          next(e.GlobalId for e in f.by_type("IfcFlowMovingDevice"))])
    yield x
    h.encerrar()


def grupos(f):  # nome: membros (None = sem relação)
    return {g.Name: (sorted(o.Name for r in g.IsGroupedBy for o in r.RelatedObjects) if g.IsGroupedBy else None)
            for g in f.by_type("IfcGroup")}


def test_relacao_de_grupo_nunca_vazia(m):
    vazias = [r.Name for r in m.f.by_type("IfcRelAssignsToGroup") if not r.RelatedObjects]
    assert not vazias, f"relação de grupo com lista vazia: {vazias}"
    assert all(r.RelatingGroup for r in m.f.by_type("IfcRelAssignsToGroup"))


def test_grupo_vazio_sai_no_2x3_e_fica_no_ifc4(m):
    assert grupos(m.f) == (FICAM_2X3 if m.esq == "IFC2X3" else FICAM_4)


def test_o_que_so_o_grupo_usa(m):  # IFC2X3: sistema sai com pset e serviço, docSo sai (revisão C1c, item 2); IFC4: tudo fica
    nomes = {r.Name for r in m.f.by_type("IfcRelationship")}
    psets = {p.Name for p in m.f.by_type("IfcPropertySet")}
    if m.esq == "IFC2X3":
        assert not {"dSis", "srv", "docSo"} & nomes and "Pset_Sis" not in psets
        assert not m.f.by_type("IfcSystem")
    else:
        assert {"dSis", "srv", "docSo"} <= nomes and "Pset_Sis" in psets
        sis = m.f.by_type("IfcSystem")[0]
        assert [b.Name for r in sis.ServicesBuildings for b in r.RelatedBuildings] == ["Edificio"]


def test_pai_com_relacao_quebrada_nao_trava(mq):  # revisão C1c, item 1
    assert mq.r.resumo is not None and mq.r.contagem_por_classe == {"IfcWall": 1, "IfcDoor": 1, "IfcFlowMovingDevice": 1}
    assert ("gFilho" in grupos(mq.f)) == (mq.esq == "IFC4") and not [e for e in mq.f.by_type("IfcWall") if e.Name == "A"]
    assert grupos(mq.f)["gMae"] == (FICAM_4 if mq.esq == "IFC4" else FICAM_2X3)["gMae"]
    assert len(valido(mq.f)) <= 1, "só a relação que já veio quebrada pode seguir no validador"


def test_contagem_so_de_pecas(m):
    assert m.r.contagem_por_classe == {"IfcWall": 1, "IfcDoor": 1, "IfcFlowMovingDevice": 1}
    assert not m.r.recusados


def test_validacao_sem_erro(m):
    erros = valido(m.f)
    assert not erros, "\n".join(erros)


def test_desfazer_refazer_e_diario(m):
    depois = m.foto()
    with m.s.escrever() as esc:
        assert m.h.desfazer(esc) is not None and not m.h.pode_desfazer
    assert not R.diferencas(m.foto(), m.antes)
    assert grupos(m.f) == {n: sorted(x[1:] if x[0] == "^" else x for x in ms) for n, (_, ms) in GRUPOS.items()}
    assert not valido(m.f)
    with m.s.escrever() as esc:
        m.h.refazer(esc)
    assert not R.diferencas(m.foto(), depois)
    arq, lat, avisos = m.D.recuperar(str(m.p), m.d.caminho)
    assert not avisos and not R.diferencas(R.foto(arq, lat), depois)
