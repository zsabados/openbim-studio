# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo O2-6: corte na prancha SVG híbrido (`motor_aberturas`) mantendo fallback OCCT.

Cobre:
1. Bloco 1 — Contrato `motor_aberturas` em `corte.gerar_corte`, `gerente._motor_padrao`, `CacheDesenho.chave` e AST de `corte.py`.
2. Bloco 2 — Equivalência geométrica vs OCCT HLR (IFC4 e IFC2x3; parede com vão de porta multi-sólido, janela via `IfcMappedItem`,
   parede traseira com janela vista em projeção, pilar; direções +Y, -Y, -X e oblíqua 30°; `celula_min=0.05`; skip `secao_plana` fora de w=0;
   `include=[ann]`; `estilo.aplicar_estilo`; determinismo).
3. Bloco 3 — Bordas e fallback seguro (folha/vidro coplanar em w=0 -> HLR, exceção do motor -> HLR, exceção de `fase` propagada,
   `faixas=2` desliga `motor_aberturas`, `profundidade_corte` curta + `moveis_caixa2d=True` + georreferenciado + unidade `mm`).
4. Bloco 4 — Cache SQLite (`pasta_cache_geometria`) com parede com abertura + porta + janela.
"""
from __future__ import annotations

import ast
import copy
import inspect
import math
import re
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.geom
import ifcopenshell.guid
import ifcopenshell.util.placement as placement
import numpy as np
import pytest
import s06_t07_aux as X
from s05_conteudo_aux import _limpa, exigir  # noqa: F401
from test_s06_t15h_profundidade_corte_oraculo import ExecutorEspiao, _modelo_sintetico_corte
from test_s06_t19b1_visibilidade_oraculo import TOL, _amostra, _cobertura, _dist, _segs
from test_s06_t19b2_visibilidade_hlr_oraculo import _coplanares
from test_s06_t19d1_motor_lateral_oraculo import _no_quadro, _svg_hlr
from test_s06_t19d2_motor_no_corte_oraculo import _cortes, _espia, _raiz
from test_s06_t27b_corte_cache_oraculo import _extrair_svg, _salvar_e_construir, _sql

from obim_geometria import desenho as D
from obim_geometria import faixas, local, silhueta, visibilidade
from openbim_app import vistas_ifc
from openbim_app.desenho import cache as CD
from openbim_app.desenho import corte as CO
from openbim_app.desenho import estilo
from openbim_app.desenho import gerente as G

NS = "{http://www.ifcopenshell.org/ns}"


def _solid_box(f, x: float, y: float, z: float, dx: float, dy: float, dz: float):
    eixo = f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, x, y, z))
    perfil = f.create_entity(
        "IfcRectangleProfileDef",
        ProfileType="AREA",
        XDim=float(dx),
        YDim=float(dy),
        Position=f.create_entity("IfcAxis2Placement2D", Location=f.create_entity("IfcCartesianPoint", Coordinates=(dx / 2.0, dy / 2.0))),
    )
    return f.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=perfil,
        Position=eixo,
        Depth=float(dz),
        ExtrudedDirection=f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
    )


def _add_porta_multisolido(f, ctx, x: float, y_folha0: float, y_folha1: float, z: float = 0.0, largura: float = 1.0, altura: float = 2.1):
    """IfcDoor multi-sólido: batente (y in [-0.14, 0.14]) + folha (y in [y_folha0, y_folha1])."""
    bat_esq = _solid_box(f, 0.0, -0.14, 0.0, 0.06, 0.28, altura)
    bat_dir = _solid_box(f, largura - 0.06, -0.14, 0.0, 0.06, 0.28, altura)
    bat_sup = _solid_box(f, 0.06, -0.14, altura - 0.06, largura - 0.12, 0.28, 0.06)
    folha = _solid_box(f, 0.06, y_folha0, 0.0, largura - 0.12, y_folha1 - y_folha0, altura - 0.06)
    rep = f.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=ctx,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[bat_esq, bat_dir, bat_sup, folha],
    )
    porta = X.elemento(f, "IfcDoor", "Porta")
    porta.ObjectPlacement = f.create_entity(
        "IfcLocalPlacement",
        RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, x, 0.0, z)),
    )
    porta.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[rep])
    return porta


def _add_janela_mapped(f, ctx, nome: str, x: float, y: float, z: float, largura: float = 1.0, altura: float = 1.0, y_vidro0: float = -0.01, y_vidro1: float = 0.01):
    """IfcWindow com IfcMappedItem (quadro + vidro)."""
    m1 = _solid_box(f, 0.0, -0.06, 0.0, 0.05, 0.12, altura)
    m2 = _solid_box(f, largura - 0.05, -0.06, 0.0, 0.05, 0.12, altura)
    m3 = _solid_box(f, 0.05, -0.06, 0.0, largura - 0.10, 0.12, 0.05)
    m4 = _solid_box(f, 0.05, -0.06, altura - 0.05, largura - 0.10, 0.12, 0.05)
    vidro = _solid_box(f, 0.05, y_vidro0, 0.05, largura - 0.10, y_vidro1 - y_vidro0, altura - 0.10)
    rep_src = f.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=ctx,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[m1, m2, m3, m4, vidro],
    )
    mapa = f.create_entity(
        "IfcRepresentationMap",
        MappingOrigin=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, 0.0, 0.0, 0.0)),
        MappedRepresentation=rep_src,
    )
    op = f.create_entity("IfcCartesianTransformationOperator3D", LocalOrigin=X._pt(f, 0.0, 0.0, 0.0))
    rep = f.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=ctx,
        RepresentationIdentifier="Body",
        RepresentationType="MappedRepresentation",
        Items=[f.create_entity("IfcMappedItem", MappingSource=mapa, MappingTarget=op)],
    )
    jan = X.elemento(f, "IfcWindow", nome)
    jan.ObjectPlacement = f.create_entity(
        "IfcLocalPlacement",
        RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, x, y, z)),
    )
    jan.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[rep])
    return jan


def _criar_vista_direcao(f, direcao: str, origem=(2.5, -0.02, 1.4), tamanho=(10.0, 6.0, 6.0)):
    gid = vistas_ifc.criar_vista(f, f"C_{direcao}", "CORTE", escala="1:50", origem=origem, tamanho=tamanho)
    eixo = f.by_guid(gid).ObjectPlacement.RelativePlacement
    if direcao == "+Y":
        ax, ref = (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)
    elif direcao == "-Y":
        ax, ref = (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)
    elif direcao == "-X":
        ax, ref = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    elif direcao == "30":
        rad = math.radians(30.0)
        s, c = math.sin(rad), math.cos(rad)
        ax, ref = (s, -c, 0.0), (c, s, 0.0)
    else:
        raise ValueError(direcao)
    eixo.Axis = f.create_entity("IfcDirection", DirectionRatios=ax)
    eixo.RefDirection = f.create_entity("IfcDirection", DirectionRatios=ref)
    X.deslocar_bloco(f, gid, (-tamanho[0] / 2.0, -tamanho[1] / 2.0, -tamanho[2]))
    return gid


def _add_pilar_alinhado_30(f, pav, ox: float, oy: float):
    """Pilar alinhado ao quadro 30 graus, cruzando w=0 em (ox, oy)."""
    el = X.caixa(f, "IfcColumn", "PilarCorte", 0.0, 0.0, 0.0, 0.4, 0.4, 2.8)
    el.Representation.Representations[0].Items[0].SweptArea.Position.Location.Coordinates = (0.0, 0.0)
    rad = math.radians(30.0)
    c, s = math.cos(rad), math.sin(rad)
    eixo = f.create_entity(
        "IfcAxis2Placement3D",
        Location=X._pt(f, ox, oy, 0.0),
        Axis=f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
        RefDirection=f.create_entity("IfcDirection", DirectionRatios=(c, s, 0.0)),
    )
    el.ObjectPlacement = f.create_entity("IfcLocalPlacement", RelativePlacement=eixo)
    X.conter(f, pav, el)
    return el


def _cena_aberturas(
    tmp_path: Path,
    *,
    schema: str = "IFC4",
    direcao: str = "+Y",
    origem=(2.5, -0.02, 1.4),
    folha_y=(-0.04, 0.00),
    vidro_y=(-0.01, 0.01),
    off=(0.0, 0.0),
    unit_mm: bool = False,
    incluir_movel: bool = False,
):
    exigir()
    f, pavs = X.estrutura(schema, off=off, n_pav=1)
    ctx = f.by_type("IfcGeometricRepresentationContext")[0]
    pav = pavs[0]
    ox, oy = off

    # Parede frontal (y in [-0.15, 0.15]) com porta (folha cortada em y=-0.02) e janela (IfcMappedItem)
    par_f = X.caixa(f, "IfcWall", "ParedeFrente", ox + 0.0, oy - 0.15, 0.0, 5.0, 0.30, 2.8)
    vao_p = X.caixa(f, "IfcOpeningElement", "VaoPorta", ox + 0.8, oy - 0.25, 0.0, 1.0, 0.50, 2.1)
    porta = _add_porta_multisolido(f, ctx, ox + 0.8, oy + folha_y[0], oy + folha_y[1], z=0.0)
    vao_j = X.caixa(f, "IfcOpeningElement", "VaoJanela", ox + 2.8, oy - 0.25, 0.9, 1.2, 0.50, 1.0)
    jan_f = _add_janela_mapped(f, ctx, "JanelaFrente", ox + 2.8, oy, 0.9, largura=1.2, altura=1.0, y_vidro0=vidro_y[0], y_vidro1=vidro_y[1])

    # Parede traseira (y in [2.5, 2.8]) com janela vista em projecao (atras do plano de corte)
    par_t = X.caixa(f, "IfcWall", "ParedeTras", ox + 0.0, oy + 2.5, 0.0, 5.0, 0.30, 2.8)
    vao_jt = X.caixa(f, "IfcOpeningElement", "VaoJanelaTras", ox + 1.0, oy + 2.4, 0.9, 1.2, 0.50, 1.0)
    jan_t = _add_janela_mapped(f, ctx, "JanelaTras", ox + 1.0, oy + 2.65, 0.9, largura=1.2, altura=1.0)

    pilar = X.caixa(f, "IfcColumn", "Pilar", ox + 4.3, oy + 0.8, 0.0, 0.35, 0.35, 2.8)

    X.conter(f, pav, par_f, par_t, jan_f, jan_t, pilar)
    for par, vao, fill in ((par_f, vao_p, porta), (par_f, vao_j, jan_f), (par_t, vao_jt, jan_t)):
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=par, RelatedOpeningElement=vao, **X.kw(f))
        f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(), RelatingOpeningElement=vao, RelatedBuildingElement=fill, **X.kw(f))

    els = [par_f, vao_p, porta, vao_j, jan_f, par_t, vao_jt, jan_t, pilar]
    if direcao == "-X":
        p_lat = X.caixa(f, "IfcWall", "ParedeLat", ox + origem[0] - 0.15, oy - 0.15, 0.0, 0.30, 3.0, 2.8)
        X.conter(f, pav, p_lat)
        els.append(p_lat)
    elif direcao == "30":
        els.append(_add_pilar_alinhado_30(f, pav, ox + origem[0], oy + origem[1]))
    if incluir_movel:
        movel = X.caixa(f, X.MOVEL[schema], "Movel", ox + 1.8, oy + 1.2, 0.0, 0.8, 0.6, 0.75)
        X.conter(f, pav, movel)
        els.append(movel)

    gid = _criar_vista_direcao(f, direcao, origem=(ox + origem[0], oy + origem[1], origem[2]))
    esc_m = 1.0
    if unit_mm:
        for u in f.by_type("IfcSIUnit"):
            if u.UnitType == "LENGTHUNIT":
                u.Prefix = "MILLI"
        for p in f.by_type("IfcCartesianPoint"):
            p.Coordinates = tuple(float(c) * 1000.0 for c in p.Coordinates)
        for prof in f.by_type("IfcRectangleProfileDef"):
            prof.XDim *= 1000.0
            prof.YDim *= 1000.0
        for ext in f.by_type("IfcExtrudedAreaSolid"):
            ext.Depth *= 1000.0
        for blk in f.by_type("IfcBlock"):
            blk.XLength *= 1000.0
            blk.YLength *= 1000.0
            blk.ZLength *= 1000.0
        esc_m = 0.001

    arq = tmp_path / f"cena_{schema}_{direcao}.ifc"
    f.write(str(arq))
    f_lido = ifcopenshell.open(str(arq))
    els_lidos = [f_lido.by_guid(e.GlobalId) for e in els]
    ped = {
        "protocolo": 1,
        "op": "desenho",
        "arquivo": str(arq),
        "elementos": [[e.id(), e.GlobalId] for e in els_lidos],
        "threads": 1,
        "vista": {"tipo": "CORTE", "guid": gid, "escala": esc_m},
    }
    m = placement.get_local_placement(f_lido.by_guid(gid).ObjectPlacement)
    Q = SimpleNamespace(
        origem=np.array(m[:3, 3], float) * esc_m,
        u=np.array(m[:3, 0], float),
        v=np.array(m[:3, 1], float),
        w=np.array(m[:3, 2], float),
    )
    st = ifcopenshell.geom.settings()
    st.set(st.USE_WORLD_COORDS, True)
    malhas = []
    for e in els_lidos:
        if e.is_a("IfcOpeningElement"):
            continue
        sh = ifcopenshell.geom.create_shape(st, e)
        malhas.append((np.array(sh.geometry.verts, float).reshape(-1, 3), np.array(sh.geometry.faces, np.int64).reshape(-1, 3)))
    return SimpleNamespace(
        arq=arq,
        f=f_lido,
        gid=gid,
        ped=ped,
        Q=Q,
        malhas=malhas,
        els={e.Name: e for e in els_lidos},
    )


def _confere_linhas(ref, r, malhas, Q, minimo=0.99):
    a, b = _segs(_svg_hlr(ref["svg"])[0]), _segs(_svg_hlr(r["svg"])[0])
    assert len(a) and len(b), "sem linhas"
    cop, resto = [], []
    for m in malhas:
        c, rs = _coplanares(_no_quadro(Q, m))
        cop.append(c)
        resto.append(rs)
    cop, resto = np.concatenate(cop), np.concatenate(resto)
    p, w = _amostra(a)
    ficar = ~((_dist(p, cop) <= TOL) & (_dist(p, resto) > TOL))
    cob_hlr = float(w[ficar & (_dist(p, b) <= TOL)].sum() / w[ficar].sum())
    assert cob_hlr >= minimo, f"linha do HLR faltando no motor ({cob_hlr:.4f})"
    cob_mot = _cobertura(b, a)
    assert cob_mot >= minimo, f"linha sobrando no motor ({cob_mot:.4f})"


def _confere_tampas(ref, r):
    cr, cm = _cortes(ref["svg"]), _cortes(r["svg"])
    assert cr, "HLR sem tampas"
    assert set(cm) == set(cr), f"grupos de corte diferem: {set(cr) ^ set(cm)}"
    for g, ge in cr.items():
        assert ge.area > 0 and abs(cm[g].area - ge.area) <= 0.01 * ge.area, f"área tampa {g}: {cm[g].area} x {ge.area}"
        assert cm[g].symmetric_difference(ge).area <= 0.01 * ge.area, f"tampa {g} difere do HLR"


# ---------------------------------------------------------------- Bloco 1: Contrato & AST
def test_bloco1_contrato_gerar_corte_e_chave(tmp_path):
    p = inspect.signature(CO.gerar_corte).parameters
    assert "motor_aberturas" in p
    assert p["motor_aberturas"].kind is inspect.Parameter.KEYWORD_ONLY
    assert p["motor_aberturas"].default is None

    f, gid, *_ = _modelo_sintetico_corte("IFC4")
    for invalido in (1, 0, "sim", "", 1.0, [], (True,)):
        esp = ExecutorEspiao()
        with pytest.raises(ValueError):
            CO.gerar_corte(f, gid, motor_aberturas=invalido, executor=esp)
        assert not esp.pedidos_desenho

    pedidos = []
    for val in (None, True, False):
        esp = ExecutorEspiao()
        CO.gerar_corte(f, gid, motor_visivel=True, motor_aberturas=val, executor=esp)
        ped = esp.pedidos_desenho[0]
        if val is None:
            assert "motor_aberturas" not in ped
        else:
            assert ped["motor_aberturas"] is val
        pedidos.append(ped)

    cd = CD.CacheDesenho(tmp_path / "cache")
    ch_none = cd.chave(f, pedidos[0])
    ch_true = cd.chave(f, pedidos[1])
    ch_false = cd.chave(f, pedidos[2])
    assert ch_true != ch_none and ch_true != ch_false and ch_false != ch_none


def test_bloco1_gerente_motor_padrao_liga_por_padrao_e_respeita_env_e_kwarg(monkeypatch):
    vistos = []

    def fake_gerar_corte(ifc, guid, **kw):
        vistos.append(dict(kw))
        return SimpleNamespace(svg="<svg/>", n_paths=0, tempos={}, caixas=(), em_cache=())

    monkeypatch.setattr(CO, "gerar_corte", fake_gerar_corte)
    monkeypatch.delenv("OBIM_CORTE_HIBRIDO", raising=False)
    G._motor_padrao("corte", object(), "G1", {}, cancelar=threading.Event(), progresso=lambda _: None, cache=None)
    assert vistos[-1]["motor_visivel"] is True and vistos[-1]["motor_aberturas"] is True

    G._motor_padrao("corte", object(), "G1", {"motor_aberturas": False}, cancelar=threading.Event(), progresso=lambda _: None, cache=None)
    assert vistos[-1]["motor_aberturas"] is False

    monkeypatch.setenv("OBIM_CORTE_HIBRIDO", "0")
    G._motor_padrao("corte", object(), "G1", {}, cancelar=threading.Event(), progresso=lambda _: None, cache=None)
    assert vistos[-1]["motor_aberturas"] is False

    G._motor_padrao("corte", object(), "G1", {"motor_aberturas": True}, cancelar=threading.Event(), progresso=lambda _: None, cache=None)
    assert vistos[-1]["motor_aberturas"] is True


def test_bloco1_ast_corte_py_sem_imports_proibidos():
    arq = Path(__file__).resolve().parent.parent / "app" / "openbim_app" / "desenho" / "corte.py"
    arvore = ast.parse(arq.read_text(encoding="utf-8"), filename=str(arq))
    proibidos = {"os", "sqlite3", "cache_geometria", "cache_leitura", "ifcopenshell.geom", "geom", "serializers"}
    achados = set()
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
    assert not achados, f"corte.py importou modulos proibidos: {sorted(achados)}"


# ---------------------------------------------------------------- Bloco 2: Equivalencia geometrica vs OCCT HLR
@pytest.mark.parametrize("schema", ["IFC4", "IFC2X3"])
@pytest.mark.parametrize(
    "direcao,origem",
    [
        ("+Y", (2.5, -0.02, 1.4)),
        ("-Y", (2.5, -0.02, 1.4)),
        ("-X", (5.2, 1.2, 1.4)),
        ("30", (5.3, -0.5, 1.4)),
    ],
)
def test_bloco2_equivalencia_hlr_direcoes_e_esquemas(tmp_path, monkeypatch, schema, direcao, origem):
    c = _cena_aberturas(tmp_path, schema=schema, direcao=direcao, origem=origem)

    ref = D.processar(copy.deepcopy(c.ped))
    assert ref["ok"], ref.get("erro")

    lin = _espia(monkeypatch, "linhas_visiveis_vista")
    sec = _espia(monkeypatch, "secao_plana")
    iter_hlr = []
    real_iter = ifcopenshell.geom.iterator

    def spy_iter(st, f, threads, include=None, **kw):
        try:
            eh_hlr = bool(st.get("svg-project"))
        except Exception:
            eh_hlr = False
        if eh_hlr:
            iter_hlr.append([el.id() for el in (include or ())])
        return real_iter(st, f, threads, include=include, **kw)

    monkeypatch.setattr(ifcopenshell.geom, "iterator", spy_iter)

    r1 = D.processar({**copy.deepcopy(c.ped), "motor_visivel": True, "motor_aberturas": True})
    sec_r1 = len(sec)
    r2 = D.processar({**copy.deepcopy(c.ped), "motor_visivel": True, "motor_aberturas": True})
    assert r1["ok"] and r2["ok"]
    assert r1["svg"] == r2["svg"], "motor híbrido deve ser determinístico"

    mp = set(r1["motor_pecas"])
    for nome in ("ParedeFrente", "Porta", "JanelaFrente", "ParedeTras", "JanelaTras", "Pilar"):
        assert c.els[nome].id() in mp, f"{nome} deve ir pelo motor"
    assert iter_hlr == [[c.f.by_guid(c.gid).id()], [c.f.by_guid(c.gid).id()]], "100% no motor -> include == [ann]"

    assert r1["n_paths"] == r1["svg"].count("<path")
    assert _raiz(r1["svg"]) == _raiz(ref["svg"])
    _confere_tampas(ref, r1)
    _confere_linhas(ref, r1, c.malhas, c.Q)

    # `celula_min=0.05` repassado e `secao_plana` pulada para peças fora de w=0
    assert len(lin) >= 1 and lin[0][1]["celula_min"] == pytest.approx(0.05)
    assert sec_r1 < len(mp), "peças fora de w=0 não devem chamar secao_plana"

    # Consumidor real de estilo (`estilo.aplicar_estilo`)
    est = estilo.aplicar_estilo(r1["svg"], "1:50")
    raiz = ET.fromstring(est)
    cut_guids = {
        e.get(NS + "guid")
        for e in raiz.iter()
        if e.tag.endswith("}g") and "cut" in (e.get("class") or "").split()
    }
    assert cut_guids == set(_cortes(ref["svg"]))


# ---------------------------------------------------------------- Bloco 3: Bordas e fallback seguro
@pytest.mark.parametrize("folha_y", [(-0.04, 0.00), (0.00, 0.04)])
def test_bloco3_folha_e_vidro_coplanar_w0_cai_para_hlr(tmp_path, folha_y):
    c = _cena_aberturas(
        tmp_path,
        schema="IFC4",
        direcao="+Y",
        origem=(2.5, 0.00, 1.4),
        folha_y=folha_y,
        vidro_y=folha_y,
    )
    ref = D.processar(copy.deepcopy(c.ped))
    r = D.processar({**copy.deepcopy(c.ped), "motor_visivel": True, "motor_aberturas": True})
    assert ref["ok"] and r["ok"]

    mp = set(r["motor_pecas"])
    assert c.els["ParedeFrente"].id() in mp
    assert c.els["Porta"].id() not in mp, "porta com folha coplanar em w=0 deve cair no HLR"
    assert c.els["JanelaFrente"].id() not in mp, "janela com vidro coplanar em w=0 deve cair no HLR"
    _confere_tampas(ref, r)
    # Motor e HLR nao se ocultam entre si (contrato T19d2): toda linha do HLR de referencia esta presente
    a, b = _segs(_svg_hlr(ref["svg"])[0]), _segs(_svg_hlr(r["svg"])[0])
    assert _cobertura(a, b) >= 0.99


@pytest.mark.parametrize("onde", ["linhas_visiveis_vista", "secao_plana"])
def test_bloco3_excecao_no_motor_cai_inteiro_para_hlr(tmp_path, monkeypatch, onde):
    c = _cena_aberturas(tmp_path)
    arq, pasta, f2 = _salvar_e_construir(tmp_path, c.f, nome="exc_cache.ifc")
    ped_base = {
        **copy.deepcopy(c.ped),
        "arquivo": str(arq),
        "elementos": [[f2.by_guid(e.GlobalId).id(), e.GlobalId] for e in c.els.values()],
    }
    ref = D.processar(copy.deepcopy(ped_base))
    _espia(monkeypatch, onde, quebra_na=1)
    r = D.processar({**copy.deepcopy(ped_base), "motor_visivel": True, "motor_aberturas": True, "pasta_cache_geometria": str(pasta)})
    assert r["ok"] is True
    assert r["motor_pecas"] == []
    assert r["n_pecas_cache"] == 0 and r["n_pecas_fallback"] == 0
    assert r["svg"] == ref["svg"]


@pytest.mark.parametrize("onde", ["geometria", "motor"])
def test_bloco3_excecao_na_fase_nao_e_engolida(tmp_path, onde):
    class Cancelado(Exception):
        pass

    def fase(nome):
        if nome == onde:
            raise Cancelado("cancelado")

    c = _cena_aberturas(tmp_path)
    r = D.processar({**copy.deepcopy(c.ped), "motor_visivel": True, "motor_aberturas": True}, fase)
    assert r["ok"] is False and r["erro"]["tipo"] == "Cancelado"


def test_bloco3_faixas_2_desliga_motor_aberturas(tmp_path, monkeypatch):
    c = _cena_aberturas(tmp_path)
    # Sem caixas_coords completo -> _corte_em_faixas cai em normal() mantendo faixas=2
    # Tambem testamos com caixas_coords completo e rodar_filho em memoria
    monkeypatch.setattr(faixas, "rodar_filho", lambda q: D.processar(dict(q)))
    lin = _espia(monkeypatch, "linhas_visiveis_vista")

    st = ifcopenshell.geom.settings()
    st.set(st.USE_WORLD_COORDS, True)
    caixas_coords = {}
    for e in c.els.values():
        if e.is_a("IfcOpeningElement"):
            continue
        sh = ifcopenshell.geom.create_shape(st, e)
        vs = np.array(sh.geometry.verts, float).reshape(-1, 3)
        caixas_coords[e.id()] = [float(x) for x in (*vs.min(axis=0), *vs.max(axis=0))]

    ref = D.processar({**copy.deepcopy(c.ped), "faixas": 2, "caixas_coords": caixas_coords})
    r = D.processar(
        {**copy.deepcopy(c.ped), "faixas": 2, "caixas_coords": caixas_coords, "motor_visivel": True, "motor_aberturas": True}
    )
    assert ref["ok"] and r["ok"]
    assert lin and all("celula_min" not in k for _a, k in lin), "com faixas=2, motor_aberturas deve estar desligado"
    assert set(_cortes(r["svg"])) == set(_cortes(ref["svg"]))


@pytest.mark.parametrize(
    "off,unit_mm",
    [
        ((324550.0, 7405473.0), False),
        ((10.0, 20.0), True),
    ],
)
def test_bloco3_profundidade_curta_moveis_caixa2d_georref_e_mm(tmp_path, monkeypatch, off, unit_mm):
    c = _cena_aberturas(
        tmp_path,
        schema="IFC4",
        direcao="+Y",
        origem=(2.5, -0.02, 1.4),
        off=off,
        unit_mm=unit_mm,
        incluir_movel=True,
    )
    # profundidade_corte=1.0 corta a parede frontal e exclui ParedeTras/JanelaTras (y=2.65)
    extra = {"profundidade_corte": 1.0, "moveis_caixa2d": True}
    ref = D.processar({**copy.deepcopy(c.ped), **extra})
    iter_hlr = []
    real_iter = ifcopenshell.geom.iterator

    def spy_iter(st, f, threads, include=None, **kw):
        try:
            eh_hlr = bool(st.get("svg-project"))
        except Exception:
            eh_hlr = False
        if eh_hlr:
            iter_hlr.append([el.id() for el in (include or ())])
        return real_iter(st, f, threads, include=include, **kw)

    monkeypatch.setattr(ifcopenshell.geom, "iterator", spy_iter)
    r = D.processar({**copy.deepcopy(c.ped), "motor_visivel": True, "motor_aberturas": True, **extra})
    assert ref["ok"] and r["ok"]
    assert set(r["motor_pecas"]) == {
        c.els[n].id() for n in ("ParedeFrente", "Porta", "JanelaFrente", "ParedeTras", "JanelaTras", "Pilar")
    }
    assert iter_hlr == [[c.f.by_guid(c.gid).id()]]
    assert c.els["ParedeTras"].GlobalId not in r["svg"]
    assert c.els["JanelaTras"].GlobalId not in r["svg"]
    assert c.els["Movel"].id() in r["caixas"]
    assert c.els["Movel"].id() not in r["motor_pecas"]
    _confere_tampas(ref, r)
    if off == (324550.0, 7405473.0):
        # Em 7,4e6 m o OCCT HLR perde linhas internas do IfcMappedItem; comparamos com a cena na origem
        c0 = _cena_aberturas(tmp_path / "orig", schema="IFC4", direcao="+Y", origem=(2.5, -0.02, 1.4), incluir_movel=True)
        ref0 = D.processar({**copy.deepcopy(c0.ped), **extra})
        _confere_linhas(ref0, r, c0.malhas, c0.Q)
    else:
        _confere_linhas(ref, r, c.malhas, c.Q)


def test_bloco3_tem_face_coplanar_w0_direto_e_standardcase_e_desligado(tmp_path):
    Q = SimpleNamespace(
        origem=np.array([0.0, 0.0, 0.0]),
        u=np.array([1.0, 0.0, 0.0]),
        v=np.array([0.0, 0.0, 1.0]),
        w=np.array([0.0, -1.0, 0.0]),
    )
    assert D._tem_face_coplanar_w0(np.zeros((0, 3)), np.zeros((0, 3), np.int64), Q) is False
    assert D._tem_face_coplanar_w0(np.array([[0.0, 0.0, 0.0]]), np.zeros((0, 3), np.int64), Q) is False
    # degenerada em w=0 vs fora de w=0 vs fronteira eps=1e-6
    v_deg = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    assert D._tem_face_coplanar_w0(v_deg, np.array([[0, 0, 1]]), Q) is True
    v_lim = np.array([[0.0, 1e-6, 0.0], [1.0, -1e-6, 0.0], [0.5, 0.0, 1.0]])
    assert D._tem_face_coplanar_w0(v_lim, np.array([[0, 1, 2]]), Q) is True
    v_fora = np.array([[0.0, 1.1e-6, 0.0], [1.0, 0.0, 0.0], [0.5, 0.0, 1.0]])
    assert D._tem_face_coplanar_w0(v_fora, np.array([[0, 1, 2]]), Q) is False

    # motor_aberturas=False explicito deixa paredes com abertura, porta e janela no HLR
    c = _cena_aberturas(tmp_path / "off")
    r_off = D.processar({**copy.deepcopy(c.ped), "motor_visivel": True, "motor_aberturas": False})
    assert r_off["ok"]
    assert set(r_off["motor_pecas"]) == {c.els["Pilar"].id()}

    # IfcDoorStandardCase e IfcWindowStandardCase: coplanar cai no HLR, fora de w=0 vai ao motor
    exigir()
    f, pavs = X.estrutura("IFC4", n_pav=1)
    ctx = f.by_type("IfcGeometricRepresentationContext")[0]
    pav = pavs[0]
    porta_sc = f.create_entity("IfcDoorStandardCase", GlobalId=ifcopenshell.guid.new(), Name="PortaSC")
    porta_sc.ObjectPlacement = f.create_entity("IfcLocalPlacement", RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, 0.5, 0.0, 0.0)))
    porta_sc.Representation = f.create_entity(
        "IfcProductDefinitionShape",
        Representations=[f.create_entity("IfcShapeRepresentation", ContextOfItems=ctx, RepresentationIdentifier="Body", RepresentationType="SweptSolid", Items=[_solid_box(f, 0.0, -0.04, 0.0, 0.8, 0.04, 2.0)])],
    )
    jan_sc = f.create_entity("IfcWindowStandardCase", GlobalId=ifcopenshell.guid.new(), Name="JanelaSC")
    jan_sc.ObjectPlacement = f.create_entity("IfcLocalPlacement", RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, 2.5, 1.5, 0.9)))
    jan_sc.Representation = f.create_entity(
        "IfcProductDefinitionShape",
        Representations=[f.create_entity("IfcShapeRepresentation", ContextOfItems=ctx, RepresentationIdentifier="Body", RepresentationType="SweptSolid", Items=[_solid_box(f, 0.0, -0.05, 0.0, 1.0, 0.10, 1.0)])],
    )
    X.conter(f, pav, porta_sc, jan_sc)
    gid = _criar_vista_direcao(f, "+Y", origem=(2.0, 0.00, 1.4))
    arq = tmp_path / "stdcase.ifc"
    f.write(str(arq))
    f2 = ifcopenshell.open(str(arq))
    ped = {
        "protocolo": 1,
        "op": "desenho",
        "arquivo": str(arq),
        "elementos": [[f2.by_guid(e.GlobalId).id(), e.GlobalId] for e in (porta_sc, jan_sc)],
        "threads": 1,
        "vista": {"tipo": "CORTE", "guid": gid, "escala": 1.0},
        "motor_visivel": True,
        "motor_aberturas": True,
    }
    r_sc = D.processar(ped)
    assert r_sc["ok"]
    assert f2.by_guid(porta_sc.GlobalId).id() not in r_sc["motor_pecas"]
    assert f2.by_guid(jan_sc.GlobalId).id() in r_sc["motor_pecas"]


# ---------------------------------------------------------------- Bloco 4: Cache SQLite
def test_bloco4_cache_sqlite_parede_porta_janela(tmp_path, monkeypatch):
    c0 = _cena_aberturas(tmp_path)
    arq, pasta, f2 = _salvar_e_construir(tmp_path, c0.f, nome="cache_ab.ifc")
    ped_base = {
        **copy.deepcopy(c0.ped),
        "arquivo": str(arq),
        "elementos": [[f2.by_guid(e.GlobalId).id(), e.GlobalId] for e in c0.els.values()],
        "motor_visivel": True,
        "motor_aberturas": True,
    }
    sem_cache = D.processar(copy.deepcopy(ped_base))
    assert sem_cache["ok"] and len(sem_cache["motor_pecas"]) == 6

    chamadas_formas = []
    real_formas = silhueta.formas_do_mundo
    monkeypatch.setattr(
        silhueta,
        "formas_do_mundo",
        lambda f_, es, **k: (chamadas_formas.append([e.id() for e in es]), real_formas(f_, es, **k))[1],
    )
    com_cache = D.processar({**copy.deepcopy(ped_base), "pasta_cache_geometria": str(pasta)})
    assert com_cache["ok"]
    assert com_cache["n_pecas_cache"] == len(com_cache["motor_pecas"]) == 6
    assert com_cache["n_pecas_fallback"] == 0
    assert com_cache["queda_corte"] is None
    assert chamadas_formas == [], "com cache SQLite completo, formas_do_mundo não deve ser chamada"
    assert sorted(com_cache["enviados"]) == sorted(sem_cache["enviados"])
    assert sorted(com_cache["motor_pecas"]) == sorted(sem_cache["motor_pecas"])
    assert list(com_cache["caixas"]) == list(sem_cache["caixas"])
    assert sorted(com_cache["falhas_geometria"]) == sorted(sem_cache["falhas_geometria"])
    assert com_cache["n_paths"] == com_cache["svg"].count("<path")
    _, g_sem, _ = _extrair_svg(sem_cache["svg"])
    _, g_com, _ = _extrair_svg(com_cache["svg"])
    assert set(g_com) == set(g_sem)
    assert all(g_com[g][0] == g_sem[g][0] for g in g_sem)
    _confere_tampas(sem_cache, com_cache)
    a, b = _segs(_svg_hlr(sem_cache["svg"])[0]), _segs(_svg_hlr(com_cache["svg"])[0])
    assert _cobertura(a, b, tol=1e-5) == pytest.approx(1.0)
    assert _cobertura(b, a, tol=1e-5) == pytest.approx(1.0)


def test_bloco4_cache_sqlite_porta_coplanar_desconta_cache_e_fallback(tmp_path):
    c0 = _cena_aberturas(tmp_path / "cop", origem=(2.5, 0.00, 1.4), folha_y=(-0.04, 0.00), vidro_y=(-0.04, 0.00))
    arq, pasta, f2 = _salvar_e_construir(tmp_path / "cop", c0.f, nome="cache_cop.ifc")
    ped = {
        **copy.deepcopy(c0.ped),
        "arquivo": str(arq),
        "elementos": [[f2.by_guid(e.GlobalId).id(), e.GlobalId] for e in c0.els.values()],
        "motor_visivel": True,
        "motor_aberturas": True,
        "pasta_cache_geometria": str(pasta),
    }
    r_cache = D.processar(copy.deepcopy(ped))
    assert r_cache["ok"] and r_cache["queda_corte"] is None
    assert f2.by_guid(c0.els["Porta"].GlobalId).id() not in r_cache["motor_pecas"]
    assert r_cache["n_pecas_cache"] == len(r_cache["motor_pecas"]) == 4
    assert r_cache["n_pecas_fallback"] == 0
    assert r_cache["n_pecas_cache"] + r_cache["n_pecas_fallback"] == len(r_cache["motor_pecas"])

    # Remove apenas a Porta coplanar do SQLite -> vem do fallback e é descartada: fallback deve descontar
    _sql(pasta, "DELETE FROM ocorrencias WHERE global_id = ?", (c0.els["Porta"].GlobalId,))
    r_fb = D.processar(copy.deepcopy(ped))
    assert r_fb["ok"] and r_fb["queda_corte"] is None
    assert r_fb["n_pecas_cache"] == len(r_fb["motor_pecas"]) == 4
    assert r_fb["n_pecas_fallback"] == 0
    assert r_fb["n_pecas_cache"] + r_fb["n_pecas_fallback"] == len(r_fb["motor_pecas"])
