# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP B1: hibrido ampliado, abaixo do corte, hachura de piso, corrida streaming _hibrido_pendentes e LRU."""
import math
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.guid
import numpy as np
import pytest

import s06_t07_aux as S7
from openbim_app import paredes as PA
from openbim_app.planta2d import completo, leve, ligacao
from openbim_app.planta2d.vista import COR_VISTA, VistaPlanta
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_desemp_mover_oraculo_b import assentar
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
# Teste 1: Constantes, elegibilidade e helpers puros B1
# ---------------------------------------------------------------------------
def test_01_classes_abaixo_corte_helpers_e_snapshot_caixas():
    assert ligacao.CLASSES_HIBRIDO_MOVEIS == frozenset({
        "IfcFurnishingElement",
        "IfcFurniture",
        "IfcSystemFurnitureElement",
        "IfcSanitaryTerminal",
        "IfcFlowTerminal",
        "IfcBuildingElementProxy",
        "IfcLightFixture",
    })
    assert ligacao.CLASSES_HIBRIDO_ABAIXO_CORTE == frozenset({
        "IfcSlab",
        "IfcSlabStandardCase",
        "IfcGeographicElement",
    })

    # _eps_plano e _abaixo_do_corte
    assert ligacao._abaixo_do_corte(None, 1.2) is False
    assert ligacao._abaixo_do_corte(0.5, None) is False
    assert ligacao._abaixo_do_corte(True, 1.2) is False
    assert ligacao._abaixo_do_corte(0.5, False) is False
    assert ligacao._abaixo_do_corte(float("nan"), 1.2) is False
    assert ligacao._abaixo_do_corte(0.5, float("inf")) is False
    assert ligacao._abaixo_do_corte(0.5, 1.2) is True
    assert ligacao._abaixo_do_corte(1.2 + 1e-12, 1.2) is True
    assert ligacao._abaixo_do_corte(1.2 + 1e-3, 1.2) is False

    # Elegibilidade estrutural e condicional por classe
    f, (pav, _) = S7.estrutura("IFC4")
    proxy = S7.caixa(f, "IfcBuildingElementProxy", "Nicho", 0, 0, 0, 0.5, 0.5, 0.5)
    flow = S7.caixa(f, "IfcFlowTerminal", "Cooktop", 1, 0, 0, 0.6, 0.5, 0.1)
    lum = S7.caixa(f, "IfcLightFixture", "Spot", 2, 0, 0, 0.2, 0.2, 0.1)
    slab = S7.caixa(f, "IfcSlab", "Piso", 3, 0, -0.2, 2.0, 2.0, 0.2)
    slab_std = S7.caixa(f, "IfcSlabStandardCase", "PisoStd", 4, 0, -0.2, 2.0, 2.0, 0.2)
    geo = S7.caixa(f, "IfcGeographicElement", "Grama", 6, 0, -0.3, 2.0, 2.0, 0.25)
    slab_ab = S7.caixa(f, "IfcSlab", "PisoVao", 9, 0, -0.2, 2.0, 2.0, 0.2)
    op = S7.caixa(f, "IfcOpeningElement", "Vao", 9, 0, -0.2, 0.5, 0.5, 0.2)
    f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=slab_ab, RelatedOpeningElement=op)
    slab_agg = S7.elemento(f, "IfcSlab", "PisoAgg")
    S7.agregar(f, slab_agg, S7.caixa(f, "IfcBuildingElementProxy", "ParteSlab", 12, 0, 0, 0.2, 0.2, 0.2))
    geo_agg = S7.elemento(f, "IfcGeographicElement", "GeoAgg")
    S7.agregar(f, geo_agg, S7.caixa(f, "IfcBuildingElementProxy", "ParteGeo", 13, 0, 0, 0.2, 0.2, 0.2))
    S7.conter(f, pav, proxy, flow, lum, slab, slab_std, geo, slab_ab, slab_agg, geo_agg)

    assert ligacao.eh_hibrido_movel(proxy) is True
    assert ligacao.eh_hibrido_movel(flow) is True
    assert ligacao.eh_hibrido_movel(lum) is True
    assert ligacao.eh_hibrido_movel(slab) is False  # sem zmax/z_c -> False
    assert ligacao.eh_hibrido_movel(slab, zmax_local=0.0, z_c_local=1.2) is True
    assert ligacao.eh_hibrido_movel(slab, zmax_local=1.5, z_c_local=1.2) is False
    assert ligacao.eh_hibrido_movel(slab_std, zmax_local=0.0, z_c_local=1.2) is True
    assert ligacao.eh_hibrido_movel(geo, zmax_local=-0.05, z_c_local=1.2) is True
    assert ligacao.eh_hibrido_movel(slab_ab, zmax_local=0.0, z_c_local=1.2) is False
    assert ligacao.eh_hibrido_movel(slab_agg, zmax_local=0.0, z_c_local=1.2) is False
    assert ligacao.eh_hibrido_movel(geo_agg, zmax_local=0.0, z_c_local=1.2) is False

    # _snapshot_caixas_zmax filtra entradas invalidas e adquire _caixas_lock
    eventos_lock = []

    class _LockEsp:
        def __enter__(self):
            eventos_lock.append("enter")

        def __exit__(self, *a):
            eventos_lock.append("exit")

    fake = SimpleNamespace(
        _v=SimpleNamespace(
            _caixas={
                "ok": ((0.0, 0.0, 0.0), (1.0, 1.0, 0.75)),
                "nan": ((0.0, 0.0, 0.0), (1.0, 1.0, float("nan"))),
                "curta": ((0.0, 0.0, 0.0), (1.0, 1.0)),
                "tupla_1": ((0.0, 0.0, 0.0),),
                "str_mal": "invalido",
                "none": None,
            },
            _caixas_lock=_LockEsp(),
        )
    )
    snap = ligacao.LigacaoPlanta._snapshot_caixas_zmax(fake)
    assert snap == {"ok": 0.75} and math.isfinite(snap["ok"])
    assert eventos_lock == ["enter", "exit"]


