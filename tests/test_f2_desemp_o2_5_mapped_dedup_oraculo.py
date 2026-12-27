# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo O2-5: dedup explícito refcounted de IfcMappedItem na tesselação 3D."""
from __future__ import annotations

import inspect
import os
import time
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.geom
import ifcopenshell.guid
import numpy as np
import pytest

from openbim_app.viewport.formato_malha import LoteMalha
from openbim_app.viewport.viewport_qrhi import carregador as cr
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga
from obim_geometria import processo_malhas as pm


MM = 1000.0


def _base_ifc(esq: str = "IFC4", unidade: str = "MILLIMETRE"):
    api = ifcopenshell.api.run
    f = api("project.create_file", version=esq)
    if esq == "IFC2X3":
        p = api("owner.add_person", f)
        o = api("owner.add_organisation", f)
        api("owner.add_person_and_organisation", f, person=p, organisation=o)
        api("owner.add_application", f)
    api("root.create_entity", f, ifc_class="IfcProject", name="O2-5")
    if unidade == "MILLIMETRE":
        api("unit.assign_unit", f, length={"is_metric": True, "raw": "MILLIMETRES"})
        k = MM
    else:
        api("unit.assign_unit", f, length={"is_metric": True, "raw": "METRES"})
        k = 1.0
    ctx = api("context.add_context", f, context_type="Model")
    corpo = api(
        "context.add_context",
        f,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=ctx,
    )
    return f, corpo, k


def _mapa_caixa(f, corpo, k: float, dx=1.0, dy=0.5, dz=2.0, origin=(0.0, 0.0, 0.0)):
    if f.schema == "IFC2X3":
        pt = lambda *c: f.createIfcCartesianPoint([float(v * k) for v in c])  # noqa: E731
        perf = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(dx / 2, dy / 2)), dx * k, dy * k)
        sol = f.createIfcExtrudedAreaSolid(
            perf,
            f.createIfcAxis2Placement3D(pt(0, 0, 0)),
            f.createIfcDirection((0.0, 0.0, 1.0)),
            dz * k,
        )
        rep = f.createIfcShapeRepresentation(corpo, "Body", "SweptSolid", [sol])
    else:
        pts = f.createIfcCartesianPointList3D(
            CoordList=[
                (x * dx * k, y * dy * k, z * dz * k)
                for z in (0, 1)
                for y in (0, 1)
                for x in (0, 1)
            ]
        )
        quads = [(1, 3, 4, 2), (5, 6, 8, 7), (1, 2, 6, 5), (3, 7, 8, 4), (1, 5, 7, 3), (2, 4, 8, 6)]
        faces = [f.createIfcIndexedPolygonalFace(CoordIndex=list(q)) for q in quads]
        tfs = f.createIfcPolygonalFaceSet(Coordinates=pts, Closed=True, Faces=faces)
        rep = f.createIfcShapeRepresentation(corpo, "Body", "Tessellation", [tfs])
    origem = f.createIfcAxis2Placement3D(
        Location=f.createIfcCartesianPoint(tuple(float(v * k) for v in origin))
    )
    return f.createIfcRepresentationMap(MappingOrigin=origem, MappedRepresentation=rep)


