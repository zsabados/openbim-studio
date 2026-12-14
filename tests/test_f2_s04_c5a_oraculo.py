# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C5a (Opus; só o Opus edita): mover parede e `niveis._mover` com vetor (spec F2-S04 §3.1 "mover", §3.2 R14,
decisões 6, 10 e 11; cartão F2-S04-C5). Casos no modelo `montar` do S03-C1 (N1 girado 90°, edifício em z 0,5 m; W relativa
a N1; WA absoluta com Vao e P relativos a ela; F1 divide o eixo com WA; F0 divide o ponto com N1). Casa, .obim e mutação: c5b.
Hoje falha: `paredes.mover` não existe (AttributeError); `_mover` com vetor: TypeError (soma escalar com tupla).
API fixada:
  paredes.mover(sessao, historico, guids, vetor) -> transacao.Resumo | None
      guids: list ou tuple de GlobalId (str) de IfcWall (IfcWallStandardCase conta como IfcWall); repetido conta uma vez.
          Parede editável ou travada (sem corpo, com vão, com perfil estranho...) move igual (decisões 10 e 11).
      vetor: (dx, dy, dz) em metros, no mundo; 3 números reais finitos (int ou float; bool não), |cada um| <= 1e6 m;
          dz == 0 (spec §3.1: só horizontal na S04). Destino da origem de cada parede fora de |x|, |y| <= 1e6 m: recusa (c5b).
      Um sessao.escrever(espera=0.2) e UMA transação "Mover". Invariante (o de niveis._mover, agora com vetor): cada parede
          pedida e seus dependentes (niveis.dependentes: vãos, preenchimentos, partes agregadas, aninhados) andam `vetor` no
          mundo, sem girar; toda outra peça fica igual no mundo (inclusive a que divide posição, eixo ou ponto com quem move,
          ou que está pendurada na posição de quem move). Elevation de nenhum nível muda. O .obim não muda.
      Lista vazia ou vetor nulo: None, sem passo.
      Recusa: ParedeInvalida (nunca NivelInvalido, AttributeError ou outra exceção crua), arquivo e .obim intactos, sem passo,
          histórico não quebrado, para: guids que não é list/tuple (um str sozinho também), item que não é str, GlobalId
          inexistente (de qualquer formato), peça que não é IfcWall (laje, nível, tipo, vão), lote com 1 item ruim (nada move);
          vetor fora da regra acima (None, str, tamanho != 3, bool, nan, inf, 10**400, |c| > 1e6 m, dz != 0); parede sem
          ObjectPlacement; IfcGridPlacement na cadeia de posição da parede ou de um dependente que move (R14).
  niveis._mover(f, movem, v)  v = (dx, dy, dz) no mundo, na unidade do arquivo (antes: dz escalar). Mesmo invariante. Não
      grava Elevation: quem grava é o chamador do nível (niveis.aplicar, que segue igual para os oráculos do S03).
