# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4c (Opus; só o Opus edita): 4 defeitos da revisão Opus do código do C4 (spec F2-S04 §3.1, §3.3, §3.4).
API e fixtures: docstrings de test_f2_s04_c4a_oraculo e test_f2_s04_c4b_oraculo (nada delas muda). Além delas:
  1. Base da parede no mundo = z de (Mw @ Ms) (ObjectPlacement composto com o Position da extrusão) menos o z do edifício,
     a mesma conta de paredes.ler (base + cota do nível base). Vale em todo lugar que mede a altura do topo preso:
     criar, mudar, recalcular_topos, previa (invertidas e soltas). Parede importada editável pode ter Position com z != 0.
  2. Solta = a parede existe, mas não acompanha mais o nível: além do topo apagado pelo plano (c4a), corpo que deixou de
     ser uma extrusão simples (2 sólidos, sem Body) ou registro sem "topo_nivel" válido. previa lista em `soltas`; aplicar
     apaga o registro no mesmo passo "Editar níveis" e não mexe no IFC dela (Depth fica). previa == aplicar; nenhuma
     exceção crua (TypeError, KeyError). Parede que não existe mais segue como no c4a (previa não lista; registro sai).
  3. edicao.apagar decodifica só os ids das peças efetivamente apagadas: registro inválido na coleção "paredes" (id que o
     Lateral aceita e decodificar_guid_id recusa, ex. "lixo") não derruba o Apagar de outra peça e fica intacto.
  4. Registro sem "topo_nivel" (ex. {"versao": 2}) = registro inválido sem topo: vira solta (regra 2), sem KeyError.
Fora deste oráculo (anotado ao PO): id "lixo" na coleção também derruba previa/aplicar com EstadoProjetoInvalido.
Hoje falha: recalcular_topos e previa medem a base só pelo ObjectPlacement (topo errado e invertida trocada); previa dá
TypeError com corpo não simples e o ignora quando a base não move; apagar decodifica todos os ids (EstadoProjetoInvalido);
registro sem topo_nivel dá KeyError em previa e aplicar."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c1_oraculo import _pa, rep
from test_f2_s04_c4a_oraculo import ESQ, NOME, REG, _nv, alt, aplicar, cod, novo, parede, reg, um_passo  # noqa: F401

PZ = [0.5, -0.5]


def _cota(m, nome):  # m
    return next(n.cota for n in _nv().ler_niveis(m.f) if n.guid == nivel(m.f, nome).GlobalId) / m.k


def importada(m, pz):  # parede com topo preso, base 0,5 m; extrusão com Position z = pz e posição pz abaixo (mesmo lugar no mundo)
    P, k = _pa(), m.k
    g = parede(m, base=0.5, altura=1.0)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="importa"):
        w = m.f.by_guid(g)
        rep(w, "Body").Items[0].Position = m.f.createIfcAxis2Placement3D(m.f.createIfcCartesianPoint((0.0, 0.0, pz * k)))
        x, y, z = w.ObjectPlacement.RelativePlacement.Location.Coordinates
        w.ObjectPlacement.RelativePlacement.Location = m.f.createIfcCartesianPoint((x, y, z - pz * k))
    assert P.reconhecer_editavel(m.f, g).estado == "editavel" and P.ler(m.f, g).base == pytest.approx(0.5)
    P.mudar(m.s, m.h, g, topo_preso=True)
    assert alt(m, g) == pytest.approx(2.5 * k) and reg(m, g) == REG(m, "Cobertura")
    return g


def _plano(m, quem, cota):
    N = _nv()
    return [N.MudarCota(nivel(m.f, quem).GlobalId, cota * m.k, False)]


def _previa_aplicar(m, plano):  # prévia antes; depois aplica em 1 passo
    N = _nv()
    pv = N.previa(m.f, plano, lateral=m.lat)
    antes = m.foto()
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    return pv


# --- 1. base pela mesma conta de ler (Mw @ Ms) ---

@pytest.mark.parametrize("pz", PZ)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_position_z_topo_sobe(novo, esquema, unidade, pz):
    P, m = _pa(), novo(esquema, unidade)
    g = importada(m, pz)
    pv = _previa_aplicar(m, _plano(m, "Cobertura", 4.0))
    assert pv.invertidas == () and pv.soltas == ()
    lr = P.ler(m.f, g)
    assert lr.base + lr.altura == pytest.approx(4.0, abs=1e-6), "topo no mundo não bate com a Cobertura"
    assert alt(m, g) == pytest.approx(3.5 * m.k) and reg(m, g) == REG(m, "Cobertura")