def _inst_mapeada(
    f,
    corpo,
    mapa,
    k: float,
    *,
    nome="P",
    pos=(0.0, 0.0, 0.0),
    rot_z_deg=0.0,
    local_origin=(0.0, 0.0, 0.0),
    target_rot_z_deg=0.0,
    scale=None,
    scale2=None,
    scale3=None,
    axis1=None,
    axis2=None,
    classe="IfcWall",
):
    api = ifcopenshell.api.run
    lo = f.createIfcCartesianPoint(tuple(float(v * k) for v in local_origin))
    if axis1 is None and target_rot_z_deg:
        rad = np.radians(target_rot_z_deg)
        axis1 = (float(np.cos(rad)), float(np.sin(rad)), 0.0)
        axis2 = (float(-np.sin(rad)), float(np.cos(rad)), 0.0)
    d1 = f.createIfcDirection(axis1) if axis1 is not None else None
    d2 = f.createIfcDirection(axis2) if axis2 is not None else None
    if scale2 is not None or scale3 is not None:
        alvo = f.createIfcCartesianTransformationOperator3DnonUniform(
            Axis1=d1,
            Axis2=d2,
            LocalOrigin=lo,
            Scale=1.0 if scale is None else float(scale),
            Scale2=1.0 if scale2 is None else float(scale2),
            Scale3=1.0 if scale3 is None else float(scale3),
        )
    else:
        alvo = f.createIfcCartesianTransformationOperator3D(
            Axis1=d1,
            Axis2=d2,
            LocalOrigin=lo,
            Scale=scale,
        )
    item = f.createIfcMappedItem(MappingSource=mapa, MappingTarget=alvo)
    rep = f.createIfcShapeRepresentation(corpo, "Body", "MappedRepresentation", [item])
    p = api("root.create_entity", f, ifc_class=classe, name=nome)
    api("geometry.assign_representation", f, product=p, representation=rep)
    m = np.eye(4)
    if rot_z_deg:
        r = np.radians(rot_z_deg)
        m[:2, :2] = [[np.cos(r), -np.sin(r)], [np.sin(r), np.cos(r)]]
    m[:3, 3] = pos
    api("geometry.edit_object_placement", f, product=p, matrix=m)
    return p, item


def _carregar(caminho: Path, monkeypatch, **kw):
    monkeypatch.setenv("OBIM_CACHE_3D", "0")
    car = CarregadorMalhas(str(caminho), **kw)
    car.iniciar()
    lotes = []
    fim = time.perf_counter() + 60.0
    while time.perf_counter() < fim:
        x = car.obter(timeout=0.05)
        if isinstance(x, ResumoCarga):
            assert car.aguardar(timeout=10.0)
            return lotes, x
        if isinstance(x, LoteMalha):
            lotes.append(x)
    car.cancelar()
    raise AssertionError("CarregadorMalhas timeout")


def _extrair_por_produto(lotes):
    out = {}
    for lt in lotes:
        for o in lt.objetos:
            pid = int(o["id_step"])
            iv, nv = int(o["primeiro_vertice"]), int(o["n_vertices"])
            ii, ni = int(o["primeiro_indice"]), int(o["n_indices"])
            pos = lt.vertices["pos"][iv : iv + nv].astype(np.float64) + lt.deslocamento
            nor = lt.vertices["normal"][iv : iv + nv].astype(np.float64)
            cor = lt.vertices["cor"][iv : iv + nv]
            idx = lt.indices[ii : ii + ni].astype(np.int64) - iv
            if pid in out:
                p0, n0, c0, i0 = out[pid]
                off = len(p0)
                out[pid] = (
                    np.vstack([p0, pos]),
                    np.vstack([n0, nor]),
                    np.vstack([c0, cor]),
                    np.concatenate([i0, idx + off]),
                )
            else:
                out[pid] = (pos, nor, cor, idx)
    return out


def _baseline_mundo(caminho: Path):
    f = ifcopenshell.open(str(caminho))
    cfg = pm.config_geometria()
    it = ifcopenshell.geom.iterator(cfg, f, 1, geometry_library="hybrid-cgal-simple-opencascade")
    out = {}
    if it.initialize():
        while True:
            s = it.get()
            r = cr.produto_para_numpy(s.geometry, cr.paleta_da_peca(s.geometry))
            if r is not None:
                out[s.id] = r
            if not it.next():
                break
    return out


def _area(pos, idx):
    tri = pos[idx.reshape(-1, 3)]
    return float(np.sum(np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)) * 0.5)


def _vol_assinalado(pos, idx):
    tri = pos[idx.reshape(-1, 3)]
    return float(np.sum(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2]))) / 6.0)


