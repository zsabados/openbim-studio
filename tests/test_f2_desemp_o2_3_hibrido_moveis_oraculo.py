# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP O2-3: hibrido moveis/loucas + reuso malha 3D na 1a planta."""
import time
import threading

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid
import numpy as np
import pytest

import s06_t07_aux as S7
from obim_geometria import planta_cache, visibilidade
from openbim_app import edicao as ED, esquadrias as ES, paredes as PA, vistas_ifc as VI
from openbim_app.desenho import auxiliar
from openbim_app.desenho.planta import gerar_planta
from openbim_app.planta2d import completo, leve, ligacao
from openbim_app.planta2d.vista import calcular_hachuras
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_desemp_mover_oraculo_b import (
    _andar_movel,
    _apagar,
    _mover,
    _resumir,
    assentar,
    do_zero,
    na_tela,
)
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, abrir, erros, janela7, ligar_cena  # noqa: F401


@pytest.fixture(autouse=True)
def _hibrido_ligado_padrao(monkeypatch):
    """Testa comportamento padrao de producao (sem OBIM_HIBRIDO_MOVEIS=0 do conftest)."""
    monkeypatch.delenv("OBIM_HIBRIDO_MOVEIS", raising=False)


def _malha_caixa(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float):
    v = np.array(
        [
            [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
            [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
        ],
        dtype=np.float64,
    )
    t = np.array(
        [
            [0, 2, 1], [0, 3, 2],
            [4, 5, 6], [4, 6, 7],
            [0, 1, 5], [0, 5, 4],
            [1, 2, 6], [1, 6, 5],
            [2, 3, 7], [2, 7, 6],
            [3, 0, 4], [3, 4, 7],
        ],
        dtype=np.int64,
    )
    return v, t


# ---------------------------------------------------------------------------
# Bloco 1: Classificacao IFC4 + IFC2x3 e env var OBIM_HIBRIDO_MOVEIS
# ---------------------------------------------------------------------------
def test_01_classificacao_hibrida_ifc4_e_ifc2x3():
    assert ligacao.CLASSES_HIBRIDO_MOVEIS == frozenset({
        "IfcFurnishingElement",
        "IfcFurniture",
        "IfcSystemFurnitureElement",
        "IfcSanitaryTerminal",
        "IfcFlowTerminal",
        "IfcBuildingElementProxy",
        "IfcLightFixture",
    })
    assert ligacao.eh_hibrido_movel(None) is False

    # IFC4
    f4, (pav4, _) = S7.estrutura("IFC4")
    furn = S7.caixa(f4, "IfcFurniture", "Mesa", 0, 0, 0, 1, 1, 0.7)
    sysf = S7.caixa(f4, "IfcSystemFurnitureElement", "Estacao", 2, 0, 0, 1, 1, 0.7)
    san4 = S7.caixa(f4, "IfcSanitaryTerminal", "Vaso", 4, 0, 0, 0.5, 0.5, 0.4)
    flow_puro = S7.caixa(f4, "IfcFlowTerminal", "Tomada", 6, 0, 0, 0.1, 0.1, 0.1)
    light = S7.caixa(f4, "IfcLightFixture", "Lum", 7, 0, 0, 0.2, 0.2, 0.1)
    wall = S7.caixa(f4, "IfcWall", "W", 8, 0, 0, 2, 0.2, 2.8)
    door = S7.caixa(f4, "IfcDoor", "D", 9, 0, 0, 0.8, 0.2, 2.1)
    win = S7.caixa(f4, "IfcWindow", "J", 10, 0, 0, 1.0, 0.2, 1.0)
    S7.conter(f4, pav4, furn, sysf, san4, flow_puro, light, wall, door, win)

    assert ligacao.eh_hibrido_movel(furn) is True
    assert ligacao.eh_hibrido_movel(sysf) is True
    assert ligacao.eh_hibrido_movel(san4) is True
    assert ligacao.eh_hibrido_movel(flow_puro) is True
    assert ligacao.eh_hibrido_movel(light) is True
    assert ligacao.eh_hibrido_movel(wall) is False
    assert ligacao.eh_hibrido_movel(door) is False
    assert ligacao.eh_hibrido_movel(win) is False

    # HasOpenings rejeita
    furn_ab = S7.caixa(f4, "IfcFurniture", "ArmarioVao", 12, 0, 0, 1, 1, 2)
    op = S7.caixa(f4, "IfcOpeningElement", "Op", 12, 0, 0, 0.5, 0.5, 1)
    f4.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=furn_ab, RelatedOpeningElement=op)
    assert ligacao.eh_hibrido_movel(furn_ab) is False

    # Pai agregado com IfcElement em IsDecomposedBy rejeita
    furn_pai = S7.elemento(f4, "IfcFurniture", "Conjunto")
    filho = S7.caixa(f4, "IfcBuildingElementProxy", "Parte", 14, 0, 0, 0.5, 0.5, 0.5)
    S7.agregar(f4, furn_pai, filho)
    assert ligacao.eh_hibrido_movel(furn_pai) is False

    # IFC2x3: IfcFurnishingElement + IfcFlowTerminal com IfcSanitaryTerminalType
    f2, (pav2, _) = S7.estrutura("IFC2X3")
    fe2 = S7.caixa(f2, "IfcFurnishingElement", "Cadeira", 0, 0, 0, 0.5, 0.5, 0.8)
    san2 = S7.caixa(f2, "IfcFlowTerminal", "Bacia2x3", 2, 0, 0, 0.5, 0.5, 0.4)
    tp_san = S7.elemento(f2, "IfcSanitaryTerminalType", "BaciaTipo", PredefinedType="TOILETPAN")
    f2.create_entity("IfcRelDefinesByType", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[san2], RelatingType=tp_san, **S7.kw(f2))
    flow2 = S7.caixa(f2, "IfcFlowTerminal", "Ponto2x3", 4, 0, 0, 0.1, 0.1, 0.1)
    tp_light = S7.elemento(f2, "IfcLightFixtureType", "LumTipo", PredefinedType="POINTSOURCE")
    f2.create_entity("IfcRelDefinesByType", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[flow2], RelatingType=tp_light, **S7.kw(f2))
    S7.conter(f2, pav2, fe2, san2, flow2)

    assert ligacao.eh_hibrido_movel(fe2) is True
    assert ligacao.eh_hibrido_movel(san2) is True
    assert ligacao.eh_hibrido_movel(flow2) is True


# ---------------------------------------------------------------------------
# Bloco 2: Helper puro desenhar_peca_malha e filtro excluir_guids em gerar_planta
# ---------------------------------------------------------------------------
def test_02_desenhar_peca_malha_e_excluir_guids():
    # Malha invalida -> None
    assert planta_cache.desenhar_peca_malha(None, None, 1.2) is None
    assert planta_cache.desenhar_peca_malha(np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64), 1.2) is None

    # Acima do corte -> ((), ())
    v_top, t_top = _malha_caixa(0, 0, 2.0, 1, 1, 2.5)
    assert planta_cache.desenhar_peca_malha(v_top, t_top, 1.2) == ((), ())

    # Abaixo do corte -> ((), vista) igual a linhas_visiveis
    v_bx, t_bx = _malha_caixa(0, 0, 0.0, 1, 0.5, 0.7)
    corte_bx, vista_bx = planta_cache.desenhar_peca_malha(v_bx, t_bx, 1.2)
    assert corte_bx == ()
    ref_vista = visibilidade.linhas_visiveis(v_bx, t_bx)
    assert len(vista_bx) == len(ref_vista) and len(vista_bx) > 0

    # Cruzando corte -> anel fechado + vista recortada (encolher=5e-4)
    v_cr, t_cr = _malha_caixa(0, 0, 0.0, 2.0, 1.0, 2.0)
    corte_cr, vista_cr = planta_cache.desenhar_peca_malha(v_cr, t_cr, 1.2)
    assert len(corte_cr) == 1
    anel = corte_cr[0]
    assert np.allclose(anel[0], anel[-1])
    assert abs(abs(planta_cache._area_estavel(anel[:-1])) - 2.0) < 1e-6
    assert all(isinstance(p, np.ndarray) and p.ndim == 2 and p.shape[1] == 2 for p in vista_cr)

    # Vertices em todos os 5 planos candidatos -> None (secao_aberta)
    zs = [1.2 + d for d in (0.0, *planta_cache._DELTAS_PLANO)]
    v_bloq = np.vstack([_malha_caixa(0, 0, 0, 1, 1, 2)[0], [[0.5, 0.5, z] for z in zs]])
    assert planta_cache.desenhar_peca_malha(v_bloq, t_cr, 1.2) is None

    # excluir_guids em gerar_planta exclui moveis sem alterar paredes
    f, (pav, _) = S7.estrutura("IFC4")
    w = S7.caixa(f, "IfcWall", "W", 0, 0, 0, 4, 0.2, 2.8)
    m = S7.caixa(f, "IfcFurniture", "M", 1, 2, 0, 1, 0.6, 0.7)
    S7.conter(f, pav, w, m)
    gid = VI.criar_vista(f, "P", "PLANTA", origem=(0, 0, 1.2))
    S7.conter(f, pav, f.by_guid(gid))

    p_sem = gerar_planta(f, gid, excluir_guids=[m.GlobalId], sem_projecao=True, por_peca=True)
    grupos_sem = completo.ler(p_sem.svg).grupos
    assert w.GlobalId in grupos_sem and m.GlobalId not in grupos_sem


