# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-DESEMP B2:
1. Default intacto (`selecao.CATEGORIAS_PADRAO_PLANTA_OCULTAS` e `gerar_planta`/`gerar_corte` com `ocultar_secundarias=True`).
2. Contrato `LigacaoPlanta`: `CATEGORIAS_PLANTA_UI_OCULTAS`, `pedir_completo` com `ocultar_secundarias=False`,
   `IfcRailing` na planta UI e fora do híbrido (`eh_hibrido_movel` False em IFC4 e IFC2X3).
3. Camadas na UI (`PopoverCamadas` na janela real + `GerenteFalso` + `CenaFalsa`):
   marcar/desmarcar "Guarda-corpos" (`IfcRailing`) sem novo pedido ao gerente, ocultar antes de abrir e "Mostrar tudo".
4. O2-6 parede tangente em `w = 0` (`IfcWall` e `IfcWallStandardCase`, lados `(-0.30, 0.0)` e `(0.0, 0.30)`,
   parede cruzando `w = 0` com face interna coplanar, parede afastada, cache SQLite e `motor_aberturas=False`).
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.guid
import ifcopenshell.util.placement as placement
import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import s06_t07_aux as X
import s06_t07b_aux as B
from s05_conteudo_aux import _limpa, exigir  # noqa: F401
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_desemp_o2_6_corte_prancha_oraculo import _confere_linhas, _confere_tampas, _criar_vista_direcao, _solid_box
from test_f2_v2d_c7_oraculo import CenaFalsa, _pastas_isoladas, erros  # noqa: F401
from test_f2_v2d_c8c_oraculo import GerenteFalso, completo_de, leve_de
from test_s06_t15a_pecas_finas_oraculo import SECUNDARIAS_ESPERADAS, _modelo_sintetico_t15a
from test_s06_t15d_corte_secundarias_oraculo import _modelo_sintetico_corte
from test_s06_t27b_corte_cache_oraculo import _salvar_e_construir, _sql

RAIZ = Path(__file__).resolve().parent.parent
GEOMETRIA = RAIZ / "geometria"
if str(GEOMETRIA) not in sys.path:
    sys.path.insert(0, str(GEOMETRIA))

from obim_geometria import desenho as D
from obim_geometria import local
from openbim_app import autosave as A, novo_projeto as NP, paredes as PA, vistas_ifc as V
from openbim_app.desenho import corte, planta, selecao
from openbim_app.planta2d import ligacao
from openbim_app.transacao import Resumo


# ---------------------------------------------------------------------------
# Bloco 1: Default intacto em selecao, gerar_planta e gerar_corte
# ---------------------------------------------------------------------------
def test_bloco1_default_intacto_oculta_as_4_secundarias():
    assert selecao.CATEGORIAS_PADRAO_PLANTA_OCULTAS == (
        "IfcMember",
        "IfcPlate",
        "IfcMechanicalFastener",
        "IfcRailing",
    )

    f_pl, gid_pl, _pav_pl, els_pl = _modelo_sintetico_t15a("IFC4")
    res_pl = planta.gerar_planta(f_pl, gid_pl, executor=local.executar)
    assert res_pl.selecao.ids == (els_pl["IfcWall"].id(),)
    assert els_pl["IfcWall"].GlobalId in res_pl.svg
    for cls in SECUNDARIAS_ESPERADAS:
        assert els_pl[cls].id() not in res_pl.selecao.ids
        assert B.grupo(res_pl.svg, els_pl[cls].GlobalId) is None
        assert res_pl.selecao.ocultos_por_classe.get(cls) == 1

    f_ct, gid_ct, _pav_ct, els_ct = _modelo_sintetico_corte("IFC4")
    res_ct = corte.gerar_corte(f_ct, gid_ct, executor=local.executar)
    assert res_ct.selecao.ids == (els_ct["IfcWall"].id(),)
    assert els_ct["IfcWall"].GlobalId in res_ct.svg
    for cls in SECUNDARIAS_ESPERADAS:
        assert els_ct[cls].id() not in res_ct.selecao.ids
        assert B.grupo(res_ct.svg, els_ct[cls].GlobalId) is None
        assert res_ct.selecao.ocultos_por_classe.get(cls) == 1