# ---------- 1. Paridade geométrica (mm + LocalOrigin != 0 + rotação/translação) ----------
def test_1_paridade_geometrica_mm_local_origin_rotacao(tmp_path, monkeypatch):
    f, corpo, k = _base_ifc("IFC4", "MILLIMETRE")
    mapa = _mapa_caixa(f, corpo, k, dx=1.2, dy=0.6, dz=2.4, origin=(0.15, -0.25, 0.4))
    _inst_mapeada(f, corpo, mapa, k, nome="Rep", pos=(2.0, 3.0, 0.5), rot_z_deg=35.0,
                  local_origin=(0.5, 0.25, -0.1), target_rot_z_deg=20.0)
    _inst_mapeada(f, corpo, mapa, k, nome="C1", pos=(-4.0, 7.0, 1.5), rot_z_deg=-60.0,
                  local_origin=(-0.3, 0.8, 0.2), target_rot_z_deg=90.0)
    _inst_mapeada(f, corpo, mapa, k, nome="C2", pos=(10.0, -2.0, 3.0), rot_z_deg=145.0,
                  local_origin=(0.0, 0.0, 0.0), target_rot_z_deg=-45.0)
    arq = tmp_path / "paridade.ifc"
    f.write(str(arq))

    lotes, r = _carregar(arq, monkeypatch)
    assert r.estado == "concluido" and r.produtos_com_malha == 3 and r.sem_malha == []
    got = _extrair_por_produto(lotes)
    ref = _baseline_mundo(arq)
    assert set(got) == set(ref)
    for pid in ref:
        gp, gn, _gc, gi = got[pid]
        rp, rn, _rc, ri = ref[pid]
        assert len(gi) == len(ri)
        assert np.allclose(gp.min(axis=0), rp.min(axis=0), atol=1e-5)
        assert np.allclose(gp.max(axis=0), rp.max(axis=0), atol=1e-5)
        assert _area(gp, gi) == pytest.approx(_area(rp, ri), abs=1e-5)
        assert np.allclose(np.sort(gp, axis=0), np.sort(rp, axis=0), atol=1e-5)
        normas = np.linalg.norm(gn, axis=1)
        assert np.allclose(normas, 1.0, atol=1e-5)


# ---------- 2. Escala não-uniforme + espelhamento det(R) < 0 ----------
def test_2_escala_nao_uniforme_e_espelhamento(tmp_path, monkeypatch):
    f, corpo, k = _base_ifc("IFC4", "METRE")
    mapa = _mapa_caixa(f, corpo, k, dx=1.0, dy=0.5, dz=2.0)
    rep, _ = _inst_mapeada(f, corpo, mapa, k, nome="Rep", pos=(0.0, 0.0, 0.0))
    nu, _ = _inst_mapeada(f, corpo, mapa, k, nome="NaoUnif", pos=(5.0, 0.0, 0.0), scale=2.0, scale2=1.0, scale3=0.5)
    esp, _ = _inst_mapeada(f, corpo, mapa, k, nome="Espelho", pos=(10.0, 0.0, 0.0), axis1=(-1.0, 0.0, 0.0), axis2=(0.0, 1.0, 0.0))
    nu_esp, _ = _inst_mapeada(
        f, corpo, mapa, k, nome="NuEsp", pos=(15.0, 0.0, 0.0),
        scale=2.0, scale2=1.0, scale3=0.5, axis1=(-1.0, 0.0, 0.0), axis2=(0.0, 1.0, 0.0),
    )
    arq = tmp_path / "escala_espelho.ifc"
    f.write(str(arq))

    lotes, r = _carregar(arq, monkeypatch)
    assert r.estado == "concluido" and r.produtos_com_malha == 4
    got = _extrair_por_produto(lotes)

    # Todos devem ter volume assinalado > 0 e normais unitárias alinhadas para fora (dot > 0.999)
    for prod in (rep, nu, esp, nu_esp):
        pos, nor, _cor, idx = got[prod.id()]
        assert _vol_assinalado(pos, idx) > 0.9
        assert np.allclose(np.linalg.norm(nor, axis=1), 1.0, atol=1e-5)
        tri = pos[idx.reshape(-1, 3)]
        fn = cr._unitarias(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]))
        dots = np.sum(fn[:, None, :] * nor[idx.reshape(-1, 3)], axis=2)
        assert float(dots.min()) > 0.999

    # Não-uniforme: dx=2, dy=0.5, dz=1.0 -> área = 2*(2*0.5 + 2*1 + 0.5*1) = 7.0
    p_nu, _, _, i_nu = got[nu.id()]
    assert _area(p_nu, i_nu) == pytest.approx(7.0, abs=1e-5)
    assert np.allclose(p_nu.min(axis=0), [5.0, 0.0, 0.0], atol=1e-5)
    assert np.allclose(p_nu.max(axis=0), [7.0, 0.5, 1.0], atol=1e-5)

    # Espelhada (det < 0): x espelhado [-1, 0] + [10, 0, 0] -> [9, 10], e winding invertido vs rep
    p_esp, _, _, i_esp = got[esp.id()]
    assert np.allclose(p_esp.min(axis=0), [9.0, 0.0, 0.0], atol=1e-5)
    assert np.allclose(p_esp.max(axis=0), [10.0, 0.5, 2.0], atol=1e-5)
    assert not np.array_equal(i_esp, got[rep.id()][3])

    # Não-uniforme + espelhada: x in [13, 15], y in [0, 0.5], z in [0, 1.0], área = 7.0
    p_ne, _, _, i_ne = got[nu_esp.id()]
    assert _area(p_ne, i_ne) == pytest.approx(7.0, abs=1e-5)
    assert np.allclose(p_ne.min(axis=0), [13.0, 0.0, 0.0], atol=1e-5)
    assert np.allclose(p_ne.max(axis=0), [15.0, 0.5, 1.0], atol=1e-5)


