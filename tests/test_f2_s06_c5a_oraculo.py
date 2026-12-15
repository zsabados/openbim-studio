# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C5 parte a (mover_pilar e mover_viga; spec F2-S06 §1, §4 R15, §5, §7 T8, §8 C5). Apagar, entradas e rede: c5b.
Hoje falha: `mover_pilar` e `mover_viga` não existem em `openbim_app.estrutura` (AttributeError).
API fixada (metros, mundo):
  mover_pilar(sessao, historico, guids, vetor) -> transacao.Resumo | None    rótulo do passo "Mover"
  mover_viga(sessao, historico, guids, vetor) -> transacao.Resumo | None     rótulo do passo "Mover"
  guids: list ou tuple de GlobalId (str); repetido conta uma vez. mover_pilar só IfcColumn (IfcColumnStandardCase conta);
      mover_viga só IfcBeam (IfcBeamStandardCase conta). Editável ou travada move igual (ficha §8 itens 2 e 5), menos R15.
  vetor: (dx, dy, dz) em m no mundo; 3 reais finitos (int ou float; bool não); |dx|, |dy| <= 1e6; dz == 0.
  Um sessao.escrever(espera=0.2) e UMA transação "Mover"; devolve o Resumo do passo (cada peça pedida em Resumo.alterados).
  Invariante (o de niveis._mover, agora com vetor): cada peça pedida e seus dependentes (niveis.dependentes: vãos, saliências,
      partes) andam `vetor` no mundo, sem girar; toda outra peça fica igual no mundo, inclusive a que dividia posição ou ponto
      com quem move (essa guarda as mesmas entidades) ou que está pendurada na posição de quem move. Nenhum Elevation muda.
      Só ObjectPlacement muda: corpo, eixo, perfil, tipo, material, Pset e relações ficam iguais (viga Convenção A continua A,
      seção girada continua de pé; mover NÃO regrava). Travada continua travada com o mesmo motivo; editável continua
      editável e `ler_*` devolve o Geo de antes com ponto (pilar) ou p1/p2 (viga) + (dx, dy).
  Lista vazia ou vetor nulo (também -0.0): None, sem passo.
  Recusa (EstruturaInvalida; nunca NivelInvalido, HistoricoQuebrado ou exceção crua; arquivo intacto, sem passo, h._quebrado
      falso): R15 da peça (IfcGridPlacement na cadeia da peça ou do nível, Location 2D) e peça sem ObjectPlacement. Entradas: c5b.
