# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S13-V02 (T3): escala, faixa, duplicar e apagar vista, no IFC e no `.obim`. Quem implementa não edita este arquivo.
Fontes: decisões do PO (27 e 28/12), spec F2-VISTAS §2.3, §2.5 e §3, ADR-003 §3.1, §8 e §18.

CONTRATO
`app/openbim_app/vistas_ifc.py` (recebem o `ifcopenshell.file`; escrever só dentro de `Historico.transacao`, que é de quem chama):
  mudar_escala(ifc, gid, escala) -> None
      "1:50" ou "1/50". Grava sempre os dois: EPset_Drawing.Scale "1/50" e HumanScale "1:50". Fora de 1:n com n finito > 0: ValueError.
  ler_faixa(ifc, gid) -> (corte, fundo)
      METROS a partir do nível, em qualquer unidade de arquivo. Sem valor gravado: (1.2, None). Fundo None = sem limite. Nunca grava.
  mudar_faixa(ifc, gid, corte, fundo) -> None
      Os dois obrigatórios. OBIM_View.CutHeight e BottomHeight em IfcReal, em metros (não IfcLengthMeasure: `desenho.planta._altura_corte`
      lê o número cru). fundo=None tira a propriedade. Regra: corte > 0, fundo < corte (fundo negativo vale), números finitos; senão ValueError.
      Não há parâmetro Topo e nada grava TopHeight (decisão 12); se o arquivo trouxer um, ele fica.
  ler_faixa e mudar_faixa só valem para PLANTA; outro tipo: ValueError.
  Pset ou propriedade que serve a outra vista (IFC de fora) é copiado antes de mudar; o resto do pset fica.
`app/openbim_app/vistas_edicao.py` (novo; abrem `sessao.escrever()` e a transação sozinhas, como `desenho2d.criar_linha`):
  duplicar_vista(sessao, historico, gid) -> GlobalId da cópia
      Copia tipo, nível, escala, faixa, volume com posição e giro, e subjacência. Nome + " (2)", " (3)": o primeiro livre entre todas as
      vistas. Location, documento, grupo, posição e volume próprios. Não entra em prancha nem leva desenho 2D (decisão 11).
  apagar_completo(sessao, historico, gid) -> None
      IFC (`vistas_ifc.apagar_vista`), `views` e `viewports` do `.obim`, e a chave da vista em subjacencia/atual.
  As duas: 1 passo de desfazer. A SUBJACÊNCIA não cabe nesse passo: `transacao._FORA_DO_DESFAZER` recusa a coleção em transação comum
  (a spec §3, armadilha 6, pedia tudo na mesma). Por isso ela vai num segundo passo `desfazivel=False`, dentro do mesmo `escrever()` e depois
  do primeiro. Desfazer o apagar devolve IFC, `views` e `viewports`; a vista volta com a subjacência padrão.
Todas: gid que não é vista -> `vistas_ifc.VistaInexistente`. Recusa não muda nada e não cria passo.
`app/openbim_app/niveis.py`: nível inserido com planta copia também a faixa da planta vizinha (spec §3, armadilha 8).

