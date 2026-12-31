# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo O3-4: reuso de caixas 3D em selecao.selecionar e corte.gerar_corte."""
from __future__ import annotations

import ast
import inspect
import math
import threading
from pathlib import Path
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.guid
import numpy as np
import pytest
import s06_t04_aux as A
import s06_t07_aux as X
from PySide6.QtWidgets import QApplication
from s05_conteudo_aux import _limpa, exigir  # noqa: F401
from test_f2_desemp_o2_1_oraculo import _lote
from test_f2_desemp_o2_6_corte_prancha_oraculo import _add_janela_mapped, _add_porta_multisolido, _solid_box
from test_s06_t15h_profundidade_corte_oraculo import ExecutorEspiao, _criar_corte_xyz
from test_s06_t27b_corte_cache_oraculo import _salvar_e_construir

import obim_geometria.local as local
from openbim_app import vistas_ifc
from openbim_app.desenho import auxiliar, corte, selecao
from openbim_app.desenho.selecao import SessaoSelecao, TOL_CAIXA_CONHECIDA
from openbim_app.viewport.painel_3d import LIMITE_LOCAL_CAIXA_M, PainelViewport3D


def _lote_caixas(itens: list[tuple[str, tuple[float, float, float, float, float, float]]], desl=(0.0, 0.0, 0.0), lote_id: int = 1):
    """Monta LoteMalha com caixas explícitas [(guid, (xmin, ymin, zmin, xmax, ymax, zmax)), ...]."""
    lote = _lote([(g, 0.0, 1.0) for g, _ in itens], lote_id=lote_id, desl=desl)
    for k, (_, cx) in enumerate(itens):
        lote.objetos[k]["caixa_min"] = np.array(cx[:3], dtype=np.float32)
        lote.objetos[k]["caixa_max"] = np.array(cx[3:], dtype=np.float32)
    return lote


def _novo_painel():
    _ = QApplication.instance() or QApplication([])
    return PainelViewport3D()


def _modelo_completo(tmp_path: Path, *, k: float = 1.0, off: tuple[float, float] = (0.0, 0.0)):
    """Modelo com parede, laje, pilar, porta, janela, móvel, abertura, oculta e peça fora."""
    exigir()
    ox, oy = off
    f = A.novo_arquivo("IFC4")
    for u in f.by_type("IfcSIUnit"):
        if u.UnitType == "LENGTHUNIT":
            u.Prefix = "MILLI" if k == 1000.0 else None
    ctx = f.by_type("IfcGeometricRepresentationContext")[0]
    site, edif = X.elemento(f, "IfcSite", "Terreno"), X.elemento(f, "IfcBuilding", "Edificio")
    pav = X.elemento(f, "IfcBuildingStorey", "Pav0", Elevation=0.0)
    pav.ObjectPlacement = f.create_entity(
        "IfcLocalPlacement",
        RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, 0.0, 0.0, 0.0)),
    )
    X.agregar(f, f.by_type("IfcProject")[0], site)
    X.agregar(f, site, edif)
    X.agregar(f, edif, pav)

    parede = X.caixa(f, "IfcWall", "Parede1", (ox + 0.0) * k, (oy - 0.1) * k, 0.0, 5.0 * k, 0.2 * k, 2.8 * k)
    ab = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(), Name="VaoPorta")
    ab.ObjectPlacement = f.create_entity(
        "IfcLocalPlacement",
        RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, (ox + 1.0) * k, (oy - 0.15) * k, 0.0)),
    )
    ab.Representation = f.create_entity(
        "IfcProductDefinitionShape",
        Representations=[
            f.create_entity(
                "IfcShapeRepresentation",
                ContextOfItems=ctx,
                RepresentationIdentifier="Body",
                RepresentationType="SweptSolid",
                Items=[_solid_box(f, 0.0, 0.0, 0.0, 1.0 * k, 0.3 * k, 2.1 * k)],
            )
        ],
    )
    f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=parede, RelatedOpeningElement=ab)

    porta = _add_porta_multisolido(f, ctx, (ox + 1.0) * k, -0.04 * k, 0.04 * k, 0.0, 1.0 * k, 2.1 * k)
    if oy != 0.0:
        porta.ObjectPlacement.RelativePlacement.Location = X._pt(f, (ox + 1.0) * k, oy * k, 0.0)
    f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(), RelatingOpeningElement=ab, RelatedBuildingElement=porta)

    laje = X.caixa(f, "IfcSlab", "Laje", (ox - 0.2) * k, (oy - 0.5) * k, -0.2 * k, 5.4 * k, 2.0 * k, 0.2 * k)
    pilar = X.caixa(f, "IfcColumn", "Pilar", (ox + 4.4) * k, (oy + 0.5) * k, 0.0, 0.3 * k, 0.3 * k, 2.8 * k)
    janela = _add_janela_mapped(f, ctx, "Janela", (ox + 2.8) * k, (oy + 0.8) * k, 0.9 * k, 1.0 * k, 1.0 * k, -0.01 * k, 0.01 * k)
    movel = X.caixa(f, X.MOVEL["IFC4"], "Movel", (ox + 2.0) * k, (oy + 0.5) * k, 0.0, 0.6 * k, 0.5 * k, 0.8 * k)
    oculta3d = X.caixa(f, "IfcWall", "OcultaNo3D", (ox + 0.2) * k, (oy + 0.9) * k, 0.0, 1.2 * k, 0.2 * k, 2.5 * k)
    fora = X.caixa(f, "IfcWall", "Fora", (ox + 20.0) * k, (oy + 20.0) * k, 0.0, 2.0 * k, 0.2 * k, 2.8 * k)

    X.conter(f, pav, parede, porta, laje, pilar, janela, movel, oculta3d, fora)
    gid = _criar_corte_xyz(f, "Corte_O3_4", ox - 0.5, ox + 5.5, oy - 0.02, oy + 4.0, -0.5, 3.2, k=k)
    els = {
        "parede": parede,
        "abertura": ab,
        "porta": porta,
        "laje": laje,
        "pilar": pilar,
        "janela": janela,
        "movel": movel,
        "oculta3d": oculta3d,
        "fora": fora,
    }
    return f, gid, els