# ---------------------------------------------------------------------------
# Teste 2: Hibrido ampliado + guardas de IfcSlab/IfcGeographicElement
# ---------------------------------------------------------------------------
def test_02_hibrido_ampliado_e_guardas_abaixo_corte(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.falhas = []
    t.w.gerente_planta().falhou.connect(lambda _c, m: t.falhas.append(m))
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))

    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="pecas_b1"):
        f = esc.arquivo
        k = PA._k(f)
        pav = f.by_guid(t.niveis["Térreo"])
        slab_bx = S7.caixa(f, "IfcSlab", "PisoBaixo", 6.0 * k, 0.0, -0.2 * k, 2.0 * k, 2.0 * k, 0.2 * k)
        slab_cr = S7.caixa(f, "IfcSlab", "PisoAlto", 10.0 * k, 0.0, 0.0, 2.0 * k, 2.0 * k, 1.8 * k)
        slab_vao = S7.caixa(f, "IfcSlab", "PisoVao", 14.0 * k, 0.0, -0.2 * k, 2.0 * k, 2.0 * k, 0.2 * k)
        op = S7.caixa(f, "IfcOpeningElement", "Op", 14.5 * k, 0.5 * k, -0.2 * k, 0.5 * k, 0.5 * k, 0.2 * k)
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=slab_vao, RelatedOpeningElement=op)
        geo_bx = S7.caixa(f, "IfcGeographicElement", "Jardim", 18.0 * k, 0.0, -0.3 * k, 2.0 * k, 2.0 * k, 0.2 * k)
        flow = S7.caixa(f, "IfcFlowTerminal", "Cooktop", 22.0 * k, 0.0, 0.8 * k, 0.6 * k, 0.5 * k, 0.1 * k)
        proxy = S7.caixa(f, "IfcBuildingElementProxy", "Nicho", 24.0 * k, 0.0, 1.0 * k, 0.4 * k, 0.2 * k, 0.4 * k)
        lum = S7.caixa(f, "IfcLightFixture", "Arandela", 26.0 * k, 0.0, 1.8 * k, 0.2 * k, 0.2 * k, 0.2 * k)
        S7.conter(f, pav, slab_bx, slab_cr, slab_vao, geo_bx, flow, proxy, lum)
        guids = (slab_bx.GlobalId, slab_cr.GlobalId, slab_vao.GlobalId, geo_bx.GlobalId, flow.GlobalId, proxy.GlobalId, lum.GlobalId)
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    pedidos_ger = []
    orig_pedir = t.w.gerente_planta().pedir
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: (pedidos_ger.append(dict(k)), orig_pedir(*a, **k))[1])

    lig = t.lig = abrir(t)
    assentar(t)

    g_sbx, g_scr, g_svao, g_geo, g_flow, g_prox, g_lum = guids
    hib_esperados = {g_sbx, g_geo, g_flow, g_prox, g_lum}
    assert hib_esperados <= lig._hibrido_guids
    assert g_scr not in lig._hibrido_guids and g_svao not in lig._hibrido_guids
    assert hib_esperados <= set(pedidos_ger[0].get("excluir_guids") or ())
    assert g_scr not in (pedidos_ger[0].get("excluir_guids") or ())
    assert g_svao not in (pedidos_ger[0].get("excluir_guids") or ())
    assert ((hib_esperados - {g_lum}) | {g_scr}) <= set(lig.widget._completo)
    assert g_lum in lig._hibrido and g_lum not in lig.widget._completo and g_lum in lig.camada.guids()  # acima do corte: a leve desenha
    assert lig.widget._completo[g_sbx].corte == () and len(lig.widget._completo[g_sbx].vista) > 0
    assert len(lig.widget._completo[g_scr].corte) == 1

    # Guardas diretas de _processar_hibrido: verts vazio, pre-guarda zmax > z_c, pos-guarda res[0] != ()
    v_ok, t_ok = _malha_caixa(0, 0, -0.2, 1, 1, 0.0)
    v_cr, t_cr = _malha_caixa(0, 0, 0.0, 1, 1, 2.0)
    v_vazio = np.zeros((0, 3), dtype=np.float64)
    grupos, _, fb = lig._processar_hibrido(
        {"vazio": (v_vazio, t_ok), "pre_alto": (v_cr, t_ok), "pos_corte": (v_ok, t_ok), "ok": (v_ok, t_ok)},
        {"vazio": "IfcFurniture", "pre_alto": "IfcSlab", "pos_corte": "IfcSlab", "ok": "IfcSlab"},
        1.2, {}, 100.0,
    )
    assert set(grupos) == {"pos_corte", "ok"} and set(fb) == {"vazio", "pre_alto"}

    # Pos-guarda: se desenhar_peca_malha devolver corte nao vazio para IfcSlab, cai em fallback
    from obim_geometria import planta_cache
    monkeypatch.setattr(
        planta_cache, "desenhar_peca_malha",
        lambda v, tr, z: ((np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 0.0]]),), ()),
    )
    grupos2, _, fb2 = lig._processar_hibrido({"s": (v_ok, t_ok)}, {"s": "IfcSlab"}, 1.2, {}, 100.0)
    assert grupos2 == {} and fb2 == ["s"]
    assert erros == []