# ---------------------------------------------------------------------------
# Fixture hibrida real (paredes + porta + moveis livre/encostado/alto + louca)
# ---------------------------------------------------------------------------
@pytest.fixture
def casa_hibrida(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.falhas = []
    t.w.gerente_planta().falhou.connect(lambda _c, m: t.falhas.append(m))
    t.calculadas = []
    t.pedidos_ger = []
    orig_exec = auxiliar.executar
    orig_pedir = t.w.gerente_planta().pedir

    def executar(prep, **k):
        ped = prep.pedido
        if ped.get("op") != "desenho":
            return orig_exec(prep, **k)
        guid = dict(ped.get("elementos") or ())
        if "so_ids" not in ped:
            t.calculadas += guid.values()
            return orig_exec(prep, **k)
        r = orig_exec(prep, **k)
        t.calculadas += [g for i, g in guid.items() if i in set(r["enviados"]) or g in r["svg"]]
        return r

    def espiar_pedir(*a, **kw):
        t.pedidos_ger.append(dict(kw))
        return orig_pedir(*a, **kw)

    monkeypatch.setattr(auxiliar, "executar", executar)
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", espiar_pedir)
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    def parede(p1, p2):
        g = PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], p1, p2, 0.0, 2.8, 0.15, "eixo", None),
                     fabrica=("Parede 15 cm", "Bloco cerâmico"), juntar=True)
        t.w._parede_criada(g)
        return g

    def bruto(fn):
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="bruto"):
            r = fn(esc.arquivo)
        t.fazer(None)
        return r

    t.parede, t.bruto = parede, bruto
    t.A = parede((0.0, 0.0), (4.0, 0.0))
    t.B = parede((4.0, 0.0), (4.0, 3.0))
    t.D = parede((0.0, 10.0), (5.0, 10.0))
    t.P = ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", t.D, 2.0, 0.80, 2.10, None, True, True, None),
                   fabrica=("Porta 80", "Madeira"))
    t.fazer(None)
    t.X = parede((10.0, 0.0), (14.0, 4.0))
    t.N = parede((30.0, 0.0), (33.0, 0.0))

    def moveis(f):
        k = PA._k(f)
        m_enc = S7.caixa(f, "IfcFurniture", "MesaEncostada", 12.0 * k, 1.4 * k, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        m_liv = S7.caixa(f, "IfcFurniture", "MesaLivre", 20.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        m_alto = S7.caixa(f, "IfcFurniture", "ArmarioAlto", 8.0 * k, 20.0 * k, 0.0, 0.8 * k, 0.6 * k, 2.0 * k)
        san = S7.caixa(f, "IfcSanitaryTerminal", "Vaso", 25.0 * k, 0.0, 0.0, 0.5 * k, 0.4 * k, 0.4 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), m_enc, m_liv, m_alto, san)
        return m_enc.GlobalId, m_liv.GlobalId, m_alto.GlobalId, san.GlobalId

    t.M_enc, t.M_liv, t.M_alto, t.San = bruto(moveis)
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t)
    assentar(t)
    t.calculadas.clear()
    t.pedidos_ger.clear()
    yield t
    assert erros == []


