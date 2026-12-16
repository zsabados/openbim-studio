# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C6 parte a (Opus; só o Opus edita): registro `estrutura` no .obim, criar/mudar com vínculo e recálculo
pelos níveis (mudar cota, inserir, invertidas, apagar nível). Apagar peça, prévia somada à da parede, ganchos e regra 9: c6b.
Regras: spec F2-S06 §6 e §8; decisões PO S06 #2; S04 §2.4, §3.3, §3.4 (invertida da parede vale para o pilar).
Hoje falha: criar_pilar(topo_preso=True) e criar_viga(vincular_nivel=True) recusam citando C6; ganchos não existem.
API fixada (metros na API; Depth na unidade do arquivo):
  Coleção "estrutura", id = estado_projeto.codificar_guid_id(GlobalId), gravada por t.lado NO MESMO passo da mudança no IFC.
  Pilar preso: {"versao": 1, "classe": "pilar", "topo_nivel": GlobalId, "deslocamento_topo": float, "invertida": bool}.
  Viga ligada: {"versao": 1, "classe": "viga", "ref_nivel": GlobalId, "deslocamento_topo": float, "alinhamento": "topo_centro"}.
  Sem registro = altura fixa (pilar) ou cota livre (viga).
  criar_pilar(..., topo_preso=True): topo = nível IMEDIATAMENTE acima do nível base (por cota), deslocamento_topo 0.0;
      altura = cota(topo) + deslocamento_topo - (cota(base) + base); geo.altura validada mas não usada. Sem nível acima, ou
      altura < 0,01 m: EstruturaInvalida, nada muda.
  criar_viga(..., vincular_nivel=True): ref_nivel = geo.nivel, deslocamento_topo = geo.deslocamento.
  mudar_pilar: topo_preso True/False como paredes.mudar (False apaga o registro e mantém o Depth); altura com topo preso
      recusa; base com topo preso: o topo fica, o Depth segue (escolha deste oráculo). mudar_viga(nivel/deslocamento) numa
      viga ligada reescreve ref_nivel/deslocamento_topo no mesmo passo.
  Recálculo (dentro da transação de niveis.aplicar, 1 passo "Editar níveis"): pilar preso regrava Depth E o Axis (a peça
      segue editável); altura < 0,01 m = invertida (Depth e Axis ficam, "invertida": true; volta a false quando >= 0,01 m);
      topo apagado = vira fixa (registro sai, Depth fica); peça apagada = registro sai. Viga no próprio ref_nivel anda com
      ele (nada a regravar, registro igual); ref apagado com "mover para" = ref_nivel vira o destino e deslocamento_topo =
      z do topo no mundo - cota(destino): a viga fica no mesmo lugar (decisão PO #2). Inserir nível não muda nada."""
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c4a_oraculo import aplicar, cod, nada, novo, passos, um_passo  # noqa: F401
from test_f2_s06_c1a_oraculo import ESQ, _es, _verts, geop, geov, valido

ESQ2 = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")]
PILAR, VIGA = ("Pilar Teste", "Concreto"), ("Viga Teste", "Concreto")


def _nv():
    import openbim_app.niveis as N
    return N


def abrir(novo, esquema, unidade):  # Térreo 0, Cobertura 3, Ático 6 (3 níveis: "imediatamente acima" != "o mais alto")
    m = novo(esquema, unidade)
    aplicar(m, _nv().Inserir(nivel(m.f, "Cobertura").GlobalId, True, "Ático", 6.0 * m.k))
    return m


def gid(m, nome):
    return nivel(m.f, nome).GlobalId


def pil(m, nome="Térreo", preso=True, **kw):
    return _es().criar_pilar(m.s, m.h, geop(m, nome, **kw), topo_preso=preso, fabrica=PILAR)


def vig(m, nome="Cobertura", lig=True, **kw):
    return _es().criar_viga(m.s, m.h, geov(m, nome, **kw), vincular_nivel=lig, fabrica=VIGA)


def reg(m, g):
    return m.lat.obter("estrutura", cod(g))


def REGP(m, topo, desl=0.0, inv=False):
    return {"versao": 1, "classe": "pilar", "topo_nivel": gid(m, topo), "deslocamento_topo": desl, "invertida": inv}


def REGV(m, ref, desl):
    return {"versao": 1, "classe": "viga", "ref_nivel": gid(m, ref), "deslocamento_topo": pytest.approx(desl, abs=1e-9),
            "alinhamento": "topo_centro"}


def corpo(m, g):
    reps = {r.RepresentationIdentifier: r for r in m.f.by_guid(g).Representation.Representations}
    return reps["Body"].Items[0], reps["Axis"].Items[0]


def alt(m, g, h):  # Depth = round(h*k, 6), Axis do mesmo tamanho, pilar editável e ler_pilar coerente
    E, (sol, eixo) = _es(), corpo(m, g)
    assert sol.Depth == pytest.approx(round(h * m.k, 6), abs=1e-6 * m.k), (sol.Depth / m.k, h)
    assert eixo.Points[-1].Coordinates[2] == pytest.approx(sol.Depth, abs=1e-6 * m.k), "Axis não acompanhou o Depth"
    assert E.reconhecer_editavel_pilar(m.f, g).estado == "editavel" and E.ler_pilar(m.f, g).altura == pytest.approx(h, abs=1e-6)


def topo_viga(m, g):  # z do topo da viga no mundo (m)
    return float(_verts(m.f.by_guid(g))[:, 2].max())


def z_nivel(m, nome):
    import ifcopenshell.util.placement as U
    return float(U.get_local_placement(nivel(m.f, nome).ObjectPlacement)[2, 3]) / m.k


def forjar(m, g, **campos):  # registro mexido à mão (só por aqui dá para ter deslocamento_topo no pilar)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="forjar") as t:
        t.lado.alterar("estrutura", cod(g), {**t.lado.obter("estrutura", cod(g)), **campos})


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_criar_com_vinculo(novo, esquema, unidade):
    E, m = _es(), abrir(novo, esquema, unidade)
    antes = m.foto()
    p = pil(m)  # base 0,2 no Térreo; geo.altura 2,81234567 ignorada
    um_passo(m, antes, "Criar pilar")
    alt(m, p, 2.8)
    assert m.lat.ids("estrutura") == [cod(p)] and reg(m, p) == REGP(m, "Cobertura"), "topo = nível imediatamente acima"
    antes = m.foto()
    v = vig(m)
    um_passo(m, antes, "Criar viga")
    assert reg(m, v) == REGV(m, "Cobertura", -0.10)
    assert reg(m, pil(m, preso=False)) is None and reg(m, vig(m, lig=False)) is None, "sem vínculo: sem registro"
    assert len(m.lat.ids("estrutura")) == 2
    valido(m.f)
    antes, n = m.foto(), passos(m)
    for x in (lambda: pil(m, "Ático"), lambda: pil(m, base=2.995)):  # sem nível acima; altura 0,005 m (invertida ao nascer)
        with pytest.raises(E.EstruturaInvalida):
            x()
    nada(m, antes, n)


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_mudar_com_vinculo(novo, esquema, unidade):
    E, m = _es(), abrir(novo, esquema, unidade)
    p, v = pil(m, preso=False), vig(m)
    antes = m.foto()
    E.mudar_pilar(m.s, m.h, p, topo_preso=True)
    um_passo(m, antes, "Editar pilar")
    alt(m, p, 2.8)
    assert reg(m, p) == REGP(m, "Cobertura")
    antes, n = m.foto(), passos(m)
    assert E.mudar_pilar(m.s, m.h, p, topo_preso=True) is None
    with pytest.raises(E.EstruturaInvalida):
        E.mudar_pilar(m.s, m.h, p, altura=2.0)  # altura travada pelo topo preso
    nada(m, antes, n)
    E.mudar_pilar(m.s, m.h, p, base=0.5)
    um_passo(m, antes, "Editar pilar")
    alt(m, p, 2.5)
    assert reg(m, p) == REGP(m, "Cobertura"), "base muda, topo fica preso"
    antes = m.foto()
    E.mudar_pilar(m.s, m.h, p, topo_preso=False)
    um_passo(m, antes, "Editar pilar")
    assert reg(m, p) is None and corpo(m, p)[0].Depth == pytest.approx(2.5 * m.k), "volta a fixa e mantém o Depth"
    antes = m.foto()
    E.mudar_viga(m.s, m.h, v, deslocamento=-0.25)
    um_passo(m, antes, "Editar viga")
    assert reg(m, v) == REGV(m, "Cobertura", -0.25)
    E.mudar_viga(m.s, m.h, v, nivel=gid(m, "Térreo"))
    assert reg(m, v) == REGV(m, "Térreo", -0.25) and topo_viga(m, v) == pytest.approx(z_nivel(m, "Térreo") - 0.25, abs=1e-6)
    valido(m.f)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mudar_cota_e_inserir(novo, esquema, unidade):
    N, m = _nv(), abrir(novo, esquema, unidade)
    k, c, t = m.k, gid(m, "Cobertura"), gid(m, "Térreo")
    p, q, r, v = pil(m), pil(m, preso=False), pil(m, base=0.0, ponto=(5.0, 5.0)), vig(m)
    forjar(m, r, deslocamento_topo=-0.10)
    regs = {g: reg(m, g) for g in (p, r, v)}
    antes = m.foto()
    res = aplicar(m, N.MudarCota(c, 3.5 * k, False))
    um_passo(m, antes, "Editar níveis")
    alt(m, p, 3.3)
    alt(m, r, 3.4)  # topo = cota(topo) + deslocamento_topo
    alt(m, q, 2.81234567)
    assert p in res.alterados and {g: reg(m, g) for g in regs} == regs, "registros iguais"
    assert topo_viga(m, v) == pytest.approx(3.5 + z_nivel(m, "Térreo") - 0.10, abs=1e-6), "a viga anda com o nível, uma vez só"
    assert _es().ler_viga(m.f, v).deslocamento == pytest.approx(-0.10, abs=1e-6)
    aplicar(m, N.MudarCota(t, -1.0 * k, False))  # só a base desce: o pilar estica
    alt(m, p, 4.3)
    alt(m, q, 2.81234567)
    plano = [N.Inserir(t, True, "Mezanino", 1.5 * k)]
    assert N.previa(m.f, plano, lateral=m.lat)[3:] == ((), ())
    aplicar(m, *plano)
    alt(m, p, 4.3)
    alt(m, r, 4.4)
    assert {g: reg(m, g) for g in regs} == regs, "inserir não muda vínculo nem Depth (decisão 18 da S04)"
    valido(m.f)


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_invertida(novo, esquema, unidade):  # S04 §3.4 I1 (topo desce) e I2 (base sobe com base > 0)
    N, m = _nv(), abrir(novo, esquema, unidade)
    k, c, t = m.k, gid(m, "Cobertura"), gid(m, "Térreo")
    p = pil(m)
    nome = m.f.by_guid(p).Name
    for plano, volta in (([N.MudarCota(c, 0.205 * k, False)], N.MudarCota(c, 3.0 * k, False)),
                         ([N.MudarCota(t, 2.795 * k, False)], N.MudarCota(t, 0.0, False))):
        antes, n = m.foto(), passos(m)
        assert N.previa(m.f, plano, lateral=m.lat).invertidas == ((p, nome),)
        nada(m, antes, n)
        aplicar(m, *plano)
        um_passo(m, antes, "Editar níveis")
        alt(m, p, 2.8)  # Depth e Axis de antes
        assert reg(m, p) == REGP(m, "Cobertura", inv=True)
        aplicar(m, volta)
        alt(m, p, 2.8)
        assert reg(m, p) == REGP(m, "Cobertura"), "volta a false quando a altura fica >= 0,01 m"
    aplicar(m, N.MudarCota(c, 0.215 * k, False))  # 0,015 m: não é invertida
    alt(m, p, 0.015)
    assert reg(m, p) == REGP(m, "Cobertura")
    valido(m.f)


@pytest.mark.parametrize("modo", ["apagar junto", "mover para"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_apagar_nivel(novo, esquema, unidade, modo):  # §6 item 2
    N, E, m = _nv(), _es(), abrir(novo, esquema, unidade)
    k, c, t = m.k, gid(m, "Cobertura"), gid(m, "Térreo")
    a, b, v = pil(m, "Cobertura"), pil(m), vig(m)  # a: base no Cobertura, topo Ático; b: topo Cobertura; v: ref Cobertura
    xv = _verts(m.f.by_guid(v))
    plano = [N.Apagar(c, t if modo == "mover para" else None)]
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    assert pv.soltas == ((b, m.f.by_guid(b).Name),) and pv.invertidas == (), "N pilares desvinculados"
    nada(m, antes, n)
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert reg(m, b) is None
    alt(m, b, 2.8)  # vira fixa com o Depth de antes
    if modo == "apagar junto":
        assert m.lat.ids("estrutura") == [] and not m.f.by_type("IfcBeam") and len(m.f.by_type("IfcColumn")) == 1
    else:
        ga, gv = E.ler_pilar(m.f, a), E.ler_viga(m.f, v)
        assert (ga.nivel, ga.base) == (t, pytest.approx(3.2, abs=1e-6)) and reg(m, a) == REGP(m, "Ático"), "base = diferença"
        alt(m, a, 2.8)
        assert numpy.allclose(_verts(m.f.by_guid(v)), xv, atol=1e-6), "viga fica no mesmo lugar no mundo (decisão PO #2)"
        assert (gv.nivel, gv.deslocamento) == (t, pytest.approx(2.9, abs=1e-6)) and reg(m, v) == REGV(m, "Térreo", 2.9)
        aplicar(m, N.MudarCota(gid(m, "Ático"), 7.0 * k, False))
        alt(m, a, 3.8)  # topo continua preso
        aplicar(m, N.MudarCota(t, -0.5 * k, False))
        alt(m, a, 4.3)
        assert topo_viga(m, v) == pytest.approx(z_nivel(m, "Térreo") + 2.9, abs=1e-6) and reg(m, v) == REGV(m, "Térreo", 2.9)
    valido(m.f)
