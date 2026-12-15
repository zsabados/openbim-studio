# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4g (Opus): 4 defeitos da revisão rodada 4 (Carbon) do C4 (respec C4 rodada 5).
API e fixtures: docstrings de test_f2_s04_c4a a c4f (nada delas muda). Regras desta rodada:
  R1. Parede presa = registro completo + topo_nivel que é um IfcBuildingStorey do arquivo + parede que passa no portão do
      C3 (`ler`). Decidir isso NÃO lê os outros níveis: erro de outro nível ou de outro edifício não é da parede.
      Logo, num IFC válido com 2º IfcBuilding, nível sem ObjectPlacement ou nível inclinado: mudar(topo_preso=False) solta
      a parede presa (1 passo "Editar parede", Depth fica); mudar(True) nela não faz nada; mudar(True) em parede solta é
      ParedeInvalida (portão de níveis de _acima). niveis.previa e niveis.aplicar recusam o plano com NivelInvalido.
  R2. Um dz por parede em cada passo "mover", mesmo dependente de dois níveis movidos (como o conjunto de _mover).
  R3. Portão único de níveis: nível com cadeia toda em IfcLocalPlacement, det 1 e não inclinado (o mesmo de criar e do
      C3) e que nunca levanta. Nível fora disso (singular, IfcGridPlacement no 2º elo, Location 2D) faz previa e aplicar levantarem
      NivelInvalido, sem mudar nada (antes: singular passava em ler_niveis e soltava a parede só no aplicar).
  R4. Posição da parede (Mw @ Ms) que transborda para infinito com coordenadas finitas: parede travada, logo solta.
Invariante geral previa == aplicar por sorteio de planos: c4h.
Hoje falha: R1 mudar devolve None (registro fica); R2 dz em dobro; R3 previa/aplicar não recusam (ou AttributeError);
R4 RuntimeError cru."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c1_oraculo import _pa
from test_f2_s04_c3a_oraculo import corpo, poli, pt, raiz
from test_f2_s04_c4a_oraculo import (  # noqa: F401
    ESQ, NOME, REG, _nv, alt, aplicar, cod, nada, novo, parede, passos, reg, um_passo, valido,
)


def _d(f, *v):
    return f.createIfcDirection(v)


def _andar(m, nome, eixo):  # nível novo no edifício; eixo None = sem ObjectPlacement
    f = m.f
    ed = f.by_type("IfcBuilding")[0]
    pl = eixo and f.createIfcLocalPlacement(ed.ObjectPlacement, f.createIfcAxis2Placement3D(pt(f, 0.0, 0.0, 9.0 * m.k), *eixo))
    st = raiz(f, "IfcBuildingStorey", Name=nome, CompositionType="ELEMENT", ObjectPlacement=pl)
    ed.IsDecomposedBy[0].RelatedObjects = (*ed.IsDecomposedBy[0].RelatedObjects, st)


def estragar(m, qual):  # arquivo editado fora, numa transação à parte
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        if qual == "sem_posicao":
            _andar(m, "Sem posição", None)
        elif qual == "inclinado":
            _andar(m, "Rampa", (_d(f, 0.0, 0.2, 1.0), _d(f, 1.0, 0.0, 0.0)))
        elif qual == "singular":
            _andar(m, "Singular", (_d(f, 0.0, 0.0, 1.0), _d(f, 0.0, 0.0, 1.0)))
        elif qual == "segundo_edificio":
            rel = f.by_type("IfcBuilding")[0].Decomposes[0]
            rel.RelatedObjects = (*rel.RelatedObjects, raiz(f, "IfcBuilding", Name="Anexo", CompositionType="ELEMENT"))
        elif qual.startswith("singular_"):  # nível que já existe fica singular
            n = nivel(f, qual[9:])
            n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(
                pt(f, *n.ObjectPlacement.RelativePlacement.Location.Coordinates), _d(f, 0.0, 0.0, 1.0), _d(f, 0.0, 0.0, 1.0))
        elif qual == "grade_2o_elo":  # como o E3 do c4e
            k = m.k
            ax = [f.createIfcGridAxis(t, poli(f, k, xy), True) for t, xy in (("A", [(0, -9), (0, 9)]), ("1", [(-9, 0), (9, 0)]))]
            raiz(f, "IfcGrid", Name="G", UAxes=[ax[0]], VAxes=[ax[1]])
            nivel(f, "Cobertura").ObjectPlacement.PlacementRelTo = f.createIfcGridPlacement(
                f.createIfcVirtualGridIntersection(ax, [0.0, 0.0, 0.0]), None)
        elif qual == "location_2d":  # get_local_placement levanta ValueError
            rp = nivel(f, "Cobertura").ObjectPlacement.RelativePlacement
            rp.Location = pt(f, *rp.Location.Coordinates[:2])


def recusa_plano(m, plano):  # previa e aplicar recusam com NivelInvalido e nada muda
    N = _nv()
    antes, n = m.foto(), passos(m)
    with pytest.raises(N.NivelInvalido):
        N.previa(m.f, plano, lateral=m.lat)
    with pytest.raises(N.NivelInvalido):
        aplicar(m, *plano)
    nada(m, antes, n)


# --- R1. erro de outro nível ou edifício não solta nem prende a parede ---

