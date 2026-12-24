# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C2, parte b (Opus; so o autor do oraculo edita): parede de Geo = corte da malha real, altura de corte, tempo e imports.
API (alem da parte a; detalhe em docs/state/reports/F2-V2D/C2-api-oraculo.md):
  leve.retangulo_parede(p1, p2, espessura, linha) -> ndarray (4,4) float64: os 4 lados do corpo da parede em planta, no mesmo espaco de p1/p2
      (linha em paredes.LINHAS: "eixo", "direita", "esquerda"; mesma regra de paredes._gravar).
  leve.z_corte(ifc, gid_vista, desl_z) -> float: z_c no espaco local da cena = Planta.altura_corte do gerar_planta (z da POSICAO do nivel x escala
      da unidade + OBIM_View.CutHeight, nao o Elevation) menos desl_z. Conta num lugar so.
Malha real: obim_geometria.processo_malhas.malhas_de_pecas (a mesma do 3D: mundo, nao soldada, tris planos (3m,)).
Tempo (cartao: informativo, nao bloqueia): 2.000 pecas de 500 triangulos cortadas em <= 0,2 s; acima disso o teste vira xfail com o tempo medido.
Hoje: os casos que usam leve falham por ModuleNotFoundError; o do main_window ja passa (tem de continuar)."""
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, plantas

RAIZ = Path(__file__).resolve().parent.parent
APP, GEO = RAIZ / "app", RAIZ / "geometria"


def _leve():
    from openbim_app.planta2d import leve
    return leve


def _anel_eh(anel, cantos, tol=1e-6):
    anel = np.asarray(anel, float)
    assert anel.shape == (len(cantos), 2), f"anel com {len(anel)} vertices, esperado {len(cantos)} (sem colineares)"
    for c in cantos:
        assert np.min(np.hypot(*(anel - np.asarray(c, float)).T)) <= tol, f"canto {c} ausente do anel {anel.tolist()}"


def _sessao(f):
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    s = SessaoModelo(f)
    return s, Historico(s, Lateral())


@pytest.mark.parametrize("linha", ["eixo", "direita", "esquerda"])
def test_parede_de_geo_igual_ao_corte_da_malha_da_mesma_parede(linha):
    import obim_geometria.processo_malhas as PM
    from openbim_app import paredes
    from openbim_app.viewport.atualizacao_3d import BIBLIOTECA
    L = _leve()
    f = casa()  # arquivo em mm
    ter = nivel(f, "Térreo")
    vista = plantas(f, ter)[0].GlobalId
    s, h = _sessao(f)
    p1, p2, esp = (1.0, 2.0), (4.0, 3.5), 0.15  # diagonal: pega erro de lado e de sinal
    g = paredes.criar(s, h, paredes.Geo(ter.GlobalId, p1, p2, 0.0, 2.8, esp, linha, None), fabrica=("Parede 15 cm", "Reboco"))
    desl = np.array([5.0, -3.0, 0.4])  # deslocamento da cena != 0
    with s.ler() as arq:
        [(_, gg, pos, _n, _c, ind)] = PM.malhas_de_pecas(arq, [arq.by_guid(g)], BIBLIOTECA)
        z_c = L.z_corte(arq, vista, float(desl[2]))
    assert gg == g
    c = L.CamadaLeve(ter.GlobalId, z_c, (-desl[2], 3.0 - desl[2]))
    c.adicionar({g: L.Malha(np.asarray(pos, float) - desl, ind, ter.GlobalId)})
    ret = np.asarray(L.retangulo_parede(tuple(np.subtract(p1, desl[:2])), tuple(np.subtract(p2, desl[:2])), esp, linha), float)
    assert ret.shape == (4, 4)
    c.trocar_provisoria("prov", ret)
    malha, prov = c.peca(g), c.peca("prov")
    assert len(malha.aneis) == 1 and len(prov.aneis) == 1 and prov.provisoria and not malha.provisoria
    _anel_eh(prov.aneis[0], np.asarray(malha.aneis[0], float))  # sem pulo: mesmos 4 cantos, <= 1e-6 m
    assert np.allclose(prov.caixa, malha.caixa, atol=1e-6, rtol=0)


@pytest.mark.parametrize("nome, z_pos_mm, corte, desl_z", [("Cobertura", 3150.0, 1.45, 0.75), ("Térreo", None, None, -2.5)])
def test_altura_de_corte_igual_a_do_gerar_planta(nome, z_pos_mm, corte, desl_z):
    import ifcopenshell.api
    import ifcopenshell.util.placement as U
    from openbim_app.desenho import planta as P
    f = casa()  # mm
    n = nivel(f, nome)
    vista = plantas(f, n)[0].GlobalId
    if z_pos_mm is not None:  # posicao do nivel != Elevation (3000 mm)
        rp = n.ObjectPlacement.RelativePlacement
        n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, z_pos_mm)), rp.Axis, rp.RefDirection)
        assert abs(U.get_local_placement(n.ObjectPlacement)[2, 3] - float(n.Elevation)) > 100
    if corte is not None:
        ps = ifcopenshell.api.run("pset.add_pset", f, product=f.by_guid(vista), name="OBIM_View")
        ifcopenshell.api.run("pset.edit_pset", f, pset=ps, properties={"CutHeight": corte})
    esperado = P.gerar_planta(f, vista, caminho_ifc=None).altura_corte
    if z_pos_mm is not None:
        assert esperado == pytest.approx(3.15 + 1.45, abs=1e-6)  # o caso discrimina posicao x Elevation
    assert _leve().z_corte(f, vista, desl_z) + desl_z == pytest.approx(esperado, abs=1e-6, rel=0)


def _prisma_500():
    n = 126  # tampas 2 x 124 + lados 2 x 126 = 500 triangulos
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    base = np.c_[0.3 * np.cos(a), 0.3 * np.sin(a)]
    v = np.vstack([np.c_[base, np.zeros(n)], np.c_[base, np.full(n, 3.0)]])
    t = [(0, i + 1, i) for i in range(1, n - 1)] + [(n, n + i, n + i + 1) for i in range(1, n - 1)]
    for i in range(n):
        j = (i + 1) % n
        t += [(i, j, j + n), (i, j + n, i + n)]
    return v.astype(np.float32), np.array(t, np.uint32)


def test_tempo_2000_pecas_de_500_triangulos_informativo():
    L = _leve()
    v, t = _prisma_500()
    assert len(t) == 500
    malhas = {f"p{k}": L.Malha(v + np.float32([(k % 45) * 1.0, (k // 45) * 1.0, 0.0]), t, "N") for k in range(2000)}
    c = L.CamadaLeve("N", 1.2, (0.0, 3.0))
    t0 = time.perf_counter()
    c.adicionar(malhas)
    dt = time.perf_counter() - t0
    assert len(list(c.guids())) == 2000 and all(len(c.peca(g).aneis) == 1 for g in ("p0", "p1999"))
    print(f"\n[F2-V2D-C2] 2000 pecas x 500 triangulos: {dt:.3f} s (meta 0,2 s)")
    if dt > 0.2:
        pytest.xfail(f"informativo (cartao C2, nao bloqueia): {dt:.3f} s > 0,2 s")


def _sub(codigo):
    pre = "import sys; sys.path[:0] = sys.argv[1:3]; "
    return subprocess.run([sys.executable, "-I", "-c", pre + codigo, str(APP), str(GEO)], capture_output=True, text=True)


def test_planta2d_sem_ifcopenshell_geom_e_leve_sem_qt():
    arqs = sorted((APP / "openbim_app" / "planta2d").glob("*.py"))
    assert (APP / "openbim_app" / "planta2d" / "leve.py") in arqs and (APP / "openbim_app" / "planta2d" / "__init__.py") in arqs
    achados = [str(a) for a in arqs if "ifcopenshell.geom" in a.read_text(encoding="utf-8") or "from ifcopenshell import geom" in a.read_text(encoding="utf-8")]
    assert not achados, achados
    r = _sub("import openbim_app.planta2d.leve; m = sys.modules; "
             "sys.exit(int(any(k.startswith('PySide6') for k in m)) + 2 * int('ifcopenshell.geom' in m))")
    assert r.returncode == 0, f"leve puxou Qt (1) ou ifcopenshell.geom (2): {r.returncode} {r.stderr[-300:]}"
    from test_s04_p1_trava_oraculo import test_p1_regra_9_nenhum_ifcopenshell_geom_no_app as regra_9
    regra_9()


def test_main_window_em_processo_limpo_nao_carrega_obim_geometria():
    r = _sub("import openbim_app.main_window; m = sys.modules; "
             "sys.exit(int('obim_geometria' in m) + 2 * int('openbim_app.planta2d' in m))")
    assert r.returncode == 0, f"main_window puxou obim_geometria (1) ou planta2d (2): {r.returncode} {r.stderr[-300:]}"
