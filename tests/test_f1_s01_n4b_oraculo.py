# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-N4b: `obimvisib.processar_celulas_e_recortar` fundida com sub-grade nativa.

Limites aceitos: sinal de zero e bits de NaN em empates de `hhi` (`np.argsort` instavel no Python).
"""
from __future__ import annotations

import ast, concurrent.futures, importlib, os, re, shutil, subprocess, sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from obim_geometria import visib_base, visib_mapa, visib_nativo, visibilidade
from test_s06_t24q_grade_2o_nivel_oraculo_b import _CENAS_DENSAS, _cena_benchmark_densa_grande
from test_s06_t24q_grade_2o_nivel_oraculo_d import _cena_triangulo_ingreme

RAIZ = Path(__file__).resolve().parent.parent
PASTA_NATIVO = RAIZ / "native" / "obim_visib"
BUILD_SH, VISIB_PY = PASTA_NATIVO / "build.sh", RAIZ / "geometria" / "obim_geometria" / "visibilidade.py"
_GUARD_MSVC = re.compile(r"#\s*(?:if\b[^\n]*_M_FP_PRECISE|ifndef\s+_M_FP_PRECISE\b)(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_GUARD_FM = re.compile(r"#\s*(?:ifdef\s+__FAST_MATH__\b|if\s+defined(?:\s*\(\s*__FAST_MATH__\s*\)|\s+__FAST_MATH__\b))(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_SAT_DENSE = re.compile(r"dense_pair_sum[\s\S]{0,200}(?:kI64Max|INT64_MAX|max\(\)|add_overflow)|(?:kI64Max|INT64_MAX|max\(\)|add_overflow)[\s\S]{0,200}dense_pair_sum")
_MALHA = ("a", "b", "d", "ea", "eb", "tv", "A", "gx", "gy", "nx_", "ny_", "cc_", "tx0", "tx1", "ty0", "ty1", "tzmax", "ex0", "ex1", "ey0", "ey1", "ezmin")
_TODAS_CHAVES = ("unir_intervalos", "filtrar_e_recortar", "expandir_celulas", "subseg_cels", "filtrar_arestas_mapa_z", "pares_celulas", "subgrade_celulas_densas")
_CENAS_N4B = ("peca_densa_80x80", "borda_e_fronteira_celula", "triangulo_grande_atravessando_densa", "aresta_longa_atravessando_densa", "dois_clusters_50m", "utm_densa", "triangulo_ingreme")


def _bits(a: np.ndarray) -> np.ndarray:
    assert a.dtype == np.float64
    return np.ascontiguousarray(a).view(np.uint64)


def _compactar_py(H_l: list) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if not H_l:
        return np.zeros(0, np.int64), np.zeros(0, np.float64), np.zeros(0, np.float64)
    he, lo, hi = H_l[0] if len(H_l) == 1 else tuple(np.concatenate(x) for x in zip(*H_l))
    return visib_mapa._unir_intervalos_py(he, lo, hi)


def _igual_h(obt, esp) -> None:
    assert isinstance(obt, tuple) and len(obt) == 3, f"esperava 3-tupla (He, Hlo, Hhi), veio {len(obt) if isinstance(obt, tuple) else type(obt)}"
    assert obt[0].dtype == np.int64 and obt[1].dtype == np.float64 and obt[2].dtype == np.float64
    assert np.array_equal(obt[0], esp[0]) and np.array_equal(_bits(obt[1]), _bits(esp[1])) and np.array_equal(_bits(obt[2]), _bits(esp[2]))


def _igual_visib(obt, esp) -> None:
    assert len(obt) == len(esp)
    for po, pe in zip(obt, esp):
        assert len(po) == len(pe)
        for so, se in zip(po, pe):
            assert so.shape == se.shape and np.array_equal(_bits(so), _bits(se))


def _denso(cx: int, cy: int = 0, n: int = 128, x0: float = 0.02) -> list:
    return [
        [(cx + x0 + 0.002 * k, cy + 0.02, 5.0 + 0.005 * k), (cx + 0.98, cy + 0.02, 5.0 + 0.005 * k), (cx + x0 + 0.002 * k, cy + 0.98, 5.0 + 0.005 * k)]
        for k in range(n)
    ]


def _cena(
    tris, arestas, spans, *, Wc: int = 4, Hc: int = 2, mn_x: float = 0.0, mn_y: float = 0.0, cg: float = 1.0,
    ek_idx=None, zf_flat=None, filtrar_zf: bool = False, tol_z: float = 1e-4, d_eps: float = 0.0,
    usar_subgrade: bool = True, lim_t_bloco: int = 2_000_000, lim_e_bloco: int = 400_000, lim_denso_pares: int = 20_000_000,
) -> dict:
    p = np.asarray(tris, np.float64).reshape(-1, 3)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, tv, _ = visib_base._preparar_triangulos(p, np.arange(len(p), dtype=np.int64).reshape(-1, 3))
    assert len(A) == len(tris)
    a, b = np.asarray([e[0] for e in arestas], np.float64).reshape(-1, 3), np.asarray([e[1] for e in arestas], np.float64).reshape(-1, 3)
    nt, ne, sp = len(A), len(a), np.asarray(spans, np.int64).reshape(-1, 4)
    return dict(
        t_s=sp[:, 0].copy(), iy_s=sp[:, 1].copy(), ix0_s=sp[:, 2].copy(), ix1_s=sp[:, 3].copy(),
        ek_idx=np.arange(ne, dtype=np.int64) if ek_idx is None else np.asarray(ek_idx, np.int64),
        zf_flat=np.full(Wc * Hc, -np.inf) if zf_flat is None else np.asarray(zf_flat, np.float64),
        filtrar_zf=bool(filtrar_zf), mn_x=float(mn_x), mn_y=float(mn_y), cg=float(cg), Wc=int(Wc), Hc=int(Hc),
        a=a, b=b, d=b - a, ea=np.full(ne, -1, np.int64), eb=np.full(ne, -2, np.int64), tv=tv,
        A=A, gx=gx, gy=gy, nx_=nx_, ny_=ny_, cc_=cc_, tx0=tx0, tx1=tx1, ty0=ty0, ty1=ty1, tzmax=tzmax,
        ex0=np.minimum(a[:, 0], b[:, 0]), ex1=np.maximum(a[:, 0], b[:, 0]), ey0=np.minimum(a[:, 1], b[:, 1]),
        ey1=np.maximum(a[:, 1], b[:, 1]), ezmin=np.minimum(a[:, 2], b[:, 2]), nt_all=max(nt, 1), tol_z=float(tol_z),
        d_eps=float(d_eps), usar_subgrade=bool(usar_subgrade), lim_t_bloco=int(lim_t_bloco), lim_e_bloco=int(lim_e_bloco), lim_denso_pares=int(lim_denso_pares),
    )


def _chamar_nativo(mod, c: dict, *, com_lims: bool = True):
    """Helper unico da ponte `obimvisib.processar_celulas_e_recortar` (ordem exata da spec N4b secao 1)."""
    base = (
        c["t_s"], c["iy_s"], c["ix0_s"], c["ix1_s"], c["ek_idx"], c["zf_flat"], c["filtrar_zf"],
        c["mn_x"], c["mn_y"], c["cg"], c["Wc"], c["Hc"], *(c[k] for k in _MALHA),
        c["tol_z"], c["d_eps"], c["usar_subgrade"],
    )
    lims = (c["lim_t_bloco"], c["lim_e_bloco"], c["lim_denso_pares"]) if com_lims else ()
    return mod.processar_celulas_e_recortar(*base, *lims)


def _chamar_py(fn, c: dict, H_l: list) -> None:
    fn(
        c["t_s"], c["iy_s"], c["ix0_s"], c["ix1_s"], c["ek_idx"], c["zf_flat"], c["filtrar_zf"],
        c["mn_x"], c["mn_y"], c["cg"], c["Wc"], c["Hc"], *(c[k] for k in _MALHA),
        c["nt_all"], c["tol_z"], c["d_eps"], c["usar_subgrade"], H_l,
        lim_t_bloco=c["lim_t_bloco"], lim_e_bloco=c["lim_e_bloco"], lim_denso_pares=c["lim_denso_pares"],
    )


def _comparar(mod, c: dict, *, com_lims: bool = True):
    H_py: list = []
    _chamar_py(visib_mapa._pares_celulas_e_recortar_py, c, H_py)
    nat = _chamar_nativo(mod, c, com_lims=com_lims)
    _igual_h(nat, _compactar_py(H_py))
    return nat


@pytest.fixture(scope="module")
def obimvisib_mod(tmp_path_factory):
    bash = shutil.which("bash")
    if os.environ.get("OBIM_VISIB_BUILD") != "1" or not os.environ.get("CONDA_PREFIX") or shutil.which("cmake") is None or bash is None:
        pytest.skip("requer OBIM_VISIB_BUILD=1, CONDA_PREFIX, cmake e bash no PATH")
    assert BUILD_SH.is_file(), f"ausente: {BUILD_SH}"
    out = tmp_path_factory.mktemp("obimvisib_n4b")
    res = subprocess.run([bash, str(BUILD_SH), str(out)], capture_output=True, text=True, timeout=300)
    assert res.returncode == 0, f"build.sh falhou ({res.returncode}):\n{res.stdout}\n{res.stderr}"
    antes = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "obimvisib" or k.startswith("obimvisib.")}
    sys.path.insert(0, str(out))
    importlib.invalidate_caches()
    try:
        yield importlib.import_module("obimvisib")
    finally:
        if str(out) in sys.path:
            sys.path.remove(str(out))
        for k in [k for k in sys.modules if k == "obimvisib" or k.startswith("obimvisib.")]:
            sys.modules.pop(k, None)
        sys.modules.update(antes)


def _sem_com(txt: str) -> str:
    return re.sub(r"//.*", "", re.sub(r"/\*.*?\*/", "", txt, flags=re.S))


def _tem_guarda(arq: Path, pat: re.Pattern[str], vistos: set[Path] | None = None) -> bool:
    vistos = set() if vistos is None else vistos
    if arq in vistos or not arq.is_file():
        return False
    vistos.add(arq)
    cod = _sem_com(arq.read_text(encoding="utf-8"))
    return bool(pat.search(cod)) or any(_tem_guarda((arq.parent / inc).resolve(), pat, vistos) for inc in re.findall(r'#\s*include\s*"([^"]+)"', cod))


def _proxy_mod(mod):
    n, orig = [0], mod.processar_celulas_e_recortar
    attrs = {k: getattr(mod, k) for k in dir(mod) if not k.startswith("__")}
    attrs["processar_celulas_e_recortar"] = lambda *a, **kw: (n.__setitem__(0, n[0] + 1), orig(*a, **kw))[1]
    return SimpleNamespace(**attrs), n


def test_fontes_guardas_fp_contrato_saturacao_e_bloco_py():
    cpps = sorted(PASTA_NATIVO.glob("*.cpp"))
    assert cpps
    for cpp in cpps:
        assert _tem_guarda(cpp.resolve(), _GUARD_MSVC), f"falta guarda _M_FP_PRECISE em {cpp.name}"
        assert _tem_guarda(cpp.resolve(), _GUARD_FM), f"falta guarda __FAST_MATH__ em {cpp.name}"
    for arq in [*cpps, *sorted(PASTA_NATIVO.glob("*.h")), PASTA_NATIVO / "CMakeLists.txt"]:
        txt = arq.read_text(encoding="utf-8")
        cod = re.sub(r"#.*", "", txt) if arq.name == "CMakeLists.txt" else re.sub(r"^\s*#\s*error\b.*$", "", _sem_com(txt), flags=re.M)
        assert "-ffast-math" not in cod.lower() and "/fp:fast" not in cod.lower(), f"flag proibida em {arq.name}"
    # Spec secao 4 item 4: saturacao de dense_pair_sum contra overflow int64.
    assert _SAT_DENSE.search(_sem_com((PASTA_NATIVO / "pares.cpp").read_text(encoding="utf-8"))), "pares.cpp deve manter saturacao em dense_pair_sum"
    for no in ast.walk(ast.parse(VISIB_PY.read_text(encoding="utf-8"))):
        nomes = [al.name for al in no.names] if isinstance(no, ast.Import) else ([no.module or "", *(al.name for al in no.names)] if isinstance(no, ast.ImportFrom) else [])
        assert all("visib_nativo" not in n and "obimvisib" not in n for n in nomes), f"import proibido: {nomes}"
    for nome in ("_pares_celulas_e_recortar_nativo", "_pares_celulas_bloco_py", "_pares_celulas_e_recortar"):
        assert callable(getattr(visib_mapa, nome, None)), f"ausente em visib_mapa: {nome}"
    assert all(k in visib_mapa._obter_chamadas_py() for k in _TODAS_CHAVES)


def test_caso_a_3tupla_chamada_unica_seletor_import_error_e_contadores(obimvisib_mod, monkeypatch):
    # B0 normal (w=130) + B1 denso (cont=130 acionando subgrade); contrato N4b exige 3-tupla e chamada unica sem queda por bloco.
    tris = [[(0, 0, 5), (1.8, 0, 5), (0, 1.8, 5)], *_denso(2, 0, 130)]
    ars = [[(0.1, 0.2, 0), (0.9, 0.2, 0)], [(2.05, 0.15, 0), (2.9, 0.15, 0)], [(2.05, 0.35, 0), (2.9, 0.35, 0)]]
    spans = [(0, 0, 0, 1)] * 65 + [(1 + k, 0, 2, 2) for k in range(130)]
    c = _cena(tris, ars, spans, Wc=4, Hc=2, lim_t_bloco=130, lim_denso_pares=200)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    assert _comparar(obimvisib_mod, c)[0].tolist() == [0, 1, 2]
    assert len(_comparar(obimvisib_mod, _cena(tris[:1], ars[:1], []), com_lims=False)[0]) == 0
    visib_mapa._zerar_chamadas_py()
    H_py: list = []
    _chamar_py(visib_mapa._pares_celulas_e_recortar, c, H_py)
    cnt_py = visib_mapa._obter_chamadas_py()
    assert cnt_py["pares_celulas"] == 1 and cnt_py["subgrade_celulas_densas"] == 1
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    for fake in (None, SimpleNamespace(versao=lambda: visib_nativo.VERSAO_ESPERADA, flags_fp=lambda: "")):
        monkeypatch.setitem(sys.modules, "obimvisib", fake)
        visib_mapa._zerar_chamadas_py()
        with pytest.raises(ImportError, match=r".+"):
            _chamar_py(visib_mapa._pares_celulas_e_recortar, c, [])
        assert all(v == 0 for v in visib_mapa._obter_chamadas_py().values())
    proxy, n_pcr = _proxy_mod(obimvisib_mod)
    bloco_py, sub_glue = [0], [0]
    monkeypatch.setitem(sys.modules, "obimvisib", proxy)
    monkeypatch.setattr(visib_mapa, "_pares_celulas_bloco_py", lambda *a, **kw: bloco_py.__setitem__(0, bloco_py[0] + 1))
    monkeypatch.setattr(visib_mapa, "_subgrade_celulas_densas", lambda *a, **kw: sub_glue.__setitem__(0, sub_glue[0] + 1))
    c32 = dict(c, nt_all=0, **{k: c[k].astype(np.int32) for k in ("t_s", "iy_s", "ix0_s", "ix1_s", "ek_idx", "ea", "eb", "tv")})
    visib_mapa._zerar_chamadas_py()
    H_nat: list = []
    _chamar_py(visib_mapa._pares_celulas_e_recortar, c32, H_nat)
    cnt_nat = visib_mapa._obter_chamadas_py()
    assert n_pcr == [1] and bloco_py == [0] and sub_glue == [0] and len(H_nat) == 1
    assert all(cnt_nat[k] == 0 for k in _TODAS_CHAVES), f"contadores esperados zerados: {cnt_nat}"
    _igual_h(_compactar_py(H_nat), _compactar_py(H_py))
    visib_mapa._zerar_chamadas_py()
    H_vaz: list = []
    _chamar_py(visib_mapa._pares_celulas_e_recortar, dict(c32, ek_idx=np.zeros(0, np.int32)), H_vaz)
    assert len(H_vaz) == 0 and all(v == 0 for v in visib_mapa._obter_chamadas_py().values())


def test_caso_b_multiblocos_alternados_e_usar_subgrade(obimvisib_mod, monkeypatch):
    # 4 blocos (lim_t_bloco=130): B0 normal (+ w=0), B1 denso (< lim), B2 denso (fatia1 >= lim, fatia2 < lim via lim_e_bloco=2), B3 normal.
    tris = [[(0, 0, 5), (1.8, 0, 5), (0, 1.8, 5)], *_denso(2, 0, 130), *_denso(4, 0, 130), [(6, 0, 5), (7.8, 0, 5), (6, 1.8, 5)]]
    ars = [
        [(0.1, 0.2, 0), (0.9, 0.2, 0)], [(2.05, 0.2, 0), (2.9, 0.2, 0)], [(4.05, 0.12, 0), (4.9, 0.12, 0)],
        [(4.05, 0.28, 0), (4.9, 0.28, 0)], [(4.05, 0.44, 0), (4.9, 0.44, 0)], [(6.1, 0.2, 0), (6.9, 0.2, 0)],
    ]
    spans = [(0, 0, 0, 1)] * 65 + [(0, 0, 1, 0)] + [(1 + k, 0, 2, 2) for k in range(130)] + [(131 + k, 0, 4, 4) for k in range(130)] + [(261, 0, 6, 6)]
    zf = np.full(16, -np.inf)
    zf[0] = 4.0
    c_on = _cena(tris, ars, spans, Wc=8, Hc=2, zf_flat=zf, filtrar_zf=True, lim_t_bloco=130, lim_e_bloco=2, lim_denso_pares=200, usar_subgrade=True)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    r_on = _comparar(obimvisib_mod, c_on)
    r_off = _comparar(obimvisib_mod, dict(c_on, usar_subgrade=False))
    assert r_on[0].tolist() == [0, 1, 2, 3, 4, 5]
    _igual_h(r_on, r_off)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    proxy, n_pcr = _proxy_mod(obimvisib_mod)
    monkeypatch.setitem(sys.modules, "obimvisib", proxy)
    visib_mapa._zerar_chamadas_py()
    H_g: list = []
    _chamar_py(visib_mapa._pares_celulas_e_recortar, c_on, H_g)
    assert n_pcr == [1] and all(v == 0 for v in visib_mapa._obter_chamadas_py().values())
    _igual_h(_compactar_py(H_g), r_on)


def test_mutantes_m1_m2_m3_m4_m5_e_saturacao_secao4(obimvisib_mod, monkeypatch):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    NEG0, POS0 = 0x8000000000000000, 0x0000000000000000
    # Empate -0.0 (celula densa, t=0) vs +0.0 (celula normal, t=128) em hlo discrimina disparo da subgrade bit a bit:
    # sem subgrade -> celulas juntas -> t=0 primeiro (-0.0); com subgrade -> normal emitido antes -> +0.0.
    t129 = [[(-1, -1, 5.0 + 0.001 * k), (3, -1, 5.0 + 0.001 * k), (-1, 3, 5.0 + 0.001 * k)] for k in range(129)]
    sp128 = [(k, 0, 0, 0) for k in range(128)] + [(128, 0, 1, 1)]
    sp127 = [(k, 0, 0, 0) for k in range(127)] + [(128, 0, 1, 1)]
    # dx=1.05 > 0.999*cg -> nsub=2; subseg 0 cai em cel 0 e subseg 1 em cels 0 e 1 (antes dedup: 256; apos dedup: 128).
    e_m4 = [[(0.0, 0.2, 0.0), (1.05, 0.2, 0.0)]]
    e_two = [e_m4[0], [(0.1, 0.3, 0.0), (0.8, 0.3, 0.0)]]

    def _c_sinal(sp, ars, *, lim_d: int, usg: bool = True) -> dict:
        c = _cena(t129, ars, sp, Wc=3, Hc=1, lim_denso_pares=lim_d, usar_subgrade=usg)
        c["tx0"] = np.zeros(129, dtype=np.float64)
        c["tx0"][0] = -0.0
        return c

    # M1a: cont == 128 dispara (mata > 128); cont == 127 nao dispara.
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_m4, lim_d=128))[1])[0]) == POS0
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp127, e_m4, lim_d=127))[1])[0]) == NEG0
    # M1b: dense_pair_sum == lim_denso_pares == 256 dispara (mata >); 257 nao dispara.
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_two, lim_d=256))[1])[0]) == POS0
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_two, lim_d=257))[1])[0]) == NEG0
    # M1c: usar_subgrade=False nao dispara mesmo com dense_pair_sum >= lim_denso_pares.
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_m4, lim_d=128, usg=False))[1])[0]) == NEG0
    # M2 (spec 3 item 1): dense_pair_sum < lim_denso_pares emite todas as celulas juntas -> preserva -0.0.
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_m4, lim_d=300))[1])[0]) == NEG0
    # M4: somar dense_pair_sum antes do dedup de cels_e daria 256 >= 200 (+0.0); apos dedup da 128 < 200 (-0.0).
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_m4, lim_d=200))[1])[0]) == NEG0
    # Secao 4: limites extremos de lim_denso_pares (INT64_MAX e 0 com/sem celula densa) sem overflow.
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_m4, lim_d=(1 << 63) - 1))[1])[0]) == NEG0
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp128, e_m4, lim_d=0))[1])[0]) == POS0
    assert int(_bits(_comparar(obimvisib_mod, _c_sinal(sp127, e_m4, lim_d=0))[1])[0]) == NEG0
    # M3: quando dense_pair_sum >= lim_denso_pares, preservar pares normais (cnt < 128) na mesma fatia [e0, e1).
    t_m3 = [*_denso(0, 0, 128), [(2.1, 0.05, 5), (2.9, 0.05, 5), (2.1, 0.95, 5)], [(2.2, 0.05, 6), (2.95, 0.05, 6), (2.2, 0.95, 6)]]
    a_m3 = [[(0.05, 0.15, 0), (0.9, 0.15, 0)], [(2.15, 0.15, 0), (2.8, 0.15, 0)], [(0.05, 0.25, 0), (2.85, 0.25, 0)]]
    sp_m3 = [(k, 0, 0, 0) for k in range(128)] + [(128, 0, 2, 2), (129, 0, 2, 2)]
    assert _comparar(obimvisib_mod, _cena(t_m3, a_m3, sp_m3, Wc=4, Hc=1, lim_denso_pares=200))[0].tolist() == [0, 1, 2, 2]
    # M5: finalizar_intervalos unindo e ordenando bloco normal (B0: e0,e1) e sub-grades (B1: e1; B2: e0 sobrepostos -> bruto [0,1,1,0]).
    t_m5 = [[(0, 0, 5), (0.65, 0, 5), (0, 1, 5)], [(0, 1, 5), (0.65, 1, 5), (0, 2, 5)], *_denso(0, 0, 128, x0=0.30), *_denso(0, 1, 128, x0=0.30)]
    a_m5 = [[(0.05, 1.15, 0), (0.9, 1.15, 0)], [(0.05, 0.15, 0), (0.9, 0.15, 0)]]
    sp_m5 = [(0, 0, 0, 63), (1, 1, 0, 63)] + [(2 + k, 0, 0, 0) for k in range(128)] + [(130 + k, 1, 0, 0) for k in range(128)]
    assert _comparar(obimvisib_mod, _cena(t_m5, a_m5, sp_m5, Wc=64, Hc=2, lim_t_bloco=128, lim_denso_pares=128))[0].tolist() == [0, 1]


def test_nao_contiguos_somente_leitura_e_threads_denso(obimvisib_mod, monkeypatch):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    tris = [*_denso(0, 0, 128), [(2.05, 0.05, 5), (2.9, 0.05, 5), (2.05, 0.9, 5)]]
    ars = [[(0.05, 0.15, 0), (0.9, 0.15, 0)], [(0.05, 0.30, 0), (2.8, 0.30, 0)], [(2.1, 0.2, 0), (2.7, 0.2, 0)]]
    c = _cena(tris, ars, [(k, 0, 0, 0) for k in range(128)] + [(128, 0, 2, 2)], Wc=4, Hc=1, lim_denso_pares=200)
    esp = _comparar(obimvisib_mod, c)

    def _nc(x, inv: bool):
        if not isinstance(x, np.ndarray):
            return x
        arr = np.asfortranarray((x[::-1, ::-1] if inv else x).repeat(2, 0).repeat(2, 1)) if x.ndim == 2 else np.repeat(x[::-1] if inv else x, 2)
        arr = (arr[::-2, ::-2] if inv else arr[::2, ::2]) if x.ndim == 2 else (arr[::-2] if inv else arr[::2])
        arr.setflags(write=False)
        return arr

    c_nc = {k: _nc(v, k in ("t_s", "iy_s", "ix0_s", "ix1_s", "ek_idx", "a", "A")) for k, v in c.items()}
    _igual_h(_chamar_nativo(obimvisib_mod, c_nc), esp)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    visib_mapa._zerar_chamadas_py()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs_c = [ex.submit(_chamar_nativo, obimvisib_mod, c_nc) for _ in range(8)]
        futs_g = [ex.submit(lambda: (h := [], _chamar_py(visib_mapa._pares_celulas_e_recortar, c, h), h)[2]) for _ in range(8)]
        res_c = [f.result() for f in futs_c]
        res_g = [f.result() for f in futs_g]
    assert all(v == 0 for v in visib_mapa._obter_chamadas_py().values())
    for r in res_c:
        _igual_h(r, esp)
    for h in res_g:
        _igual_h(_compactar_py(h), esp)


@pytest.mark.parametrize("nome", _CENAS_N4B)
def test_caso_c_linhas_visiveis_multi_cenas_densas_t24q(nome, obimvisib_mod, monkeypatch):
    pecas = _cena_triangulo_ingreme(1000.0, 1e-4, eps=1e-6) if nome == "triangulo_ingreme" else _CENAS_DENSAS[nome]()
    # Limiar 500k garante disparo real da sub-grade nas 7 cenas t24q (no default 20M so bench_100k dispara).
    orig_pares = visibilidade._pares_celulas_e_recortar
    monkeypatch.setattr(visibilidade, "_pares_celulas_e_recortar", lambda *a, **kw: orig_pares(*a, lim_denso_pares=500_000, **kw))
    monkeypatch.setenv("OBIM_VISIB_SUBGRADE", "1")
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_mapa._zerar_chamadas_py()
    ref = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=1)
    assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] >= 1, f"{nome} nao disparou subgrade em Python"
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    bloco_calls: list[int] = []
    monkeypatch.setattr(visib_mapa, "_pares_celulas_bloco_py", lambda *a, **kw: bloco_calls.append(1))
    for n_trab in (1, 2, 4):
        visib_mapa._zerar_chamadas_py()
        obt = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=n_trab)
        cnt = visib_mapa._obter_chamadas_py()
        assert all(cnt[k] == 0 for k in _TODAS_CHAVES), f"{nome}/t{n_trab} contadores: {cnt}"
        assert bloco_calls == [], f"{nome}/t{n_trab} caiu para _pares_celulas_bloco_py"
        _igual_visib(obt, ref)


def test_caso_c_pipeline_limiar_padrao_20m(obimvisib_mod, monkeypatch):
    pecas = _cena_benchmark_densa_grande()
    monkeypatch.setenv("OBIM_VISIB_SUBGRADE", "1")
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_mapa._zerar_chamadas_py()
    ref = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=1)
    assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] >= 1
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    bloco_calls: list[int] = []
    monkeypatch.setattr(visib_mapa, "_pares_celulas_bloco_py", lambda *a, **kw: bloco_calls.append(1))
    for n_trab in (1, 4):
        visib_mapa._zerar_chamadas_py()
        obt = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=n_trab)
        cnt = visib_mapa._obter_chamadas_py()
        assert all(cnt[k] == 0 for k in _TODAS_CHAVES), f"bench_20m/t{n_trab} contadores: {cnt}"
        assert bloco_calls == [], f"bench_20m/t{n_trab} caiu para _pares_celulas_bloco_py"
        _igual_visib(obt, ref)