def _caixas_exatas_mundo(f, gid: str) -> dict[str, tuple[float, float, float, float, float, float]]:
    elems = [e for e in f.by_type("IfcElement") if getattr(e, "Representation", None) and not e.is_a("IfcOpeningElement")]
    with auxiliar.preparar(
        f,
        {
            "op": "caixas",
            "elementos": [[e.id(), e.GlobalId] for e in elems],
            "vista": {"guid": gid},
            "threads": 1,
        },
    ) as prep:
        resp = local.executar(prep.pedido)
    assert resp["ok"], resp
    return {
        f.by_id(int(eid)).GlobalId: tuple(float(v) for v in cx)
        for eid, cx in resp["caixas_envolventes"].items()
    }


# ---------- Bloco 1: Contrato e validação ----------

def test_bloco1_assinaturas_e_tipos_invalidos(monkeypatch):
    for fn in (selecao.selecionar, corte.gerar_corte):
        sig = inspect.signature(fn)
        assert "caixas_conhecidas" in sig.parameters
        p = sig.parameters["caixas_conhecidas"]
        assert p.kind == inspect.Parameter.KEYWORD_ONLY
        assert p.default is None
    assert TOL_CAIXA_CONHECIDA == 1e-3

    # Validação deve disparar TypeError ANTES de ler vista ou chamar executor
    monkeypatch.setattr(vistas_ifc, "ler_vista", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ler_vista não deve ser chamado")))
    monkeypatch.setattr(selecao, "selecionar", lambda *a, **k: (_ for _ in ()).throw(AssertionError("selecionar não deve ser chamado")))
    explodir = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("executor não deve ser chamado"))  # noqa: E731
    ifc_fake = SimpleNamespace(schema="IFC4")

    for invalido in (123, [], "x", True, object()):
        with pytest.raises(TypeError):
            corte.gerar_corte(ifc_fake, "G1", executor=explodir, caixas_conhecidas=invalido)

    # Restaura selecao.selecionar real para testar validação direta nela
    monkeypatch.undo()
    monkeypatch.setattr(vistas_ifc, "ler_vista", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ler_vista não deve ser chamado")))
    for invalido in (123, [], "x", True, object()):
        with pytest.raises(TypeError):
            selecao.selecionar(ifc_fake, "G1", executor=explodir, caixas_conhecidas=invalido)


# ---------- Bloco 2: Equivalência + zero op="caixas" ----------

def test_bloco2_equivalencia_e_zero_op_caixas(tmp_path, monkeypatch):
    f, gid, els = _modelo_completo(tmp_path)
    cx_exatas = _caixas_exatas_mundo(f, gid)

    painel = _novo_painel()
    try:
        desl = (10.0, -5.0, 2.0)
        itens = [
            (g, (c[0] - desl[0], c[1] - desl[1], c[2] - desl[2], c[3] - desl[0], c[4] - desl[1], c[5] - desl[2]))
            for g, c in cx_exatas.items()
        ]
        painel.adicionar_lote(_lote_caixas(itens, desl=desl))
        painel.definir_ocultos([els["oculta3d"].GlobalId])
        caixas_3d = painel.caixas_mundo()
        assert els["oculta3d"].GlobalId in caixas_3d
    finally:
        painel.fechar()

    esp_ref = ExecutorEspiao()
    ref_sel = selecao.selecionar(f, gid, executor=esp_ref)
    ref_corte = corte.gerar_corte(f, gid, executor=esp_ref, motor_visivel=True, motor_aberturas=True)
    assert els["oculta3d"].id() in ref_sel.ids
    assert els["abertura"].id() not in ref_sel.ids
    assert els["fora"].id() not in ref_sel.ids
    assert len(esp_ref.pedidos_caixas) >= 1

    prep_chamadas: list[str] = []
    real_prep = auxiliar.preparar

    def spy_prep(ifc_, ped, **kw):
        prep_chamadas.append(ped.get("op", ""))
        return real_prep(ifc_, ped, **kw)

    monkeypatch.setattr(auxiliar, "preparar", spy_prep)
    esp_novo = ExecutorEspiao()
    sel_novo = selecao.selecionar(f, gid, executor=esp_novo, caixas_conhecidas=caixas_3d)
    assert esp_novo.pedidos_caixas == []
    assert [p for p in esp_novo.chamadas if p.get("op") == "caixas_cache"] == []
    assert prep_chamadas == []

    corte_novo = corte.gerar_corte(
        f,
        gid,
        executor=esp_novo,
        motor_visivel=True,
        motor_aberturas=True,
        caixas_conhecidas=caixas_3d,
    )
    assert sel_novo.ids == ref_sel.ids
    assert sel_novo.faixa == ref_sel.faixa
    assert sel_novo.falhas_geometria == ref_sel.falhas_geometria == ()
    assert sel_novo.erros_geometria == ref_sel.erros_geometria == ()
    assert corte_novo.selecao.ids == ref_corte.selecao.ids
    assert corte_novo.n_paths == ref_corte.n_paths
    assert corte_novo.svg == ref_corte.svg
    assert esp_novo.pedidos_caixas == []
    assert [p for p in esp_novo.chamadas if p.get("op") == "caixas_cache"] == []
    assert prep_chamadas == ["desenho"]


# ---------- Bloco 3: Banda de borda 1 mm (2 lados) ----------

def test_bloco3_banda_borda_1mm_dois_lados(tmp_path):
    exigir()
    f = A.novo_arquivo("IFC4")
    for u in f.by_type("IfcSIUnit"):
        if u.UnitType == "LENGTHUNIT":
            u.Prefix = None
    site, edif = X.elemento(f, "IfcSite", "T"), X.elemento(f, "IfcBuilding", "E")
    pav = X.elemento(f, "IfcBuildingStorey", "P0", Elevation=0.0)
    pav.ObjectPlacement = f.create_entity(
        "IfcLocalPlacement",
        RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, 0.0, 0.0, 0.0)),
    )
    X.agregar(f, f.by_type("IfcProject")[0], site)
    X.agregar(f, site, edif)
    X.agregar(f, edif, pav)

    # Faixa em X: [0.0, 5.0], Y: [0.0, 4.0], Z: [0.0, 3.0]
    dentro_05mm = X.caixa(f, "IfcWall", "D05", -1.0, 0.5, 0.5, 1.0005, 0.2, 1.0)  # xmax = +0.0005
    fora_05mm = X.caixa(f, "IfcWall", "F05", -1.0, 0.5, 0.5, 0.9995, 0.2, 1.0)    # xmax = -0.0005
    dentro_2mm = X.caixa(f, "IfcWall", "D20", -1.0, 1.5, 0.5, 1.0020, 0.2, 1.0)   # xmax = +0.0020
    fora_2mm = X.caixa(f, "IfcWall", "F20", -1.0, 1.5, 0.5, 0.9980, 0.2, 1.0)     # xmax = -0.0020
    X.conter(f, pav, dentro_05mm, fora_05mm, dentro_2mm, fora_2mm)
    gid = _criar_corte_xyz(f, "Corte_Borda", 0.0, 5.0, 0.0, 4.0, 0.0, 3.0)

    arq, pasta, f2 = _salvar_e_construir(tmp_path, f, nome="borda.ifc")
    cx = {
        dentro_05mm.GlobalId: (-1.0, 0.5, 0.5, 0.0005, 0.7, 1.5),
        fora_05mm.GlobalId: (-1.0, 0.5, 0.5, -0.0005, 0.7, 1.5),
        dentro_2mm.GlobalId: (-1.0, 1.5, 0.5, 0.0020, 1.7, 1.5),
        fora_2mm.GlobalId: (-1.0, 1.5, 0.5, -0.0020, 1.7, 1.5),
    }
    esp = ExecutorEspiao()
    sel = selecao.selecionar(
        f2,
        gid,
        caminho_ifc=arq,
        pasta_cache_geometria=pasta,
        executor=esp,
        caixas_conhecidas=cx,
    )
    id_d05 = f2.by_guid(dentro_05mm.GlobalId).id()
    id_f05 = f2.by_guid(fora_05mm.GlobalId).id()
    id_d20 = f2.by_guid(dentro_2mm.GlobalId).id()
    id_f20 = f2.by_guid(fora_2mm.GlobalId).id()

    assert [p for p in esp.chamadas if p.get("op") == "caixas_cache"] == []
    assert esp.ids_pedidos_caixas == {id_d05, id_f05}
    assert set(sel.ids) == {id_d05, id_d20}
    assert id_f05 not in sel.ids and id_f20 not in sel.ids


