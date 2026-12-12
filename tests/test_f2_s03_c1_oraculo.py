# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C1 (Opus; só o Opus edita): mudar a cota do nível, motor sem Qt. Regras: spec F2-S03 §2.1 a §2.4 e §2.6;
cartão F2-S03-C1 critérios 1 a 8. Hoje cada caso falha com ModuleNotFoundError (`openbim_app.niveis` não existe).
API fixada de `app/openbim_app/niveis.py`:
  NivelInvalido(ValueError).  Nivel = namedtuple("Nivel", "guid nome cota")  (cota = z no mundo do nível menos o do edifício).
  ler_niveis(arquivo) -> list[Nivel] em ordem crescente de cota.  dependentes(arquivo, guid_nivel) -> set[GlobalId] (§2.2, sem ele).
  MudarCota = namedtuple("MudarCota", "nivel cota acima")  nivel: GlobalId; cota: float; acima: False "só este", True "e os de cima".
  previa(arquivo, plano) -> Previa  só leitura; Previa.movidos = {GlobalId do nível movido: nº de dependentes dele}, com os
      arrastados por acima=True. Plano inválido: NivelInvalido.
  aplicar(sessao, historico, plano) -> Resumo | None  plano = lista na ordem; um sessao.escrever(espera=0.2), uma
      historico.transacao(esc, rotulo="Editar níveis"). Inválido: NivelInvalido, nada muda. Vazio ou sem mudança: None, sem passo.