@pytest.mark.parametrize("qual", ["sem_posicao", "segundo_edificio", "inclinado", "singular"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_r1_outro_nivel_ruim_nao_e_da_parede(novo, esquema, unidade, qual):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, c = m.k, nivel(m.f, "Cobertura").GlobalId
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    estragar(m, qual)
    if qual == "singular":  # Axis paralelo a RefDirection: IFC inválido (regra do IfcAxis2Placement3D)
        with pytest.raises(AssertionError):
            valido(m.f)
    else:
        valido(m.f)
    assert P.reconhecer_editavel(m.f, g) == ("editavel", None)
    antes, n = m.foto(), passos(m)
    assert P.mudar(m.s, m.h, h, topo_preso=True) is None, "já presa: nada"
    nada(m, antes, n)
    recusa_plano(m, [N.MudarCota(c, 4.0 * k, False)])
    d0, antes = alt(m, g), m.foto()
    assert P.mudar(m.s, m.h, g, topo_preso=False) is not None
    um_passo(m, antes, "Editar parede")
    assert reg(m, g) is None and alt(m, g) == d0 and reg(m, h) == REG(m, "Cobertura")
    antes, n = m.foto(), passos(m)
    with pytest.raises(P.ParedeInvalida):
        P.mudar(m.s, m.h, g, topo_preso=True)
    nada(m, antes, n)


# --- R2. dependente de dois níveis movidos: um dz só ---

def dupla(m, esquema, g):  # g contida no Térreo e aninhada (IFC4) ou preenchendo vão (IFC2X3) de peça da Cobertura
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="vínculo externo"):
        host = raiz(f, "IfcBuildingElementProxy", Name="Hospedeiro")
        raiz(f, "IfcRelContainedInSpatialStructure", RelatedElements=[host], RelatingStructure=nivel(f, "Cobertura"))
        if esquema == "IFC4":
            raiz(f, "IfcRelNests", RelatingObject=host, RelatedObjects=[f.by_guid(g)])
        else:
            op = raiz(f, "IfcOpeningElement", Name="Vão")
            raiz(f, "IfcRelVoidsElement", RelatingBuildingElement=host, RelatedOpeningElement=op)
            raiz(f, "IfcRelFillsElement", RelatingOpeningElement=op, RelatedBuildingElement=f.by_guid(g))


@pytest.mark.parametrize("descer", [False, True])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_r2_dependente_duplo_um_dz(novo, esquema, unidade, descer):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, t = m.k, nivel(m.f, "Térreo").GlobalId
    g = parede(m, preso=True)
    if descer:  # invertida antes: Térreo a 0,5 cm da Cobertura
        aplicar(m, N.MudarCota(t, 2.995 * k, False))
    dupla(m, esquema, g)
    valido(m.f)
    plano = [N.MudarCota(t, (-0.005 if descer else 3.0) * k, True)]  # dz = -3 ou +3 m no Térreo e na Cobertura
    pv = N.previa(m.f, plano, lateral=m.lat)
    antes = m.foto()
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert pv.invertidas == (((g, NOME),) if descer else ()) and pv.soltas == (), f"prévia {pv}"
    assert reg(m, g) == REG(m, "Cobertura", inv=descer)
    if not descer:
        assert alt(m, g) == pytest.approx(3.0 * k) and P.ler(m.f, g).base == pytest.approx(0.0)


# --- R3. portão único de níveis em previa e aplicar ---

@pytest.mark.parametrize("qual", ["singular_Térreo", "singular_Cobertura", "grade_2o_elo", "location_2d"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_r3_nivel_ruim_recusa_o_plano(novo, esquema, unidade, qual):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, t, c = m.k, nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    aplicar(m, N.Inserir(c, True, "Ático", 6.0 * k))
    at = nivel(m.f, "Ático").GlobalId
    g, h = parede(m, "Térreo", preso=True), parede(m, "Cobertura", preso=True)
    estragar(m, qual)
    if qual.startswith("singular"):
        with pytest.raises(AssertionError):
            valido(m.f)
        assert P.reconhecer_editavel(m.f, g if qual.endswith("Térreo") else h).estado == "travada", "portão do C3"
    for plano in ([N.MudarCota(at, 7.0 * k, False)], [N.Apagar(c, t), N.MudarCota(at, 7.0 * k, False)],
                  [N.Apagar(t, c)], [N.Renomear(at, "Topo")]):
        recusa_plano(m, plano)


# --- R4. transbordo finito em Mw @ Ms ---

@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_r4_transbordo_vira_solta(novo, esquema, unidade):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, c = m.k, nivel(m.f, "Cobertura").GlobalId
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="coordenadas enormes"):
        w = m.f.by_guid(g)
        w.ObjectPlacement.RelativePlacement.Location = pt(m.f, 0.0, 0.0, -1e308)
        corpo(w).Position = m.f.createIfcAxis2Placement3D(pt(m.f, 0.0, 0.0, -1e308))
    assert P.reconhecer_editavel(m.f, g).estado == "travada"
    d0, plano = alt(m, g), [N.MudarCota(c, 4.0 * k, False)]
    pv = N.previa(m.f, plano, lateral=m.lat)
    antes = m.foto()
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert pv.soltas == ((g, NOME),) and pv.invertidas == ()
    assert reg(m, g) is None and alt(m, g) == d0 and not m.h.quebrado
    assert reg(m, h) == REG(m, "Cobertura") and alt(m, h) == pytest.approx(4.0 * k)