# ---------------------------------------------------------------------------
# Teste 3: Hachura de piso no completo (vista.py) e invalidacao por _p[g]
# ---------------------------------------------------------------------------
def test_03_hachura_piso_no_completo_e_invalidacao():
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    cam = leve.CamadaLeve("niv", 1.2, (-1.0, 3.0), escala_denominador=100.0)
    v_piso, t_piso = _malha_caixa(0.0, 0.0, -0.2, 2.0, 2.0, 0.0)
    cam.adicionar({"piso": leve.Malha(v_piso, t_piso, "niv", eh_piso=True)})
    assert cam.hachura_vista("piso") is not None and len(cam.hachura_vista("piso")) > 0

    vista = VistaPlanta(cam)
    vista.resize(400, 400)
    grupo_vista = completo.Grupo(
        "piso", "IfcSlab", (),
        (np.array([[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0], [0.0, 0.0]]),),
        (), (0.0, 0.0, 2.0, 2.0), None,
    )
    vista.definir_completo({"piso": grupo_vista}, materiais=None)
    cmds_hach = [c for c in vista.comandos_desenho() if c.guid == "piso" and c.tipo == "hachura"]
    assert cmds_hach and all(c.camada == "completo" and c.cor == COR_VISTA for c in cmds_hach)

    # Em vista de corte (self.corte=True) ou grupo cortado, nao usa hachura_vista
    vista_corte = VistaPlanta(cam)
    vista_corte.corte = True
    vista_corte.resize(400, 400)
    vista_corte.definir_completo({"piso": grupo_vista}, materiais=None)
    assert not [c for c in vista_corte.comandos_desenho() if c.guid == "piso" and c.tipo == "hachura"]
    grupo_corte = completo.Grupo(
        "piso", "IfcSlab",
        (np.array([[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0], [0.0, 0.0]]),),
        (), (), (0.0, 0.0, 2.0, 2.0), None,
    )
    vista.definir_completo({"piso": grupo_corte}, materiais=None)
    assert not [c for c in vista.comandos_desenho() if c.guid == "piso" and c.tipo == "hachura"]

    # Troca de _p[g] na CamadaLeve invalida cache de blocos de _desenho_base
    vista.definir_completo({"piso": grupo_vista}, materiais=None)
    antes_blocos = vista._desenho_base()[3]
    v_piso2, t_piso2 = _malha_caixa(10.0, 10.0, -0.2, 12.0, 12.0, 0.0)
    cam.adicionar({"piso": leve.Malha(v_piso2, t_piso2, "niv", eh_piso=True)})
    depois_blocos = vista._desenho_base()[3]
    assert depois_blocos is not antes_blocos
    xs_hach = [b[2][:, 0].min() for b in depois_blocos if b[1] == "piso" and b[0] == "hachura"]
    assert xs_hach and min(xs_hach) >= 10.0 - 1e-6