# ---------------------------------------------------------------------------
# Bloco 2b: Paridade arquitetonica OCCT + presenca total de moveis/loucas
# ---------------------------------------------------------------------------
def test_03_paridade_arquitetonica_e_presenca_total_moveis(casa_hibrida):
    t = casa_hibrida
    tela = na_tela(t)
    zero = do_zero(t)
    moveis_g = {t.M_enc, t.M_liv, t.M_alto, t.San}

    # Todos moveis e loucas presentes (inclusive o encostado na parede X!)
    assert moveis_g <= set(tela)
    assert moveis_g <= t.lig._hibrido_guids
    assert tela[t.M_enc][2]  # vista presente
    assert tela[t.M_alto][1]  # corte presente (armario 2.0 m cruza 1.2 m)

    # Elementos arquitetonicos tem paridade exata com OCCT
    arq_zero = {g: v for g, v in zero.items() if g not in moveis_g}
    arq_tela = {g: v for g, v in tela.items() if g not in moveis_g}
    assert arq_tela == arq_zero


# ---------------------------------------------------------------------------
# Bloco 3: Mover / criar / apagar movel < 0,1s, 0 OCCT + LRU hit
# ---------------------------------------------------------------------------
def test_04_mover_criar_apagar_movel_zero_occt_e_lru(casa_hibrida):
    t = casa_hibrida
    lig = t.lig

    # Mover 1 movel: 0 chamadas ao gerente / OCCT, sem espera de 800ms
    caixa_antes = lig.widget._completo[t.M_liv].caixa
    t0 = time.perf_counter()
    _andar_movel(t, t.M_liv, 1.5, 0.5)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert not lig._timer.isActive()
    dt = time.perf_counter() - t0
    assert t.pedidos_ger == [] and t.calculadas == []
    assert dt < 1.0  # muito abaixo da espera de 800ms + OCCT
    caixa_depois = lig.widget._completo[t.M_liv].caixa
    assert np.allclose(caixa_depois, (caixa_antes[0] + 1.5, caixa_antes[1] + 0.5, caixa_antes[2] + 1.5, caixa_antes[3] + 0.5), atol=1e-4)

    # Criar 1 louca: 0 OCCT, aparece em _completo
    def criar_pia(f):
        k = PA._k(f)
        p = S7.caixa(f, "IfcSanitaryTerminal", "PiaNova", 27.0 * k, 0.0, 0.0, 0.6 * k, 0.5 * k, 0.85 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), p)
        return p.GlobalId

    pia = t.bruto(criar_pia)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert not lig._timer.isActive()
    assert t.pedidos_ger == [] and t.calculadas == []
    assert pia in lig.widget._completo

    # Apagar 1 movel: 0 OCCT, sai de _completo
    _apagar(t, [t.San])
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert not lig._timer.isActive()
    assert t.pedidos_ger == [] and t.calculadas == []
    assert t.San not in lig.widget._completo

    # LRU hit ao reabrir aba: 0 OCCT, mantem moveis e paredes
    idx = t.w.abas.indice_da_vista(lig.gid)
    assert t.w.fechar_aba(idx)
    lig2 = t.lig = abrir(t)
    assert t.pedidos_ger == [] and t.calculadas == []
    assert not lig2.simplificada()
    assert pia in lig2.widget._completo and t.M_liv in lig2.widget._completo
    assert np.allclose(lig2.widget._completo[t.M_liv].caixa, caixa_depois, atol=1e-4)