Cotas e coordenadas sempre na unidade do arquivo.
O invariante do §2.3 é conferido em todo IfcProduct com posição (z muda dz nos movidos, 0 nos outros; x, y e rotação iguais).
Durante aplicar, geometry.edit_object_placement e spatial.assign_container falham (proibidos no motor, §2.3 e cartão).
Modelo `montar(k)` (k = unidades por metro): edifício em z 0,5 m; N0 0, N1 3 m (girado, Elevation vazio), N2 6 m (Elevation
errado). N1: W relativa, WA absoluta com Vao e P (só preenchimento) relativos a WA, Sala agregada com M absoluto dentro. N0: Ref
(referenciada em N1), Pend (pendurada na posição de N1), F0 e F1 (dividem ponto com N1 e eixo com WA). N2: C."""
import sys
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

DEP_N1 = {"W", "WA", "Vao", "P", "Sala", "M"}


def _nv():
    import openbim_app.niveis as N  # hoje: ModuleNotFoundError em cada caso
    return N


def montar(k):
    import ifcopenshell
    import ifcopenshell.api
    f = ifcopenshell.file(schema="IFC4")
    run = lambda uso, **kw: ifcopenshell.api.run(uso, f, **kw)  # noqa: E731
    e = {}
    for c, n in (("IfcProject", "Proj"), ("IfcSite", "Site"), ("IfcBuilding", "Ed"), *((("IfcBuildingStorey", f"N{i}") for i in range(3))),
                 ("IfcWall", "W"), ("IfcWall", "WA"), ("IfcOpeningElement", "Vao"), ("IfcDoor", "P"), ("IfcSpace", "Sala"),
                 ("IfcFurniture", "M"), ("IfcWall", "Ref"), ("IfcWall", "Pend"), ("IfcColumn", "F0"), ("IfcColumn", "F1"), ("IfcWall", "C")):
        e[n] = run("root.create_entity", ifc_class=c, name=n)
    run("unit.assign_unit", length={"is_metric": True, "raw": "MILLIMETERS" if k == 1000 else "METERS"})
    for filho, mae in (("Site", "Proj"), ("Ed", "Site"), ("N0", "Ed"), ("N1", "Ed"), ("N2", "Ed"), ("Sala", "N1")):
        run("aggregate.assign_object", products=[e[filho]], relating_object=e[mae])
    for nivel, pecas in (("N1", ("W", "WA")), ("Sala", ("M",)), ("N0", ("Ref", "Pend", "F0", "F1")), ("N2", ("C",))):
        run("spatial.assign_container", products=[e[p] for p in pecas], relating_structure=e[nivel])
    run("spatial.reference_structure", products=[e["Ref"]], relating_structure=e["N1"])
    run("feature.add_feature", feature=e["Vao"], element=e["WA"])
    run("feature.add_filling", opening=e["Vao"], element=e["P"])
    # posições por último (as chamadas acima podem relocalizar); N1 girado 90° em z
    def por(n, rel, x=0.0, z=0.0, ponto=None, eixo=None):
        ref = (0.0, 1.0, 0.0) if n == "N1" else (1.0, 0.0, 0.0)
        eixo = eixo or f.createIfcAxis2Placement3D(ponto or f.createIfcCartesianPoint((x * k, 0.0, z * k)),
                                                   f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection(ref))
        e[n].ObjectPlacement = f.createIfcLocalPlacement(rel and e[rel].ObjectPlacement, eixo)
    for n, rel, x, z in (("Site", None, 0, 0), ("Ed", "Site", 0, .5), ("N0", "Ed", 0, 0), ("N1", "Ed", 0, 3), ("N2", "Ed", 0, 6),
                         ("W", "N1", 1, 0), ("WA", None, 2, 3.5), ("Vao", "WA", .5, 0), ("P", "WA", .5, 0), ("Sala", "N1", 0, 0),
                         ("M", None, 3, 3.5), ("Ref", "N0", 0, 0), ("Pend", "N1", 4, 0), ("C", "N2", 0, 0)):
        por(n, rel, float(x), float(z))
    por("F0", None, ponto=e["N1"].ObjectPlacement.RelativePlacement.Location)  # ponto compartilhado com N1
    por("F1", None, eixo=e["WA"].ObjectPlacement.RelativePlacement)  # IfcAxis2Placement3D compartilhado com WA
    e["N0"].Elevation, e["N1"].Elevation, e["N2"].Elevation = 0.0, None, 999.0
    return f


def abrir(f, k, mp):  # sessão, lateral vazio e Historico real; motor proibido de usar as duas funções da API
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    s, lat = SessaoModelo(f), Lateral()
    x = SimpleNamespace(f=f, s=s, lat=lat, h=Historico(s, lat), k=k, g={e.Name: e.GlobalId for e in f.by_type("IfcRoot") if e.Name})
    x.foto = lambda: R.foto(f, lat)
    import ifcopenshell.api.geometry
    import ifcopenshell.api.spatial

    def falha(*a, **kw):
        raise AssertionError("niveis não usa edit_object_placement nem assign_container (spec §2.3)")
    for pac, nome in ((ifcopenshell.api.geometry, "edit_object_placement"), (ifcopenshell.api.spatial, "assign_container")):
        mp.setattr(pac, nome, falha)
        mp.setattr(sys.modules[f"{pac.__name__}.{nome}"], nome, falha)
    return x


@pytest.fixture
def novo(monkeypatch):  # novo(arquivo, k) abre; tudo encerra no fim do caso
    R.exigir()
    abertos = []
    yield lambda f, k=1000: abertos.append(abrir(f, k, monkeypatch)) or abertos[-1]
    for x in abertos:
        x.h.encerrar()


@pytest.fixture(params=[1000, 1], ids=["mm", "m"])
def m(request, novo):
    return novo(montar(request.param), request.param)


def mc(m, nome, cota_m, acima=False):
    return _nv().MudarCota(m.g[nome], cota_m * m.k, acima)


def aplicar(m, *ops):
    return _nv().aplicar(m.s, m.h, list(ops))


def mover(m, desfazer):
    with m.s.escrever() as esc:
        return (m.h.desfazer if desfazer else m.h.refazer)(esc)


def mundo(f):
    import ifcopenshell.util.placement as U
    return {e.GlobalId: U.get_local_placement(e.ObjectPlacement) for e in f.by_type("IfcProduct") if e.ObjectPlacement}


def confere(m, antes, movem, dz_m):  # invariante §2.3 em todo IfcProduct; e critério 7
    import numpy
    depois, gm = mundo(m.f), {m.g[n] for n in movem}
    assert depois.keys() == antes.keys()
    for g, a in antes.items():
        d, nome = depois[g], m.f.by_guid(g).Name
        assert numpy.allclose(d[:3, :3], a[:3, :3], rtol=0, atol=1e-9), f"{nome}: rotação mudou"
        assert numpy.allclose(d[:2, 3], a[:2, 3], rtol=0, atol=1e-6 * m.k), f"{nome}: x, y mudaram"
        esperado = a[2, 3] + (dz_m * m.k if g in gm else 0.0)
        assert abs(d[2, 3] - esperado) <= 1e-6 * m.k, f"{nome}: z {d[2, 3]} esperado {esperado}"
    valido(m.f)


def elevacao_ok(m, *nomes):  # critério 3: Elevation == cota pela posição (§2.1)
    w = mundo(m.f)
    z0 = w[ed][2, 3] if (ed := m.f.by_type("IfcBuilding")[0].GlobalId) in w else 0.0  # edifício sem posição: 0
    for n in nomes:
        nv = m.f.by_guid(m.g[n])
        assert nv.Elevation is not None and abs(nv.Elevation - (w[m.g[n]][2, 3] - z0)) <= 1e-6 * m.k, n


def valido(f):  # critério 7
    import ifcopenshell.validate
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    erros = [x for x in log.statements if x.get("level") != "info"]
    assert not erros, erros[:5]


def igual_sem_passo(m, antes):
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer


def test_ler_niveis_e_dependentes(m):
    N = _nv()
    niveis = N.ler_niveis(m.f)
    assert [(n.guid, n.nome) for n in niveis] == [(m.g[x], x) for x in ("N0", "N1", "N2")]
    assert [n.cota for n in niveis] == pytest.approx([0.0, 3.0 * m.k, 6.0 * m.k], abs=1e-6 * m.k)  # relativa ao edifício
    assert N.dependentes(m.f, m.g["N1"]) == {m.g[n] for n in DEP_N1}  # sem Ref (só referenciada) e sem Pend
    assert N.dependentes(m.f, m.g["N2"]) == {m.g["C"]}
    assert N.dependentes(m.f, m.g["N0"]) == {m.g[n] for n in ("Ref", "Pend", "F0", "F1")}


def test_so_este_invariante_e_pontos_compartilhados(m):  # critérios 1, 2, 3, 7
    antes = mundo(m.f)
    f0, f1, n1, wa = (m.f.by_guid(m.g[n]).ObjectPlacement.RelativePlacement for n in ("F0", "F1", "N1", "WA"))
    p_f0, c_f0, eixo_f1 = f0.Location.id(), f0.Location.Coordinates, f1.id()
    assert aplicar(m, mc(m, "N1", 4.5)) is not None
    confere(m, antes, {"N1", *DEP_N1}, 1.5)
    f0, f1 = (m.f.by_guid(m.g[n]).ObjectPlacement.RelativePlacement for n in ("F0", "F1"))
    assert f0.Location.id() == p_f0 and f0.Location.Coordinates == c_f0, "F0 perdeu o ponto antigo"
    assert f1.id() == eixo_f1 and f1.Location.Coordinates[2] == pytest.approx(3.5 * m.k), "F1 perdeu o eixo antigo"
    n1, wa = (m.f.by_guid(m.g[n]).ObjectPlacement.RelativePlacement for n in ("N1", "WA"))
    assert n1.Location.id() != p_f0 and wa.id() != eixo_f1, "ponto compartilhado editado no lugar"
    elevacao_ok(m, "N1")
    assert [n.cota for n in _nv().ler_niveis(m.f)] == pytest.approx([0.0, 4.5 * m.k, 6.0 * m.k], abs=1e-6 * m.k)


@pytest.mark.parametrize("nova", [2.0, 7.0, 3.5])  # para baixo; para cima passando do N2 antigo; para cima
def test_este_e_os_de_cima(m, nova):  # critérios 1, 3, 4, 7
    antes = mundo(m.f)
    aplicar(m, mc(m, "N1", nova, acima=True))
    confere(m, antes, {"N1", *DEP_N1, "N2", "C"}, nova - 3.0)
    elevacao_ok(m, "N1", "N2")  # N2 tinha Elevation errado


@pytest.mark.parametrize("nova,acima", [(6.0, False), (7.0, False), (0.0, False), (-1.0, False), (0.0, True), (-1.0, True)])
def test_modos_recusam_empate_e_cruzamento(m, nova, acima):  # critério 4
    antes = m.foto()
    with pytest.raises(_nv().NivelInvalido):
        _nv().previa(m.f, [mc(m, "N1", nova, acima)])
    with pytest.raises(_nv().NivelInvalido):
        aplicar(m, mc(m, "N1", nova, acima))
    igual_sem_passo(m, antes)


def test_empate_que_veio_no_arquivo_nao_impede(novo):  # critério 4, último item
    f = montar(1000)
    n2 = f.by_type("IfcBuildingStorey")[2]
    import ifcopenshell.api
    n2b = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="N2b")
    ifcopenshell.api.run("aggregate.assign_object", f, products=[n2b], relating_object=f.by_type("IfcBuilding")[0])
    n2b.ObjectPlacement, n2b.Elevation = f.createIfcLocalPlacement(n2.ObjectPlacement.PlacementRelTo, n2.ObjectPlacement.RelativePlacement), 6000.0
    m = novo(f)
    aplicar(m, mc(m, "N1", 4.0), mc(m, "N0", -1.0))
    assert [n.cota for n in _nv().ler_niveis(m.f)] == pytest.approx([-1000.0, 4000.0, 6000.0, 6000.0])
    valido(m.f)


def test_um_passo_desfazer_refazer(m):  # critério 5
    antes = m.foto()
    r = aplicar(m, mc(m, "N1", 4.0), mc(m, "N0", -1.0))
    assert m.g["N1"] in r.alterados and m.h.rotulo_desfazer == "Editar níveis"
    depois = m.foto()
    assert mover(m, True) is not None and not m.h.pode_desfazer, "o plano deve ser UM passo"
    assert R.diferencas(antes, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == []
    valido(m.f)


def test_falha_no_meio_ou_nada_a_mudar_sem_passo(m):  # critério 5
    antes = m.foto()
    with pytest.raises(_nv().NivelInvalido):  # a 2ª cruza o N1 já movido pela 1ª: tudo aborta
        aplicar(m, mc(m, "N1", 4.0), mc(m, "N0", 5.0))
    igual_sem_passo(m, antes)
    assert aplicar(m) is None
    assert aplicar(m, mc(m, "N1", 3.0)) is None
    igual_sem_passo(m, antes)


@pytest.mark.parametrize("estrago", ["sem_posicao", "inclinado", "dois_edificios"])
def test_recusas_antes_de_mexer(novo, estrago):  # critério 6
    f = montar(1000)
    n1 = next(s for s in f.by_type("IfcBuildingStorey") if s.Name == "N1")
    if estrago == "sem_posicao":  # com Elevation certo e acima=True: qualquer leitura alternativa aceitaria
        n1.ObjectPlacement, n1.Elevation = None, 3000.0
    elif estrago == "inclinado":
        n1.ObjectPlacement.RelativePlacement.Axis = f.createIfcDirection((0.0, 0.6, 0.8))
    else:
        import ifcopenshell.api
        ed2 = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Ed2")
        ifcopenshell.api.run("aggregate.assign_object", f, products=[ed2], relating_object=f.by_type("IfcSite")[0])
    m = novo(f)
    antes = m.foto()
    with pytest.raises(_nv().NivelInvalido):
        aplicar(m, mc(m, "N1", 4.0, acima=True))
    igual_sem_passo(m, antes)


def test_previa_conta_e_nao_muda(m):  # critério 8
    antes, N = m.foto(), _nv()
    assert N.previa(m.f, [mc(m, "N1", 4.0)]).movidos == {m.g["N1"]: len(DEP_N1)}
    assert N.previa(m.f, [mc(m, "N1", 4.0, acima=True)]).movidos == {m.g["N1"]: len(DEP_N1), m.g["N2"]: 1}
    igual_sem_passo(m, antes)


def test_vista_de_planta_do_construir_acompanha(novo):  # critério 1: vista absoluta (vistas_ifc.criar_vista)
    from openbim_app import novo_projeto as NP
    f = NP.construir(NP.ler_modelo(NP.PASTA_MODELOS / "generico.json"), "Casa", "en")
    m = novo(f)
    n1 = next(s for s in f.by_type("IfcBuildingStorey") if s.Name == "Level 1")
    movem = {n1.Name, *(p.Name for r in n1.ContainsElements for p in r.RelatedElements)}
    assert any(f.by_guid(m.g[n]).is_a("IfcAnnotation") for n in movem)
    antes = mundo(f)
    aplicar(m, mc(m, "Level 1", 4.2))
    confere(m, antes, movem, 1.2)
    elevacao_ok(m, "Level 1")