# ---------- Bloco 4: UTM + unidade mm ----------

def test_bloco4_utm_e_unidade_mm(tmp_path):
    off = (324550.0, 7405473.0)
    f, gid, els = _modelo_completo(tmp_path, k=1000.0, off=off)
    cx_exatas = _caixas_exatas_mundo(f, gid)

    painel = _novo_painel()
    try:
        desl = (off[0], off[1], 0.0)
        itens = [
            (g, (c[0] - desl[0], c[1] - desl[1], c[2] - desl[2], c[3] - desl[0], c[4] - desl[1], c[5] - desl[2]))
            for g, c in cx_exatas.items()
        ]
        painel.adicionar_lote(_lote_caixas(itens, desl=desl))
        cx_mundo = painel.caixas_mundo()
    finally:
        painel.fechar()

    # Confirma soma em float64 em metros do mundo (~7.4e6)
    cx_parede = cx_mundo[els["parede"].GlobalId]
    assert cx_parede[0] == pytest.approx(off[0], abs=1e-4)
    assert cx_parede[1] == pytest.approx(off[1] - 0.1, abs=1e-4)

    esp_ref = ExecutorEspiao()
    ref = corte.gerar_corte(f, gid, executor=esp_ref, motor_visivel=True, motor_aberturas=True)

    esp = ExecutorEspiao()
    novo = corte.gerar_corte(f, gid, executor=esp, motor_visivel=True, motor_aberturas=True, caixas_conhecidas=cx_mundo)
    assert esp.pedidos_caixas == []
    assert novo.selecao.ids == ref.selecao.ids
    assert novo.n_paths == ref.n_paths

    # Tol fixa 1e-3 mesmo em UTM 7.4e6 m (não escalada pela magnitude da coordenada!)
    cx_borda = dict(cx_mundo)
    gid_p = els["pilar"].GlobalId
    fx_min_x = ref.selecao.faixa[0][0]
    cx_borda[gid_p] = (fx_min_x - 0.5, off[1] + 0.5, 0.0, fx_min_x + 0.0005, off[1] + 0.8, 2.8)
    esp_borda = ExecutorEspiao()
    selecao.selecionar(f, gid, executor=esp_borda, caixas_conhecidas=cx_borda)
    assert esp_borda.ids_pedidos_caixas == {els["pilar"].id()}