Não fixado (spec diverge): IfcCurtainWall (R3 diz travada, que move; §4.4 diz só IfcWall). Outro nível em grade: c5b."""
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c1_oraculo import _nv, m, montar, mover, novo, valido  # noqa: F401  (m, novo = fixtures)
from test_f2_s03_c1b_oraculo import _api, _peca
from test_f2_s04_c1_oraculo import _pa

V = (1.5, -2.0, 0.0)  # m


def _resumo():
    from openbim_app.transacao import Resumo
    return Resumo


def niveis_elev(f):
    return {s.GlobalId: s.Elevation for s in f.by_type("IfcBuildingStorey")}


def _w(f):  # posição no mundo de cada IfcProduct; None se não se calcula (grade, posição estragada)
    out = {}
    for e in f.by_type("IfcProduct"):
        try:
            out[e.GlobalId] = U.get_local_placement(e.ObjectPlacement) if e.ObjectPlacement else None
        except Exception:  # noqa: BLE001
            out[e.GlobalId] = None
    return out


def invariante(m, antes, movem, v):  # movem (GlobalIds) anda v (m, mundo), finita; os outros iguais; rotação igual (nan = nan)
    depois = _w(m.f)
    assert depois.keys() == antes.keys()
    for g, a in antes.items():
        d = depois[g]
        if a is None or d is None:
            assert g not in movem and (a is None) == (d is None), g
            continue
        assert numpy.allclose(d[:3, :3], a[:3, :3], rtol=0, atol=1e-9, equal_nan=True), f"{g}: girou"
        if g in movem:
            assert numpy.all(numpy.isfinite(a[:3, 3])) and numpy.allclose(d[:3, 3], a[:3, 3] + numpy.array(v, float) * m.k, rtol=0, atol=1e-6 * m.k), g
        else:
            assert numpy.allclose(d[:3, 3], a[:3, 3], rtol=0, atol=1e-6 * m.k, equal_nan=True), f"{g}: andou"


def confere_v(m, antes, movem, v):
    invariante(m, antes, movem, v)
    valido(m.f)


def passo(m, guids, movem, v=V):  # mover em 1 passo "Mover", invariante, Elevation igual, Ctrl+Z/Ctrl+Y exatos
    antes, foto, el, n = _w(m.f), m.foto(), niveis_elev(m.f), len(m.h._lh)
    r = _pa().mover(m.s, m.h, guids, v)
    assert isinstance(r, _resumo()) and len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == "Mover", "um passo só"
    confere_v(m, antes, movem, v)
    assert niveis_elev(m.f) == el, "mover parede não mexe na Elevation"
    depois = m.foto()
    assert mover(m, True) is not None and R.diferencas(foto, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"
    assert not m.h.quebrado


def recusa(m, guids, v=V):
    foto, n = m.foto(), len(m.h._lh)
    with pytest.raises(_pa().ParedeInvalida):
        _pa().mover(m.s, m.h, guids, v)
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h.quebrado, "recusa mexeu"


ALVOS = {"W_no_nivel_girado": (("W",), {"W"}), "WA_com_vao_e_porta": (("WA",), {"WA", "Vao", "P"}),
         "duas": (("W", "WA"), {"W", "WA", "Vao", "P"}), "repetida": (("WA", "WA"), {"WA", "Vao", "P"}),
         "pendurada_no_N1": (("Pend",), {"Pend"}), "referenciada": (("Ref",), {"Ref"})}


@pytest.mark.parametrize("alvo", list(ALVOS))
def test_invariante_no_modelo_do_s03(m, alvo):
    nomes, movem = ALVOS[alvo]
    f0, f1 = (m.f.by_guid(m.g[n]).ObjectPlacement.RelativePlacement for n in ("F0", "F1"))
    ids = (f0.Location.id(), f0.Location.Coordinates, f1.id(), f1.Location.id(), f1.Location.Coordinates)
    passo(m, [m.g[n] for n in nomes], {m.g[n] for n in movem})
    mover(m, True)
    assert _pa().mover(m.s, m.h, tuple(m.g[n] for n in nomes), V) is not None, "tuple vale como list"
    f0, f1 = (m.f.by_guid(m.g[n]).ObjectPlacement.RelativePlacement for n in ("F0", "F1"))
    assert (f0.Location.id(), f0.Location.Coordinates, f1.id(), f1.Location.id(), f1.Location.Coordinates) == ids, \
        "quem fica perdeu o ponto ou o eixo que dividia"


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
def test_pendurada_parte_e_posicao_dividida(novo, k):
    f = montar(k)
    run = _api(f)
    w = next(p for p in f.by_type("IfcWall") if p.Name == "W")
    wb = _peca(f, "IfcWall", "WB", "N0")  # pendurada na posição de W: fica parada quando só W move
    wb.ObjectPlacement = f.createIfcLocalPlacement(w.ObjectPlacement, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((1.0 * k, 0.0, 0.0))))
    pt = run("root.create_entity", ifc_class="IfcBuildingElementPart", name="Pt")  # parte agregada a W: anda com W
    run("aggregate.assign_object", products=[pt], relating_object=w)
    pt.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((2.0 * k, 1.0 * k, 3.5 * k))))
    a, b = _peca(f, "IfcWall", "A1", "N1"), _peca(f, "IfcWall", "B0", "N0")  # A1 (move) e B0 (fica) com a mesma posição
    a.ObjectPlacement = b.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 3.5 * k))))
    c, d = _peca(f, "IfcWall", "C1", "N1"), _peca(f, "IfcColumn", "D0", "N0")  # C1 (move) e D0 (fica) com o mesmo ponto
    ponto = f.createIfcCartesianPoint((7.0 * k, 1.0 * k, 0.0))
    c.ObjectPlacement, d.ObjectPlacement = (f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(ponto)) for _ in "cd")
    m = novo(f, k)
    g = m.g
    passo(m, [g["W"]], {g["W"], g["Pt"]})
    passo(m, [g["W"], g["WB"]], {g["W"], g["WB"], g["Pt"]})  # cada uma anda v uma vez (não 2v)
    fixo = (b.ObjectPlacement.id(), b.ObjectPlacement.RelativePlacement.id(), b.ObjectPlacement.RelativePlacement.Location.Coordinates,
            d.ObjectPlacement.RelativePlacement.Location.id(), ponto.Coordinates)
    passo(m, [g["A1"], g["C1"]], {g["A1"], g["C1"]})
    assert (b.ObjectPlacement.id(), b.ObjectPlacement.RelativePlacement.id(), b.ObjectPlacement.RelativePlacement.Location.Coordinates,
            d.ObjectPlacement.RelativePlacement.Location.id(), d.ObjectPlacement.RelativePlacement.Location.Coordinates) == fixo, \
        "quem fica trocou ou editou a posição/ponto que dividia"


@pytest.mark.parametrize("v", [(0.7, -1.2, 0.4), (0.0, 0.0, 1.5), (-2.0, 3.0, 0.0)])
def test_niveis_mover_com_vetor(m, v):  # _mover(f, movem, v) na unidade do arquivo; Elevation fica com o chamador
    N = _nv()
    antes, el = _w(m.f), niveis_elev(m.f)
    f0 = m.f.by_guid(m.g["F0"]).ObjectPlacement.RelativePlacement.Location
    p0, c0 = f0.id(), f0.Coordinates
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="teste"):
        N._mover(m.f, [m.g["N1"]], tuple(c * m.k for c in v))
    confere_v(m, antes, {m.g[n] for n in ("N1", "W", "WA", "Vao", "P", "Sala", "M")}, v)
    assert niveis_elev(m.f) == el, "_mover não grava Elevation (spec §3.1: sai para o chamador do nível)"
    f0 = m.f.by_guid(m.g["F0"]).ObjectPlacement.RelativePlacement.Location
    assert (f0.id(), f0.Coordinates) == (p0, c0), "F0 (fica) perdeu o ponto que dividia com N1"


def _grade(f, k):
    eixo = lambda n, p: f.createIfcGridAxis(n, f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint(p)]), True)  # noqa: E731
    g = _peca(f, "IfcGrid", "G", "N0", z=0.0)
    g.UAxes, g.VAxes = [eixo("A", (10.0 * k, 0.0))], [eixo("1", (0.0, 10.0 * k))]
    return f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([g.UAxes[0], g.VAxes[0]], (0.0, 0.0, 0.0)), None)


@pytest.mark.parametrize("onde", ["parede", "pai_da_parede", "nivel_da_parede", "dependente"])
def test_grade_recusada(novo, onde):  # R14: posição em grade não move; ParedeInvalida, nunca NivelInvalido
    f = montar(1000)
    gp, por = _grade(f, 1000), {e.Name: e for e in f.by_type("IfcProduct")}
    if onde == "parede":
        por["WA"].ObjectPlacement = gp
    elif onde == "pai_da_parede":
        por["WA"].ObjectPlacement.PlacementRelTo = gp
    elif onde == "nivel_da_parede":
        por["N1"].ObjectPlacement.PlacementRelTo = gp
    else:
        por["Vao"].ObjectPlacement = gp
    m = novo(f)
    recusa(m, [m.g["W" if onde == "nivel_da_parede" else "WA"]])
    if onde in ("parede", "dependente"):  # a grade é de peça com dono: Ref (N0, fora dela) segue movendo
        passo(m, [m.g["Ref"]], {m.g["Ref"]})
    else:  # posição em grade sem dono na cadeia de peça parada: borda do S03 (respec C4 §6); recusar ou mover, sem crua
        ou_recusa_ou_move(m, [m.g["Ref"]], {m.g["Ref"]})


def ou_recusa_ou_move(m, guids, movem, v=V):
    try:
        foto, n = m.foto(), len(m.h._lh)
        _pa().mover(m.s, m.h, guids, v)
    except _pa().ParedeInvalida:
        assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h.quebrado, "recusa mexeu"
        return
    mover(m, True)
    passo(m, guids, movem, v)


@pytest.mark.parametrize("quem", ["Vao", "P", "N1", "Sala", "M", "Proj", "Ed", "inexistente", "lote_com_vao"])
def test_so_parede(m, quem):  # S04 move só IfcWall (§4.4); outras peças na F2-S09
    import ifcopenshell.guid
    gs = {"inexistente": [ifcopenshell.guid.new()], "lote_com_vao": [m.g["W"], m.g["Vao"]]}.get(quem) or [m.g[quem]]
    recusa(m, gs)


def test_lista_vazia_e_vetor_nulo(m):
    foto = m.foto()
    for gs, v in (([], V), ((), V), ([m.g["W"]], (0.0, 0.0, 0.0)), ([m.g["W"], m.g["WA"]], (0, -0.0, 0))):
        assert _pa().mover(m.s, m.h, gs, v) is None
    assert R.diferencas(foto, m.foto()) == [] and not m.h.pode_desfazer