@pytest.mark.parametrize("pz", PZ)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_position_z_base_move(novo, esquema, unidade, pz):
    P, m = _pa(), novo(esquema, unidade)
    g = importada(m, pz)
    pv = _previa_aplicar(m, _plano(m, "Térreo", 1.0))  # só este: a parede vai junto (base no mundo 1,5 m)
    assert pv.invertidas == () and pv.soltas == ()
    lr = P.ler(m.f, g)
    assert lr.base == pytest.approx(0.5) and alt(m, g) == pytest.approx(1.5 * m.k), "altura = 3 - (1 + 0,5)"
    assert _cota(m, "Térreo") + lr.base + lr.altura == pytest.approx(_cota(m, "Cobertura"), abs=1e-6)


# (pz, cota nova da Cobertura em m, invertida?, Depth depois em m): a base real é 0,5 m nos dois
INV = [(0.5, 0.505, True, 2.5), (-0.5, 0.995, False, 0.495)]


@pytest.mark.parametrize("pz,cota,inv,depth", INV)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_position_z_invertida(novo, esquema, unidade, pz, cota, inv, depth):
    m = novo(esquema, unidade)
    g = importada(m, pz)
    pv = _previa_aplicar(m, _plano(m, "Cobertura", cota))
    assert pv.invertidas == (((g, NOME),) if inv else ()), "prévia mediu a base errada"
    assert pv.soltas == ()
    assert reg(m, g)["invertida"] is inv and alt(m, g) == pytest.approx(depth * m.k)


# --- 2. corpo que não é extrusão simples: solta na prévia e no aplicar ---

def _dois_solidos(m, w):
    b, ex = rep(w, "Body"), rep(w, "Body").Items[0]
    pos = m.f.createIfcAxis2Placement3D(m.f.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    b.Items = (ex, m.f.createIfcExtrudedAreaSolid(ex.SweptArea, pos, ex.ExtrudedDirection, ex.Depth))


def _sem_body(m, w):
    w.Representation.Representations = tuple(r for r in w.Representation.Representations if r.RepresentationIdentifier != "Body")


@pytest.mark.parametrize("quem,cota", [("Térreo", -1.0), ("Cobertura", 3.5)])
@pytest.mark.parametrize("troca", [_dois_solidos, _sem_body], ids=["dois_solidos", "sem_body"])
def test_corpo_nao_simples_vira_solta(novo, troca, quem, cota):
    m = novo()
    g = parede(m, preso=True)
    ex = rep(m.f.by_guid(g), "Body").Items[0]
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        troca(m, m.f.by_guid(g))
    pv = _previa_aplicar(m, _plano(m, quem, cota))
    assert pv.soltas == ((g, NOME),) and pv.invertidas == (), "prévia != aplicar"
    assert reg(m, g) is None and ex.Depth == pytest.approx(3.0 * m.k) and not m.h.quebrado


# --- 3. registro lixo na coleção não derruba o Apagar ---

def test_apagar_com_registro_lixo(novo):
    from openbim_app import edicao as E
    m = novo()
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="obim de fora") as t:
        t.lado.criar("paredes", "lixo", {"versao": 1})
    antes = m.foto()
    E.apagar(m.s, m.h, [h])
    um_passo(m, antes, m.h.rotulo_desfazer)
    assert reg(m, h) is None and reg(m, g) == REG(m, "Cobertura"), "o registro da apagada sai; o da outra fica"
    assert m.lat.obter("paredes", "lixo") == {"versao": 1} and sorted(m.lat.ids("paredes")) == sorted([cod(g), "lixo"])
    assert not m.h.quebrado


# --- 4. registro sem topo_nivel = solta, sem KeyError ---

@pytest.mark.parametrize("ruim", [{"versao": 2}, {"versao": 1, "invertida": False}])
def test_registro_sem_topo_nivel(novo, ruim):
    m = novo()
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="obim de fora") as t:
        t.lado.alterar("paredes", cod(g), ruim)
    pv = _previa_aplicar(m, _plano(m, "Cobertura", 3.5))
    assert pv.soltas == ((g, NOME),) and pv.invertidas == ()
    assert reg(m, g) is None and alt(m, g) == pytest.approx(3.0 * m.k), "solta: registro sai, Depth fica"
    assert reg(m, h) == REG(m, "Cobertura") and alt(m, h) == pytest.approx(3.5 * m.k) and not m.h.quebrado