# ---------- 3. Cores e overrides (StyledItem, Material, TypeObject) ----------
@pytest.mark.parametrize("esq", ["IFC4", "IFC2X3"])
def test_3_cores_e_overrides_nao_vazam_entre_instancias(tmp_path, monkeypatch, esq):
    api = ifcopenshell.api.run
    f, corpo, k = _base_ifc(esq, "METRE")
    mapa = _mapa_caixa(f, corpo, k, dx=1.0, dy=1.0, dz=1.0)

    def cor_mat(nome, rgb):
        mat = api("material.add_material", f, name=nome)
        st = api("style.add_style", f, name=f"St_{nome}")
        api(
            "style.add_surface_style",
            f,
            style=st,
            ifc_class="IfcSurfaceStyleShading",
            attributes={"SurfaceColour": {"Name": None, "Red": rgb[0], "Green": rgb[1], "Blue": rgb[2]}},
        )
        api(
            "style.assign_material_style",
            f,
            material=mat,
            style=st,
            context=corpo,
            should_use_presentation_style_assignment=(esq == "IFC2X3"),
        )
        return mat

    # (a) 2 plain (cinza padrão)
    p_cinza1, _ = _inst_mapeada(f, corpo, mapa, k, nome="Cinza1", pos=(0.0, 0.0, 0.0))
    p_cinza2, _ = _inst_mapeada(f, corpo, mapa, k, nome="Cinza2", pos=(2.0, 0.0, 0.0))

    # (b) 1 com IfcStyledItem no IfcMappedItem (vermelho) -> fallback
    p_red, it_red = _inst_mapeada(f, corpo, mapa, k, nome="RedStyled", pos=(4.0, 0.0, 0.0))
    st_red = api("style.add_style", f, name="Red")
    api(
        "style.add_surface_style",
        f,
        style=st_red,
        ifc_class="IfcSurfaceStyleShading",
        attributes={"SurfaceColour": {"Name": None, "Red": 1.0, "Green": 0.0, "Blue": 0.0}},
    )
    styles_red = [f.createIfcPresentationStyleAssignment([st_red])] if esq == "IFC2X3" else [st_red]
    f.createIfcStyledItem(Item=it_red, Styles=styles_red)

    # (c) 2 com IfcRelAssociatesMaterial azul
    mat_b = cor_mat("Azul", (0.0, 0.0, 1.0))
    p_blue1, _ = _inst_mapeada(f, corpo, mapa, k, nome="Blue1", pos=(6.0, 0.0, 0.0))
    p_blue2, _ = _inst_mapeada(f, corpo, mapa, k, nome="Blue2", pos=(8.0, 0.0, 0.0))
    api("material.assign_material", f, products=[p_blue1, p_blue2], material=mat_b)

    # (d) 2 com IfcTypeObject verde
    mat_g = cor_mat("Verde", (0.0, 1.0, 0.0))
    tp_g = api("root.create_entity", f, ifc_class="IfcWallType", name="TipoVerde")
    api("material.assign_material", f, products=[tp_g], material=mat_g)
    p_green1, _ = _inst_mapeada(f, corpo, mapa, k, nome="Green1", pos=(10.0, 0.0, 0.0))
    p_green2, _ = _inst_mapeada(f, corpo, mapa, k, nome="Green2", pos=(12.0, 0.0, 0.0))
    api("type.assign_type", f, related_objects=[p_green1, p_green2], relating_type=tp_g)

    arq = tmp_path / f"cores_{esq}.ifc"
    f.write(str(arq))

    lotes, r = _carregar(arq, monkeypatch)
    assert r.estado == "concluido" and r.produtos_com_malha == 7
    got = _extrair_por_produto(lotes)
    ref = _baseline_mundo(arq)
    for pid, expected_rgb in [
        (p_cinza1.id(), ref[p_cinza1.id()][2][0]),
        (p_cinza2.id(), ref[p_cinza2.id()][2][0]),
        (p_red.id(), np.array([255, 0, 0, 255], dtype=np.uint8)),
        (p_blue1.id(), np.array([0, 0, 255, 255], dtype=np.uint8)),
        (p_blue2.id(), np.array([0, 0, 255, 255], dtype=np.uint8)),
        (p_green1.id(), np.array([0, 255, 0, 255], dtype=np.uint8)),
        (p_green2.id(), np.array([0, 255, 0, 255], dtype=np.uint8)),
    ]:
        cor = got[pid][2]
        assert np.all(cor == expected_rgb), (pid, cor[0].tolist(), expected_rgb.tolist())