# ---------- Bloco 5: Ausente, inválida, distante, excluir e _guids_ocultos ----------

def test_bloco5_ausente_invalida_distante_excluir_e_ocultos(tmp_path):
    f, gid, els = _modelo_completo(tmp_path)
    cx_exatas = _caixas_exatas_mundo(f, gid)

    painel = _novo_painel()
    try:
        itens = list(cx_exatas.items()) + [
            ("GUID_DISTANTE", (LIMITE_LOCAL_CAIXA_M + 1.0, 0.0, 0.0, LIMITE_LOCAL_CAIXA_M + 2.0, 1.0, 1.0)),
            ("GUID_NAN", (0.0, 0.0, 0.0, float("nan"), 1.0, 1.0)),
            ("GUID_INV", (5.0, 0.0, 0.0, 1.0, 1.0, 1.0)),
        ]
        painel.adicionar_lote(_lote_caixas(itens, desl=(0.0, 0.0, 0.0)))
        painel.definir_ocultos([els["oculta3d"].GlobalId])
        cx_filtradas = painel.caixas_mundo(excluir={els["movel"].GlobalId})
    finally:
        painel.fechar()

    assert "GUID_DISTANTE" not in cx_filtradas
    assert "GUID_NAN" not in cx_filtradas
    assert "GUID_INV" not in cx_filtradas
    assert els["movel"].GlobalId not in cx_filtradas
    assert els["oculta3d"].GlobalId in cx_filtradas

    # Injetar entradas inválidas e remover uma peça conhecida -> devem cair em op="caixas"
    cx_teste = dict(cx_exatas)
    cx_teste.pop(els["parede"].GlobalId)  # ausente
    cx_teste[els["pilar"].GlobalId] = (0.0, 0.0, 0.0, float("nan"), 1.0, 1.0)
    cx_teste[els["laje"].GlobalId] = (0.0, 0.0, 0.0, float("inf"), 1.0, 1.0)
    cx_teste[els["porta"].GlobalId] = (0.0, 0.0, 0.0, 1.0, 1.0)  # curta
    cx_teste[els["janela"].GlobalId] = (5.0, 0.0, 0.0, 1.0, 1.0, 1.0)  # min > max
    cx_teste[els["movel"].GlobalId] = (True, 0.0, 0.0, 2.0, 1.0, 1.0)  # bool
    cx_teste[els["oculta3d"].GlobalId] = ("a", 0.0, 0.0, 2.0, 1.0, 1.0)  # não numérico

    esp = ExecutorEspiao()
    sel = selecao.selecionar(f, gid, executor=esp, caixas_conhecidas=cx_teste)
    ref = selecao.selecionar(f, gid)
    assert esp.ids_pedidos_caixas == {
        els["parede"].id(),
        els["pilar"].id(),
        els["laje"].id(),
        els["porta"].id(),
        els["janela"].id(),
        els["movel"].id(),
        els["oculta3d"].id(),
    }
    assert sel.ids == ref.ids


