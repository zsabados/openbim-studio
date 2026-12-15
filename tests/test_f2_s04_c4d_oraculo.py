# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4d: 6 defeitos da revisão rodada 2 do C4 (spec F2-S04 §3.1, §3.3, §3.4).
API e fixtures: docstrings de test_f2_s04_c4a_oraculo, c4b e c4c (nada delas muda). Além delas:
  M1. Registro .obim inválido (sem "invertida" ou com "topo_nivel" não-string/não-hashable, ex. ["x"]) = parede solta:
      niveis.previa e niveis.aplicar não dão KeyError/TypeError cru; previa lista em `soltas`, aplicar apaga o registro no
      mesmo passo "Editar níveis" e mantém o Depth (previa == aplicar). Outras paredes recalculam normal.
  M2. Plano sem efeito líquido ([] ou operações que se cancelam voltando ao estado inicial): previa NÃO lista `soltas` nem
      `invertidas`, concordando com aplicar que retorna None sem criar passo nem alterar IFC ou lateral.
  M3. Parede presa cujo ObjectPlacement (direto ou em PlacementRelTo) é IfcGridPlacement: previa e aplicar não dão
      AttributeError cru; vira solta (mesma regra do corpo não simples) em IFC4 mm e IFC2X3 m.
  B4. paredes.criar(..., topo_preso=X) com X não-bool ("nao", 1, 0, None) levanta ParedeInvalida antes da transação, sem
      passo (igual a mudar).
  B5. Limite de 1 cm com regra única em _acima, recalcular_topos, previa, criar e mudar: em mm, 9,9996 mm é invertida em
      todos os caminhos (previa/aplicar marcam invertida e mantêm Depth; criar/mudar recusam) e 10,0 mm exato não é.
  L.  Id "lixo" na coleção "paredes" (decodificar_guid_id recusa) não derruba niveis.previa nem niveis.aplicar: registro
      lixo é ignorado (fica intacto no .obim) e as outras paredes recalculam normal.