# ---------------------------------------------------------------------------
# Teste 4: Mover piso baixo (0 OCCT) vs subir acima do corte + corrida _tratar_acao_hibrida
# ---------------------------------------------------------------------------
def test_04_editar_piso_despromocao_e_corrida_tratar_acao_hibrida(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="slab"):
        f = esc.arquivo
        k = PA._k(f)
        slab = S7.caixa(f, "IfcSlab", "PisoMovel", 8.0 * k, 0.0, -0.2 * k, 2.0 * k, 2.0 * k, 0.2 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), slab)
        s_gid = slab.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    pedidos_ger = []
    orig_pedir = t.w.gerente_planta().pedir
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: (pedidos_ger.append(dict(k)), orig_pedir(*a, **k))[1])

    lig = t.lig = abrir(t)
    assentar(t)
    assert s_gid in lig._hibrido_guids
    pedidos_ger.clear()

    # Mover piso no mesmo plano (zmax continua <= z_c): 0 OCCT
    from openbim_app import edicao as ED
    r_mv = ED.mover(pr.sessao, pr.historico, [s_gid], [1.0, 0.0, 0.0])
    t.fazer(r_mv)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert not lig._timer.isActive() and pedidos_ger == []
    assert s_gid in lig._hibrido_guids

    # Subir piso acima do corte: despromove e vai ao OCCT
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="subir_piso"):
        sl = esc.arquivo.by_guid(s_gid)
        sl.Representation.Representations[0].Items[0].Depth = 1.8 * PA._k(esc.arquivo)
    t.fazer(None)
    assentar(t)
    assert s_gid not in lig._hibrido_guids
    assert s_gid in lig._hibrido_recusados
    assert any(s_gid in (p.get("so_guids") or ()) for p in pedidos_ger)
    assert len(lig.widget._completo[s_gid].corte) == 1

    # Corrida direta em _tratar_acao_hibrida: caixas atualizou para zmax > z_c antes de _desenhos_lidos
    lig._hibrido_recusados.discard(s_gid)
    lig._hibrido_guids.add(s_gid)
    lig._devendo.pop(s_gid, None)
    lig._timer.stop()
    z_c = lig._base_de_agora()[1]
    t.v._caixas[s_gid] = (np.array([0.0, 0.0, 0.0]), np.array([2.0, 2.0, z_c + 0.5]))
    lig._tratar_acao_hibrida((s_gid,), (), {s_gid: "IfcSlab"})
    assert s_gid not in lig._hibrido_guids
    assert s_gid in lig._hibrido_recusados
    assert s_gid in lig._devendo
    assert lig._timer.isActive()
    lig._timer.stop()
    assert erros == []