def _criar_casa_com_elementos(tmp_path: Path, nome_dir: str, specs: tuple[tuple, ...]):
    obra = tmp_path / nome_dir
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    pr_prep = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=tmp_path / "local")
    try:
        with pr_prep.sessao.escrever() as esc, pr_prep.historico.transacao(esc, rotulo=f"prep_{nome_dir}"):
            f_ed = esc.arquivo
            k = PA._k(f_ed)
            terreo = next(n for n in f_ed.by_type("IfcBuildingStorey") if n.Name == "Térreo")
            ents = {
                cls: X.caixa(f_ed, cls, nome, x * k, y * k, z * k, dx * k, dy * k, dz * k)
                for cls, nome, x, y, z, dx, dy, dz in specs
            }
            X.conter(f_ed, terreo, *ents.values())
            guids = {cls: e.GlobalId for cls, e in ents.items()}
        pr_prep.autosave.gravar_normal()
    finally:
        pr_prep.diario.fechar()
        pr_prep.trava.soltar()
        pr_prep.historico.encerrar()
    return casa, guids


# ---------------------------------------------------------------------------
# Bloco 2: Contrato LigacaoPlanta + gerar_planta UI + eh_hibrido_movel
# ---------------------------------------------------------------------------
def test_bloco2_contrato_ligacao_ui_ocultas_e_railing_fora_hibrido(tmp_path, monkeypatch, erros):
    assert ligacao.CATEGORIAS_PLANTA_UI_OCULTAS == (
        "IfcMember",
        "IfcPlate",
        "IfcMechanicalFastener",
    )

    # eh_hibrido_movel(railing) is False em IFC4 e IFC2X3
    for schema in ("IFC4", "IFC2X3"):
        f, (pav, _) = X.estrutura(schema)
        railing = X.caixa(f, "IfcRailing", f"GC_{schema}", 0.0, 0.0, 0.0, 1.0, 0.1, 1.1)
        X.conter(f, pav, railing)
        assert ligacao.eh_hibrido_movel(railing) is False
        assert ligacao.eh_hibrido_movel(railing, zmax_local=1.1, z_c_local=1.2) is False

    # Janela com IfcWall, IfcRailing, IfcMember, IfcPlate, IfcMechanicalFastener
    exigir()
    casa, guids = _criar_casa_com_elementos(
        tmp_path,
        "obra_b2",
        (
            ("IfcWall", "ParedeUI", 0.0, 0.0, 0.0, 3.0, 0.2, 2.8),
            ("IfcRailing", "GuardaCorpoUI", 4.0, 0.0, 0.0, 1.5, 0.1, 1.5),
            ("IfcMember", "MontanteUI", 6.5, 0.0, 0.0, 0.1, 0.1, 2.8),
            ("IfcPlate", "ChapaUI", 7.5, 0.0, 0.0, 0.5, 0.05, 2.8),
            ("IfcMechanicalFastener", "ParafusoUI", 8.5, 0.0, 0.0, 0.1, 0.1, 2.8),
        ),
    )

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        ger = GerenteFalso()
        monkeypatch.setattr(w, "gerente_planta", lambda: ger)
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        cena = CenaFalsa()
        monkeypatch.setattr(w.viewport_3d, "_cena", cena)
        monkeypatch.setattr(w.viewport_3d, "amostras_relogio_ms", lambda: ([], 0.0))
        w._aplicar_resumo(Resumo((), tuple(guids.values()), (), (), (), ()))
        assert w.aguardar_3d(15.0)

        with w.projeto.sessao.ler() as a:
            vista = next(x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA" and x["nome"] == "Planta Térreo")
        w.abrir_planta(vista)
        lig = w.ligacao_planta(vista["gid"])
        assert lig is not None and lig.aguardar(15.0) and lig.pronta()
        assert _aguardar(lambda: len(ger.da_vista(lig.gid)) >= 1, 5.0)

        p = ger.da_vista(lig.gid)[-1]
        assert p.opcoes.get("ocultar_secundarias") is False
        assert tuple(p.opcoes.get("categorias_ocultas") or ()) == ligacao.CATEGORIAS_PLANTA_UI_OCULTAS
        assert guids["IfcRailing"] not in lig._hibrido_guids
        assert guids["IfcRailing"] not in lig._hibrido_pendentes

        with w.projeto.sessao.ler() as a:
            res = planta.gerar_planta(
                a,
                lig.gid,
                ocultar_secundarias=p.opcoes["ocultar_secundarias"],
                categorias_ocultas=p.opcoes["categorias_ocultas"],
                executor=local.executar,
            )
            wall_id = a.by_guid(guids["IfcWall"]).id()
            rail_id = a.by_guid(guids["IfcRailing"]).id()
            ocultos_ids = {cls: a.by_guid(guids[cls]).id() for cls in ligacao.CATEGORIAS_PLANTA_UI_OCULTAS}

        assert wall_id in res.selecao.ids and rail_id in res.selecao.ids
        assert guids["IfcWall"] in res.svg and guids["IfcRailing"] in res.svg
        assert B.grupo(res.svg, guids["IfcWall"]) is not None
        assert B.grupo(res.svg, guids["IfcRailing"]) is not None
        for cls, eid in ocultos_ids.items():
            assert eid not in res.selecao.ids
            assert guids[cls] not in res.svg
            assert B.grupo(res.svg, guids[cls]) is None
            assert res.selecao.ocultos_por_classe.get(cls) == 1
        assert "IfcRailing" not in res.selecao.ocultos_por_classe
        assert erros == []


# ---------------------------------------------------------------------------
# Bloco 3: Camadas na UI (PopoverCamadas + IfcRailing)
# ---------------------------------------------------------------------------
def _item_camada(pop, classe: str):
    for i in range(pop.lista.count()):
        it = pop.lista.item(i)
        if it.data(Qt.ItemDataRole.UserRole) == classe:
            return it
    return None


def _alternar_camada_por_clique(pop, classe: str):
    it = _item_camada(pop, classe)
    assert it is not None, f"Categoria {classe} ausente em PopoverCamadas"
    pop.lista.scrollToItem(it)
    r = pop.lista.visualItemRect(it)
    QTest.mouseClick(pop.lista.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(60, r.center().y()))
    QApplication.processEvents()
    return it


def _gerar_svg_planta(w, gid: str) -> str:
    with w.projeto.sessao.ler() as a:
        return planta.gerar_planta(
            a,
            gid,
            ocultar_secundarias=False,
            categorias_ocultas=ligacao.CATEGORIAS_PLANTA_UI_OCULTAS,
            executor=local.executar,
        ).svg


def test_bloco3_camadas_ui_guarda_corpos_leve_completo_ocultar_e_mostrar_tudo(tmp_path, monkeypatch, erros):
    exigir()
    casa, guids = _criar_casa_com_elementos(
        tmp_path,
        "obra_b3",
        (
            ("IfcWall", "ParedeCamada", 0.0, 0.0, 0.0, 3.0, 0.2, 2.8),
            ("IfcRailing", "GuardaCorpoCamada", 0.0, 2.0, 0.0, 2.5, 0.1, 1.5),
        ),
    )
    g_wall, g_rail = guids["IfcWall"], guids["IfcRailing"]

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        ger = GerenteFalso()
        monkeypatch.setattr(w, "gerente_planta", lambda: ger)
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        cena = CenaFalsa()
        monkeypatch.setattr(w.viewport_3d, "_cena", cena)
        monkeypatch.setattr(w.viewport_3d, "amostras_relogio_ms", lambda: ([], 0.0))
        w._aplicar_resumo(Resumo((), (g_wall, g_rail), (), (), (), ()))
        assert w.aguardar_3d(15.0)

        with w.projeto.sessao.ler() as a:
            vista = next(x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA" and x["nome"] == "Planta Térreo")

        # 1) IfcRailing marcado (padrao): entra na CamadaLeve antes do completo
        w.abrir_planta(vista)
        lig = w.ligacao_planta(vista["gid"])
        assert lig is not None and lig.aguardar(15.0) and lig.pronta()
        assert _aguardar(lambda: len(ger.da_vista(lig.gid)) == 1, 5.0)
        assert g_rail in lig.camada.guids()
        assert leve_de(lig, g_rail), "IfcRailing deve aparecer na CamadaLeve antes do completo"
        assert g_wall in lig.camada.guids()

        # Apos completo: vai para camada == "completo" sem duplicar no leve
        p1 = ger.da_vista(lig.gid)[0]
        ger.responder(p1, _gerar_svg_planta(w, lig.gid))
        assert lig.aguardar(15.0)
        assert leve_de(lig, g_rail) == []
        assert completo_de(lig, g_rail), "IfcRailing deve migrar para camada == 'completo'"

        # 2) Desmarcar "Guarda-corpos" no PopoverCamadas -> some na hora sem novo pedido ao gerente
        pedidos_antes = len(ger.pedidos)
        pop = w.controle_visibilidade.abrir_camadas(w.abas.botao_camadas)
        assert pop is not None
        pop.show()
        QApplication.processEvents()
        it = _item_camada(pop, "IfcRailing")
        assert it is not None and it.text() == "Guarda-corpos" and it.checkState() == Qt.CheckState.Checked
        _alternar_camada_por_clique(pop, "IfcRailing")
        assert it.checkState() == Qt.CheckState.Unchecked
        assert g_rail not in {c.guid for c in lig.widget.comandos_desenho()}
        assert g_wall in {c.guid for c in lig.widget.comandos_desenho()}
        assert len(ger.pedidos) == pedidos_antes

        # 3) Remarcar "Guarda-corpos" -> volta na hora (camada == "completo"), sem novo pedido
        _alternar_camada_por_clique(pop, "IfcRailing")
        assert it.checkState() == Qt.CheckState.Checked
        assert completo_de(lig, g_rail) and leve_de(lig, g_rail) == []
        assert len(ger.pedidos) == pedidos_antes

        # 4) Ocultar IfcRailing antes de abrir a planta -> nasce oculto na leve e apos _completo
        _alternar_camada_por_clique(pop, "IfcRailing")
        pop.close()
        assert w.fechar_aba(w.abas.indice_da_vista(lig.gid))
        w._cache_completo.clear()

        w.abrir_planta(vista)
        lig2 = w.ligacao_planta(vista["gid"])
        assert lig2 is not None and lig2.aguardar(15.0) and lig2.pronta()
        assert _aguardar(lambda: len(ger.da_vista(lig2.gid)) >= 2, 5.0)
        assert g_rail not in {c.guid for c in lig2.widget.comandos_desenho()}

        p2 = ger.da_vista(lig2.gid)[-1]
        ger.responder(p2, _gerar_svg_planta(w, lig2.gid))
        assert lig2.aguardar(15.0)
        assert g_rail not in {c.guid for c in lig2.widget.comandos_desenho()}

        # 5) "Mostrar tudo" -> reexibe IfcRailing imediatamente sem novo pedido
        pedidos_antes2 = len(ger.pedidos)
        pop2 = w.controle_visibilidade.abrir_camadas(w.abas.botao_camadas)
        assert pop2 is not None
        pop2.show()
        QApplication.processEvents()
        pop2.btn_mostrar_tudo.click()
        QApplication.processEvents()
        pop2.close()
        assert completo_de(lig2, g_rail) and leve_de(lig2, g_rail) == []
        assert len(ger.pedidos) == pedidos_antes2
        assert erros == []


# ---------------------------------------------------------------------------
# Bloco 4: O2-6 parede tangente em w = 0
# ---------------------------------------------------------------------------
def _parede_dois_solidos(f, nome: str, x: float, y0: float, y_mid: float, y1: float, dx: float = 1.6, dz: float = 2.8):
    """IfcWall cruzando w=0 com face interna coplanar em w=y_mid."""
    ctx = f.by_type("IfcGeometricRepresentationContext")[0]
    s1 = _solid_box(f, 0.0, y0, 0.0, dx, y_mid - y0, dz)
    s2 = _solid_box(f, 0.0, y_mid, 0.0, dx, y1 - y_mid, dz)
    rep = f.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=ctx,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[s1, s2],
    )
    w = X.elemento(f, "IfcWall", nome)
    w.ObjectPlacement = f.create_entity(
        "IfcLocalPlacement",
        RelativePlacement=f.create_entity("IfcAxis2Placement3D", Location=X._pt(f, x, 0.0, 0.0)),
    )
    w.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[rep])
    return w