# ---------- Bloco 6: Não polui SessaoSelecao ----------

def test_bloco6_nao_polui_sessao_selecao(tmp_path):
    f, gid, els = _modelo_completo(tmp_path)
    cx_exatas = _caixas_exatas_mundo(f, gid)
    sessao = SessaoSelecao()

    esp1 = ExecutorEspiao()
    sel1 = selecao.selecionar(f, gid, sessao=sessao, executor=esp1, caixas_conhecidas=cx_exatas)
    assert esp1.pedidos_caixas == []
    assert sessao._caixas == {}
    assert sessao._do_cache == set()
    assert els["pilar"].id() in sel1.ids

    # 2ª vista com corte passando a 0.5 mm da borda do pilar -> recalcula via op="caixas"
    cx_pilar = cx_exatas[els["pilar"].GlobalId]
    gid2 = _criar_corte_xyz(f, "Corte_Borda_Sessao", -0.5, cx_pilar[0] + 0.0005, -0.5, 4.0, -0.5, 3.2)
    esp2 = ExecutorEspiao()
    selecao.selecionar(f, gid2, sessao=sessao, executor=esp2, caixas_conhecidas=cx_exatas)
    assert els["pilar"].id() in esp2.ids_pedidos_caixas


# ---------- Bloco 7: Thread-safety painel_3d e profundidade_corte curta ----------

class _CenaStub:
    def __getattr__(self, _):
        return lambda *_a, **_k: None