# ---------------------------------------------------------------------------
# Bloco 4: Mover parede no parcial mantendo moveis intactos
# ---------------------------------------------------------------------------
def test_05_mover_parede_parcial_mantem_moveis(casa_hibrida):
    t = casa_hibrida
    lig = t.lig
    antes_m = lig.widget._completo[t.M_liv]
    _mover(t, [t.N], (0.5, 0.0, 0.0))
    assentar(t)

    assert len(t.pedidos_ger) == 1
    assert set(t.pedidos_ger[0]["so_guids"]) == {t.N}
    assert {t.M_enc, t.M_liv, t.M_alto, t.San} <= set(t.pedidos_ger[0]["excluir_guids"])
    assert t.M_liv not in t.calculadas and t.A not in t.calculadas
    assert lig.widget._completo[t.M_liv] is antes_m
    assert set(na_tela(t)) >= {t.A, t.B, t.D, t.X, t.N, t.M_enc, t.M_liv, t.M_alto, t.San}


# ---------------------------------------------------------------------------
# Bloco 5: Fallback _cena is None, OBIM_HIBRIDO_MOVEIS="0" e peca fallback == None
# ---------------------------------------------------------------------------
def test_06_fallback_sem_cena_desligado_e_peca_none(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    t.pr = pr = t.w.projeto
    t.falhas = []
    t.w.gerente_planta().falhou.connect(lambda _c, m: t.falhas.append(m))
    pedidos_ger = []
    orig_pedir = t.w.gerente_planta().pedir

    def espiar_pedir(*a, **kw):
        pedidos_ger.append(dict(kw))
        return orig_pedir(*a, **kw)

    monkeypatch.setattr(t.w.gerente_planta(), "pedir", espiar_pedir)
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="m"):
        k = PA._k(esc.arquivo)
        m = S7.caixa(esc.arquivo, "IfcFurniture", "Mesa", 10.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        S7.conter(esc.arquivo, esc.arquivo.by_guid(t.niveis["Térreo"]), m)
        m_gid = m.GlobalId
    t.fazer(None)

    # Sem cena -> 100% OCCT (sem excluir_guids)
    t.v._cena = None
    lig = t.lig = abrir(t)
    assentar(t)
    assert pedidos_ger and "excluir_guids" not in pedidos_ger[-1]
    assert m_gid in lig.widget._completo
    t.w.fechar_aba(t.w.abas.indice_da_vista(lig.gid))
    t.w._cache_completo.clear()

    # Com cena e OBIM_HIBRIDO_MOVEIS="0" -> 100% OCCT (sem excluir_guids)
    ligar_cena(t, monkeypatch)
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="m2"):
        k = PA._k(esc.arquivo)
        m2 = S7.caixa(esc.arquivo, "IfcFurniture", "Mesa2", 12.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        S7.conter(esc.arquivo, esc.arquivo.by_guid(t.niveis["Térreo"]), m2)
        m2_gid = m2.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)
    monkeypatch.setenv("OBIM_HIBRIDO_MOVEIS", "0")
    pedidos_ger.clear()
    lig_off = t.lig = abrir(t)
    assentar(t)
    assert pedidos_ger and "excluir_guids" not in pedidos_ger[-1]
    assert lig_off._hibrido_guids == set()
    t.w.fechar_aba(t.w.abas.indice_da_vista(lig_off.gid))
    t.w._cache_completo.clear()
    monkeypatch.delenv("OBIM_HIBRIDO_MOVEIS", raising=False)

    # Com cena, mas peca retorna None em desenhar_peca_malha -> fallback so_guids=[m2_gid] no OCCT
    orig_dpm = planta_cache.desenhar_peca_malha
    monkeypatch.setattr(planta_cache, "desenhar_peca_malha", lambda v, tr, z: None if len(v) and v[:, 0].min() > 1.0 else orig_dpm(v, tr, z))
    pedidos_ger.clear()
    lig2 = t.lig = abrir(t)
    assentar(t)
    monkeypatch.setattr(planta_cache, "desenhar_peca_malha", orig_dpm)
    assert any(p.get("so_guids") == [m2_gid] for p in pedidos_ger), f"esperava fallback so_guids={[m2_gid]}: {pedidos_ger}"
    assert m2_gid in lig2.widget._completo
    assert m2_gid not in lig2._hibrido_guids
    assert erros == []