def _cena_parede_tangente(tmp_path: Path, lado: tuple[float, float], cls_tan: str, *, incluir_extras: bool = True):
    exigir()
    f, pavs = X.estrutura("IFC4", n_pav=1)
    pav = pavs[0]
    y0, y1 = lado
    tan = X.caixa(f, cls_tan, "ParedeTangente", 0.2, y0, 0.0, 1.8, y1 - y0, 2.8)
    els = [tan]
    if incluir_extras:
        cruz = _parede_dois_solidos(f, "ParedeCruzando", 2.4, -0.15, 0.0, 0.15, dx=1.4)
        afast = X.caixa(f, "IfcWall", "ParedeAfastada", 4.2, -3.0, 0.0, 1.6, 0.30, 2.8)
        els.extend([cruz, afast])
    X.conter(f, pav, *els)
    gid = _criar_vista_direcao(f, "-Y", origem=(3.0, 0.0, 1.4), tamanho=(10.0, 6.0, 6.0))
    arq = tmp_path / f"tan_{cls_tan}_{y0}_{y1}.ifc"
    f.write(str(arq))
    f2 = ifcopenshell.open(str(arq))
    els2 = [f2.by_guid(e.GlobalId) for e in els]
    ped = {
        "protocolo": 1,
        "op": "desenho",
        "arquivo": str(arq),
        "elementos": [[e.id(), e.GlobalId] for e in els2],
        "threads": 1,
        "vista": {"tipo": "CORTE", "guid": gid, "escala": 1.0},
    }
    m = placement.get_local_placement(f2.by_guid(gid).ObjectPlacement)
    Q = SimpleNamespace(
        origem=np.array(m[:3, 3], float),
        u=np.array(m[:3, 0], float),
        v=np.array(m[:3, 1], float),
        w=np.array(m[:3, 2], float),
    )
    st = ifcopenshell.geom.settings()
    st.set(st.USE_WORLD_COORDS, True)
    malhas = []
    for e in els2:
        sh = ifcopenshell.geom.create_shape(st, e)
        malhas.append((np.array(sh.geometry.verts, float).reshape(-1, 3), np.array(sh.geometry.faces, np.int64).reshape(-1, 3)))
    return SimpleNamespace(arq=arq, f=f2, gid=gid, ped=ped, Q=Q, malhas=malhas, els={e.Name: e for e in els2})


