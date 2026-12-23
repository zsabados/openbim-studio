# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C2, parte c (emenda apos REV-C2 Opus; so o autor do oraculo edita).
Spec F2-V2D §6.1; revisao docs/state/reports/F2-V2D/REV-C2-opus.md (itens 1, 3, 4, 5, 6, 7 e mutantes M2, M11, M12).
Decisoes (detalhe na secao 'Emenda' de docs/state/reports/F2-V2D/C2-api-oraculo.md):
  - adicionar: peca que falha vira retangulo provisorio da caixa xy dos vertices da malha (provisoria=True, arestas = 4 lados,
    segmentos e aneis vazios) e NAO derruba o lote (as outras pecas entram). Falha = excecao no corte/analisar; ou cruza e
    nenhum anel fechado tem area > 1e-12 m2 (faces duplicadas, peca mais fina que a solda 1e-5); ou nao cruza e nao tem
    aresta de vista (esfera lisa). Faces duplicadas: tirar as repetidas e dar o anel certo tambem vale.
  - trocar_provisoria com segmentos vazios: ValueError com "segmentos vazios" na mensagem; a camada fica como estava.
  - trocar_provisoria copia o buffer do chamador.
  - retangulo_parede com p1 == p2 (comprimento < 1e-9): ValueError com "comprimento zero"; eixos com linha de comprimento
    < 1e-9: ValueError com "comprimento zero" e o eixo anterior fica.
  - z_corte recusa como o gerar_planta: vista que nao e PLANTA e pavimento sem Elevation levantam SelecaoInvalida (ValueError).
  - consultar_caixa de 2e6 x 2e6 m com 100 pecas: < 0,5 s (rodado em processo separado, com limite de memoria e de tempo).