Hoje falha: M1 dá KeyError/TypeError; M2 lista soltas/invertidas em plano no-op; M3 dá AttributeError em IfcGridPlacement;
B4 aceita topo_preso não-bool em criar; B5 diverge entre invertida (round(alt/k,6)) e _acima (9,9996 mm); L dá
EstadoProjetoInvalido em previa e aplicar."""
import ifcopenshell.util.element as UE
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c1_oraculo import _pa, geo
from test_f2_s04_c3a_oraculo import raiz
from test_f2_s04_c4a_oraculo import (  # noqa: F401
    ESQ, NOME, REG, _nv, alt, aplicar, cod, nada, novo, parede, passos, reg, um_passo, valido,
)
from test_f2_s04_c4c_oraculo import _plano, _previa_aplicar


# --- M1. registro .obim sem "invertida" ou com topo_nivel não-string/não-hashable ---

@pytest.mark.parametrize("caso", ["sem_invertida", "topo_lista"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_m1_registro_invalido_vira_solta(novo, esquema, unidade, caso):
    N, m = _nv(), novo(esquema, unidade)
    c = nivel(m.f, "Cobertura").GlobalId
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    ruim = {"versao": 1, "topo_nivel": c} if caso == "sem_invertida" else {"versao": 1, "topo_nivel": ["x"], "invertida": False}
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="obim de fora") as t:
        t.lado.alterar("paredes", cod(g), ruim)
    plano = _plano(m, "Cobertura", 3.5)
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    nada(m, antes, n)
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert pv.soltas == ((g, NOME),) and pv.invertidas == (), "registro inválido deve virar solta na prévia"
    assert reg(m, g) is None and alt(m, g) == pytest.approx(3.0 * m.k), "solta: registro sai no mesmo passo, Depth fica"
    assert reg(m, h) == REG(m, "Cobertura") and alt(m, h) == pytest.approx(3.5 * m.k), "outra parede recalcula normal"
    assert not m.h.quebrado
    valido(m.f)


# --- M2. plano sem efeito líquido: previa concorda com aplicar (vazio, sem passo) ---

@pytest.mark.parametrize("plano_tipo", ["vazio", "vai_e_volta"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_m2_plano_sem_efeito_liquido(novo, esquema, unidade, plano_tipo):
    N, m = _nv(), novo(esquema, unidade)
    k = m.k
    t, c = nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    g_solta = parede(m, preso=True)
    g_inv = parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    aplicar(m, N.MudarCota(t, 2.995 * k, False))  # g_inv fica invertida (Cobertura continua em 3,0 m)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="obim de fora") as tr:
        tr.lado.alterar("paredes", cod(g_solta), {"versao": 2})  # viraria solta num plano efetivo
    plano = [] if plano_tipo == "vazio" else [N.MudarCota(c, 4.0 * k, False), N.MudarCota(c, 3.0 * k, False)]
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    assert pv == N.Previa({}, {}, {}, (), ()), f"plano sem efeito não pode listar soltas nem invertidas: {pv}"
    assert aplicar(m, *plano) is None
    nada(m, antes, n)
    assert reg(m, g_solta) == {"versao": 2} and reg(m, g_inv)["invertida"] is True
    assert not m.h.quebrado


# --- M3. parede presa com IfcGridPlacement (direto ou em PlacementRelTo) vira solta ---

def _por_grade(m, g, modo):
    f, k = m.f, m.k
    w = f.by_guid(g)
    ax1 = f.createIfcGridAxis("A", f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint((10.0 * k, 0.0))]), True)
    ax2 = f.createIfcGridAxis("1", f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint((0.0, 10.0 * k))]), True)
    plg = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0))))
    raiz(f, "IfcGrid", Name="G", ObjectPlacement=plg, UAxes=[ax1], VAxes=[ax2])
    gp = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([ax1, ax2], [0.0, 0.0]))
    if modo == "direto":
        ant = w.ObjectPlacement
        w.ObjectPlacement = gp
        UE.remove_deep2(f, ant)
    else:
        raiz(f, "IfcColumn", Name="P1", ObjectPlacement=gp)
        w.ObjectPlacement.PlacementRelTo = gp


@pytest.mark.parametrize("modo", ["direto", "placement_rel_to"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_m3_grid_placement_vira_solta(novo, esquema, unidade, modo):
    N, m = _nv(), novo(esquema, unidade)
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="grade externa"):
        _por_grade(m, g, modo)
    plano = _plano(m, "Cobertura", 3.5)
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    nada(m, antes, n)
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert pv.soltas == ((g, NOME),) and pv.invertidas == (), "parede em grade deve virar solta sem AttributeError"
    assert reg(m, g) is None and alt(m, g) == pytest.approx(3.0 * m.k), "solta: registro sai, Depth fica"
    assert reg(m, h) == REG(m, "Cobertura") and alt(m, h) == pytest.approx(3.5 * m.k)
    assert not m.h.quebrado
    valido(m.f)


# --- B4. paredes.criar(..., topo_preso=X) com X não-bool ---

@pytest.mark.parametrize("valor", ["nao", 1, 0, None])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_b4_criar_topo_preso_nao_bool(novo, esquema, unidade, valor):
    P, m = _pa(), novo(esquema, unidade)
    antes, n = m.foto(), passos(m)
    with pytest.raises(P.ParedeInvalida):
        P.criar(m.s, m.h, geo(m, "Térreo"), topo_preso=valor, fabrica=(NOME, "Alvenaria"))
    nada(m, antes, n)
    assert not m.h.quebrado


# --- B5. limite de 1 cm com regra única em _acima, recalcular_topos, previa, criar, mudar ---

@pytest.mark.parametrize("esquema", ["IFC4", "IFC2X3"])
def test_b5_limite_1cm_consistente(novo, esquema):
    N, P, m = _nv(), _pa(), novo(esquema, "MILLIMETRE")
    c = nivel(m.f, "Cobertura").GlobalId
    g = parede(m, preso=True, base=0.0)
    f_fixa = parede(m, preso=False, base=0.0, p1=(0.0, 0.0), p2=(3.0, 0.0))

    # 9,9996 mm (< 1 cm): invertida em previa e recalcular_topos; recusada em criar e mudar
    plano_inv = [N.MudarCota(c, 9.9996, False)]
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano_inv, lateral=m.lat)
    nada(m, antes, n)
    assert pv.invertidas == ((g, NOME),) and pv.soltas == ()
    aplicar(m, *plano_inv)
    um_passo(m, antes, "Editar níveis")
    assert reg(m, g) == REG(m, "Cobertura", inv=True) and alt(m, g) == pytest.approx(3000.0)

    antes, n = m.foto(), passos(m)
    with pytest.raises(P.ParedeInvalida):
        parede(m, preso=True, base=0.0, p1=(0.0, 1.0), p2=(3.0, 1.0))
    with pytest.raises(P.ParedeInvalida):
        P.mudar(m.s, m.h, f_fixa, topo_preso=True)
    nada(m, antes, n)

    # 10,0 mm exato (= 1 cm): não é invertida em nenhum caminho
    plano_ok = [N.MudarCota(c, 10.0, False)]
    antes, n = m.foto(), passos(m)
    pv2 = N.previa(m.f, plano_ok, lateral=m.lat)
    nada(m, antes, n)
    assert pv2.invertidas == () and pv2.soltas == ()
    aplicar(m, *plano_ok)
    um_passo(m, antes, "Editar níveis")
    assert reg(m, g) == REG(m, "Cobertura", inv=False) and alt(m, g) == pytest.approx(10.0)

    antes = m.foto()
    g2 = parede(m, preso=True, base=0.0, p1=(0.0, 1.0), p2=(3.0, 1.0))
    um_passo(m, antes, "Criar parede")
    assert alt(m, g2) == pytest.approx(10.0) and reg(m, g2) == REG(m, "Cobertura", inv=False)

    antes = m.foto()
    P.mudar(m.s, m.h, f_fixa, topo_preso=True)
    um_passo(m, antes, "Editar parede")
    assert alt(m, f_fixa) == pytest.approx(10.0) and reg(m, f_fixa) == REG(m, "Cobertura", inv=False)
    valido(m.f)

    # 0,01 m exato em metros (ruído de ponto flutuante 3,0 - 2,99) também não é invertida
    mm = novo(esquema, "METRE")
    t_m = nivel(mm.f, "Térreo").GlobalId
    gm = parede(mm, preso=True, base=0.0)
    fm = parede(mm, preso=False, base=0.0, p1=(0.0, 0.0), p2=(3.0, 0.0))
    pvm = _previa_aplicar(mm, [N.MudarCota(t_m, 2.99, False)])
    assert pvm.invertidas == () and pvm.soltas == ()
    assert reg(mm, gm) == REG(mm, "Cobertura", inv=False) and alt(mm, gm) == pytest.approx(0.01)
    P.mudar(mm.s, mm.h, fm, topo_preso=True)
    assert alt(mm, fm) == pytest.approx(0.01)
    valido(mm.f)


# --- L. id "lixo" na coleção "paredes" ignorado em previa e aplicar ---

@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_l_registro_lixo_ignorado_nos_niveis(novo, esquema, unidade):
    N, m = _nv(), novo(esquema, unidade)
    g = parede(m, preso=True)
    h = parede(m, preso=True, base=0.5, p1=(0.0, 0.0), p2=(3.0, 0.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="obim de fora") as t:
        t.lado.criar("paredes", "lixo", {"versao": 1})

    plano = _plano(m, "Cobertura", 3.5)
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    nada(m, antes, n)
    assert pv.invertidas == () and pv.soltas == ()
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert m.lat.obter("paredes", "lixo") == {"versao": 1} and "lixo" in m.lat.ids("paredes"), "registro lixo fica intacto"
    assert reg(m, g) == REG(m, "Cobertura") and alt(m, g) == pytest.approx(3.5 * m.k)
    assert reg(m, h) == REG(m, "Cobertura") and alt(m, h) == pytest.approx(3.0 * m.k)

    pv2 = _previa_aplicar(m, _plano(m, "Cobertura", 0.505))
    assert pv2.invertidas == ((h, NOME),) and pv2.soltas == ()
    assert reg(m, h) == REG(m, "Cobertura", inv=True) and alt(m, g) == pytest.approx(0.505 * m.k)
    assert m.lat.obter("paredes", "lixo") == {"versao": 1}
    assert not m.h.quebrado
    valido(m.f)
