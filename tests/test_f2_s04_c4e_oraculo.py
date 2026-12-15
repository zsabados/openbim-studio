# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4e (Opus): 6 defeitos da revisão rodada 3 (Carbon) do C4 (spec F2-S04 §2.4, §3.1, §3.3, §3.4; respec C4).
API e fixtures: docstrings de test_f2_s04_c4a a c4d (nada delas muda). Regra única desta rodada (respec C4):
  Parede presa = registro completo (c4d) com topo_nivel que existe E parede que passa no portão do C3 (paredes.ler /
  reconhecer_editavel = "editavel"). Fora disso é SOLTA: previa lista em `soltas`, aplicar apaga o registro no mesmo passo
  e não mexe no Depth (previa == aplicar). Nenhuma exceção crua (ValueError, RuntimeError, AttributeError, TypeError,
  EstadoProjetoInvalido) sai de previa, aplicar, criar, mudar ou edicao.apagar por arquivo ou .obim editado fora.
  Base da parede = a de `ler` (cota do nível base + ler.base) em criar, mudar, recalcular_topos e previa.
  E1. Posição da parede ou da extrusão com Location 2D ou eixos singulares/nulos: solta (era ValueError/RuntimeError).
  E2. mudar(topo_preso=True) em parede solta com registro inválido ou órfão: prende (1 passo "Editar parede", registro
      trocado, Depth recalculado). mudar(topo_preso=False) nela: já está fixa, nada (sem passo).
  E3. Outro nível com IfcGridPlacement na cadeia: criar/mudar(topo_preso=True) = ParedeInvalida, nada muda.
  E4. Parede presa que ficou não vertical (extrusão para baixo, z local deitado): solta, Depth fica.
  E5. GlobalId de fora fora do padrão base64 IFC (22 caracteres com "-"): edicao.apagar apaga normal; mudar(True) =
      ParedeInvalida; mudar(False/None) = nada. Registro de outra parede fica.
  E6. Micro-inclinação aceita pelo C3 (5e-4 rad) com perfil fora da origem: Inserir + Renomear não mudam o Depth; o topo
      recalculado bate com a cota no mundo pela conta de `ler`.