# ---------------------------------------------------------------------------
# Bloco 6: Mudanca de z_c recalcula moveis hibridos
# ---------------------------------------------------------------------------
def test_07_mudanca_z_c_recalcula_hibrido(casa_hibrida):
    t = casa_hibrida
    lig = t.lig
    # Antes (z_c = 1.2): MesaLivre (altura 0.7 m) esta abaixo do corte (so vista, sem corte)
    assert lig.widget._completo[t.M_liv].corte == ()
    assert len(lig.widget._completo[t.M_liv].vista) > 0

    # Muda CutHeight para 0.4 m: agora MesaLivre cruza o corte!
    def mudar_cut(f):
        import ifcopenshell.util.element as U
        anot = f.by_guid(lig.gid)
        d = U.get_pset(anot, "OBIM_View")
        p = f.by_id(d["id"]) if d else ifcopenshell.api.run("pset.add_pset", f, product=anot, name="OBIM_View")
        ifcopenshell.api.run("pset.edit_pset", f, pset=p, properties={"CutHeight": 0.4})
    t.bruto(mudar_cut)
    assentar(t)

    g_liv = lig.widget._completo[t.M_liv]
    assert len(g_liv.corte) == 1
    assert np.isclose(lig._base_de_agora()[1], 0.4 - DESL[2], atol=1e-6)