Mutantes que este arquivo mata: M2 (sem solda em grade 1e-5), M11 (trocar_provisoria mantem arestas), M12 (colinear 1 mm)."""
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, plantas

NV = "NIVEL_TERREO"
RAIZ = Path(__file__).resolve().parent.parent
APP, GEO = RAIZ / "app", RAIZ / "geometria"


def _leve():
    from openbim_app.planta2d import leve
    return leve


def _extrudar(pol, tri_pol, mapa):
    """Malha soldada fechada: poligono 2D `pol`, triangulos da tampa `tri_pol`, mapa(a, b, t) -> ponto 3D (t = 0 ou 1)."""
    n = len(pol)
    v = [mapa(a, b, t) for t in (0, 1) for a, b in pol]
    tris = [(i, k, j) for i, j, k in tri_pol] + [(i + n, j + n, k + n) for i, j, k in tri_pol]
    for i in range(n):
        j = (i + 1) % n
        tris += [(i, j, j + n), (i, j + n, i + n)]
    return np.array(v, float), np.array(tris, int)


def _caixa(x0, y0, z0, x1, y1, z1):
    return _extrudar([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], [(0, 1, 2), (0, 2, 3)], lambda a, b, s: (a, b, z0 + s * (z1 - z0)))


def _esfera(cx, cy, cz, r, nlon=16, nlat=12):
    """Esfera UV soldada e fechada; angulo entre faces vizinhas < 30 graus (sem aresta viva no analisar)."""
    v = [(cx, cy, cz + r), (cx, cy, cz - r)]
    for i in range(1, nlat):
        th = np.pi * i / nlat
        for j in range(nlon):
            ph = 2 * np.pi * j / nlon
            v.append((cx + r * np.sin(th) * np.cos(ph), cy + r * np.sin(th) * np.sin(ph), cz + r * np.cos(th)))
    anel = lambda i, j: 2 + (i - 1) * nlon + j % nlon  # noqa: E731
    t = [(0, anel(1, j), anel(1, j + 1)) for j in range(nlon)]
    t += [(1, anel(nlat - 1, j + 1), anel(nlat - 1, j)) for j in range(nlon)]
    for i in range(1, nlat - 1):
        for j in range(nlon):
            t += [(anel(i, j), anel(i + 1, j), anel(i + 1, j + 1)), (anel(i, j), anel(i + 1, j + 1), anel(i, j + 1))]
    return np.array(v, float), np.array(t, int)


def _lados(x0, y0, x1, y1):
    return {((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x0, y1), (x1, y1)), ((x0, y0), (x0, y1))}


def _segs_set(segs):  # segmentos sem direcao, arredondados a 1e-6
    out = set()
    for x0, y0, x1, y1 in np.asarray(segs, float).reshape(-1, 4):
        a, b = (round(x0, 6) + 0.0, round(y0, 6) + 0.0), (round(x1, 6) + 0.0, round(y1, 6) + 0.0)
        out.add((min(a, b), max(a, b)))
    return out


def _anel_eh(anel, cantos, tol=1e-6):
    anel = np.asarray(anel, float)
    assert anel.shape == (len(cantos), 2), f"anel com {len(anel)} vertices, esperado {len(cantos)} (sem colineares)"
    for c in cantos:
        assert np.min(np.hypot(*(anel - np.asarray(c, float)).T)) <= tol, f"canto {c} ausente do anel {anel.tolist()}"


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _cam(z_c=1.2, **kw):
    return _leve().CamadaLeve(NV, z_c, (0.0, 3.0), **kw)


def _foto(p):
    if p is None:
        return None
    arr = lambda a: np.round(np.asarray(a, float), 9).tobytes()  # noqa: E731
    return (p.nivel, arr(p.segmentos), tuple(arr(a) for a in p.aneis), arr(p.arestas), tuple(np.round(p.caixa, 9)),
            p.outro_nivel, p.provisoria, None if p.eixo is None else arr(p.eixo))


def _eh_retangulo_provisorio(p, r, nome):
    assert p is not None, f"{nome}: peca sumiu (devia virar retangulo provisorio)"
    assert p.provisoria and len(p.segmentos) == 0 and not p.aneis, nome
    x0, y0, x1, y1 = r
    lados = _segs_set([(x0, y0, x1, y0), (x1, y0, x1, y1), (x0, y1, x1, y1), (x0, y0, x0, y1)])
    assert _segs_set(p.arestas) == lados and np.allclose(p.caixa, r, atol=1e-6, rtol=0), (nome, p.caixa)


# ---------- item 1: peca de resultado vazio vira retangulo provisorio e nao derruba o lote ----------

def _ruins():
    v, t = _caixa(0, 0, 0, 1, 2, 3)
    dup = (v, np.vstack([t, t]))  # faces duplicadas (comum em IFC exportado): o corte se anula
    esf = _esfera(0.5, 0.5, 0.5, 0.4)  # lisa, abaixo do corte: sem aresta viva
    fina = _caixa(0, 0, 0, 1, 5e-6, 3)  # mais fina que a grade de solda 1e-5: o corte some
    r_esf = (*esf[0][:, :2].min(axis=0), *esf[0][:, :2].max(axis=0))  # caixa xy dos vertices da malha
    return {"duplicada": (dup, (0, 0, 1, 2)), "esfera": (esf, r_esf), "fina": (fina, (0, 0, 1, 5e-6))}


def _confere_ruim(nome, p, r):
    if nome == "duplicada" and not p.provisoria:  # tirar as faces repetidas e cortar certo tambem vale
        assert len(p.aneis) == 1 and len(p.arestas) == 0, nome
        _anel_eh(p.aneis[0], _rect(*r))
        assert np.allclose(p.caixa, r, atol=1e-6, rtol=0), nome
        return
    if nome == "esfera" and not p.provisoria:  # F2-DESEMP-C4b: o contorno redondo tambem vale (e e o que o oraculo do C4b exige)
        raios = np.hypot(p.arestas[:, [0, 2]] - 0.5, p.arestas[:, [1, 3]] - 0.5)
        assert len(p.arestas) >= 8 and not len(p.segmentos) and not len(p.aneis) and np.abs(raios - 0.4).max() < 1e-3, nome
        assert np.allclose(p.caixa, r, atol=1e-3, rtol=0), nome
        return
    _eh_retangulo_provisorio(p, r, nome)


@pytest.mark.parametrize("nome", ["duplicada", "esfera", "fina"])
def test_peca_de_resultado_vazio_vira_retangulo_e_nao_derruba_o_lote(nome):
    L = _leve()
    (v, t), r = _ruins()[nome]
    c = _cam()
    lote = {"antes": L.Malha(*_caixa(10, 0, 0, 11, 1, 3), NV), nome: L.Malha(v, t, NV), "depois": L.Malha(*_caixa(20, 0, 0, 21, 1, 3), NV)}
    c.adicionar(lote)  # nao pode levantar
    for g, x in (("antes", 10), ("depois", 20)):
        p = c.peca(g)
        assert p is not None and not p.provisoria and len(p.aneis) == 1, g
        _anel_eh(p.aneis[0], _rect(x, 0, x + 1, 1))
    _confere_ruim(nome, c.peca(nome), r)
    assert set(c.guids()) == {"antes", nome, "depois"}
    assert set(c.consultar_caixa(r[0], r[1], r[2], r[3])) == {nome}  # no indice, no lugar da caixa da malha


def test_lote_com_tres_pecas_ruins_e_boas_intercaladas():
    L = _leve()
    ruins = _ruins()
    lote, boas = {}, []
    for k, (nome, ((v, t), _r)) in enumerate(ruins.items()):
        lote[f"boa{k}"] = L.Malha(*_caixa(10 + 3 * k, 0, 0, 11 + 3 * k, 1, 3), NV)
        boas.append((f"boa{k}", 10 + 3 * k))
        lote[nome] = L.Malha(v, t, NV)
    lote["boa_fim"] = L.Malha(*_caixa(30, 0, 0, 31, 1, 3), NV)
    boas.append(("boa_fim", 30))
    c = _cam()
    c.adicionar(lote)
    for g, x in boas:
        _anel_eh(c.peca(g).aneis[0], _rect(x, 0, x + 1, 1))
    for nome, (_m, r) in ruins.items():
        _confere_ruim(nome, c.peca(nome), r)
    assert set(c.guids()) == set(lote)


# ---------- item 2: trocar_provisoria com segmentos vazios ----------

@pytest.mark.parametrize("vazio", [[], np.zeros((0, 4))])
def test_trocar_provisoria_vazia_recusa_com_mensagem_clara(vazio):
    L, c = _leve(), _cam()
    c.adicionar({"a": L.Malha(*_caixa(0, 0, 0, 1, 1, 3), NV)})
    antes = _foto(c.peca("a"))
    with pytest.raises(ValueError, match="segmentos vazios"):
        c.trocar_provisoria("a", vazio)
    assert _foto(c.peca("a")) == antes and set(c.consultar_caixa(0.2, 0.2, 0.4, 0.4)) == {"a"}
    with pytest.raises(ValueError, match="segmentos vazios"):
        c.trocar_provisoria("novo", vazio)
    assert c.peca("novo") is None and set(c.guids()) == {"a"}


# ---------- item 3: trocar_provisoria copia o buffer ----------

def test_trocar_provisoria_copia_o_buffer_do_chamador():
    c = _cam()
    buf = np.array([(3.0, 0.0, 4.0, 0.0), (4.0, 0.0, 4.0, 2.0), (4.0, 2.0, 3.0, 2.0), (3.0, 2.0, 3.0, 0.0)], np.float64)
    c.trocar_provisoria("b", buf)
    antes = _foto(c.peca("b"))
    buf += 100.0  # fantasma de arrasto reusa o mesmo array
    p = c.peca("b")
    assert _foto(p) == antes and _segs_set(p.segmentos) == _lados(3, 0, 4, 2)
    assert np.allclose(p.caixa, (3, 0, 4, 2), atol=1e-9)
    assert set(c.consultar_caixa(3.5, 1.5, 3.6, 1.9)) == {"b"} and set(c.consultar_caixa(103, 100, 104, 102)) == set()


# ---------- item 4: comprimento zero ----------

@pytest.mark.parametrize("p2", [(1.0, 2.0), (1.0 + 1e-12, 2.0)])
def test_retangulo_parede_de_comprimento_zero_recusa_sem_nan(p2):
    L = _leve()
    with pytest.raises(ValueError, match="comprimento zero"):
        L.retangulo_parede((1.0, 2.0), p2, 0.15, "eixo")
    ok = np.asarray(L.retangulo_parede((1.0, 2.0), (1.0, 2.0 + 1e-6), 0.15, "eixo"), float)  # curta mas valida
    assert ok.shape == (4, 4) and np.isfinite(ok).all()


def test_eixo_de_comprimento_zero_recusa_e_mantem_o_anterior():
    L, c = _leve(), _cam()
    c.adicionar({"a": L.Malha(*_caixa(0, 0, 0, 1, 1, 3), NV)})
    c.eixos("a", ((0, 0.5), (1, 0.5)))
    with pytest.raises(ValueError, match="comprimento zero"):
        c.eixos("a", ((0.5, 0.5), (0.5, 0.5)))
    e = c.peca("a").eixo
    assert e is not None and np.isfinite(np.asarray(e, float)).all()
    assert np.allclose(np.asarray(e, float), [(0, 0.5), (1, 0.5)], atol=1e-12)


# ---------- item 5: mutantes vivos M2, M11, M12 ----------

def test_m2_solda_em_grade_costura_malha_nao_soldada_com_ruido_em_z():
    # Cada triangulo com vertices proprios; o z de cada copia anda +-4e-6 (alterna por triangulo). x e y exatos.
    # Sem solda: o ponto do corte na diagonal de cada face lateral sai em dois lugares a ~1e-5 um do outro (> tolerancia
    # 1e-6 dos aneis): anel quebrado. Com solda em grade 1e-5: as copias viram um vertice so e o anel fecha com 4 cantos exatos.
    v, t = _caixa(0, 0, 0, 4, 4, 3)
    sol = v[t].reshape(-1, 3).copy()
    sinal = np.repeat(np.where(np.arange(len(t)) % 2 == 0, 1.0, -1.0), 3)
    sol[:, 2] += 4e-6 * sinal
    c = _cam()
    c.adicionar({"A": _leve().Malha(sol, np.arange(len(sol)).reshape(-1, 3), NV)})
    p = c.peca("A")
    assert not p.provisoria and len(p.aneis) == 1, f"aneis={len(p.aneis)} provisoria={p.provisoria}"
    _anel_eh(p.aneis[0], _rect(0, 0, 4, 4))
    assert np.allclose(p.caixa, (0, 0, 4, 4), atol=1e-6)


def test_m11_trocar_provisoria_zera_as_arestas_de_vista_antigas():
    L, c = _leve(), _cam()
    c.adicionar({"laje": L.Malha(*_caixa(-1, -1, -0.2, 5, 4, 0.0), NV),  # abaixo: so arestas de vista
                 "N": L.Malha(None, None, NV, (5, 5, 0, 6, 7, 1))})  # sem malha: retangulo em arestas
    assert len(c.peca("laje").arestas) == 4 and len(c.peca("N").arestas) == 4
    novo = [(0.0, 0.0, 1.0, 0.0), (1.0, 0.0, 1.0, 1.0), (1.0, 1.0, 0.0, 1.0), (0.0, 1.0, 0.0, 0.0)]
    for g in ("laje", "N"):
        c.trocar_provisoria(g, novo)
        p = c.peca(g)
        assert len(p.arestas) == 0, f"{g}: arestas de vista antigas ficaram ({len(p.arestas)})"
        assert p.provisoria and _segs_set(p.segmentos) == _lados(0, 0, 1, 1)
        assert np.allclose(p.caixa, (0, 0, 1, 1), atol=1e-9), (g, p.caixa)
    assert set(c.consultar_caixa(4.0, 3.0, 4.5, 3.5)) == set() and set(c.consultar_caixa(5.2, 5.2, 5.8, 6.8)) == set()


def _pentagono(desvio):
    return [(0.0, 0.0), (0.5, -desvio), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]


def _segs_do_anel(pol):
    return [(*pol[i], *pol[(i + 1) % len(pol)]) for i in range(len(pol))]


@pytest.mark.parametrize("caminho", ["trocar_provisoria", "adicionar"])
def test_m12_canto_de_0_2_mm_fica_desvio_de_1e9_some(caminho):
    L, c = _leve(), _cam()
    for g, d in (("real", 2e-4), ("ruido", 1e-9)):
        pol = _pentagono(d)
        if caminho == "trocar_provisoria":
            c.trocar_provisoria(g, _segs_do_anel(pol))
        else:
            c.adicionar({g: L.Malha(*_extrudar(pol, [(0, 1, 2), (0, 2, 3), (0, 3, 4)], lambda a, b, s: (a, b, 3.0 * s)), NV)})
    pr, pn = c.peca("real"), c.peca("ruido")
    assert len(pr.aneis) == 1 and len(pn.aneis) == 1
    _anel_eh(pr.aneis[0], _pentagono(2e-4), tol=1e-9)  # canto de 0,2 mm e vertice (snap E do C3)
    _anel_eh(pn.aneis[0], _rect(0, 0, 1, 1), tol=1e-9)  # 1e-9 e colinear: some


# ---------- item 6: z_corte recusa como o gerar_planta ----------

def test_z_corte_recusa_vista_que_nao_e_planta():
    import ifcopenshell.api
    import ifcopenshell.util.element as UE
    from openbim_app.desenho import planta as P
    from openbim_app.desenho.selecao import SelecaoInvalida
    f = casa()
    vista = plantas(f, nivel(f, "Térreo"))[0]
    ps = UE.get_psets(vista)["EPset_Drawing"]["id"]
    ifcopenshell.api.run("pset.edit_pset", f, pset=f.by_id(ps), properties={"TargetView": "SECTION_VIEW"})
    with pytest.raises(SelecaoInvalida):
        P.gerar_planta(f, vista.GlobalId, caminho_ifc=None)
    with pytest.raises(SelecaoInvalida):
        _leve().z_corte(f, vista.GlobalId, 0.0)


def test_z_corte_recusa_pavimento_sem_elevation():
    from openbim_app.desenho import planta as P
    from openbim_app.desenho.selecao import SelecaoInvalida
    f = casa()
    n = nivel(f, "Térreo")
    vista = plantas(f, n)[0].GlobalId
    n.Elevation = None
    with pytest.raises(SelecaoInvalida):
        P.gerar_planta(f, vista, caminho_ifc=None)
    with pytest.raises(SelecaoInvalida):
        _leve().z_corte(f, vista, 0.0)


# ---------- item 7: consulta com caixa enorme continua rapida ----------

_CODIGO_CAIXA_ENORME = """
import sys, time
sys.path[:0] = sys.argv[1:3]
try:
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))  # sem limite, a grade densa come a memoria da maquina
except (ImportError, ValueError, OSError):
    pass