@pytest.mark.parametrize("lado", [(-0.30, 0.0), (0.0, 0.30)])
@pytest.mark.parametrize("cls_tan", ["IfcWall", "IfcWallStandardCase"])
def test_bloco4_parede_tangente_w0_lados_classes_e_cobertura(tmp_path, monkeypatch, lado, cls_tan):
    c = _cena_parede_tangente(tmp_path, lado, cls_tan)
    ref = D.processar(copy.deepcopy(c.ped))
    assert ref["ok"]

    iter_hlr = []
    real_iter = ifcopenshell.geom.iterator

    def spy_iter(st, f, threads, include=None, **kw):
        try:
            eh_hlr = bool(st.get("svg-project"))
        except Exception:
            eh_hlr = False
        if eh_hlr and include is not None:
            iter_hlr.append([el.id() for el in include])
        return real_iter(st, f, threads, include=include, **kw)

    monkeypatch.setattr(ifcopenshell.geom, "iterator", spy_iter)
    r = D.processar({**copy.deepcopy(c.ped), "motor_visivel": True, "motor_aberturas": True})
    assert r["ok"]

    id_tan = c.els["ParedeTangente"].id()
    id_cruz = c.els["ParedeCruzando"].id()
    id_afast = c.els["ParedeAfastada"].id()
    id_ann = c.f.by_guid(c.gid).id()

    assert id_tan not in r["motor_pecas"]
    assert id_cruz in r["motor_pecas"]
    assert id_afast in r["motor_pecas"]
    assert iter_hlr == [[id_tan, id_ann]]
    assert c.els["ParedeTangente"].GlobalId in r["svg"]
    _confere_tampas(ref, r)
    _confere_linhas(ref, r, c.malhas, c.Q, minimo=0.99)