# ---------------------------------------------------------------------------
# Teste 5: Corrida streaming 3D (_hibrido_pendentes)
# ---------------------------------------------------------------------------
def test_05_corrida_streaming_3d_hibrido_pendentes(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="stream"):
        f = esc.arquivo
        k = PA._k(f)
        pav = f.by_guid(t.niveis["Térreo"])
        m_pronto = S7.caixa(f, "IfcFurniture", "MesaPronta", 8.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        m_pend = S7.caixa(f, "IfcFurniture", "MesaPend", 11.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        s_bx_pend = S7.caixa(f, "IfcSlab", "PisoPendBx", 14.0 * k, 0.0, -0.2 * k, 2.0 * k, 2.0 * k, 0.2 * k)
        s_al_pend = S7.caixa(f, "IfcSlab", "PisoPendAlto", 18.0 * k, 0.0, 0.0, 2.0 * k, 2.0 * k, 1.8 * k)
        S7.conter(f, pav, m_pronto, m_pend, s_bx_pend, s_al_pend)
        g_mp, g_md, g_sbx, g_sal = m_pronto.GlobalId, m_pend.GlobalId, s_bx_pend.GlobalId, s_al_pend.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    # Simula streaming 3D incompleto: remove 3 pecas de _caixas e cena antes de abrir a planta
    guardados = {}
    for g in (g_md, g_sbx, g_sal):
        guardados[g] = (t.v._caixas.pop(g), t.cena.malhas.pop(g))

    pedidos_ger = []
    orig_pedir = t.w.gerente_planta().pedir
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: (pedidos_ger.append(dict(k)), orig_pedir(*a, **k))[1])

    lig = t.lig = abrir(t)
    assentar(t)

    # Apenas g_mp foi excluido do OCCT; os 3 pendentes ficaram em _hibrido_pendentes
    excl = set(pedidos_ger[0].get("excluir_guids") or ())
    assert g_mp in excl and not ({g_md, g_sbx, g_sal} & excl)
    assert {g_md, g_sbx, g_sal} <= set(lig._hibrido_pendentes)

    # Agora chega o lote de streaming 3D com as 3 pecas faltantes
    lote_itens = []
    for g in (g_md, g_sbx, g_sal):
        cx, (v, tr) = guardados[g]
        t.v._caixas[g] = cx
        t.cena.malhas[g] = (v, tr)
        lote_itens.append((g, v, tr))

    # Monta lote no formato esperado por malhas_do_lote
    verts_all, idx_all, objs = [], [], []
    pv = pi = 0
    for g, v, tr in lote_itens:
        nv = len(v)
        ind = (tr.reshape(-1) + pv).astype(np.uint32)
        ni = len(ind)
        verts_all.append(v)
        idx_all.append(ind)
        objs.append((g.encode("ascii").ljust(36, b"\0"), pv, nv, pi, ni))
        pv += nv
        pi += ni
    v_cat = np.vstack(verts_all)
    verts_rec = np.zeros(len(v_cat), dtype=[("pos", np.float32, (3,))])
    verts_rec["pos"] = v_cat
    objs_rec = np.array(
        objs,
        dtype=[("guid", "S36"), ("primeiro_vertice", np.int32), ("n_vertices", np.int32),
               ("primeiro_indice", np.int32), ("n_indices", np.int32)],
    )
    lote_fake = SimpleNamespace(
        vertices=verts_rec,
        indices=np.concatenate(idx_all),
        objetos=objs_rec,
        deslocamento=np.array(DESL, dtype=np.float64),
    )

    pedidos_ger.clear()
    t.v.pecas_mudaram.emit(lote_fake, ())
    assert lig.aguardar(15.0)
    assert g_md in lig._hibrido_guids and g_sbx in lig._hibrido_guids
    assert g_sal not in lig._hibrido_guids and g_sal not in lig._hibrido_pendentes
    assert {g_md, g_sbx, g_sal} <= set(lig.widget._completo)
    assert pedidos_ger == []  # zero re-pedido ao OCCT
    assert erros == []


# ---------------------------------------------------------------------------
# Teste 6: LRU preserva e drena _hibrido_pendentes ao reabrir aba
# ---------------------------------------------------------------------------
def test_06_lru_restaura_e_promove_hibrido_pendentes(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="lru_pend"):
        f = esc.arquivo
        k = PA._k(f)
        pav = f.by_guid(t.niveis["Térreo"])
        m_pend = S7.caixa(f, "IfcFurniture", "MesaLru", 10.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        s_bx = S7.caixa(f, "IfcSlab", "PisoLruBx", 13.0 * k, 0.0, -0.2 * k, 2.0 * k, 2.0 * k, 0.2 * k)
        s_al = S7.caixa(f, "IfcSlab", "PisoLruAlto", 17.0 * k, 0.0, 0.0, 2.0 * k, 2.0 * k, 1.8 * k)
        S7.conter(f, pav, m_pend, s_bx, s_al)
        g_mp, g_sbx, g_sal = m_pend.GlobalId, s_bx.GlobalId, s_al.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    # Tira as 3 de _caixas antes de abrir para gravarem em _hibrido_pendentes no LRU
    guardados = {g: (t.v._caixas.pop(g), t.cena.malhas.pop(g)) for g in (g_mp, g_sbx, g_sal)}
    lig = t.lig = abrir(t)
    assentar(t)
    assert {g_mp, g_sbx, g_sal} <= set(lig._hibrido_pendentes)
    assert len(t.w._cache_completo) == 1

    # Fecha aba e simula streaming 3D completando antes de reabrir
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(lig.gid))
    for g, (cx, malha) in guardados.items():
        t.v._caixas[g] = cx
        t.cena.malhas[g] = malha

    pedidos_ger = []
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: pedidos_ger.append(dict(k)))
    lig2 = t.lig = abrir(t)
    assert lig2.aguardar(15.0)
    assert pedidos_ger == []  # LRU hit: 0 OCCT
    assert g_mp in lig2._hibrido_guids and g_sbx in lig2._hibrido_guids
    assert g_sal not in lig2._hibrido_guids and g_sal not in lig2._hibrido_pendentes
    assert {g_mp, g_sbx, g_sal} <= set(lig2.widget._completo)
    assert erros == []