import numpy as np
from openbim_app.planta2d import leve as L
c = L.CamadaLeve("N", 1.2, (0.0, 3.0))
c.adicionar({f"p{k}": L.Malha(None, None, "N", ((k % 10) * 5.0, (k // 10) * 5.0, 0.0, (k % 10) * 5.0 + 1, (k // 10) * 5.0 + 1, 3.0))
             for k in range(100)})
t0 = time.perf_counter()
r = c.consultar_caixa(-1e6, -1e6, 1e6, 1e6)
dt = time.perf_counter() - t0
assert sorted(r) == sorted(f"p{k}" for k in range(100)) and len(r) == 100, r
print(f"DT={dt:.6f}")
"""


def test_consultar_caixa_enorme_rapida():
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _CODIGO_CAIXA_ENORME, str(APP), str(GEO)],
                           capture_output=True, text=True, timeout=60, env=env)
    except subprocess.TimeoutExpired:
        pytest.fail("consultar_caixa(-1e6, -1e6, 1e6, 1e6) passou de 60 s (grade densa?)")
    assert r.returncode == 0, f"processo falhou ({r.returncode}): {r.stderr[-400:]}"
    dt = float(r.stdout.split("DT=")[1])
    assert dt < 0.5, f"consultar_caixa com caixa de 2e6 m e 100 pecas: {dt:.3f} s (limite 0,5 s)"