Régua: `s05_conteudo_aux.foto` (conteúdo inteiro do IFC, sem tolerância) e contagem por classe."""
from collections import Counter
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.unit as UU
import pytest
import s05_conteudo_aux as R
import s06_t04_aux as A
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import desenho2d, vistas_ifc as V
from openbim_app.lateral import Lateral
from openbim_app.sessao_modelo import SessaoModelo
from openbim_app.transacao import Historico

novo = ifcopenshell.guid.new
UNIDADES = {"m": ("METERS", 1.0), "mm": ("MILLIMETERS", 0.001)}


# ---------- montagem ----------
def _arquivo(esquema, unidade):
    """Projeto, terreno, edifício e dois níveis (0 e 3 m), com posição, na unidade pedida."""
    f = A.novo_arquivo(esquema)
    A.api("unit.assign_unit", f, length={"is_metric": True, "raw": UNIDADES[unidade][0]})
    assert UU.calculate_unit_scale(f) == pytest.approx(UNIDADES[unidade][1])
    kw, k, pai, lugar = V._kw(f), 1 / UNIDADES[unidade][1], f.by_type("IfcProject")[0], None
    for classe, nomes in (("IfcSite", ["Terreno"]), ("IfcBuilding", ["Casa"]), ("IfcBuildingStorey", ["Térreo", "Superior"])):
        filhos = []
        for i, nome in enumerate(nomes):
            z = 3.0 * k * i
            eixo = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, z)), None, None)
            e = f.create_entity(classe, GlobalId=novo(), Name=nome, CompositionType="ELEMENT",
                                ObjectPlacement=f.createIfcLocalPlacement(lugar, eixo), **kw)
            if classe == "IfcBuildingStorey":
                e.Elevation = z
            filhos.append(e)
        f.create_entity("IfcRelAggregates", GlobalId=novo(), RelatingObject=pai, RelatedObjects=filhos, **kw)
        pai, lugar = filhos[0], filhos[0].ObjectPlacement
    return f


@pytest.fixture(params=[(e, u) for e in A.ESQUEMAS for u in UNIDADES], ids="-".join)
def c(request):
    """Casa com uma planta em cada nível e um corte diagonal contido no térreo."""
    f = _arquivo(*request.param)
    terreo, superior = f.by_type("IfcBuildingStorey")
    p = V.criar_planta_do_pavimento(f, terreo, "Planta Térreo")
    q = V.criar_planta_do_pavimento(f, superior, "Planta Superior")
    corte = V.criar_corte(f, "Corte AA", (1.0, 2.0), (4.0, 6.0), (0.0, 9.0), 2.5, (-0.5, 6.0))
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=novo(), RelatedElements=[f.by_guid(corte)],
                    RelatingStructure=terreo, **V._kw(f))
    return _abrir(f, p=p, q=q, corte=corte, terreo=terreo.GlobalId, superior=superior.GlobalId)


def _abrir(f, **extra):
    s, lat = SessaoModelo(f), Lateral()
    return SimpleNamespace(f=f, s=s, lat=lat, h=Historico(s, lat), **extra)


def _passo(c, fn, *args):  # uma transação comum
    with c.s.escrever() as esc, c.h.transacao(esc) as t:
        return fn(t.ifc, *args)


def _lado(c, *objetos, desfazivel=True):
    with c.s.escrever() as esc, c.h.transacao(esc, desfazivel=desfazivel) as t:
        for colecao, ident, obj in objetos:
            t.lado.criar(colecao, ident, obj)


def _desfazer(c):
    with c.s.escrever() as esc:
        assert c.h.desfazer(esc) is not None


def _refazer(c):
    with c.s.escrever() as esc:
        assert c.h.refazer(esc) is not None


def _ida_e_volta(c, acao):
    """Roda `acao`; desfazer UMA vez devolve o conteúdo igual, refazer devolve o de depois. Devolve o retorno de `acao`."""
    antes, lado0 = R.foto(c.f), _lado_desfazivel(c)
    r = acao()
    depois, lado1 = R.foto(c.f), _lado_desfazivel(c)
    assert R.diferencas(antes, depois) or lado0 != lado1, "a ação não mudou nada"
    _desfazer(c)
    assert R.diferencas(antes, R.foto(c.f)) == [] and _lado_desfazivel(c) == lado0
    _refazer(c)
    assert R.diferencas(depois, R.foto(c.f)) == [] and _lado_desfazivel(c) == lado1
    return r


def _lado_desfazivel(c):
    return {(col, i): c.lat.obter(col, i) for col in ("views", "viewports") for i in c.lat.ids(col)}


def _recusa(c, erro, acao):
    antes, lado, passos = R.foto(c.f), c.lat.canonico(), len(c.f.history)
    with pytest.raises(erro):
        acao()
    assert R.diferencas(antes, R.foto(c.f)) == [] and c.lat.canonico() == lado
    assert len(c.f.history) == passos, "recusa não cria passo de desfazer"


def _classes(f):
    return Counter(e.is_a() for e in f)


def _props(f, gid, pset):  # {nome: IfcPropertySingleValue}
    d = UE.get_psets(f.by_guid(gid)).get(pset)
    return {p.Name: p for p in f.by_id(d["id"]).HasProperties} if d else {}


def _dar_pset(f, gids, nome, valores, juntas=True):
    """Pset de fora em várias vistas: uma relação para todas (`juntas`) ou uma relação por vista para o mesmo pset."""
    props = [f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.create_entity(t, v)) for n, t, v in valores]
    ps = f.create_entity("IfcPropertySet", GlobalId=novo(), Name=nome, HasProperties=props, **V._kw(f))
    for grupo in ([gids] if juntas else [[g] for g in gids]):
        f.create_entity("IfcRelDefinesByProperties", GlobalId=novo(), RelatedObjects=[f.by_guid(g) for g in grupo],
                        RelatingPropertyDefinition=ps, **V._kw(f))
    return ps


def _tirar_pset(f, gid, nome):
    for r in f.by_guid(gid).IsDefinedBy:
        if r.RelatingPropertyDefinition.Name == nome:
            ps = r.RelatingPropertyDefinition
            f.remove(r)
            UE.remove_deep2(f, ps)


def _nivel(f, gid):
    rels = f.by_guid(gid).ContainedInStructure
    assert len(rels) == 1
    return rels[0].RelatingStructure.GlobalId


def _reabrir(f, tmp_path):
    f.write(str(tmp_path / "Casa.ifc"))
    return ifcopenshell.open(str(tmp_path / "Casa.ifc"))


def _duplicar(c, gid):
    from openbim_app import vistas_edicao
    return vistas_edicao.duplicar_vista(c.s, c.h, gid)


def _apagar(c, gid):
    from openbim_app import vistas_edicao
    return vistas_edicao.apagar_completo(c.s, c.h, gid)


# ---------- escala ----------
def test_escala_grava_os_dois_campos(c):
    _ida_e_volta(c, lambda: _passo(c, V.mudar_escala, c.p, "1:75"))
    ps = _props(c.f, c.p, "EPset_Drawing")
    assert {n: p.NominalValue.wrappedValue for n, p in ps.items()} == {"TargetView": "PLAN_VIEW", "Scale": "1/75", "HumanScale": "1:75"}
    assert V.ler_vista(c.f, c.p)["escala"] == "1:75" and V.ler_vista(c.f, c.q)["escala"] == "1:50"
    _passo(c, V.mudar_escala, c.corte, "1/20")
    ps = _props(c.f, c.corte, "EPset_Drawing")
    assert (ps["Scale"].NominalValue.wrappedValue, ps["HumanScale"].NominalValue.wrappedValue) == ("1/20", "1:20")


def test_escala_nao_deixa_residuo(c):
    antes = _classes(c.f)
    _passo(c, V.mudar_escala, c.p, "1:75")
    _passo(c, V.mudar_escala, c.p, "1:50")
    assert _classes(c.f) == antes


def test_escala_em_pset_de_fora_so_com_scale(c):
    def de_fora(f):
        _tirar_pset(f, c.p, "EPset_Drawing")
        _dar_pset(f, [c.p], "EPset_Drawing", [("TargetView", "IfcLabel", "PLAN_VIEW"), ("Scale", "IfcLabel", "1/100"),
                                              ("Include", "IfcLabel", "IfcWall")])
    _passo(c, de_fora)
    _passo(c, V.mudar_escala, c.p, "1:25")
    assert {n: p.NominalValue.wrappedValue for n, p in _props(c.f, c.p, "EPset_Drawing").items()} == {
        "TargetView": "PLAN_VIEW", "Scale": "1/25", "HumanScale": "1:25", "Include": "IfcWall"}


@pytest.mark.parametrize("ruim", ["", "abc", "50", "1:0", "0:50", "1:-50", "1:nan", "1:inf", "1:50:2", None])
def test_escala_invalida(c, ruim):
    _recusa(c, ValueError, lambda: _passo(c, V.mudar_escala, c.p, ruim))


# ---------- faixa ----------
def test_faixa_padrao_e_ler_nao_grava(c):
    antes = R.foto(c.f)
    assert tuple(V.ler_faixa(c.f, c.p)) == (1.2, None)
    assert R.diferencas(antes, R.foto(c.f)) == []


def test_faixa_grava_real_em_metros(c, tmp_path):
    from openbim_app.desenho.planta import _altura_corte
    _ida_e_volta(c, lambda: _passo(c, V.mudar_faixa, c.p, 1.5, -0.4))
    for f in (c.f, _reabrir(c.f, tmp_path)):
        ps = _props(f, c.p, "OBIM_View")
        assert set(ps) == {"CutHeight", "BottomHeight"}, "sem TopHeight (decisão 12)"
        assert all(p.NominalValue.is_a("IfcReal") for p in ps.values())
        assert (ps["CutHeight"].NominalValue.wrappedValue, ps["BottomHeight"].NominalValue.wrappedValue) == (1.5, -0.4)
        assert tuple(V.ler_faixa(f, c.p)) == (1.5, -0.4) and tuple(V.ler_faixa(f, c.q)) == (1.2, None)
        assert _altura_corte(f, f.by_guid(c.p)) == 1.5


def test_faixa_tirar_o_fundo_nao_deixa_residuo(c):
    _passo(c, V.mudar_faixa, c.p, 1.5, None)
    assert set(_props(c.f, c.p, "OBIM_View")) == {"CutHeight"}
    antes = _classes(c.f)
    _passo(c, V.mudar_faixa, c.p, 1.4, 0.0)
    assert tuple(V.ler_faixa(c.f, c.p)) == (1.4, 0.0), "fundo zero é um valor, não ausência"
    _ida_e_volta(c, lambda: _passo(c, V.mudar_faixa, c.p, 1.5, None))
    assert tuple(V.ler_faixa(c.f, c.p)) == (1.5, None) and set(_props(c.f, c.p, "OBIM_View")) == {"CutHeight"}
    assert _classes(c.f) == antes


def test_faixa_de_fora_vira_real_e_o_resto_fica(c):
    _passo(c, lambda f: _dar_pset(f, [c.p], "OBIM_View", [("CutHeight", "IfcLengthMeasure", 1.0), ("TopHeight", "IfcReal", 2.3),
                                                          ("Outra", "IfcLabel", "x")]))
    _passo(c, V.mudar_faixa, c.p, 1.1, 0.2)
    ps = _props(c.f, c.p, "OBIM_View")
    assert {n: (p.NominalValue.is_a(), p.NominalValue.wrappedValue) for n, p in ps.items()} == {
        "CutHeight": ("IfcReal", 1.1), "BottomHeight": ("IfcReal", 0.2), "TopHeight": ("IfcReal", 2.3), "Outra": ("IfcLabel", "x")}


@pytest.mark.parametrize("corte, fundo", [(0.0, None), (-1.0, None), (1.2, 1.2), (1.2, 1.3), (float("nan"), None), (float("inf"), None),
                                          (1.2, float("nan")), (1.2, float("-inf")), (None, None), ("alto", None), (1.2, "baixo")])
def test_faixa_invalida(c, corte, fundo):
    _recusa(c, ValueError, lambda: _passo(c, V.mudar_faixa, c.p, corte, fundo))


def test_faixa_so_na_planta(c):
    forro = _passo(c, lambda f: V.criar_planta_do_pavimento(f, f.by_guid(c.terreo), "Forro Térreo", tipo="FORRO"))
    for gid in (forro, c.corte):
        _recusa(c, ValueError, lambda: _passo(c, V.mudar_faixa, gid, 1.5, None))
        with pytest.raises(ValueError):
            V.ler_faixa(c.f, gid)


# ---------- pset e propriedade partilhados (IFC de fora) ----------
@pytest.mark.parametrize("juntas", [True, False], ids=["uma-relacao", "duas-relacoes"])
def test_pset_partilhado_so_muda_a_vista_pedida(c, juntas):
    def partilhar(f):
        for g in (c.p, c.q):
            _tirar_pset(f, g, "EPset_Drawing")
        _dar_pset(f, [c.p, c.q], "EPset_Drawing", [("TargetView", "IfcLabel", "PLAN_VIEW"), ("Scale", "IfcLabel", "1/50"),
                                                   ("HumanScale", "IfcLabel", "1:50")], juntas)
        _dar_pset(f, [c.p, c.q], "OBIM_View", [("CutHeight", "IfcReal", 1.3), ("BottomHeight", "IfcReal", 0.1)], juntas)
    _passo(c, partilhar)
    _ida_e_volta(c, lambda: _passo(c, V.mudar_escala, c.p, "1:20"))
    _ida_e_volta(c, lambda: _passo(c, V.mudar_faixa, c.p, 1.6, None))
    assert (V.ler_vista(c.f, c.p)["escala"], tuple(V.ler_faixa(c.f, c.p))) == ("1:20", (1.6, None))
    assert (V.ler_vista(c.f, c.q)["escala"], tuple(V.ler_faixa(c.f, c.q))) == ("1:50", (1.3, 0.1))
    assert V.ler_vista(c.f, c.p)["tipo"] == V.ler_vista(c.f, c.q)["tipo"] == "PLANTA"
    guids = [e.GlobalId for e in c.f.by_type("IfcRoot")]
    assert len(guids) == len(set(guids)), "a cópia do pset tem GlobalId próprio"


def test_propriedade_partilhada_entre_dois_psets(c):
    def partilhar(f):
        a = _dar_pset(f, [c.p], "OBIM_View", [("CutHeight", "IfcReal", 1.3), ("BottomHeight", "IfcReal", 0.1)])
        b = f.create_entity("IfcPropertySet", GlobalId=novo(), Name="OBIM_View", HasProperties=a.HasProperties, **V._kw(f))
        f.create_entity("IfcRelDefinesByProperties", GlobalId=novo(), RelatedObjects=[f.by_guid(c.q)], RelatingPropertyDefinition=b, **V._kw(f))
        ep, eq = (UE.get_psets(f.by_guid(g))["EPset_Drawing"]["id"] for g in (c.p, c.q))
        velhas = f.by_id(eq).HasProperties
        f.by_id(eq).HasProperties = f.by_id(ep).HasProperties
        for x in velhas:
            f.remove(x)
    _passo(c, partilhar)
    _passo(c, V.mudar_escala, c.p, "1:20")
    _passo(c, V.mudar_faixa, c.p, 1.6, None)
    assert (V.ler_vista(c.f, c.p)["escala"], tuple(V.ler_faixa(c.f, c.p))) == ("1:20", (1.6, None))
    assert (V.ler_vista(c.f, c.q)["escala"], tuple(V.ler_faixa(c.f, c.q))) == ("1:50", (1.3, 0.1))


# ---------- duplicar ----------
def _documento(f, gid):
    v = A.vista_ifc(f, gid)
    return v["location"], v["ref"].id(), v["doc"].id(), [g.id() for g in v["grupos"]]


def test_duplicar_planta(c, tmp_path):
    _passo(c, V.mudar_escala, c.p, "1:75")
    _passo(c, V.mudar_faixa, c.p, 1.5, -0.4)
    _passo(c, V.criar_prancha, "A-01", "Plantas")
    _passo(c, V.colocar_vista, "A-01", c.p)
    desenho = desenho2d.criar_linha(c.s, c.h, c.p, [(0.0, 0.0), (1.0, 0.0)], next(iter(desenho2d.LINHAS)))
    _lado(c, ("viewports", "vp1", {"view_guid": c.p, "sheet": "A-01"}))
    _lado(c, ("subjacencia", "atual", {c.p: c.terreo, c.q: c.superior}), desfazivel=False)
    n = len(c.f.by_type("IfcAnnotation"))
    g2 = _ida_e_volta(c, lambda: _duplicar(c, c.p))
    g3 = _duplicar(c, c.p)
    assert len({c.p, g2, g3}) == 3 and len(c.f.by_type("IfcAnnotation")) == n + 2, "a cópia não leva desenho 2D"
    for f in (c.f, _reabrir(c.f, tmp_path)):
        a, b = V.ler_vista(f, c.p), V.ler_vista(f, g2)
        assert (a["nome"], b["nome"], V.ler_vista(f, g3)["nome"]) == ("Planta Térreo", "Planta Térreo (2)", "Planta Térreo (3)")
        assert {k: b[k] for k in ("tipo", "escala", "origem", "tamanho")} == {k: a[k] for k in ("tipo", "escala", "origem", "tamanho")}
        assert tuple(V.ler_faixa(f, g2)) == (1.5, -0.4) and _nivel(f, g2) == _nivel(f, c.p) == c.terreo
        assert V.ler_prancha(f, "A-01")["vistas"] == [c.p]
        assert [d.GlobalId for d in desenho2d.desenhos_da_vista(f.by_guid(c.p))] == [desenho]
        assert desenho2d.desenhos_da_vista(f.by_guid(g2)) == []
        docs = [_documento(f, g) for g in (c.p, g2, g3)]
        assert all(len(d[3]) == 1 for d in docs), "um grupo DRAWING com o nome da vista"
        for i in range(3):
            assert len({str(d[i]) for d in docs}) == 3, "Location, referência e documento próprios"
        assert A.vista_ifc(f, g2)["doc"].Name == "Planta Térreo (2)"
        assert len([g for g in f.by_type("IfcGroup") if g.ObjectType == "DRAWINGS"]) == 1
    assert c.lat.obter("subjacencia", "atual") == {c.p: c.terreo, c.q: c.superior, g2: c.terreo, g3: c.terreo}
    assert list(c.lat.ids("viewports")) == ["vp1"]


def test_duplicar_usa_o_primeiro_nome_livre(c):
    _passo(c, V.renomear_vista, c.corte, "Planta Térreo (2)")
    assert V.ler_vista(c.f, _duplicar(c, c.p))["nome"] == "Planta Térreo (3)"


def test_duplicar_corte_diagonal_guarda_posicao_e_e_independente(c):
    _passo(c, V.mudar_escala, c.corte, "1:25")
    quadro = V.ler_quadro(c.f, c.corte)
    g = _ida_e_volta(c, lambda: _duplicar(c, c.corte))
    assert V.ler_quadro(c.f, g) == quadro and _nivel(c.f, g) == c.terreo
    assert (V.ler_vista(c.f, g)["nome"], V.ler_vista(c.f, g)["tipo"], V.ler_vista(c.f, g)["escala"]) == ("Corte AA (2)", "CORTE", "1:25")
    a, b = c.f.by_guid(c.corte), c.f.by_guid(g)
    assert a.ObjectPlacement != b.ObjectPlacement and a.Representation != b.Representation
    _passo(c, V.mudar_profundidade, g, 7.0)
    _passo(c, V.mudar_escala, g, "1:10")
    assert V.ler_quadro(c.f, c.corte) == quadro and V.ler_vista(c.f, c.corte)["escala"] == "1:25"
    assert V.ler_quadro(c.f, g).profundidade == pytest.approx(7.0)


def test_duplicar_faixa_e_independente(c):
    _passo(c, V.mudar_faixa, c.p, 1.5, 0.2)
    g = _duplicar(c, c.p)
    _passo(c, V.mudar_faixa, g, 0.9, None)
    assert tuple(V.ler_faixa(c.f, c.p)) == (1.5, 0.2) and tuple(V.ler_faixa(c.f, g)) == (0.9, None)


def test_duplicar_vista_sem_nivel(c):  # corte recém-criado não está contido em nível nenhum
    solto = _passo(c, lambda f: V.criar_corte(f, "Solto", (0.0, 0.0), (5.0, 0.0), (0.0, 3.0), 1.0, (0.0, 3.0)))
    g = _duplicar(c, solto)
    assert not c.f.by_guid(g).ContainedInStructure and V.ler_quadro(c.f, g) == V.ler_quadro(c.f, solto)


# ---------- apagar ----------
@pytest.mark.parametrize("qual", ["p", "corte"])
def test_duplicar_e_apagar_a_copia_volta_ao_inicio(c, qual):
    gid = getattr(c, qual)
    if qual == "p":
        _passo(c, V.mudar_faixa, gid, 1.5, 0.2)
    antes = R.foto(c.f)
    _apagar(c, _duplicar(c, gid))
    assert R.diferencas(antes, R.foto(c.f)) == []


def _vista_cheia(c):
    """Vista com nível, faixa, desenho 2D, duas pranchas, `.obim` e subjacência; devolve (gid, foto do IFC de antes dela)."""
    for numero in ("A-01", "A-02"):
        _passo(c, V.criar_prancha, numero, "x")
        _passo(c, V.colocar_vista, numero, c.p)
    antes = R.foto(c.f)
    g = _passo(c, lambda f: V.criar_planta_do_pavimento(f, f.by_guid(c.terreo), "Cheia"))
    _passo(c, V.mudar_faixa, g, 1.5, 0.2)
    desenho2d.criar_linha(c.s, c.h, g, [(0.0, 0.0), (1.0, 0.0)], next(iter(desenho2d.LINHAS)))
    for numero in ("A-01", "A-02"):
        _passo(c, V.colocar_vista, numero, g)
    _lado(c, ("views", "v1", {"view_guid": g}), ("views", "v2", {"view_guid": c.p}),
          ("viewports", "a", {"view_guid": g, "sheet": "A-01"}), ("viewports", "b", {"view_guid": g, "sheet": "A-02"}),
          ("viewports", "c", {"view_guid": c.p, "sheet": "A-01"}))
    _lado(c, ("subjacencia", "atual", {g: c.terreo, c.q: c.terreo}), desfazivel=False)
    return g, antes


def test_apagar_completo_sem_residuo(c, tmp_path):
    g, antes = _vista_cheia(c)
    _ida_e_volta(c, lambda: _apagar(c, g))
    assert R.diferencas(antes, R.foto(c.f)) == [], "nada da vista fica no IFC"
    assert _lado_desfazivel(c) == {("views", "v2"): {"view_guid": c.p}, ("viewports", "c"): {"view_guid": c.p, "sheet": "A-01"}}
    assert c.lat.obter("subjacencia", "atual") == {c.q: c.terreo}, "a subjacência das outras plantas fica"
    f = _reabrir(c.f, tmp_path)
    assert {v["gid"] for v in V.listar_vistas(f)} == {c.p, c.q, c.corte}
    assert V.ler_prancha(f, "A-01")["vistas"] == V.ler_prancha(f, "A-02")["vistas"] == [c.p]


def test_apagar_a_unica_com_subjacencia(c):
    _lado(c, ("subjacencia", "atual", {c.p: c.terreo}), desfazivel=False)
    _apagar(c, c.p)
    assert c.p not in (c.lat.obter("subjacencia", "atual") or {})


@pytest.mark.parametrize("juntas", [True, False], ids=["uma-relacao", "duas-relacoes"])
def test_apagar_nao_leva_o_pset_da_outra_vista(c, juntas):
    _passo(c, lambda f: _dar_pset(f, [c.p, c.q], "OBIM_View", [("CutHeight", "IfcReal", 1.3), ("BottomHeight", "IfcReal", 0.1)], juntas))
    _apagar(c, c.p)
    assert tuple(V.ler_faixa(c.f, c.q)) == (1.3, 0.1) and V.ler_vista(c.f, c.q)["escala"] == "1:50"


def test_apagar_falha_no_obim_nao_mexe_no_ifc(c, monkeypatch):
    from openbim_app import vistas_edicao  # noqa: F401  (sem o módulo, o teste falha aqui e não pela falha provocada)
    g, _ = _vista_cheia(c)
    original = Lateral._apagar

    def quebra(self, col, ident):
        if col == "viewports":
            raise RuntimeError("falha provocada")
        return original(self, col, ident)
    monkeypatch.setattr(Lateral, "_apagar", quebra)
    _recusa(c, RuntimeError, lambda: _apagar(c, g))
    assert not c.h.quebrado


def test_vista_inexistente(c):
    parede = _passo(c, lambda f: f.create_entity("IfcWall", GlobalId=novo(), Name="Parede", **V._kw(f)).GlobalId)
    for gid in ("naoexiste", parede):
        for acao in (lambda: _passo(c, V.mudar_escala, gid, "1:50"), lambda: _passo(c, V.mudar_faixa, gid, 1.2, None),
                     lambda: V.ler_faixa(c.f, gid), lambda: _duplicar(c, gid), lambda: _apagar(c, gid)):
            _recusa(c, V.VistaInexistente, acao)


# ---------- arquivo inteiro ----------
def test_validador_limpo(c):
    import ifcopenshell.validate as VAL

    def erros():
        log = VAL.json_logger()
        VAL.validate(c.f, log, express_rules=True)
        return Counter(str(x.get("message", x))[:200] for x in log.statements)
    antes = erros()
    _passo(c, V.mudar_escala, c.p, "1:75")
    _passo(c, V.mudar_faixa, c.p, 1.5, 0.2)
    g = _duplicar(c, c.p)
    _duplicar(c, c.corte)
    assert erros() - antes == Counter()
    _apagar(c, g)
    _apagar(c, c.p)
    assert erros() - antes == Counter()


def test_nivel_inserido_copia_a_faixa_da_planta_vizinha(c):
    from openbim_app import niveis as N
    _passo(c, V.mudar_faixa, c.q, 0.9, -0.3)
    antes = {v["gid"] for v in V.listar_vistas(c.f)}
    N.aplicar(c.s, c.h, [N.Inserir(c.superior, True, "Cobertura", 6.0 / UU.calculate_unit_scale(c.f))])
    (nova,) = {v["gid"] for v in V.listar_vistas(c.f)} - antes
    assert V.ler_vista(c.f, nova)["nome"] == "Planta Cobertura" and tuple(V.ler_faixa(c.f, nova)) == (0.9, -0.3)
    assert tuple(V.ler_faixa(c.f, c.q)) == (0.9, -0.3)


def test_copia_2x3_nao_leva_nada_das_vistas(c, tmp_path):
    from openbim_app.exportar_ifc2x3 import exportar
    if c.f.schema not in ("IFC4", "IFC2X3"):
        pytest.skip("a cópia 2x3 só sai de projeto IFC4 ou IFC2X3")
    unidade = "mm" if UU.calculate_unit_scale(c.f) < 0.5 else "m"
    exportar(_abrir(_arquivo(c.f.schema, unidade)).s, tmp_path / "sem.ifc")  # o mesmo modelo, sem vista nenhuma
    _vista_cheia(c)
    _passo(c, V.mudar_escala, c.p, "1:75")
    _duplicar(c, c.p)
    _duplicar(c, c.corte)
    vivo = R.foto(c.f)
    exportar(c.s, tmp_path / "com.ifc")
    sem, com = (ifcopenshell.open(str(tmp_path / n)) for n in ("sem.ifc", "com.ifc"))
    assert com.schema == "IFC2X3" and _classes(com) == _classes(sem)
    texto = (tmp_path / "com.ifc").read_text()
    assert [x for x in ("OBIM_View", "EPset_Drawing", "DRAWING", "CutHeight", "BottomHeight") if x in texto] == []
    assert R.diferencas(vivo, R.foto(c.f)) == [], "exportar não muda o projeto aberto"