# ---------------------------------------------------------------------------
# Bloco 7: Lacunas T3 (corridas LRU, nao-ressurreicao, bordas malha, fallbacks, despromocao)
# ---------------------------------------------------------------------------
def test_08_corrida_occt_antes_do_hibrido_nao_envenena_lru(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="m"):
        k = PA._k(esc.arquivo)
        m = S7.caixa(esc.arquivo, "IfcFurniture", "Mesa", 10.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        S7.conter(esc.arquivo, esc.arquivo.by_guid(t.niveis["Térreo"]), m)
        m_gid = m.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    # Atrasa apenas o worker hibrido em thread separada para OCCT terminar ANTES dele
    liberar = threading.Event()
    orig_submeter = ligacao.LigacaoPlanta._submeter

    def submeter_esp(self, fn, depois=None, sempre=False, fila=None):
        if getattr(depois, "__name__", "") == "_aplicar_hibrido":
            def rodar_em_paralelo():
                liberar.wait(timeout=5.0)
                res = fn()
                if res is not None:
                    with self._tr:
                        self._postados += 1
                    self._volta.emit((depois, res))
            threading.Thread(target=rodar_em_paralelo, daemon=True).start()
            return
        return orig_submeter(self, fn, depois=depois, sempre=sempre, fila=fila)

    monkeypatch.setattr(ligacao.LigacaoPlanta, "_submeter", submeter_esp)
    lig = abrir(t)
    # Espera OCCT concluir enquanto hibrido ainda esta em voo
    assert _aguardar(lambda: lig._completo is not None and lig._chave is None and lig._hibrido_em_voo > 0, 15.0)
    assert t.w._cache_completo == {}, "LRU nao pode gravar enquanto _hibrido_em_voo > 0"
    liberar.set()
    assert _aguardar(lambda: lig._hibrido_em_voo == 0 and m_gid in lig.widget._completo, 15.0)
    assert len(t.w._cache_completo) == 1

    # Reabrir aba deve restaurar o movel do LRU sem chamar OCCT
    pedidos = []
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: pedidos.append(k))
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(lig.gid))
    lig2 = abrir(t)
    assert pedidos == []
    assert m_gid in lig2.widget._completo
    assert erros == []