Hoje falha: E1 ValueError/RuntimeError; E2 mudar devolve None; E3 AttributeError; E4 Depth sobrescrito e soltas vazio;
E5 EstadoProjetoInvalido; E6 Depth muda em Inserir + Renomear."""
import math

import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c1_oraculo import _pa, rep
from test_f2_s04_c3a_oraculo import _estranha, corpo, poli, pt, raiz
from test_f2_s04_c4a_oraculo import (  # noqa: F401
    ESQ, NOME, REG, _nv, alt, aplicar, cod, nada, novo, parede, passos, reg, um_passo, valido,
)
from test_f2_s04_c4c_oraculo import _plano, _previa_aplicar


def _pos(m, w, qual):  # Position da extrusão estragada
    f, k = m.f, m.k
    d = f.createIfcDirection
    if qual == "pos_2d":
        corpo(w).Position = f.createIfcAxis2Placement3D(pt(f, 0.0, 0.0))
    else:
        corpo(w).Position = f.createIfcAxis2Placement3D(pt(f, 0.0, 0.0, 0.5 * k), d((0.0, 0.0, 1.0)), d((0.0, 0.0, 1.0)))


ESTRAGOS = {q: (lambda m, w, q=q: _estranha(m, w, m.k, q)) for q in (
    "location_2d", "singular", "refdir_nula", "z_local_y_mundo", "extrusao_para_baixo")}
ESTRAGOS.update({q: (lambda m, w, q=q: _pos(m, w, q)) for q in ("pos_2d", "pos_singular")})


# --- E1 / E4. posição 2D, singular ou não vertical: solta na prévia e no aplicar ---

@pytest.mark.parametrize("qual", list(ESTRAGOS))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_e1_e4_posicao_estragada_vira_solta(novo, esquema, unidade, qual):
    m = novo(esquema, unidade)
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    d0 = alt(m, g)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        ESTRAGOS[qual](m, m.f.by_guid(g))
    pv = _previa_aplicar(m, _plano(m, "Cobertura", 4.0))
    assert pv.soltas == ((g, NOME),) and pv.invertidas == (), f"{qual}: prévia não listou a solta: {pv}"
    assert reg(m, g) is None and alt(m, g) == d0, "solta: registro sai no mesmo passo, Depth fica"
    assert reg(m, h) == REG(m, "Cobertura") and alt(m, h) == pytest.approx(4.0 * m.k), "outra parede recalcula normal"
    assert not m.h.quebrado


# --- E2. mudar(topo_preso=...) em parede solta com registro inválido ou órfão ---

RUINS = {"sem_topo": {"versao": 2}, "sem_invertida": "c", "topo_lista": {"versao": 1, "topo_nivel": ["x"], "invertida": False},
         "topo_orfao": {"versao": 1, "topo_nivel": "0" * 22, "invertida": False}}


@pytest.mark.parametrize("ruim", list(RUINS))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_e2_mudar_parede_com_registro_invalido(novo, esquema, unidade, ruim):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    c = nivel(m.f, "Cobertura").GlobalId
    g = parede(m, altura=1.5)
    r = RUINS[ruim] if ruim != "sem_invertida" else {"versao": 1, "topo_nivel": c}
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="obim de fora") as t:
        t.lado.criar("paredes", cod(g), r)
    antes, n = m.foto(), passos(m)
    assert P.mudar(m.s, m.h, g, topo_preso=False) is None, "solta já é fixa: nada"
    nada(m, antes, n)
    assert P.mudar(m.s, m.h, g, topo_preso=True) is not None, "solta com registro ruim tem de prender"
    um_passo(m, antes, "Editar parede")
    assert reg(m, g) == REG(m, "Cobertura") and alt(m, g) == pytest.approx(3.0 * m.k)
    pv = _previa_aplicar(m, [N.MudarCota(c, 3.5 * m.k, False)])
    assert pv.soltas == () and pv.invertidas == () and alt(m, g) == pytest.approx(3.5 * m.k)
    valido(m.f)


# --- E3. outro nível com IfcGridPlacement na cadeia ---

@pytest.mark.parametrize("op", ["criar", "mudar"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_e3_outro_nivel_na_grade(novo, esquema, unidade, op):
    P, m = _pa(), novo(esquema, unidade)
    k, g = m.k, parede(m)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="grade de fora"):
        ax = [m.f.createIfcGridAxis(t, poli(m.f, k, xy), True) for t, xy in (("A", [(0, -9), (0, 9)]), ("1", [(-9, 0), (9, 0)]))]
        raiz(m.f, "IfcGrid", Name="G", UAxes=[ax[0]], VAxes=[ax[1]])
        nivel(m.f, "Cobertura").ObjectPlacement.PlacementRelTo = m.f.createIfcGridPlacement(
            m.f.createIfcVirtualGridIntersection(ax, [0.0, 0.0, 0.0]), None)
    antes, n = m.foto(), passos(m)
    with pytest.raises(P.ParedeInvalida):
        if op == "criar":
            parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
        else:
            P.mudar(m.s, m.h, g, topo_preso=True)
    nada(m, antes, n)
    assert not m.h.quebrado


# --- E5. GlobalId de fora fora do padrão base64 IFC ---

@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_e5_globalid_fora_do_padrao(novo, esquema, unidade):
    from openbim_app import edicao as E
    P, m = _pa(), novo(esquema, unidade)
    g, x = parede(m, preso=True), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    gx, gs = "012345678901234567890-", "ABCDEFGHIJKLMNOPQRSTU-"
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="ids de fora"):
        m.f.by_guid(x).GlobalId = gx
        raiz(m.f, "IfcSlab", Name="Laje de fora").GlobalId = gs
    antes, n = m.foto(), passos(m)
    for v in (None, False):
        assert P.mudar(m.s, m.h, gx, topo_preso=v) is None
    with pytest.raises(P.ParedeInvalida):
        P.mudar(m.s, m.h, gx, topo_preso=True)
    nada(m, antes, n)
    r = E.apagar(m.s, m.h, [gs])
    um_passo(m, antes, m.h.rotulo_desfazer)
    assert r.contagem_por_classe == {"IfcSlab": 1} and reg(m, g) == REG(m, "Cobertura")
    antes = m.foto()
    E.apagar(m.s, m.h, [gx])
    um_passo(m, antes, "Apagar 1 parede")
    assert m.lat.ids("paredes") == [cod(g)] and not m.h.quebrado


# --- E6. micro-inclinação aceita pelo C3: a mesma base de ler em todo lugar ---

@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_e6_micro_inclinacao_mesma_base(novo, esquema, unidade):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, c, t = m.k, nivel(m.f, "Cobertura").GlobalId, nivel(m.f, "Térreo").GlobalId
    g = parede(m, altura=1.0)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="importada"):
        w = m.f.by_guid(g)
        w.Representation.Representations = tuple(r for r in w.Representation.Representations if r.RepresentationIdentifier != "Axis")
        for r in list(w.HasAssociations) + [r for r in m.f.by_type("IfcRelDefinesByType") if w in r.RelatedObjects]:
            m.f.remove(r)
        corpo(w).SweptArea.OuterCurve = poli(m.f, k, [(0.3, 1.0), (5.3, 1.0), (5.3, 1.15), (0.3, 1.15), (0.3, 1.0)])
        a = 5e-4
        w.ObjectPlacement.RelativePlacement = m.f.createIfcAxis2Placement3D(
            pt(m.f, 0, 0, 0), m.f.createIfcDirection((0.0, math.sin(a), math.cos(a))), m.f.createIfcDirection((1.0, 0.0, 0.0)))
    assert P.reconhecer_editavel(m.f, g) == ("editavel", None)
    P.mudar(m.s, m.h, g, topo_preso=True)
    lr, d0 = P.ler(m.f, g), alt(m, g)
    assert lr.base + lr.altura == pytest.approx(3.0, abs=1e-6), "mudar: topo pela base de ler"
    pv = _previa_aplicar(m, [N.Inserir(t, True, "Meio", 1.5 * k), N.Renomear(c, "Telhado")])
    assert pv.invertidas == () and pv.soltas == ()
    assert alt(m, g) == d0, "Inserir + Renomear não mudam o Depth (decisão 18)"
    pv = _previa_aplicar(m, [N.MudarCota(c, 4.0 * k, False)])
    lr = P.ler(m.f, g)
    assert pv.soltas == () and lr.base + lr.altura == pytest.approx(4.0, abs=1e-6), "recalcular: topo pela base de ler"
    assert rep(m.f.by_guid(g), "Body").Items[0].Depth == pytest.approx(lr.altura * k)