# ---------- 4. HasOpenings e 2 Items no Body -> fallback exato ----------
def test_4_has_openings_e_dois_items_vao_para_fallback(tmp_path, monkeypatch):
    api = ifcopenshell.api.run
    f, corpo, k = _base_ifc("IFC4", "METRE")
    mapa = _mapa_caixa(f, corpo, k, dx=2.0, dy=1.0, dz=2.0)

    # 2 instâncias normais + 1 com abertura + 1 com 2 MappedItems no Body
    _inst_mapeada(f, corpo, mapa, k, nome="G0", pos=(0.0, 0.0, 0.0))
    _inst_mapeada(f, corpo, mapa, k, nome="G1", pos=(4.0, 0.0, 0.0))
    p_open, _ = _inst_mapeada(f, corpo, mapa, k, nome="ComAbertura", pos=(8.0, 0.0, 0.0))
    vao = api("root.create_entity", f, ifc_class="IfcOpeningElement", name="Vao")
    rep_vao = api("geometry.add_wall_representation", f, context=corpo, length=0.5, height=1.0, thickness=1.5)
    api("geometry.assign_representation", f, product=vao, representation=rep_vao)
    m_vao = np.eye(4)
    m_vao[:3, 3] = (8.5, 0.5, 0.5)
    api("geometry.edit_object_placement", f, product=vao, matrix=m_vao)
    api("feature.add_feature", f, feature=vao, element=p_open)

    it_a = f.createIfcMappedItem(
        MappingSource=mapa,
        MappingTarget=f.createIfcCartesianTransformationOperator3D(LocalOrigin=f.createIfcCartesianPoint((0.0, 0.0, 0.0))),
    )
    it_b = f.createIfcMappedItem(
        MappingSource=mapa,
        MappingTarget=f.createIfcCartesianTransformationOperator3D(LocalOrigin=f.createIfcCartesianPoint((3.0, 0.0, 0.0))),
    )
    p_2items = api("root.create_entity", f, ifc_class="IfcWall", name="DoisItens")
    api(
        "geometry.assign_representation",
        f,
        product=p_2items,
        representation=f.createIfcShapeRepresentation(corpo, "Body", "MappedRepresentation", [it_a, it_b]),
    )
    m2 = np.eye(4)
    m2[:3, 3] = (14.0, 0.0, 0.0)
    api("geometry.edit_object_placement", f, product=p_2items, matrix=m2)

    arq = tmp_path / "openings_2items.ifc"
    f.write(str(arq))

    lotes, r = _carregar(arq, monkeypatch)
    assert r.estado == "concluido" and r.produtos_com_malha == 4
    got = _extrair_por_produto(lotes)
    ref = _baseline_mundo(arq)
    for pid in (p_open.id(), p_2items.id()):
        assert len(got[pid][3]) == len(ref[pid][3])
        assert _vol_assinalado(got[pid][0], got[pid][3]) == pytest.approx(_vol_assinalado(ref[pid][0], ref[pid][3]), abs=1e-4)


