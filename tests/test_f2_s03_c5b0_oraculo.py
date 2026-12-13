# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C5b0 (só o autor do oráculo edita): bordas do motor de níveis registradas no LOG de 13/12 (revisões C1/C3).
  1. Apagar que liga a posição de um nível à de um nível apagado no MESMO plano (aqui: ciclo N0 -> N2 -> N0 depois de dois
     Apagar): NivelInvalido em previa e aplicar, ANTES de gravar; nada muda, sem passo. Hoje: RecursionError em aplicar.
  2. Vizinho de Inserir sem ObjectPlacement: NivelInvalido, nada muda (guarda; hoje já recusa via ler_niveis).
  3. Plano misto: MudarCota/Renomear seguidos de Apagar no mesmo plano. Cruzamento, empate e nome repetido IGNORAM os níveis
     que o plano apaga (em qualquer ponto). Aplica em 1 passo, cotas certas, peças do apagado no destino sem sair do lugar.
     Recusa legítima continua: cruzar/empatar com nível que FICA, nome de nível que FICA. Hoje: recusa indevida.
  4. Dois níveis com a MESMA IfcLocalPlacement (N0 e N1) e N2 relativo a ela (revisão Opus do C5b0): igual ao origin/main.
     Apagar de N0 ou N1 com destino N2 ou com destino o outro que divide a posição: NivelInvalido em previa e aplicar, nada
     muda, sem passo. Apagar N2 com destino N0 ou N1: aplica, mundo igual, arquivo limpo. Hoje: [Apagar(N0, N2)] dá
     RecursionError e N0<->N1 é aceito.
  Fora de escopo (achado 2 da revisão): Inserir não ignora os níveis que o plano apaga."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import aplicar, novo  # noqa: F401  (novo: fixture)
from test_f2_s03_c2b_oraculo import _recusa
from test_f2_s03_c3_oraculo import DEP3, _api, _nv, guids, limpo, montar3, mundo, no_lugar, obj, um_passo
from test_f2_s03_c3b_oraculo import _sob


def _com_n3(k=1000):  # montar3 e um quarto nível N3 (cota 9 m) agregado ao edifício
    f = montar3(k)
    run = _api(f)
    n3 = run("root.create_entity", ifc_class="IfcBuildingStorey", name="N3")
    run("aggregate.assign_object", products=[n3], relating_object=obj(f, "Ed"))
    n3.ObjectPlacement = f.createIfcLocalPlacement(obj(f, "Ed").ObjectPlacement, f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint((0.0, 0.0, 9.0 * k)), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection((1.0, 0.0, 0.0))))
    return f


@pytest.mark.parametrize("ordem", [0, 1])
def test_ciclo_por_apagar_anterior(novo, ordem):  # N2 sob N1, N0 sob N3; Apagar N1->N0 põe N2 sob N0; Apagar N3->N2 põe N0 sob N2
    N, f = _nv(), _com_n3()
    _sob(f, "N2", "N1")
    _sob(f, "N0", "N3")
    m, g = novo(f), guids(f)
    ops = [N.Apagar(g["N1"], g["N0"]), N.Apagar(g["N3"], g["N2"])]
    _recusa(m, ops[::-1] if ordem else ops)


def test_vizinho_sem_posicao(novo):
    N, f = _nv(), montar3(1000)
    obj(f, "N2").ObjectPlacement = None
    m, g = novo(f), guids(f)
    _recusa(m, [N.Inserir(g["N2"], True, "X", 9000.0)])


@pytest.mark.parametrize("cota", [1000.0, 3000.0])  # 1000: só vale porque N1 (3000) sai; 3000: assume o lugar do apagado
def test_mudar_cota_e_apagar(novo, cota):
    N, f = _nv(), montar3(1000)
    m, g = novo(f), guids(f)
    sobem = N.dependentes(f, g["N2"]) | {g["N2"]}
    plano, antes, foto = [N.MudarCota(g["N2"], cota, False), N.Apagar(g["N1"], g["N0"])], mundo(f), m.foto()
    assert N.previa(f, plano).transferidos == {g["N1"]: len(DEP3)}
    assert aplicar(m, *plano) is not None
    assert [(n.nome, n.cota) for n in N.ler_niveis(f)] == [("N0", pytest.approx(0.0)), ("N2", pytest.approx(cota))]
    no_lugar(f, antes, {g["N1"]}, 1000, sobem, cota - 6000.0)
    limpo(f)
    um_passo(m, foto)


def test_renomear_e_apagar(novo):  # Cobertura (N2) passa a se chamar como o apagado
    N, f = _nv(), montar3(1000)
    m, g = novo(f), guids(f)
    plano, antes, foto = [N.Renomear(g["N2"], "N1"), N.Apagar(g["N1"], g["N0"])], mundo(f), m.foto()
    assert aplicar(m, *plano) is not None
    assert [n.nome for n in N.ler_niveis(f)] == ["N0", "N1"] and obj(f, "N1").GlobalId == g["N2"]
    no_lugar(f, antes, {g["N1"]}, 1000)
    limpo(f)
    um_passo(m, foto)


@pytest.mark.parametrize("op", ["cruza", "empata", "nome", "proprio"])
def test_recusas_legitimas_continuam(novo, op):
    N, f = _nv(), montar3(1000)
    m, g = novo(f), guids(f)
    primeiro = {"cruza": N.MudarCota(g["N2"], -100.0, False), "empata": N.MudarCota(g["N2"], 0.0, False),
                "nome": N.Renomear(g["N2"], "N0"), "proprio": N.MudarCota(g["N2"], 1000.0, False)}[op]
    _recusa(m, [primeiro, N.Apagar(g["N1"], g["N1"] if op == "proprio" else g["N0"])])


@pytest.mark.parametrize("a,d,recusa", [("N0", "N2", True), ("N1", "N2", True), ("N0", "N1", True), ("N1", "N0", True),
                                        ("N2", "N0", False), ("N2", "N1", False)])
def test_posicao_dividida(novo, a, d, recusa):  # N0 e N1 dividem a IfcLocalPlacement; N2 relativo a ela
    N, f = _nv(), montar3(1000)
    _sob(f, "N2", "N0")
    obj(f, "N1").ObjectPlacement = obj(f, "N0").ObjectPlacement
    m, g = novo(f), guids(f)
    if recusa:
        return _recusa(m, [N.Apagar(g[a], g[d])])
    antes = mundo(f)
    assert aplicar(m, N.Apagar(g[a], g[d])) is not None
    no_lugar(f, antes, {g[a]}, 1000)
    limpo(f)