def test_09_apagar_com_worker_em_voo_nao_ressuscita_e_desfazer_refazer(casa_hibrida, monkeypatch):
    t = casa_hibrida
    lig = t.lig
    entrou = threading.Event()
    liberar = threading.Event()
    orig_dpm = planta_cache.desenhar_peca_malha

    def dpm_travado(v, tr, z):
        entrou.set()
        liberar.wait(timeout=5.0)
        return orig_dpm(v, tr, z)

    monkeypatch.setattr(planta_cache, "desenhar_peca_malha", dpm_travado)
    _andar_movel(t, t.M_liv, 0.5, 0.0)
    assert _aguardar(entrou.is_set, 5.0)

    # Apaga o movel enquanto o worker hibrido ainda esta em voo
    _apagar(t, [t.M_liv])
    liberar.set()
    monkeypatch.setattr(planta_cache, "desenhar_peca_malha", orig_dpm)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert t.M_liv not in lig._hibrido and t.M_liv not in lig._hibrido_guids
    assert t.M_liv not in lig.widget._completo

    # Desfazer e refazer: movel volta e some corretamente sem OCCT
    t.pedidos_ger.clear()
    t.w.desfazer_global()
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert t.M_liv in lig.widget._completo and t.pedidos_ger == []
    t.w.desfazer_global(True)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert t.M_liv not in lig.widget._completo and t.pedidos_ger == []


def test_10_bordas_desenhar_peca_malha(monkeypatch):
    assert planta_cache.desenhar_peca_malha(*_malha_caixa(0, 0, 0, 1, 1, 2), float("nan")) is None
    assert planta_cache.desenhar_peca_malha(*_malha_caixa(0, 0, 0, 1, 1, 2), "x") is None

    # 2 aneis sobrepostos/separados (duas torres na mesma malha) + furo
    v1, t1 = _malha_caixa(0.0, 0.0, 0.0, 2.0, 2.0, 2.0)
    v2, t2 = _malha_caixa(0.5, 0.5, 0.0, 1.5, 1.5, 2.0)
    v3, t3 = _malha_caixa(5.0, 0.0, 0.0, 6.0, 1.0, 2.0)
    v_comb = np.vstack([v1, v2, v3])
    t_comb = np.vstack([t1, t2 + len(v1), t3 + len(v1) + len(v2)])
    res = planta_cache.desenhar_peca_malha(v_comb, t_comb, 1.2)
    assert res is not None and len(res[0]) >= 2

    # Borda zmax == z_c + 1e-5 (cruza) vs zmax == z_c + 1e-12 (vista)
    v_cruz, t_cruz = _malha_caixa(0.0, 0.0, 0.0, 1.0, 1.0, 1.2 + 1e-5)
    c_cruz, _ = planta_cache.desenhar_peca_malha(v_cruz, t_cruz, 1.2)
    assert len(c_cruz) == 1

    v_bx, t_bx = _malha_caixa(0.0, 0.0, 0.0, 1.0, 1.0, 1.2 + 1e-12)
    c_bx, vis_bx = planta_cache.desenhar_peca_malha(v_bx, t_bx, 1.2)
    assert c_bx == () and len(vis_bx) > 0

    # Anel quase-colinear nao gera corte invalido
    v_col = np.array([[0, 0, 0], [1, 0, 0], [1, 1e-14, 0], [0, 0, 2], [1, 0, 2], [1, 1e-14, 2]], float)
    t_col = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4], [2, 0, 3], [2, 3, 5]], np.int64)
    res_col = planta_cache.desenhar_peca_malha(v_col, t_col, 1.0)
    assert res_col is not None and res_col[0] == ()

    # Excecao no corte/recorte cai em None (fallback seguro)
    monkeypatch.setattr(planta_cache.corte_plano, "cortar_malha_no_plano", lambda *_a: (_ for _ in ()).throw(RuntimeError("boom")))
    assert planta_cache.desenhar_peca_malha(v_cruz, t_cruz, 1.2) is None