def test_bloco7_painel_3d_ciclo_threads_e_profundidade_curta(tmp_path):
    painel = _novo_painel()
    painel._cena = _CenaStub()
    try:
        g1, g2, g3 = "G" * 21 + "1", "G" * 21 + "2", "G" * 21 + "3"
        painel.adicionar_lote(_lote_caixas([(g1, (0.0, 0.0, 0.0, 1.0, 1.0, 1.0))], desl=(100.0, 200.0, 0.0), lote_id=1))
        painel.adicionar_lote(_lote_caixas([(g1, (0.5, 0.0, 0.0, 2.0, 1.0, 1.0)), (g2, (3.0, 0.0, 0.0, 4.0, 1.0, 1.0))], desl=(999.0, 999.0, 0.0), lote_id=2))
        m = painel.caixas_mundo()
        assert m[g1] == pytest.approx((100.0, 200.0, 0.0, 102.0, 201.0, 1.0))
        assert m[g2] == pytest.approx((103.0, 200.0, 0.0, 104.0, 201.0, 1.0))

        # atualizar_pecas removendo tudo e inserindo com novo deslocamento
        painel.atualizar_pecas(_lote_caixas([(g3, (1.0, 1.0, 0.0, 2.0, 2.0, 2.0))], desl=(50.0, 60.0, 0.0), lote_id=3), [g1, g2])
        m2 = painel.caixas_mundo()
        assert set(m2) == {g3}
        assert m2[g3] == pytest.approx((51.0, 61.0, 0.0, 52.0, 62.0, 2.0))

        painel.cancelar_carga()
        assert painel.caixas_mundo() == {}
        assert np.allclose(painel._caixas_desl, 0.0)

        painel.adicionar_lote(_lote_caixas([(g1, (0.0, 0.0, 0.0, 1.0, 1.0, 1.0))], desl=(10.0, 20.0, 0.0), lote_id=4))
        assert g1 in painel.caixas_mundo()
        painel.limpar()
        assert painel.caixas_mundo() == {}
        assert np.allclose(painel._caixas_desl, 0.0)

        # Concorrência: snapshot enquanto atualiza/limpa
        erros: list[BaseException] = []
        pare = threading.Event()

        def leitor():
            try:
                while not pare.is_set():
                    res = painel.caixas_mundo()
                    for v in res.values():
                        assert len(v) == 6 and all(math.isfinite(x) for x in v)
            except BaseException as exc:
                erros.append(exc)

        th = threading.Thread(target=leitor, daemon=True)
        th.start()
        try:
            for k in range(30):
                painel.adicionar_lote(_lote_caixas([(g1, (0.0, 0.0, 0.0, 1.0, 1.0, 1.0))], desl=(float(k), 0.0, 0.0), lote_id=10 + k))
                if k % 5 == 0:
                    painel.limpar()
        finally:
            pare.set()
            th.join(5.0)
        assert erros == []
    finally:
        painel.fechar()

    # profundidade_corte curta poda peça distante em Y com caixas_conhecidas (0 op="caixas")
    f, gid, els = _modelo_completo(tmp_path)
    cx_exatas = _caixas_exatas_mundo(f, gid)
    esp_ref = ExecutorEspiao()
    ref_curto = corte.gerar_corte(f, gid, profundidade_corte=0.3, executor=esp_ref, motor_visivel=True, motor_aberturas=True)

    esp = ExecutorEspiao()
    novo_curto = corte.gerar_corte(
        f,
        gid,
        profundidade_corte=0.3,
        executor=esp,
        motor_visivel=True,
        motor_aberturas=True,
        caixas_conhecidas=cx_exatas,
    )
    assert esp.pedidos_caixas == []
    assert novo_curto.selecao.ids == ref_curto.selecao.ids
    assert els["janela"].id() not in novo_curto.selecao.ids
    assert els["parede"].id() in novo_curto.selecao.ids


# ---------- Bloco 8: AST limpa em selecao.py e corte.py ----------

def test_bloco8_ast_selecao_e_corte_limpos():
    raiz = Path(__file__).resolve().parent.parent / "app" / "openbim_app" / "desenho"
    proibidos = {
        "os",
        "sqlite3",
        "ifcopenshell.geom",
        "geom",
        "serializers",
        "cache_geometria",
        "cache_leitura",
    }
    for nome in ("selecao.py", "corte.py"):
        src = (raiz / nome).read_text(encoding="utf-8")
        arvore = ast.parse(src, filename=nome)
        achados: set[str] = set()
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                for al in no.names:
                    achados |= set(al.name.split(".")) & proibidos
                    if al.name in proibidos:
                        achados.add(al.name)
            elif isinstance(no, ast.ImportFrom):
                if no.module:
                    achados |= set(no.module.split(".")) & proibidos
                    if no.module in proibidos:
                        achados.add(no.module)
                for al in no.names:
                    achados |= set(al.name.split(".")) & proibidos
            elif isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "iterator":
                achados.add(".iterator(")
        assert not achados, f"{nome} usou símbolos proibidos: {sorted(achados)}"