# ---------------------------------------------------------------------------
# Teste 7: Lacunas T3 (corridas _aplicar/_tratar, fallbacks era_pend/LRU, _completo_lido hach_hib, _ao_lote)
# ---------------------------------------------------------------------------
def test_07_lacunas_b1_corridas_fallbacks_completo_hach_e_lru(janela7, monkeypatch, erros):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="lacunas"):
        f = esc.arquivo
        k = PA._k(f)
        pav = f.by_guid(t.niveis["Térreo"])
        m1 = S7.caixa(f, "IfcFurniture", "M1", 8.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        m2 = S7.caixa(f, "IfcFurniture", "M2", 11.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        m3 = S7.caixa(f, "IfcFurniture", "M3", 14.0 * k, 0.0, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        S7.conter(f, pav, m1, m2, m3)
        g1, g2, g3 = m1.GlobalId, m2.GlobalId, m3.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    pedidos_ger = []
    orig_pedir = t.w.gerente_planta().pedir
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: (pedidos_ger.append(dict(k)), orig_pedir(*a, **k))[1])

    lig = t.lig = abrir(t)
    assentar(t)
    base_esp = lig._base_de_agora()
    rev = pr.historico.revisao
    grp1 = completo.Grupo(g1, "IfcFurniture", (), (), (), None, None)

    # (a) _aplicar_hibrido nao promove g em apagar_set, _hibrido_recusados ou fora de _hibrido_pendentes
    lig._hibrido_pendentes = {g1: "IfcFurniture", g2: "IfcFurniture"}
    lig._hibrido_recusados.add(g2)
    lig._hibrido_guids.discard(g1)
    lig._hibrido_guids.discard(g2)
    lig._hibrido_guids.discard(g3)
    lig._aplicar_hibrido(
        (
            lig._gl, lig._hibrido_gen,
            (base_esp, rev, {g1: grp1, g2: grp1, g3: grp1}, {}, (g1,), [],
             {g1: "IfcFurniture", g2: "IfcFurniture", g3: "IfcFurniture"}, False, {},
             {g1: "IfcFurniture", g2: "IfcFurniture", g3: "IfcFurniture"}, ()),
        ),
        contado=False,
    )
    assert not ({g1, g2, g3} & lig._hibrido_guids)

    # (b) _tratar_acao_hibrida com g in _hibrido_recusados nao ressuscita e preserva _devendo[g]
    lig._hibrido_recusados.add(g2)
    lig._devendo[g2] = rev
    pedidos_ger.clear()
    lig._tratar_acao_hibrida((g2,), (), {g2: "IfcFurniture"})
    assert g2 not in lig._hibrido_guids and g2 in lig._devendo and pedidos_ger == []
    lig._hibrido_recusados.discard(g2)
    lig._devendo.pop(g2, None)

    # (c) fallback de era_pend: ja_no_completo=True -> 0 OCCT; ja_no_completo=False -> pede so_guids=[g]
    g_in = "PEND_JA_COMPLETO_0001"
    g_out = "PEND_SEM_COMPLETO_001"
    lig._completo[1][g_in] = completo.Grupo(g_in, "IfcFurniture", (), (), (), None, None)
    lig._hibrido_pendentes = {g_in: "IfcFurniture", g_out: "IfcFurniture"}
    pedidos_ger.clear()
    lig._aplicar_hibrido(
        (
            lig._gl, lig._hibrido_gen,
            (base_esp, rev, {}, {}, (), [g_in], {g_in: "IfcFurniture"}, False, {},
             {g_in: "IfcFurniture"}, ()),
        ),
        contado=False,
    )
    assert pedidos_ger == [] and g_in in lig._hibrido_recusados
    lig._hibrido_recusados.discard(g_in)
    lig._completo[1].pop(g_in, None)

    lig._aplicar_hibrido(
        (
            lig._gl, lig._hibrido_gen,
            (base_esp, rev, {}, {}, (), [g_out], {g_out: "IfcFurniture"}, False, {},
             {g_out: "IfcFurniture"}, ()),
        ),
        contado=False,
    )
    assert any(p.get("so_guids") == [g_out] for p in pedidos_ger)
    assentar(t)

    # (c2) fallback de era_pend vindo do restore LRU com ja_no_completo=True -> 0 OCCT
    lig._hibrido_pendentes = {g1: "IfcFurniture"}
    lig._completo[1][g1] = grp1
    lig._atualizar_cache_completo_lru()
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(lig.gid))
    with monkeypatch.context() as mp:
        mp.setattr(ligacao.LigacaoPlanta, "_processar_hibrido", lambda *_a, **_k: ({}, {}, [g1]))
        pedidos_ger.clear()
        lig_lru = t.lig = abrir(t)
        assert lig_lru.aguardar(15.0)
        assert pedidos_ger == []

    # (e) _completo_lido (full e parcial) preserva hach_hib sobre hach OCCT
    h_hib_val = (grp1, None, 100.0, np.zeros((1, 4)))
    h_occt_val = (completo.Grupo(g1, "IfcFurniture", (), (), (), None, None), None, 100.0, np.ones((1, 4)))
    lig_lru._hibrido[g1] = grp1
    lig_lru._hach[g1] = h_hib_val
    lig_lru._completo_lido((
        lig_lru._gl,
        (rev, {g1: h_occt_val[0]}, False, {g1: h_occt_val}, None, [], [], {}, {}, ()),
        False,
    ))
    assert lig_lru._hach[g1] is h_hib_val
    lig_lru._completo_lido((
        lig_lru._gl,
        (rev, {g1: h_occt_val[0]}, False, {g1: h_occt_val}, [g1], [], [], {}, {}, ()),
        True,
    ))
    assert lig_lru._hach[g1] is h_hib_val

    # (f) _hibrido_em_voo > 0 segura LRU; restore com descarte e not prontos_rest atualiza LRU
    t.w._cache_completo.clear()
    lig_lru._hibrido_em_voo = 1
    lig_lru._atualizar_cache_completo_lru()
    assert t.w._cache_completo == {}
    lig_lru._hibrido_em_voo = 0

    g_al = "PEND_ALTO_DESC_00001"
    t.v._caixas[g_al] = (np.array([0.0, 0.0, 0.0]), np.array([1.0, 1.0, lig_lru._base_de_agora()[1] + 2.0]))
    lig_lru._hibrido_pendentes = {g_al: "IfcSlab"}
    lig_lru._atualizar_cache_completo_lru()
    assert len(t.w._cache_completo) == 1
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(lig_lru.gid))
    lig_lru2 = t.lig = abrir(t)
    assert g_al not in lig_lru2._hibrido_pendentes
    entrada_lru = next(iter(t.w._cache_completo.values()))
    assert entrada_lru[5][4] == {}

    # (g) _processar_hibrido descarta malhas invalidas (ndim != 2 e shape[1] < 3) sem crash
    z_c_lru = lig_lru2._base_de_agora()[1]
    grupos_inv, hach_inv, fb_inv = lig_lru2._processar_hibrido(
        {
            "M_2D": (np.zeros((4, 2), dtype=np.float64), np.array([[0, 1, 2]], dtype=np.int64)),
            "M_1D": (np.zeros((12,), dtype=np.float64), np.array([[0, 1, 2]], dtype=np.int64)),
        },
        {"M_2D": "IfcFurniture", "M_1D": "IfcSlab"},
        z_c_lru,
        {},
        lig_lru2.camada.escala_denominador,
    )
    assert grupos_inv == {} and hach_inv == {} and set(fb_inv) == {"M_2D", "M_1D"}

    # rem_hib e descartados_pend em _ao_lote (remocao de pendente e IfcSlab pendente com zmax > z_c)
    lig_lru2._hibrido_pendentes = {"REM_PEND_01": "IfcFurniture", g3: "IfcSlab"}
    lig_lru2._hibrido_guids.discard(g3)
    verts_rec = np.zeros(4, dtype=[("pos", np.float32, (3,))])
    verts_rec["pos"][1:, 0] = 1.0
    verts_rec["pos"][2:, 1] = 1.0
    verts_rec["pos"][1:, 2] = z_c_lru + 2.0
    objs_rec = np.array(
        [(g3.encode("ascii").ljust(36, b"\0"), 0, 4, 0, 3)],
        dtype=[("guid", "S36"), ("primeiro_vertice", np.int32), ("n_vertices", np.int32),
               ("primeiro_indice", np.int32), ("n_indices", np.int32)],
    )
    lote_rem = SimpleNamespace(
        vertices=verts_rec,
        indices=np.array([0, 1, 2], dtype=np.uint32),
        objetos=objs_rec,
        deslocamento=np.array(DESL, dtype=np.float64),
    )
    t.v.pecas_mudaram.emit(lote_rem, ("REM_PEND_01",))
    assert lig_lru2.aguardar(15.0)
    assert "REM_PEND_01" not in lig_lru2._hibrido_pendentes
    assert g3 not in lig_lru2._hibrido_pendentes and g3 not in lig_lru2._hibrido_guids
    assert erros == []