def test_11_fallback_tris_acima_teto_geometria_none_e_erro(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.falhas = []
    t.w.gerente_planta().falhou.connect(lambda _c, m: t.falhas.append(m))
    pedidos_ger = []
    orig_pedir = t.w.gerente_planta().pedir
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: (pedidos_ger.append(dict(k)), orig_pedir(*a, **k))[1])
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="ms"):
        k = PA._k(esc.arquivo)
        m1 = S7.caixa(esc.arquivo, "IfcFurniture", "M_None", 10.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        m2 = S7.caixa(esc.arquivo, "IfcFurniture", "M_Err", 12.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        m3 = S7.caixa(esc.arquivo, "IfcFurniture", "M_Max", 14.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        S7.conter(esc.arquivo, esc.arquivo.by_guid(t.niveis["Térreo"]), m1, m2, m3)
        g1, g2, g3 = m1.GlobalId, m2.GlobalId, m3.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    monkeypatch.setattr(leve, "MAX_TRIANGULOS_PLANTA", 4)  # m3 (12 tris) excede o teto
    orig_geo = t.cena.geometria

    def geo_esp(g, mx):
        if threading.current_thread() is not threading.main_thread():
            if g == g1:
                return None
            if g == g2:
                raise RuntimeError("falha cena")
        return orig_geo(g, mx)

    monkeypatch.setattr(t.cena, "geometria", geo_esp)
    lig = t.lig = abrir(t)
    assentar(t)
    assert any(set(p.get("so_guids") or ()) == {g1, g2, g3} for p in pedidos_ger), pedidos_ger
    assert {g1, g2, g3} <= set(lig.widget._completo)
    assert not ({g1, g2, g3} & lig._hibrido_guids)
    assert erros == []


def test_12_movel_despromovido_por_hasopenings_vai_para_occt(casa_hibrida):
    t = casa_hibrida
    lig = t.lig
    t.pedidos_ger.clear()

    def abrir_vao(f):
        m = f.by_guid(t.M_alto)
        k = PA._k(f)
        op = S7.caixa(f, "IfcOpeningElement", "OpMovel", 0.1 * k, 0.1 * k, 0.0, 0.2 * k, 0.2 * k, 0.5 * k)
        op.ObjectPlacement.PlacementRelTo = m.ObjectPlacement
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=m, RelatedOpeningElement=op)

    t.bruto(abrir_vao)
    assentar(t)
    assert t.M_alto not in lig._hibrido_guids
    assert any(t.M_alto in (p.get("so_guids") or ()) for p in t.pedidos_ger)
    assert t.M_alto in lig.widget._completo

    # Filho IfcElement em IsDecomposedBy tambem despromove e envia ao OCCT
    t.pedidos_ger.clear()
    def agregar_filho(f):
        m = f.by_guid(t.M_liv)
        k = PA._k(f)
        parte = S7.caixa(f, "IfcBuildingElementProxy", "Parte", 20.1 * k, 0.1 * k, 0.0, 0.2 * k, 0.2 * k, 0.5 * k)
        S7.agregar(f, m, parte)

    t.bruto(agregar_filho)
    assentar(t)
    assert t.M_liv not in lig._hibrido_guids
    assert any(t.M_liv in (p.get("so_guids") or ()) for p in t.pedidos_ger)