def test_bloco4_parede_tangente_sqlite_cache_e_motor_aberturas_desligado(tmp_path):
    c0 = _cena_parede_tangente(tmp_path / "base", (-0.30, 0.0), "IfcWall")
    arq, pasta, f2 = _salvar_e_construir(tmp_path / "cache", c0.f, nome="cache_tan.ifc")
    ped_base = {
        **copy.deepcopy(c0.ped),
        "arquivo": str(arq),
        "elementos": [[f2.by_guid(e.GlobalId).id(), e.GlobalId] for e in c0.els.values()],
        "motor_visivel": True,
        "motor_aberturas": True,
    }
    r_cache = D.processar({**copy.deepcopy(ped_base), "pasta_cache_geometria": str(pasta)})
    assert r_cache["ok"] and r_cache["queda_corte"] is None
    assert f2.by_guid(c0.els["ParedeTangente"].GlobalId).id() not in r_cache["motor_pecas"]
    assert f2.by_guid(c0.els["ParedeCruzando"].GlobalId).id() in r_cache["motor_pecas"]
    assert f2.by_guid(c0.els["ParedeAfastada"].GlobalId).id() in r_cache["motor_pecas"]
    assert r_cache["n_pecas_cache"] == len(r_cache["motor_pecas"]) == 2
    assert r_cache["n_pecas_fallback"] == 0
    assert r_cache["n_pecas_cache"] + r_cache["n_pecas_fallback"] == len(r_cache["motor_pecas"])

    # Apagar so a parede tangente de ocorrencias -> cai no fallback e e descartada -> desconta n_pecas_fallback
    _sql(pasta, "DELETE FROM ocorrencias WHERE global_id = ?", (c0.els["ParedeTangente"].GlobalId,))
    r_fb = D.processar({**copy.deepcopy(ped_base), "pasta_cache_geometria": str(pasta)})
    assert r_fb["ok"] and r_fb["queda_corte"] is None
    assert r_fb["n_pecas_cache"] == len(r_fb["motor_pecas"]) == 2
    assert r_fb["n_pecas_fallback"] == 0
    assert r_fb["n_pecas_cache"] + r_fb["n_pecas_fallback"] == len(r_fb["motor_pecas"])

    # motor_aberturas=False: guarda nao atua (parede tangente entra em motor_pecas)
    r_off = D.processar({**copy.deepcopy(ped_base), "motor_aberturas": False})
    assert r_off["ok"]
    assert f2.by_guid(c0.els["ParedeTangente"].GlobalId).id() in r_off["motor_pecas"]
