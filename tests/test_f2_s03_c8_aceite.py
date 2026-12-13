# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S03-C8: aceite da fatia Niveis e eixos pelos motores (`niveis`, `eixos`) e pelo fluxo salvar/fechar/reabrir.
As janelas (painel, Eixos, 3D) tem oraculo proprio (C5a, C7a, C7b); aqui so o que o usuario ve no arquivo."""
import ifcopenshell
import ifcopenshell.api as api
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c3_oraculo_a import _abrir_fechando
from test_f2_s03_c1_oraculo import mundo
from test_f2_s03_c2_oraculo import casa, nivel, novo, plantas  # noqa: F401  (novo: fixture)
from test_f2_s03_c4_oraculo import erros, grade, lido

from openbim_app import eixos as E, niveis as N, novo_projeto as NP, vistas_ifc as V


def montar_pecas(f):
    """Projeto novo + pecas: parede relativa e parede absoluta no Terreo, laje na Cobertura, porta (contida na Cobertura)
    que preenche vao da parede relativa do Terreo. Devolve {nome: GlobalId}. Usado tambem para criar o IFC do roteiro do PO."""
    run = lambda uso, **kw: api.run(uso, f, **kw)  # noqa: E731
    ter, cob = nivel(f, "Térreo"), nivel(f, "Cobertura")
    ref = lambda n, x, z: f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(  # noqa: E731
        f.createIfcCartesianPoint((x, 0.0, z))))
    pecas = {}
    for nome, classe, nv, abs_ in (("ParedeRel", "IfcWall", ter, False), ("ParedeAbs", "IfcWall", ter, True),
                                   ("Laje", "IfcSlab", cob, False), ("Porta", "IfcDoor", cob, False)):
        p = pecas[nome] = run("root.create_entity", ifc_class=classe, name=nome)
        run("spatial.assign_container", products=[p], relating_structure=nv)
    pecas["Vao"] = run("root.create_entity", ifc_class="IfcOpeningElement", name="Vao")
    run("feature.add_feature", feature=pecas["Vao"], element=pecas["ParedeRel"])
    run("feature.add_filling", opening=pecas["Vao"], element=pecas["Porta"])
    for nome, pl in (("ParedeRel", ref(ter, 1000.0, 0.0)), ("ParedeAbs", f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint((5000.0, 0.0, 800.0))))), ("Laje", ref(cob, 0.0, 0.0)),
            ("Porta", ref(cob, 1500.0, 0.0)), ("Vao", ref(pecas["ParedeRel"], 0.0, 0.0))):
        pecas[nome].ObjectPlacement = pl
    return {n: p.GlobalId for n, p in pecas.items()}


def _z(f):  # z no mundo de cada peca
    return {g: m[2, 3] for g, m in mundo(f).items()}


def test_01_cota_do_terreo_leva_pecas_e_planta_o_de_cima_fica(novo):
    f = casa()
    g = montar_pecas(f)
    m = novo(f)
    antes, p_ter, p_cob = _z(f), plantas(f, nivel(f, "Térreo")), plantas(f, nivel(f, "Cobertura"))
    o_ter, o_cob = V.ler_vista(f, p_ter[0].GlobalId)["origem"], V.ler_vista(f, p_cob[0].GlobalId)["origem"]
    N.aplicar(m.s, m.h, [N.MudarCota(nivel(f, "Térreo").GlobalId, 100.0, False)])
    depois = _z(f)
    for nome in ("ParedeRel", "ParedeAbs", "Vao", "Porta"):  # porta preenche vao da parede do Terreo: segue a parede (cascata, spec 2.2)
        assert depois[g[nome]] == pytest.approx(antes[g[nome]] + 100), nome
    assert depois[nivel(f, "Térreo").GlobalId] == pytest.approx(antes[nivel(f, "Térreo").GlobalId] + 100)
    assert depois[g["Laje"]] == pytest.approx(antes[g["Laje"]])
    assert depois[nivel(f, "Cobertura").GlobalId] == pytest.approx(antes[nivel(f, "Cobertura").GlobalId])
    assert V.ler_vista(f, p_ter[0].GlobalId)["origem"][2] == pytest.approx(o_ter[2] + 100)
    assert V.ler_vista(f, p_cob[0].GlobalId)["origem"][2] == pytest.approx(o_cob[2])
    assert erros(f) == []


def _cotas(f):
    return [(n.nome, round(n.cota)) for n in N.ler_niveis(f)]


def _confere_niveis(f, esperado):
    assert _cotas(f) == esperado
    for n in f.by_type("IfcBuildingStorey"):
        assert n.Elevation == pytest.approx(next(c for nome, c in esperado if nome == n.Name))
    for nome, c in esperado:  # cada nivel tem uma planta e ela segue a cota do nivel
        (p,) = plantas(f, nivel(f, nome))
        assert V.ler_vista(f, p.GlobalId)["origem"][2] == pytest.approx(c), nome


def test_02_ponta_a_ponta_niveis_eixos_salvar_reabrir_desfazer(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    (tmp_path / "obra").mkdir()
    casa_ifc = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), tmp_path / "obra" / "Casa.ifc", "pt_BR")
    U, Vv = [(c, 4000.0 * i) for i, c in enumerate("ABCD")], [(str(i + 1), 3500.0 * i) for i in range(3)]
    with _abrir_fechando(casa_ifc, perguntar=lambda _m: False, pasta_base=tmp_path / "rec") as pr:
        f = pr.arquivo
        foto = lambda: R.foto(f, pr.lateral)  # noqa: E731
        _confere_niveis(f, [("Térreo", 0), ("Cobertura", 3000)])
        ter = lambda: nivel(f, "Térreo").GlobalId  # noqa: E731
        passos = [
            (lambda: N.aplicar(pr.sessao, pr.historico, [N.Inserir(ter(), True, "Mezanino", 1500.0)]),
             [("Térreo", 0), ("Mezanino", 1500), ("Cobertura", 3000)]),
            (lambda: N.aplicar(pr.sessao, pr.historico, [N.MudarCota(nivel(f, "Cobertura").GlobalId, 3200.0, False)]),
             [("Térreo", 0), ("Mezanino", 1500), ("Cobertura", 3200)]),
            (lambda: N.aplicar(pr.sessao, pr.historico, [N.MudarCota(ter(), 100.0, True)]),
             [("Térreo", 100), ("Mezanino", 1600), ("Cobertura", 3300)]),
            (lambda: E.aplicar_grade(pr.sessao, pr.historico, U, Vv), None),
        ]
        fotos = []
        for acao, esperado in passos:
            fotos.append(foto())
            assert acao() is not None
            if esperado:
                _confere_niveis(f, esperado)
            assert erros(f) == []
        assert lido(E.ler_grade(f)) == ([(n, pytest.approx(p)) for n, p in U], [(n, pytest.approx(p)) for n, p in Vv])
        def passo(desfaz):
            with pr.sessao.escrever() as esc:
                (pr.historico.desfazer if desfaz else pr.historico.refazer)(esc)
        for antes in reversed(fotos):  # Ctrl+Z de cada passo volta o anterior; Ctrl+Y refaz tudo
            passo(True)
            assert foto() == antes
        for _ in fotos:
            passo(False)
        _confere_niveis(f, [("Térreo", 100), ("Mezanino", 1600), ("Cobertura", 3300)])
        assert len(f.by_type("IfcGrid")) == 1
        pr.autosave.gravar_normal()
    with _abrir_fechando(casa_ifc, perguntar=lambda _m: False, pasta_base=tmp_path / "rec") as pr:
        f = pr.arquivo
        _confere_niveis(f, [("Térreo", 100), ("Mezanino", 1600), ("Cobertura", 3300)])
        assert lido(E.ler_grade(f))[0][3] == ("D", pytest.approx(12000.0)) and len(grade(f).VAxes) == 3
        assert erros(f) == []
