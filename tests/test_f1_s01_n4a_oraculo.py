# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-N4a: `obimvisib.subgrade_celulas_densas` isolada em C++ e glue em `visib_mapa`.

Limites aceitos: sinal de zero e bits de NaN em empates de `hhi` (`np.argsort` instavel no Python).
"""
from __future__ import annotations

import ast, concurrent.futures, importlib, os, re, shutil, subprocess, sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from obim_geometria import visib_base, visib_mapa, visib_nativo

RAIZ = Path(__file__).resolve().parent.parent
PASTA_NATIVO = RAIZ / "native" / "obim_visib"
BUILD_SH, VISIB_PY = PASTA_NATIVO / "build.sh", RAIZ / "geometria" / "obim_geometria" / "visibilidade.py"
_GUARD_MSVC = re.compile(r"#\s*(?:if\b[^\n]*_M_FP_PRECISE|ifndef\s+_M_FP_PRECISE\b)(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_GUARD_FM = re.compile(r"#\s*(?:ifdef\s+__FAST_MATH__\b|if\s+defined(?:\s*\(\s*__FAST_MATH__\s*\)|\s+__FAST_MATH__\b))(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_MALHA = ("a", "b", "d", "ea", "eb", "tv", "A", "gx", "gy", "nx_", "ny_", "cc_", "tx0", "tx1", "ty0", "ty1", "tzmax", "ex0", "ex1", "ey0", "ey1", "ezmin")
_TODAS_CHAVES = ("unir_intervalos", "filtrar_e_recortar", "expandir_celulas", "subseg_cels", "filtrar_arestas_mapa_z", "pares_celulas", "subgrade_celulas_densas")


def _i64(*v) -> np.ndarray:
    return np.array(v, dtype=np.int64)


def _bits(a: np.ndarray) -> np.ndarray:
    assert a.dtype == np.float64
    return np.ascontiguousarray(a).view(np.uint64)


def _compactar_py(H_l: list) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if not H_l:
        return np.zeros(0, np.int64), np.zeros(0, np.float64), np.zeros(0, np.float64)
    he, lo, hi = H_l[0] if len(H_l) == 1 else tuple(np.concatenate(x) for x in zip(*H_l))
    return visib_mapa._unir_intervalos_py(he, lo, hi)


def _igual_h(obt, esp) -> None:
    assert isinstance(obt, tuple) and len(obt) == 3
    assert obt[0].dtype == np.int64 and obt[1].dtype == np.float64 and obt[2].dtype == np.float64
    assert np.array_equal(obt[0], esp[0]) and np.array_equal(_bits(obt[1]), _bits(esp[1])) and np.array_equal(_bits(obt[2]), _bits(esp[2]))


def _cena_sub(
    tris, arestas, cels_tri: dict[int, list[int]], eobj_d, ecel_d, *,
    bx0: int = 0, by0: int = 0, Wl: int = 1, mn_x: float = 0.0, mn_y: float = 0.0, cg: float = 1.0,
    tol_z: float = 1e-4, d_eps: float = 0.0, ncel: int | None = None,
) -> dict:
    p = np.asarray(tris, np.float64).reshape(-1, 3)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, tv, _ = visib_base._preparar_triangulos(
        p, np.arange(len(p), dtype=np.int64).reshape(-1, 3)
    )
    assert len(A) == len(tris)
    a = np.asarray([e[0] for e in arestas], np.float64).reshape(-1, 3)
    b = np.asarray([e[1] for e in arestas], np.float64).reshape(-1, 3)
    nt, ne = len(A), len(a)
    nc = ncel if ncel is not None else max(max(cels_tri.keys(), default=0), max(ecel_d, default=0)) + 1
    cont, ini_cel, flat = np.zeros(nc, np.int64), np.zeros(nc, np.int64), []
    for c in sorted(cels_tri):
        ini_cel[c], cont[c] = len(flat), len(cels_tri[c])
        flat.extend(cels_tri[c])
    return dict(
        eobj_d=np.asarray(eobj_d, np.int64), ecel_d=np.asarray(ecel_d, np.int64),
        cont=cont, ini_cel=ini_cel, tri_por_cel=np.asarray(flat, np.int64),
        bx0=int(bx0), by0=int(by0), Wl=int(Wl), mn_x=float(mn_x), mn_y=float(mn_y), cg=float(cg),
        a=a, b=b, d=b - a, ea=np.full(ne, -1, np.int64), eb=np.full(ne, -2, np.int64), tv=tv,
        A=A, gx=gx, gy=gy, nx_=nx_, ny_=ny_, cc_=cc_, tx0=tx0, tx1=tx1, ty0=ty0, ty1=ty1, tzmax=tzmax,
        ex0=np.minimum(a[:, 0], b[:, 0]), ex1=np.maximum(a[:, 0], b[:, 0]),
        ey0=np.minimum(a[:, 1], b[:, 1]), ey1=np.maximum(a[:, 1], b[:, 1]),
        ezmin=np.minimum(a[:, 2], b[:, 2]), nt_all=max(nt, 1), tol_z=float(tol_z), d_eps=float(d_eps),
    )


def _chamar_nativo(mod, c: dict):
    """Helper unico da ponte `obimvisib.subgrade_celulas_densas` (ordem exata da spec N4a secao 1)."""
    return mod.subgrade_celulas_densas(
        c["eobj_d"], c["ecel_d"], c["cont"], c["ini_cel"], c["tri_por_cel"],
        c["bx0"], c["by0"], c["Wl"], c["mn_x"], c["mn_y"], c["cg"],
        *(c[k] for k in _MALHA), c["tol_z"], c["d_eps"],
    )


def _chamar_py(fn, c: dict, H_l: list) -> None:
    fn(
        c["eobj_d"], c["ecel_d"], c["cont"], c["ini_cel"], c["tri_por_cel"],
        c["bx0"], c["by0"], c["Wl"], c["mn_x"], c["mn_y"], c["cg"],
        *(c[k] for k in _MALHA), c["nt_all"], c["tol_z"], c["d_eps"], H_l,
    )


def _comparar(mod, c: dict):
    H_py: list = []
    _chamar_py(visib_mapa._subgrade_celulas_densas_py, c, H_py)
    nat = _chamar_nativo(mod, c)
    _igual_h(nat, _compactar_py(H_py))
    return nat


@pytest.fixture(scope="module")
def obimvisib_mod(tmp_path_factory):
    bash = shutil.which("bash")
    if os.environ.get("OBIM_VISIB_BUILD") != "1" or not os.environ.get("CONDA_PREFIX") or shutil.which("cmake") is None or bash is None:
        pytest.skip("requer OBIM_VISIB_BUILD=1, CONDA_PREFIX, cmake e bash no PATH")
    assert BUILD_SH.is_file(), f"ausente: {BUILD_SH}"
    out = tmp_path_factory.mktemp("obimvisib_n4a")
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


def test_fontes_guardas_fp_contrato_e_contador():
    cpps = sorted(PASTA_NATIVO.glob("*.cpp"))
    assert cpps
    for cpp in cpps:
        assert _tem_guarda(cpp.resolve(), _GUARD_MSVC), f"falta guarda _M_FP_PRECISE em {cpp.name}"
        assert _tem_guarda(cpp.resolve(), _GUARD_FM), f"falta guarda __FAST_MATH__ em {cpp.name}"
    for arq in [*cpps, *sorted(PASTA_NATIVO.glob("*.h")), PASTA_NATIVO / "CMakeLists.txt"]:
        txt = arq.read_text(encoding="utf-8")
        cod = re.sub(r"#.*", "", txt) if arq.name == "CMakeLists.txt" else re.sub(r"^\s*#\s*error\b.*$", "", _sem_com(txt), flags=re.M)
        assert "-ffast-math" not in cod.lower() and "/fp:fast" not in cod.lower(), f"flag proibida em {arq.name}"
    for no in ast.walk(ast.parse(VISIB_PY.read_text(encoding="utf-8"))):
        nomes = [al.name for al in no.names] if isinstance(no, ast.Import) else ([no.module or "", *(al.name for al in no.names)] if isinstance(no, ast.ImportFrom) else [])
        assert all("visib_nativo" not in n and "obimvisib" not in n for n in nomes), f"import proibido: {nomes}"
    for nome in ("_subgrade_celulas_densas_py", "_subgrade_celulas_densas_nativo", "_subgrade_celulas_densas"):
        assert callable(getattr(visib_mapa, nome, None)), f"ausente em visib_mapa: {nome}"
    assert "subgrade_celulas_densas" in visib_mapa._obter_chamadas_py()


def test_seletor_contador_import_error_int32_e_integracao_n3c(obimvisib_mod, monkeypatch):
    c = _cena_sub([[(0.05, 0.05, 5), (0.85, 0.05, 5), (0.05, 0.85, 5)]], [[(0.1, 0.2, 0), (0.6, 0.2, 0)]], {0: [0]}, [0], [0])
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_mapa._zerar_chamadas_py()
    H_py: list = []
    _chamar_py(visib_mapa._subgrade_celulas_densas, c, H_py)
    assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] == 1 and len(H_py) == 1
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    for fake in (None, SimpleNamespace(versao=lambda: visib_nativo.VERSAO_ESPERADA, flags_fp=lambda: "")):
        monkeypatch.setitem(sys.modules, "obimvisib", fake)
        visib_mapa._zerar_chamadas_py()
        with pytest.raises(ImportError, match=r".+"):
            _chamar_py(visib_mapa._subgrade_celulas_densas, c, [])
        assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] == 0
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    c32 = dict(c, nt_all=0, **{k: c[k].astype(np.int32) for k in ("eobj_d", "ecel_d", "cont", "ini_cel", "tri_por_cel", "ea", "eb", "tv")})
    visib_mapa._zerar_chamadas_py()
    H_nat: list = []
    _chamar_py(visib_mapa._subgrade_celulas_densas, c32, H_nat)
    assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] == 0 and len(H_nat) == 1
    _igual_h(_compactar_py(H_nat), _compactar_py(H_py))
    H_vaz: list = []
    _chamar_py(visib_mapa._subgrade_celulas_densas, dict(c32, eobj_d=np.zeros(0, np.int32)), H_vaz)
    assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] == 0 and len(H_vaz) == 0
    # Queda hibrida N3c chama _subgrade_celulas_densas agora nativa: todas as 7 chaves == 0 com OBIM_VISIB_NATIVO=1.
    tris = [[(0.02 + 0.002 * k, 0.02, 5.0 + 0.005 * k), (0.98, 0.02, 5.0 + 0.005 * k), (0.02 + 0.002 * k, 0.98, 5.0 + 0.005 * k)] for k in range(128)]
    p = np.asarray(tris, np.float64).reshape(-1, 3)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, tv, _ = visib_base._preparar_triangulos(p, np.arange(len(p), dtype=np.int64).reshape(-1, 3))
    a, b = np.array([[0.05, 0.15, 0.0], [0.05, 0.35, 0.0]]), np.array([[0.9, 0.15, 0.0], [0.9, 0.35, 0.0]])
    args_p = (
        np.arange(128, dtype=np.int64), np.zeros(128, np.int64), np.zeros(128, np.int64), np.zeros(128, np.int64),
        _i64(0, 1), np.full(2, -np.inf), False, 0.0, 0.0, 1.0, 2, 1, a, b, b - a, _i64(-1, -1), _i64(-2, -2), tv,
        A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax,
        np.minimum(a[:, 0], b[:, 0]), np.maximum(a[:, 0], b[:, 0]), np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1]),
        np.minimum(a[:, 2], b[:, 2]), 128, 1e-4, 0.0, True,
    )
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_mapa._zerar_chamadas_py()
    Hp_py, Hp_nat = [], []
    visib_mapa._pares_celulas_e_recortar(*args_p, Hp_py, lim_denso_pares=200)
    assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] == 1
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    visib_mapa._zerar_chamadas_py()
    visib_mapa._pares_celulas_e_recortar(*args_p, Hp_nat, lim_denso_pares=200)
    cnt = visib_mapa._obter_chamadas_py()
    assert all(cnt[k] == 0 for k in _TODAS_CHAVES), f"esperava 0 em todas as 7 chaves: {cnt}"
    _igual_h(_compactar_py(Hp_nat), _compactar_py(Hp_py))


def test_vazios_so_fino_so_grd_200k_e_misto_m5_finalizar(obimvisib_mod, monkeypatch):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    t_base, a_base = [[(0.05, 0.05, 5), (0.85, 0.05, 5), (0.05, 0.85, 5)]], [[(0.1, 0.2, 0), (0.6, 0.2, 0)]]
    # Vazios: eobj_d=[], cont==0 (comparados com Python) e ecel_d=[] (direto no nativo).
    assert len(_comparar(obimvisib_mod, _cena_sub(t_base, a_base, {0: [0]}, [], [0]))[0]) == 0
    assert len(_comparar(obimvisib_mod, _cena_sub(t_base, a_base, {}, [0], [0], ncel=1))[0]) == 0
    for eo_v, ec_v in (([0], []), ([], [])):
        r_v = _chamar_nativo(obimvisib_mod, _cena_sub(t_base, a_base, {0: [0]}, eo_v, ec_v))
        _igual_h(r_v, (np.zeros(0, np.int64), np.zeros(0, np.float64), np.zeros(0, np.float64)))
    # So t_fino com duplicatas/fora de ordem em eobj_d e ecel_d + aresta descartada por ok_clip.
    c_fino = _cena_sub(
        [[(0.05, 0.05, 5), (0.45, 0.05, 5), (0.05, 0.45, 5)], [(0.55, 0.05, 6), (0.95, 0.05, 6), (0.55, 0.45, 6)]],
        [[(0.1, 0.15, 0), (0.9, 0.15, 0)], [(3.0, 3.0, 0), (4.0, 3.0, 0)], [(0.6, 0.1, 0), (0.8, 0.1, 0)]],
        {0: [1, 0, 0]}, [2, 1, 0, 2, 0], [0, 0], Wl=1, cg=1.0,
    )
    assert _comparar(obimvisib_mod, c_fino)[0].tolist() == [0, 0, 2]
    assert len(_comparar(obimvisib_mod, dict(c_fino, eobj_d=_i64(1)))[0]) == 0
    # So t_grd <= 200k pares e > 200k pares (aciona pre-filtro g_* e fatias step_g).
    c_g_peq = _cena_sub([[(0, 0, 5), (4, 0, 5), (0, 4, 5)]], [[(0.2, 0.2, 0), (1.0, 0.2, 0)], [(0.2, 0.3, 9), (1.0, 0.3, 9)]], {0: [0], 15: [0]}, [1, 0], [15, 0], Wl=4, cg=1.0)
    assert _comparar(obimvisib_mod, c_g_peq)[0].tolist() == [0]
    tris_201 = [[(0.0, 0.0, 5.0 + 0.001 * k), (4.0, 0.0, 5.0 + 0.001 * k), (0.0, 4.0, 5.0 + 0.001 * k)] for k in range(201)]
    ars_1001 = [[(0.2, 0.2, 0.0), (1.0, 0.2, 0.0)], [(0.2, 0.4, 9.0), (1.0, 0.4, 9.0)]] + [[(10.0, 10.0, 0.0), (11.0, 10.0, 0.0)] for _ in range(999)]
    c_g_big = _cena_sub(tris_201, ars_1001, {0: list(range(201)), 15: [0]}, list(range(1001)), [0, 15], Wl=4, cg=1.0)
    assert _comparar(obimvisib_mod, c_g_big)[0].tolist() == [0]
    # Misto t_grd + t_fino na mesma aresta e0 (sobrepostos, t_fino estende hhi) + e1 em t_grd: mata M5 (finalizar_intervalos).
    c_misto = _cena_sub(
        [[(0.0, 0.0, 5), (4.0, 0.0, 5), (0.0, 4.0, 5)], [(3.4, 0.05, 6), (4.2, 0.05, 6), (3.4, 0.55, 6)]],
        [[(0.1, 0.15, 0), (4.5, 0.15, 0)], [(0.1, 2.5, 0), (1.0, 2.5, 0)]],
        {0: [0, 1], 15: [0]}, [0, 1], [0, 15], Wl=4, cg=1.0,
    )
    assert _comparar(obimvisib_mod, c_misto)[0].tolist() == [0, 1]


def test_mutantes_m1_m2_m3_m4_m5_nan_e_sinal_zero(obimvisib_mod, monkeypatch):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    # M1a: omitir eps=|d_eps| na caixa de t_densos (aresta so toca celula (1,0), nao (0,0)).
    c_m1a = _cena_sub([[(0, 0, 5), (0.24, 0, 5), (0.24, 0.24, 5)]], [[(0.28, 0.02, 0), (0.22, 0.92, 0)]], {0: [0]}, [0], [0], d_eps=-0.05)
    assert _comparar(obimvisib_mod, c_m1a)[0].tolist() == [0]
    # M1b: omitir pad_box = eps + 1e-9 no clip_eixo (testa parcela eps e parcela +1e-9).
    c_m1b1 = _cena_sub([[(-0.03, 0, 5), (0.3, 0, 5), (-0.03, 0.4, 5)]], [[(-0.02, 0.05, 0), (-0.02, 0.35, 0)]], {0: [0]}, [0], [0], d_eps=-0.05)
    c_m1b2 = _cena_sub([[(-1e-8, 0, 5), (0.3, 0, 5), (-1e-8, 0.4, 5)]], [[(-5e-10, 0.05, 0), (-5e-10, 0.35, 0)]], {0: [0]}, [0], [0], d_eps=0.0)
    assert _comparar(obimvisib_mod, c_m1b1)[0].tolist() == [0] and _comparar(obimvisib_mod, c_m1b2)[0].tolist() == [0]
    # M1c: omitir folga 1e-12 em ok_clip (t_hi >= t_lo - 1e-12): aresta raspando canto (-1e-9, -1e-9) com t_hi ~= t_lo - 1e-13.
    ax_c, ay_c = -0.5 - 1e-9, 0.5 - 1e-9 - 1e-13
    c_m1c = _cena_sub([[(-0.4, -0.4, 5), (0.2, -0.1, 5), (-0.1, 0.2, 5)]], [[(ax_c, ay_c, 0), (ax_c + 1.0, ay_c - 1.0, 0)]], {0: [0]}, [0], [0])
    assert _comparar(obimvisib_mod, c_m1c)[0].tolist() == [0]
    # M2: usar tzmax sem z_dil em sub_tzmax (triangulos ingremes com gx>0 e gy<0 na margem eps).
    c_m2x = _cena_sub([[(0, 0, 0), (0.19, 0, 9.5), (0, 0.19, 0)]], [[(0.19, 0.01, 10.2), (0.94, 0.01, 9.0)]], {0: [0]}, [0], [0], d_eps=-0.05)
    c_m2y = _cena_sub([[(0.01, 0.99, 0), (0.20, 0.99, 0), (0.01, 0.80, 9.5)]], [[(0.02, 0.80, 10.2), (0.02, 0.05, 9.0)]], {0: [0]}, [0], [0], d_eps=-0.05)
    assert _comparar(obimvisib_mod, c_m2x)[0].tolist() == [0] and _comparar(obimvisib_mod, c_m2y)[0].tolist() == [0]
    # M3: recortar contra (a_clip, d_clip) em vez de (a, b, d) originais corrompe [hlo, hhi].
    c_m3 = _cena_sub([[(0.2, 0.1, 5), (0.8, 0.1, 5), (0.2, 0.9, 5)]], [[(-5.0, 0.3, 0), (5.0, 0.3, 0)]], {0: [0]}, [0], [0])
    he3, lo3, hi3 = _comparar(obimvisib_mod, c_m3)
    assert he3.tolist() == [0] and abs(float(lo3[0]) - 0.52) < 1e-12 and abs(float(hi3[0]) - 0.565) < 1e-12
    # M4a: n_sub==64 (8x8 -> t_fino, e0 fora da bbox descartada) vs n_sub==65 (13x5 -> t_grd, e1 recortada).
    c_m4a = _cena_sub(
        [[(2.55, 0.05, 5), (6.0, 0.05, 5), (6.0, 1.80, 5)], [(1.30, 2.05, 5), (6.0, 2.05, 5), (6.0, 3.05, 5)]],
        [[(4.5, 0.5, 0), (5.5, 0.5, 0)], [(4.5, 2.5, 0), (5.5, 2.5, 0)]], {0: [0], 15: [1]}, [0, 1], [0, 15], Wl=4,
    )
    assert _comparar(obimvisib_mod, c_m4a)[0].tolist() == [1]
    # M4b / Spec 3.2: NaN em t_grd com <= 200k pares nao pode contaminar poda g_* e descartar t0 valido.
    c_m4b = _cena_sub([[(0, 0, 5), (4, 0, 5), (0, 4, 5)], [(0, 0, 4), (4, 0, 4), (0, 4, 4)]], [[(0.2, 0.2, 0), (1.0, 0.2, 0)]], {0: [0, 1], 15: [0, 1]}, [0], [0, 15], Wl=4)
    c_m4b["tzmax"] = c_m4b["tzmax"].copy()
    c_m4b["tzmax"][1] = np.nan
    assert _comparar(obimvisib_mod, c_m4b)[0].tolist() == [0]
    # M5a: kt1=(k+1)/dn vs kt0+1/dn (nsub=5, k=2); + sub_tzmax propagando NaN em (2,1) e (3,1).
    dy = float(np.nextafter(5.0 / 3.0, -np.inf))
    c_m5 = _cena_sub([[(1.1, 1.0, 5), (3.5, 1.0, 5), (1.1, 1.9, 5)], [(2.1, 1.1, 5), (3.5, 1.1, 5), (2.1, 1.8, 5)]], [[(0.0, 0.0, 0.0), (4.0, dy, 0.0)]], {0: [0, 1]}, [0], [0], cg=4.0)
    c_m5["tzmax"] = c_m5["tzmax"].copy()
    c_m5["tzmax"][1] = np.nan
    assert _comparar(obimvisib_mod, c_m5)[0].tolist() == []
    # NaN em sub_tzmax de t_fino descarta par da mesma sub-celula (max_f propaga NaN).
    c_szn = _cena_sub([[(0.05, 0.05, 5), (0.2, 0.05, 5), (0.05, 0.2, 5)], [(0.05, 0.05, 4), (0.2, 0.05, 4), (0.05, 0.2, 4)]], [[(0.06, 0.08, 0), (0.15, 0.08, 0)]], {0: [0, 1]}, [0], [0])
    c_szn["tzmax"] = c_szn["tzmax"].copy()
    c_szn["tzmax"][1] = np.nan
    assert _comparar(obimvisib_mod, c_szn)[0].tolist() == []
    # Spec 3.1/3.3: -0.0 em hlo preservado bit a bit em empate t0 (-0.0) vs t1 (+0.0) na sub-grade.
    c_s0 = _cena_sub([[(-0.5, -0.5, 5), (1.5, -0.5, 5), (-0.5, 1.5, 5)], [(-0.5, -0.5, 6), (1.5, -0.5, 6), (-0.5, 1.5, 6)]], [[(0.0, 0.1, 0), (0.5, 0.1, 0)]], {0: [0, 1]}, [0], [0])
    c_s0["tx0"] = np.array([-0.0, 0.0], dtype=np.float64)
    assert int(_bits(_comparar(obimvisib_mod, c_s0)[1])[0]) == 0x8000000000000000


def test_dois_clusters_while_ws_hs_e_overflow_int64_secao3_4(obimvisib_mod, monkeypatch):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    # 2 clusters (0,0) e (399,399) com 100 tris: Ws_ini*Hs_ini > 2_000_000 -> itera cg_sub *= 1.5.
    tris = [[(0.05 + 0.005 * k, 0.05, 5.0 + 0.01 * k), (0.95, 0.05, 5.0 + 0.01 * k), (0.05 + 0.005 * k, 0.95, 5.0 + 0.01 * k)] for k in range(50)]
    tris += [[(399.05 + 0.005 * k, 399.05, 5.0 + 0.01 * k), (399.95, 399.05, 5.0 + 0.01 * k), (399.05 + 0.005 * k, 399.95, 5.0 + 0.01 * k)] for k in range(50)]
    ars = [[(0.1, 0.2, 0), (0.8, 0.2, 0)], [(399.1, 399.2, 0), (399.8, 399.2, 0)]]
    c_2c = _cena_sub(tris, ars, {0: list(range(50)), 400 * 399 + 399: list(range(50, 100))}, [0, 1], [0, 400 * 399 + 399], Wl=400, cg=1.0)
    assert _comparar(obimvisib_mod, c_2c)[0].tolist() == [0, 1]
    # Spec 3.4: Ws_ini*Hs_ini > 2^63 via CSR stride-0 (sem copiar cont/ini_cel); deve iterar em double sem UB.
    Wl_g = 10**9
    c1 = (Wl_g - 1) * Wl_g + (Wl_g - 1)
    c_ov = _cena_sub([[(0.0, 0.0, 5), (1.0, 0.0, 5), (0.0, 1.0, 5)]], [[(0.1, 0.1, 0), (0.8, 0.1, 0)]], {0: [0]}, [0], [0, c1], Wl=Wl_g, cg=1.0, ncel=1)
    c_ov["cont"] = np.broadcast_to(_i64(1), (c1 + 1,))
    c_ov["ini_cel"] = np.broadcast_to(_i64(0), (c1 + 1,))
    assert _comparar(obimvisib_mod, c_ov)[0].tolist() == [0]


def test_validacoes_erros_caixa_invertida_e_limites_secao4(obimvisib_mod, monkeypatch):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    c = _cena_sub([[(0.05, 0.05, 5), (0.20, 0.05, 5), (0.05, 0.20, 5)], [(0.3, 0.05, 5), (0.4, 0.05, 5), (0.3, 0.2, 5)]], [[(0.06, 0.08, 0), (0.18, 0.08, 0)]], {0: [0, 1]}, [0], [0], Wl=1, cg=1.0)
    # Spec 3.5 / 4.2: valida malha e cont.n == ini_cel.n ANTES do retorno vazio.
    vazio = dict(c, eobj_d=np.zeros(0, np.int64), ecel_d=np.zeros(0, np.int64))
    for ov in [
        dict(cont=np.zeros(2, np.int64)), dict(a=np.zeros((1, 2))), dict(b=np.zeros((2, 3))),
        dict(tzmax=np.zeros(3)), dict(tv=np.zeros((2, 2), np.int64)),
    ]:
        with pytest.raises(ValueError):
            _chamar_nativo(obimvisib_mod, dict(vazio, **ov))
    # Spec 4.3: divisao por zero, cg/mn invalidos, area_d=+inf (laco infinito cg_sub) e overflow bx0/by0.
    for ov in [
        dict(Wl=0), dict(Wl=-1), *(dict(cg=v) for v in (0.0, -1.0, np.nan, np.inf, -np.inf, 1e200)),
        *(dict(mn_x=v) for v in (np.nan, np.inf, -np.inf)), *(dict(mn_y=v) for v in (np.nan, np.inf, -np.inf)),
        dict(bx0=(1 << 63) - 1), dict(by0=(1 << 63) - 1),
        dict(Wl=2, bx0=(1 << 63) - 1, cont=_i64(1, 1), ini_cel=_i64(0, 0), ecel_d=_i64(1)),
        dict(d_eps=1e8, a=np.array([[0.0, 0.1, 0.0]]), b=np.array([[1e8, 0.1, 0.0]]), d=np.array([[1e8, 0.0, 0.0]])),
    ]:
        with pytest.raises((ValueError, OverflowError)):
            _chamar_nativo(obimvisib_mod, dict(c, **ov))
    # Spec 4.2: OOB em eobj_d, ecel_d e tri_por_cel (IndexError), mais cont/ini_cel invalidos e overflow beg+cnt.
    for ov in [dict(eobj_d=_i64(-1)), dict(eobj_d=_i64(1)), dict(ecel_d=_i64(-1)), dict(ecel_d=_i64(1)), dict(tri_por_cel=_i64(-1, 0)), dict(tri_por_cel=_i64(0, 2))]:
        with pytest.raises(IndexError):
            _chamar_nativo(obimvisib_mod, dict(c, **ov))
    for ov in [dict(cont=_i64(-1)), dict(ini_cel=_i64(-1)), dict(cont=_i64(3)), dict(ini_cel=_i64(1), cont=_i64(2)), dict(ini_cel=_i64((1 << 63) - 1), cont=_i64(2))]:
        with pytest.raises((ValueError, IndexError, OverflowError)):
            _chamar_nativo(obimvisib_mod, dict(c, **ov))
    # Spec 4.1 / 3.5: caixa invertida tx0 > tx1 (ix1 == ix0 - 1 pula sem heap overflow; ix1 < ix0 - 1 levanta ValueError).
    c_inv0 = dict(c, tx0=np.array([0.05, 0.30]), tx1=np.array([0.20, 0.20]))
    assert _chamar_nativo(obimvisib_mod, c_inv0)[0].tolist() == [0]
    for ov in (dict(tx0=np.array([0.05, 0.80]), tx1=np.array([0.20, 0.10])), dict(ty0=np.array([0.05, 0.80]), ty1=np.array([0.20, 0.10]))):
        with pytest.raises(ValueError):
            _chamar_nativo(obimvisib_mod, dict(c, **ov))
    # Spec 3.5: d com NaN -> nsub=1 sem UB; cel_clamp(1e300/+inf) -> dim - 1 sem UB.
    r_nan = _chamar_nativo(obimvisib_mod, dict(c, d=np.array([[np.nan, 0.0, 0.0]])))
    assert isinstance(r_nan, tuple) and len(r_nan) == 3
    c_big = _cena_sub([[(0.0, 0.0, 5), (2.0, 0.0, 5), (0.0, 2.0, 5)]], [[(0.7, 0.2, 0), (0.9, 0.2, 0)]], {0: [0]}, [0], [0])
    assert _chamar_nativo(obimvisib_mod, dict(c_big, tx1=np.array([1e300]), ty1=np.array([1e300])))[0].tolist() == [0]
    assert len(_comparar(obimvisib_mod, dict(c_big, tx1=np.array([np.inf]), ty1=np.array([np.inf])))[0]) == 0


def test_nao_contiguos_somente_leitura_e_threads(obimvisib_mod, monkeypatch):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    rng = np.random.default_rng(20260421)
    nt, ne = 24, 28
    bt = rng.uniform(0.05, 1.5, (nt, 3))
    tris = np.stack([bt, bt + rng.uniform([0.2, -0.1, -0.1], [0.8, 0.3, 0.2], (nt, 3)), bt + rng.uniform([-0.1, 0.2, -0.1], [0.3, 0.8, 0.2], (nt, 3))], axis=1)
    tris[0] = [[0.0, 0.0, 4.0], [4.0, 0.0, 4.0], [0.0, 4.0, 4.0]]
    ars = np.stack([rng.uniform(-0.3, 2.3, (ne, 3)), rng.uniform(-0.3, 2.3, (ne, 3))], axis=1)
    cels = {0: list(range(0, 14)), 1: list(range(8, 20)), 2: list(range(12, 24)), 3: [0, 3, 7, 15, 23]}
    c = _cena_sub(tris, ars, cels, list(range(ne)) + [0, 5], [0, 1, 2, 3, 0], Wl=2, cg=1.0, d_eps=-1e-3)
    esp = _comparar(obimvisib_mod, c)

    def _nc(x, inv: bool):
        if not isinstance(x, np.ndarray):
            return x
        arr = np.asfortranarray((x[::-1, ::-1] if inv else x).repeat(2, 0).repeat(2, 1)) if x.ndim == 2 else np.repeat(x[::-1] if inv else x, 2)
        arr = (arr[::-2, ::-2] if inv else arr[::2, ::2]) if x.ndim == 2 else (arr[::-2] if inv else arr[::2])
        arr.setflags(write=False)
        return arr

    c_nc = {k: _nc(v, k in ("eobj_d", "ecel_d", "cont", "ini_cel", "tri_por_cel", "a", "A", "tx0")) for k, v in c.items()}
    _igual_h(_chamar_nativo(obimvisib_mod, c_nc), esp)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    visib_mapa._zerar_chamadas_py()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs_c = [ex.submit(_chamar_nativo, obimvisib_mod, c_nc) for _ in range(8)]
        futs_g = [ex.submit(lambda: (h := [], _chamar_py(visib_mapa._subgrade_celulas_densas, c, h), h)[2]) for _ in range(8)]
        for f in futs_c:
            _igual_h(f.result(), esp)
        for f in futs_g:
            _igual_h(_compactar_py(f.result()), esp)
    assert visib_mapa._obter_chamadas_py()["subgrade_celulas_densas"] == 0