# ---------- 5. Singletons e grupo todo não-rígido -> fallback bit-exato ----------
def test_5_singletons_e_grupo_nao_rigido_vao_para_fallback_bit_exato(tmp_path, monkeypatch):
    f, corpo, k = _base_ifc("IFC4", "METRE")
    m_single = _mapa_caixa(f, corpo, k, dx=1.0, dy=1.0, dz=1.0)
    m_nonrigid = _mapa_caixa(f, corpo, k, dx=1.0, dy=0.5, dz=1.0)
    p_s, _ = _inst_mapeada(f, corpo, m_single, k, nome="Single", pos=(0.0, 0.0, 0.0))
    p_nr1, _ = _inst_mapeada(f, corpo, m_nonrigid, k, nome="NR1", pos=(3.0, 0.0, 0.0), scale=2.0)
    p_nr2, _ = _inst_mapeada(f, corpo, m_nonrigid, k, nome="NR2", pos=(6.0, 0.0, 0.0), axis1=(-1.0, 0.0, 0.0), axis2=(0.0, 1.0, 0.0))

    escala = 1.0
    dedup, fb = pm._agrupar_mapeados(ifcopenshell, f, f.by_type("IfcProduct"), escala)
    assert dedup == [] and {p.id() for p in fb} == {p_s.id(), p_nr1.id(), p_nr2.id()}

    arq = tmp_path / "fallback.ifc"
    f.write(str(arq))
    lotes, r = _carregar(arq, monkeypatch)
    assert r.estado == "concluido" and r.produtos_com_malha == 3
    got = _extrair_por_produto(lotes)
    ref = _baseline_mundo(arq)
    desl = lotes[0].deslocamento
    for pid in (p_s.id(), p_nr1.id(), p_nr2.id()):
        pos_esperado = (ref[pid][0] - desl).astype(np.float32).astype(np.float64) + desl
        assert np.array_equal(got[pid][0], pos_esperado)
        assert np.array_equal(got[pid][1], ref[pid][1])
        assert np.array_equal(got[pid][2], ref[pid][2])
        assert np.array_equal(got[pid][3], ref[pid][3])