# ---------------------------------------------------------------------------
# Teste 8: Troca de CutHeight descendo e subindo em IfcSlab
# ---------------------------------------------------------------------------
def test_08_cutheight_sobe_e_desce_em_ifcslab(janela7, monkeypatch, erros):
    import ifcopenshell.api
    import ifcopenshell.util.element as U

    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.fazer = lambda _r=None: t.w._aplicar_resumo(pr.historico.ultimo_resumo)

    PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None),
             fabrica=("Parede 15 cm", "Bloco cerâmico"))
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="slab_cut"):
        f = esc.arquivo
        k = PA._k(f)
        slab = S7.caixa(f, "IfcSlab", "LajeMedia", 8.0 * k, 0.0, 0.0, 2.0 * k, 2.0 * k, 0.8 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), slab)
        s_gid = slab.GlobalId
    t.fazer(None)
    assert t.w.aguardar_3d(15.0)

    lig = t.lig = abrir(t)
    assentar(t)
    # CutHeight=1.2m: laje 0..0.8m abaixo do corte -> hibrido sem corte
    assert s_gid in lig._hibrido_guids
    assert lig.widget._completo[s_gid].corte == ()

    def set_cut(h: float):
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo=f"cut_{h}"):
            anot = esc.arquivo.by_guid(lig.gid)
            d = U.get_pset(anot, "OBIM_View")
            p = esc.arquivo.by_id(d["id"]) if d else ifcopenshell.api.run("pset.add_pset", esc.arquivo, product=anot, name="OBIM_View")
            ifcopenshell.api.run("pset.edit_pset", esc.arquivo, pset=p, properties={"CutHeight": h})
        t.fazer(None)
        assentar(t)

    # Desce CutHeight para 0.4m: laje cruza o corte -> sai do hibrido para OCCT com corte
    set_cut(0.4)
    assert s_gid not in lig._hibrido_guids
    assert len(lig.widget._completo[s_gid].corte) == 1

    # Sobe CutHeight de volta para 1.2m: laje volta abaixo do corte -> entra no hibrido sem corte
    set_cut(1.2)
    assert s_gid in lig._hibrido_guids
    assert lig.widget._completo[s_gid].corte == ()
    assert erros == []