Escolhas mínimas (spec não fixa): (1) sem ObjectPlacement recusa (nada a transladar; igual paredes.mover do S04-C5);
  (2) destino além de 1e6 m e vetor nulo com guid ruim não são fixados."""
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import mover as _volta, nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import ESQ, _es, _girar_cobertura, _verts, casa_ok, geop, geov, valido
from test_f2_s06_c2a2_oraculo import TODOS as PILARES
from test_f2_s06_c2a_oraculo import ESQ as ESQ2, montar
from test_f2_s06_c2b2_oraculo import TODOS as VIGAS
from test_f2_s06_c2b_oraculo import montar_viga

V = (1.5, -2.0, 0.0)
MOVE_P = ["R1_retangular", "R1_circular", "R2_standardcase_ret", "R4_partes", "R5_abertura", "R5_projecao", "R6_mapeado",
          "R7_Clipping", "R8_ret_hollow", "R10_incl_02rad", "R13_mps_2", "R14_pl_absoluto", "R14_pl_intermediario", "R14_solto",
          "R16_base_1001"]
MOVE_V = ["R1_retangular", "R2_standardcase", "R5_abertura", "R8_ret_pos_desloc_90", "R10_conv_a", "R10_incl_02rad", "R11_roll_90",
          "R11_roll_45", "R13_mat_simples", "geo_pos_z_offset", "R14_pl_intermediario"]
RECUSA = ["R15_grade_direta", "R15_grade_cadeia", "R15_nivel_grade", "R15_loc_2d", "estranha_sem_placement"]


def _resumo():
    from openbim_app.transacao import Resumo
    return Resumo


def mundo(f):  # posição no mundo de cada IfcProduct (None se não se calcula)
    out = {}
    for e in f.by_type("IfcProduct"):
        try:
            out[e.GlobalId] = U.get_local_placement(e.ObjectPlacement) if e.ObjectPlacement else None
        except Exception:  # noqa: BLE001
            out[e.GlobalId] = None
    return out


def sem_posicao(m, fo):  # foto dos IfcRoot sem o ObjectPlacement dos IfcProduct (índice 5)
    return {g: (c, a[:5] + a[6:]) if m.f.by_guid(g).is_a("IfcProduct") else (c, a) for g, (c, a) in fo["com"].items()}


def invariante(m, antes, movem, v):
    depois = mundo(m.f)
    assert depois.keys() == antes.keys()
    for g, a in antes.items():
        d = depois[g]
        if a is None or d is None:
            assert (a is None) == (d is None), g
            continue
        assert numpy.allclose(d[:3, :3], a[:3, :3], rtol=0, atol=1e-9, equal_nan=True), f"{g}: girou"
        alvo = a[:3, 3] + numpy.array(v, float) * m.k if g in movem else a[:3, 3]
        assert numpy.allclose(d[:3, 3], alvo, rtol=0, atol=1e-6 * m.k, equal_nan=True), f"{g}: {'não andou v' if g in movem else 'andou'}"


def verts(e):
    try:
        return _verts(e)
    except Exception:  # noqa: BLE001  corpo que o create_shape não monta: sem conferência de vértices
        return None


def passo(m, fn, guids, movem, v=V):
    """Mover em 1 passo "Mover" (Resumo, só posição muda, invariante, vértices + v, estado de edição igual, Ctrl+Z/Ctrl+Y exatos)."""
    E, f = _es(), m.f
    rec = {g: (E.reconhecer_editavel_viga if f.by_guid(g).is_a("IfcBeam") else E.reconhecer_editavel_pilar)(f, g) for g in set(guids)}
    geo = {g: (E.ler_viga if f.by_guid(g).is_a("IfcBeam") else E.ler_pilar)(f, g) for g, r in rec.items() if r.estado == "editavel"}
    vs = {g: verts(f.by_guid(g)) for g in set(guids)}
    antes, foto, n = mundo(f), m.foto(), len(m.h._lh)
    r = fn(m.s, m.h, guids, v)
    assert isinstance(r, _resumo()) and len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == "Mover" and not m.h._quebrado, "um passo só"
    assert set(guids) <= set(r.alterados), r
    invariante(m, antes, movem, v)
    assert sem_posicao(m, m.foto()) == sem_posicao(m, foto), "mover mexeu em algo além do ObjectPlacement (corpo, tipo, Elevation...)"
    for g, x in vs.items():
        if x is not None:
            assert numpy.allclose(verts(f.by_guid(g)), x + numpy.array(v, float), rtol=0, atol=1e-6), f"{g}: corpo não andou v (girou ou deitou?)"
    for g, r0 in rec.items():
        assert (E.reconhecer_editavel_viga if f.by_guid(g).is_a("IfcBeam") else E.reconhecer_editavel_pilar)(f, g) == r0, g
    for g, g0 in geo.items():
        g1 = (E.ler_viga if f.by_guid(g).is_a("IfcBeam") else E.ler_pilar)(f, g)
        esp = g0._replace(p1=(g0.p1[0] + v[0], g0.p1[1] + v[1]), p2=(g0.p2[0] + v[0], g0.p2[1] + v[1])) if hasattr(g0, "p1") else \
            g0._replace(ponto=(g0.ponto[0] + v[0], g0.ponto[1] + v[1]))
        for nm, x, y in zip(g0._fields, g1, esp):
            assert (numpy.allclose(x, y, rtol=0, atol=1e-6) if isinstance(y, (float, tuple)) else x == y), (nm, g1, esp)
    depois = m.foto()
    assert _volta(m, True) is not None and R.diferencas(foto, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert _volta(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"
    return r


def recusa(m, fn, guids, v=V):
    E, foto, n = _es(), m.foto(), len(m.h._lh)
    with pytest.raises(E.EstruturaInvalida):
        fn(m.s, m.h, guids, v)
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h._quebrado, "recusa mexeu"


def _deps(f, g):
    from openbim_app import niveis as N
    return {g, *N.dependentes(f, g)}


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mover_basico(novo, esquema, unidade):
    E, k = _es(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    m = novo(f, k)
    a = E.criar_pilar(m.s, m.h, geop(m, "Cobertura", rotacao=0.7), fabrica=("P", "Concreto"))
    b = E.criar_pilar(m.s, m.h, geop(m, "Cobertura", ponto=(5., 5.), forma="circular"), fabrica=("PC", "Concreto"))
    c = E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(-3., 1.)))
    v1 = E.criar_viga(m.s, m.h, geov(m, "Cobertura"), fabrica=("V", "Concreto"))
    v2 = E.criar_viga(m.s, m.h, geov(m, "Térreo", p1=(0., 0.), p2=(0., 4.)))
    passo(m, E.mover_pilar, [a, b, a], {a, b})  # repetido anda uma vez só
    passo(m, E.mover_pilar, (c,), {c}, (2, -1, 0))  # tuple e int valem
    passo(m, E.mover_viga, [v1, v2], {v1, v2}, (-0.3, 0.7, 0.0))
    valido(m.f)
    foto, n = m.foto(), len(m.h._lh)
    for fn, gs, v in ((E.mover_pilar, [], V), (E.mover_viga, (), V), (E.mover_pilar, [a], (0., 0., 0.)), (E.mover_viga, [v1], (0, -0.0, 0))):
        assert fn(m.s, m.h, gs, v) is None, (gs, v)
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h._quebrado


@pytest.mark.parametrize("caso,esquema,unidade", [pytest.param(c, e, u, id=f"{c}-{e}") for c in MOVE_P for e, u in ESQ2
                                                  if PILARES[c][3] in (False, e, u)])
def test_mover_pilar_editavel_e_travado(novo, caso, esquema, unidade):
    m, alvo, _ = montar(novo, caso, esquema, unidade, PILARES)
    passo(m, _es().mover_pilar, [alvo.GlobalId], _deps(m.f, alvo.GlobalId))
    if caso in ("R1_retangular", "R2_standardcase_ret", "R5_abertura", "R13_mps_2", "R14_solto"):
        valido(m.f)


@pytest.mark.parametrize("caso,esquema,unidade", [pytest.param(c, e, u, id=f"{c}-{e}") for c in MOVE_V for e, u in ESQ2
                                                  if VIGAS[c][2] in (False, e, u)])
def test_mover_viga_editavel_e_travada(novo, caso, esquema, unidade):
    m, alvo, _ = montar_viga(novo, caso, esquema, unidade, VIGAS)
    passo(m, _es().mover_viga, [alvo.GlobalId], _deps(m.f, alvo.GlobalId), (0.7, 1.1, 0.0))
    if caso in ("R1_retangular", "R10_conv_a", "R5_abertura", "R13_mat_simples"):
        valido(m.f)


@pytest.mark.parametrize("viga", [False, True], ids=["pilar", "viga"])
@pytest.mark.parametrize("caso", RECUSA)
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_r15_e_sem_posicao_recusam(novo, caso, esquema, unidade, viga):
    E = _es()
    m, alvo, _ = (montar_viga if viga else montar)(novo, caso, esquema, unidade, VIGAS if viga else PILARES)
    fn = E.mover_viga if viga else E.mover_pilar
    outro = (E.criar_viga(m.s, m.h, geov(m, "Térreo")) if viga else E.criar_pilar(m.s, m.h, geop(m, "Térreo")))
    recusa(m, fn, [alvo.GlobalId])
    recusa(m, fn, [outro, alvo.GlobalId])  # lote com 1 ruim: nada anda
    if caso not in ("R15_nivel_grade", "R15_grade_cadeia"):  # grade sem dono na cadeia de quem fica: borda do S03, não fixada
        passo(m, fn, [outro], {outro})


def _clone_pl(f, pl):
    return f.createIfcLocalPlacement(pl.PlacementRelTo, pl.RelativePlacement)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_posicao_dividida_e_pendurada(novo, esquema, unidade):
    E, k = _es(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    m = novo(f, k)
    gp = lambda **kw: E.criar_pilar(m.s, m.h, geop(m, "Cobertura", **kw), fabrica=("P", "Concreto"))  # noqa: E731
    a, b, c, d, e = gp(), gp(ponto=(3., 3.)), gp(ponto=(6., 1.)), gp(ponto=(7., 2.)), gp(ponto=(9., 9.))
    v = E.criar_viga(m.s, m.h, geov(m, "Cobertura"), fabrica=("V", "Concreto"))
    A, B, C, D, Ee, Vg = (f.by_guid(g) for g in (a, b, c, d, e, v))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        velhos = [B.ObjectPlacement, D.ObjectPlacement, Ee.ObjectPlacement, Vg.ObjectPlacement]
        B.ObjectPlacement = A.ObjectPlacement  # a e b: mesma posição
        D.ObjectPlacement = f.createIfcLocalPlacement(C.ObjectPlacement.PlacementRelTo, f.createIfcAxis2Placement3D(
            C.ObjectPlacement.RelativePlacement.Location, D.ObjectPlacement.RelativePlacement.Axis, D.ObjectPlacement.RelativePlacement.RefDirection))
        Ee.ObjectPlacement = f.createIfcLocalPlacement(A.ObjectPlacement, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.5 * k, 0., 0.))))
        Vg.ObjectPlacement = _clone_pl(f, C.ObjectPlacement)
        Vg.ObjectPlacement.RelativePlacement = C.ObjectPlacement.RelativePlacement  # viga divide o eixo com c
        for x in velhos:
            UE.remove_deep2(f, x)
    fixo = lambda: (B.ObjectPlacement.id(), B.ObjectPlacement.RelativePlacement.id(), B.ObjectPlacement.RelativePlacement.Location.Coordinates,  # noqa: E731
                    D.ObjectPlacement.RelativePlacement.Location.id(), D.ObjectPlacement.RelativePlacement.Location.Coordinates,
                    Vg.ObjectPlacement.RelativePlacement.id(), Vg.ObjectPlacement.RelativePlacement.Location.Coordinates)
    f0 = fixo()
    passo(m, E.mover_pilar, [a, c], {a, c})  # b (mesma posição), d (mesmo ponto), e (pendurada em a) e a viga ficam
    assert fixo() == f0, "quem fica trocou ou editou a posição, o eixo ou o ponto que dividia"
    passo(m, E.mover_pilar, [a, b], {a, b})
    passo(m, E.mover_viga, [v], {v}, (0., 2.5, 0.))
    valido(m.f)