# ---------- 6. _CacheMapped refcounted + liberação imediata (pico <= 1) ----------
def test_6_cache_mapped_refcounted_pico_um_e_liberacao_imediata(tmp_path):
    f, corpo, k = _base_ifc("IFC4", "METRE")
    m1 = _mapa_caixa(f, corpo, k, dx=1.0, dy=1.0, dz=1.0)
    m2 = _mapa_caixa(f, corpo, k, dx=2.0, dy=1.0, dz=1.0)
    for i in range(3):
        _inst_mapeada(f, corpo, m1, k, nome=f"A{i}", pos=(i * 3.0, 0.0, 0.0))
        _inst_mapeada(f, corpo, m2, k, nome=f"B{i}", pos=(i * 4.0, 5.0, 0.0))
    dedup, fb = pm._agrupar_mapeados(ifcopenshell, f, [p for p in f.by_type("IfcWall")], 1.0)
    assert len(dedup) == 2 and fb == []

    eventos = []

    class _CacheEspiao(pm._CacheMapped):
        def inserir(self, chave, bpos, bnor, bcor, bidx, restantes):
            super().inserir(chave, bpos, bnor, bcor, bidx, restantes)
            eventos.append(("inserir", chave, len(self), self.pico, restantes))

        def consumir(self, chave):
            res = super().consumir(chave)
            eventos.append(("consumir", chave, len(self), chave in self))
            return res

    espiao = _CacheEspiao()
    cfg_local = pm.config_geometria()
    cfg_local.set("use-world-coords", False)
    entregues = []
    sem = pm._bloco_dedup(
        ifcopenshell,
        cfg_local,
        f,
        dedup,
        {"threads": 1, "biblioteca": "hybrid-cgal-simple-opencascade"},
        lambda *a, **k: None,
        {},
        None,
        entregues.append,
        cache=espiao,
    )
    assert sem == [] and len(entregues) == 6
    assert espiao.pico == 1
    assert len(espiao) == 0
    inserts = [e for e in eventos if e[0] == "inserir"]
    consumes = [e for e in eventos if e[0] == "consumir"]
    assert len(inserts) == 2 and all(e[3] <= 1 for e in inserts)
    assert len(consumes) == 6
    # A cada grupo de 3 consumos, o 3º remove imediatamente a chave do cache (len == 0, presente == False)
    assert consumes[2][2] == 0 and consumes[2][3] is False
    assert consumes[5][2] == 0 and consumes[5][3] is False


# ---------- 7. Invariantes F5/C1/C6a + matar clone + isolado desativa dedup ----------
def test_7_invariantes_f5_c1_c6a_matar_clone_e_isolado(tmp_path, monkeypatch):
    # (a) config_geometria() preservado + 1 geom.settings( em processo_malhas.py
    assert inspect.getsource(pm).count("geom.settings(") == 1
    cfg = pm.config_geometria()
    assert cfg.get("use-world-coords") is True and cfg.get("weld-vertices") is False

    # (b) nenhum lote antes de bloco_fim + bloco com "ids" + isolado desativa dedup
    f, corpo, k = _base_ifc("IFC4", "METRE")
    m1 = _mapa_caixa(f, corpo, k, dx=1.0, dy=1.0, dz=1.0)
    p0, _ = _inst_mapeada(f, corpo, m1, k, nome="Rep", pos=(0.0, 0.0, 0.0))
    p1, _ = _inst_mapeada(f, corpo, m1, k, nome="Clone1", pos=(3.0, 0.0, 0.0))
    p2, _ = _inst_mapeada(f, corpo, m1, k, nome="Clone2", pos=(6.0, 0.0, 0.0))
    arq = tmp_path / "inv.ifc"
    f.write(str(arq))

    ev = []
    pm._converter(
        lambda t, d=None: ev.append((t, d)),
        {
            "caminho": str(arq),
            "threads": 1,
            "tamanho_bloco": 10,
            "excluir": ("IfcFeatureElementSubtraction", "IfcSpace"),
            "biblioteca": "hybrid-cgal-simple-opencascade",
            "max_bytes_lote": 8 * 1024 * 1024,
            "ids": None,
            "isolado": False,
            "desl": None,
            "por_peca": False,
            "foto": None,
        },
    )
    i_bf = next(i for i, (t, _) in enumerate(ev) if t == "bloco_fim")
    assert [t for t, _ in ev[:i_bf] if t == "lote"] == []
    bloco_msg = next(d for t, d in ev if t == "bloco")
    assert bloco_msg["ids"] == sorted([p0.id(), p1.id(), p2.id()])

    # (c) carregador: fallback sem "ids" e com "ids"
    car = CarregadorMalhas(str(arq), tamanho_bloco=2)
    car._produtos = {1: ("g1", "IfcWall", "W1", None), 2: ("g2", "IfcWall", "W2", None), 3: ("g3", "IfcWall", "W3", None)}
    car._conv = 1
    car._tratar("bloco", {"rss_mb": 10.0, "t": time.time(), "pos_emitir_mb": None, "ids": [1, 3]}, {"conv_global": 1, "filhos": 1, "blocos": []})
    assert car._bloco_ids == [1, 3]
    car._tratar("bloco", {"rss_mb": 10.0, "t": time.time(), "pos_emitir_mb": None}, {"conv_global": 2, "filhos": 1, "blocos": []})
    assert car._bloco_ids is None
    car._tratar("fim", {"tempos": {}, "pico_memoria_mb": 0.0, "mensagens": [], "pos_emitir_mb": None}, {"t": {}, "msgs": [], "pico_filho": 0.0, "picos": [None]})
    assert car._bloco_ids is None

    # (d) OBIM_TESTE_MATAR_FILHO num CLONE (não rep)
    monkeypatch.setenv("OBIM_TESTE_MATAR_FILHO", p1.GlobalId)
    lotes, r = _carregar(arq, monkeypatch)
    assert r.estado == "concluido" and r.produtos_com_malha == 3 and r.sem_malha == []
    assert any(s[0] == p1.id() for s in r.simplificadas)

    # (e) isolado=True desativa dedup (_bloco_dedup nunca chamado)
    monkeypatch.delenv("OBIM_TESTE_MATAR_FILHO", raising=False)
    monkeypatch.setattr(pm, "_bloco_dedup", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("isolado não usa dedup")))
    ev_iso = []
    pm._converter(
        lambda t, d=None: ev_iso.append((t, d)),
        {
            "caminho": str(arq),
            "threads": 1,
            "tamanho_bloco": 10,
            "excluir": ("IfcFeatureElementSubtraction", "IfcSpace"),
            "biblioteca": "hybrid-cgal-simple-opencascade",
            "max_bytes_lote": 8 * 1024 * 1024,
            "ids": None,
            "isolado": True,
            "desl": None,
            "por_peca": False,
            "foto": None,
        },
    )
    assert any(t == "lote" for t, _ in ev_iso)

    # (f) IfcMaterialConstituentSet distintos com mesmo IfcMaterial agrupam em 1 grupo + _fatiar_fallback isola > max_faces
    f_mcs, c_mcs, k_mcs = _base_ifc("IFC4", "METRE")
    mp_mcs = _mapa_caixa(f_mcs, c_mcs, k_mcs)
    mat_u = ifcopenshell.api.run("material.add_material", f_mcs, name="Unico")
    for idx_m in range(2):
        pm_i, _ = _inst_mapeada(f_mcs, c_mcs, mp_mcs, k_mcs, nome=f"M{idx_m}", pos=(idx_m * 2.0, 0.0, 0.0))
        cs = f_mcs.createIfcMaterialConstituentSet(
            MaterialConstituents=[f_mcs.createIfcMaterialConstituent(Name="C", Material=mat_u)]
        )
        f_mcs.createIfcRelAssociatesMaterial(
            GlobalId=ifcopenshell.guid.new(),
            RelatedObjects=[pm_i],
            RelatingMaterial=cs,
        )
    d_mcs, fb_mcs = pm._agrupar_mapeados(ifcopenshell, f_mcs, f_mcs.by_type("IfcWall"), 1.0)
    assert len(d_mcs) == 1 and len(d_mcs[0]["insts"]) == 2 and fb_mcs == []
    fatias = pm._fatiar_fallback(f_mcs.by_type("IfcWall"), 10, max_faces=5)
    assert [len(bl) for bl in fatias] == [1, 1]


# ---------- 8. Smoke opcional em modelo real ----------
@pytest.mark.skipif(os.environ.get("OBIM_TESTES_LENTOS") != "1", reason="requer OBIM_TESTES_LENTOS=1")
def test_8_smoke_p1_real(monkeypatch):
    p1 = Path(os.environ.get("OBIM_IFC_REFERENCIA", "ifc-de-referencia-ausente"))
    if not p1.exists():
        pytest.skip("P1 ausente")
    _, r = _carregar(p1, monkeypatch)
    assert r.estado == "concluido" and r.erro is None and r.produtos_com_malha == 785
