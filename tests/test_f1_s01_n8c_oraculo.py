# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-N8c: `_preparar_triangulos` em C++ com equivalencia bit a bit.

Contrato prescrito (Hydrogen implementa lendo este arquivo):
1. `obimvisib.preparar_triangulos(P, Tw)`:
   - Args (ordem exata): `P` ndarray `float64` 2D `(nP, 3)` e `Tw` ndarray `int64` 2D `(m, 3)`,
     CPU, `.noconvert()` em ambos (`TypeError` em dtype/ndim errado), `View2D` com strides
     (aceita nao-contiguo, invertido e somente leitura) e `gil_scoped_release` no nucleo.
   - Validacao (mesmo com `m == 0` ou `nP == 0`):
     * `P.shape[1] != 3` ou `Tw.shape[1] != 3` -> `ValueError` (`std::invalid_argument`).
     * `P` com qualquer `NaN`, `+inf` ou `-inf` (mesmo nao referenciado) -> `ValueError`.
     * Indice de `Tw` `< 0` ou `>= len(P)` (inclusive `nP == 0` com `m > 0`) -> `IndexError`.
     * `m == 0` (com `nP >= 0` e `P` valido) devolve os 13 arrays vazios (`k = 0`) abaixo.
   - Retorno: tupla de 13 ndarrays C-contiguos na MESMA ordem de `visib_base._preparar_triangulos`
     (`k` = triangulos com `ln3 > 1e-14` e `|D| > 1e-8 * ln3`):
     [0] `A` float64 `(k,3)` (vertice 0)         | [1] `gx` float64 `(k,)` (dz/dx)
     [2] `gy` float64 `(k,)` (dz/dy)             | [3] `nx_` float64 `(k,3)` (-dy/ln, arestas A-B2,B2-C2,C2-A)
     [4] `ny_` float64 `(k,3)` (dx/ln)           | [5] `cc_` float64 `(k,3)` ((dy*P0x-dx*P0y)/ln)
     [6] `xmin` float64 `(k,)` min((Ax,B2x),C2x) | [7] `xmax` float64 `(k,)` max((Ax,B2x),C2x)
     [8] `ymin` float64 `(k,)` min((Ay,B2y),C2y) | [9] `ymax` float64 `(k,)` max((Ay,B2y),C2y)
     [10] `zmax` float64 `(k,)` max((Az,B2z),C2z)| [11] `tv` int64 `(k,3)` Tw[ok] original (SEM trocar B2/C2)
     [12] `area_meia` float64 `(k,)` (0.5 * |D|)
   - Operacoes FP no C++: so `+ - * /`, `std::sqrt`, `std::fabs`, `std::hypot`, comparacoes;
     sem FMA (`-ffp-contract=off` fora de MSVC, `/fp:precise` em MSVC); `ln3 = sqrt((n0*n0+n1*n1)+n2*n2)`;
     `min`/`max` via `a < b ? a : b` e `a > b ? a : b` (empate `-0.0/+0.0` devolve o 2o operando),
     associacao `((A, B2), C2)`.
2. Glue (`visib_base._preparar_triangulos`): com `OBIM_VISIB_NATIVO=1`, converte `(P, Tw)` para
   `(float64, int64)` via `np.asarray` e chama `visib_nativo.exigir("preparar_triangulos")`
   (`ImportError` sem queda silenciosa). Contador em `visib_nativo._CHAMADAS_PY`:
   `"preparar_triangulos"` (`0` nativo, `>= 1` Python). `visibilidade.py` sem importar `visib_nativo`/`obimvisib`.
3. Mutantes: M1 FMA ligado (CMake + `flags_fp()` + bits); M2 `hypot` -> `sqrt(dx*dx+dy*dy)`;
   M3 `h <= 1e-12`; M4 `>=` no `ok`; M5 `B2/C2` trocados sem `D < 0`; M6 `min`/`max` com 1o no
   empate (associacao `(A, (B2, C2))` com `a < b ? a : b` / `a > b ? a : b` e EQUIVALENTE : devolve
   o ultimo minimo/maximo nos dois); M7 `ln3` outra ordem de soma (morto na borda);
   M8 `0.5 * D` -> `D / 2` (EQUIVALENTE IEEE 754); M9 indice de `tv` trocado.
"""
from __future__ import annotations

import ast, concurrent.futures, ctypes, importlib, os, re, shutil, subprocess, sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from obim_geometria import visib_base, visib_nativo, visibilidade

RAIZ = Path(__file__).resolve().parent.parent
PASTA_NATIVO = RAIZ / "native" / "obim_visib"
BUILD_SH, VISIB_PY = PASTA_NATIVO / "build.sh", RAIZ / "geometria" / "obim_geometria" / "visibilidade.py"
_NEG0, _POS0 = np.uint64(0x8000000000000000), np.uint64(0x0000000000000000)
_GUARD_MSVC = re.compile(r"#\s*(?:if\b[^\n]*_M_FP_PRECISE|ifndef\s+_M_FP_PRECISE\b)(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_GUARD_FM = re.compile(r"#\s*(?:ifdef\s+__FAST_MATH__\b|if\s+defined(?:\s*\(\s*__FAST_MATH__\s*\)|\s+__FAST_MATH__\b))(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_TODAS_CHAVES = (
    "unir_intervalos", "filtrar_e_recortar", "expandir_celulas", "subseg_cels", "filtrar_arestas_mapa_z",
    "pares_celulas", "subgrade_celulas_densas", "dedup_triangulos", "agrupar_arestas", "preparar_triangulos",
)
_SAIDA_SPEC = (
    (np.float64, 2), (np.float64, 1), (np.float64, 1), (np.float64, 2), (np.float64, 2), (np.float64, 2),
    (np.float64, 1), (np.float64, 1), (np.float64, 1), (np.float64, 1), (np.float64, 1), (np.int64, 2), (np.float64, 1),
)


def _bits(a: np.ndarray) -> np.ndarray:
    assert a.dtype == np.float64
    return np.ascontiguousarray(a).view(np.uint64)

def _igual_arr(obt: np.ndarray, esp: np.ndarray, *, c_contig: bool = False, tag: str = "") -> None:
    assert isinstance(obt, np.ndarray) and obt.shape == esp.shape and obt.dtype == esp.dtype, f"{tag}: {obt.shape}/{obt.dtype} != {esp.shape}/{esp.dtype}"
    assert (not c_contig) or obt.flags["C_CONTIGUOUS"], f"{tag}: nao C-contiguo"
    assert (np.array_equal(_bits(obt), _bits(esp)) if esp.dtype == np.float64 else np.array_equal(obt, esp)), f"{tag}: divergencia bit a bit"

def _igual_prep(obt: tuple, esp: tuple, *, tag: str = "") -> None:
    assert isinstance(obt, tuple) and len(obt) == 13 and len(esp) == 13, f"{tag}: len {len(obt)} != 13"
    k = len(esp[0])
    for i, ((dt, nd), ao, ae) in enumerate(zip(_SAIDA_SPEC, obt, esp)):
        forma = (k, 3) if nd == 2 else (k,)
        assert ao.shape == forma and ao.dtype == dt and ao.flags["C_CONTIGUOUS"], f"{tag}[{i}]: {ao.shape}/{ao.dtype}/C={ao.flags['C_CONTIGUOUS']}"
        _igual_arr(ao, ae, c_contig=True, tag=f"{tag}[{i}]")

def _igual_visib(obt: list, esp: list) -> None:
    assert len(obt) == len(esp)
    for i, (po, pe) in enumerate(zip(obt, esp)):
        assert len(po) == len(pe), f"peca {i}: {len(po)} != {len(pe)}"
        for j, (so, se) in enumerate(zip(po, pe)):
            _igual_arr(so, se, tag=f"visib[{i}][{j}]")


# Helper unico de chamada nativa (assinatura do contrato acima).
def _chamar_preparar(mod, P: np.ndarray, Tw: np.ndarray): return mod.preparar_triangulos(P, Tw)
def _sem_com(txt: str) -> str: return re.sub(r"//.*", "", re.sub(r"/\*.*?\*/", "", txt, flags=re.S))


def _tem_guarda(arq: Path, pat: re.Pattern[str], vistos: set[Path] | None = None) -> bool:
    vistos = set() if vistos is None else vistos
    if arq in vistos or not arq.is_file():
        return False
    vistos.add(arq)
    cod = _sem_com(arq.read_text(encoding="utf-8"))
    return bool(pat.search(cod)) or any(_tem_guarda((arq.parent / inc).resolve(), pat, vistos) for inc in re.findall(r'#\s*include\s*"([^"]+)"', cod))


def _nc_ro(x: np.ndarray, inv: bool) -> np.ndarray:
    arr = np.asfortranarray((x[::-1, ::-1] if inv else x).repeat(2, 0).repeat(2, 1))
    out = arr[::-2, ::-2] if inv else arr[::2, ::2]
    out.setflags(write=False)
    return out


def _proxy_mod(mod):
    cnt, attrs = {"preparar": 0}, {k: getattr(mod, k) for k in dir(mod) if not k.startswith("__")}
    op = mod.preparar_triangulos
    attrs["preparar_triangulos"] = lambda *a, **kw: (cnt.__setitem__("preparar", cnt["preparar"] + 1), op(*a, **kw))[1]
    return SimpleNamespace(**attrs), cnt


# Copia congelada de `visib_base._preparar_triangulos` no main (pos-N8a).
def _ref_preparar_triangulos(P: np.ndarray, Tw: np.ndarray):
    A, B, C = P[Tw[:, 0]], P[Tw[:, 1]], P[Tw[:, 2]]
    bx, by, bz = B[:, 0] - A[:, 0], B[:, 1] - A[:, 1], B[:, 2] - A[:, 2]
    cx, cy, cz = C[:, 0] - A[:, 0], C[:, 1] - A[:, 1], C[:, 2] - A[:, 2]
    n0, n1, n2 = by * cz - bz * cy, bz * cx - bx * cz, bx * cy - by * cx
    D, ln3 = n2, np.sqrt((n0 * n0 + n1 * n1) + n2 * n2)
    ok = (ln3 > 1e-14) & (np.abs(D) > 1e-8 * ln3)
    A, B, C, D, tv = A[ok], B[ok], C[ok], D[ok], Tw[ok]
    neg = D < 0
    B2, C2, D = np.where(neg[:, None], C, B), np.where(neg[:, None], B, C), np.abs(D)
    gx = ((B2[:, 2] - A[:, 2]) * (C2[:, 1] - A[:, 1]) - (C2[:, 2] - A[:, 2]) * (B2[:, 1] - A[:, 1])) / D
    gy = ((B2[:, 0] - A[:, 0]) * (C2[:, 2] - A[:, 2]) - (C2[:, 0] - A[:, 0]) * (B2[:, 2] - A[:, 2])) / D
    n = len(A)
    nx_, ny_, cc_ = np.empty((n, 3), np.float64), np.empty((n, 3), np.float64), np.empty((n, 3), np.float64)
    for j, (P0, P1) in enumerate(((A, B2), (B2, C2), (C2, A))):
        dx, dy = P1[:, 0] - P0[:, 0], P1[:, 1] - P0[:, 1]
        h = np.hypot(dx, dy)
        ln = np.where(h < 1e-12, 1.0, h)
        nx_[:, j], ny_[:, j], cc_[:, j] = -dy / ln, dx / ln, (dy * P0[:, 0] - dx * P0[:, 1]) / ln
    return (
        np.ascontiguousarray(A, np.float64), gx, gy, nx_, ny_, cc_,
        np.minimum(np.minimum(A[:, 0], B2[:, 0]), C2[:, 0]), np.maximum(np.maximum(A[:, 0], B2[:, 0]), C2[:, 0]),
        np.minimum(np.minimum(A[:, 1], B2[:, 1]), C2[:, 1]), np.maximum(np.maximum(A[:, 1], B2[:, 1]), C2[:, 1]),
        np.maximum(np.maximum(A[:, 2], B2[:, 2]), C2[:, 2]), np.ascontiguousarray(tv, np.int64), 0.5 * D,
    )


def _casos_neg0() -> tuple[np.ndarray, np.ndarray]:
    tris = [
        [(0.0, 0.0, 0.0), (-0.0, 1.0, -0.0), (1.0, -0.0, -1.0)], [(-0.0, -0.0, -0.0), (0.0, 1.0, 0.0), (1.0, 0.0, -1.0)],
        [(0.0, 1.0, -1.0), (1.0, 0.0, 0.0), (-0.0, -0.0, -0.0)], [(-0.0, 1.0, -1.0), (1.0, -0.0, -0.0), (0.0, 0.0, 0.0)],
        [(0.0, 0.0, -0.0), (-1.0, 0.0, 0.0), (-0.0, -1.0, -1.0)], [(-0.0, -0.0, 0.0), (-1.0, -0.0, -0.0), (0.0, -1.0, -1.0)],
        [(0.0, -1.0, 0.0), (-1.0, 0.0, -0.0), (-0.0, 0.0, -1.0)], [(-0.0, -1.0, -0.0), (-1.0, -0.0, 0.0), (0.0, -0.0, -1.0)],
    ]
    P = np.array(tris, dtype=np.float64).reshape(-1, 3)
    return P, np.arange(len(P), dtype=np.int64).reshape(-1, 3)


def _malha_grade(nx: int = 8, ny: int = 8) -> tuple[np.ndarray, np.ndarray]:
    us, vs = np.meshgrid(np.arange(nx + 1), np.arange(ny + 1), indexing="xy")
    zs = 0.4 * np.sin(0.9 * us.ravel()) * np.cos(0.7 * vs.ravel()) + 0.15 * ((us.ravel() + vs.ravel()) % 2)
    P, vid = np.column_stack([us.ravel() * 0.5, vs.ravel() * 0.5, zs]), lambda u, v: v * (nx + 1) + u
    T = [t for v in range(ny) for u in range(nx) for t in ([vid(u, v), vid(u + 1, v), vid(u + 1, v + 1)], [vid(u, v), vid(u + 1, v + 1), vid(u, v + 1)])]
    return np.asarray(P, dtype=np.float64), np.asarray(T, dtype=np.int64)


@pytest.fixture(scope="module")
def obimvisib_mod(tmp_path_factory):
    bash = shutil.which("bash")
    if os.environ.get("OBIM_VISIB_BUILD") != "1" or not os.environ.get("CONDA_PREFIX") or shutil.which("cmake") is None or bash is None:
        pytest.skip("requer OBIM_VISIB_BUILD=1, CONDA_PREFIX, cmake e bash no PATH")
    assert BUILD_SH.is_file(), f"ausente: {BUILD_SH}"
    out = tmp_path_factory.mktemp("obimvisib_n8c")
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


def test_copia_congelada_e_sondas_secao3_python(monkeypatch):
    # Passa no main hoje: copia congelada vs Python atual e sondas da secao 3 (libm/UCRT hypot e min/max -0/+0).
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    z1, z2 = np.array([0.0, -0.0, 0.0, -0.0], np.float64), np.array([-0.0, 0.0, 0.0, -0.0], np.float64)
    esp_z = np.array([_NEG0, _POS0, _POS0, _NEG0], np.uint64)
    assert np.array_equal(_bits(np.minimum(z1, z2)), esp_z) and np.array_equal(_bits(np.maximum(z1, z2)), esp_z)
    lib_c = ctypes.CDLL("ucrtbase" if sys.platform == "win32" else ("libSystem.B.dylib" if sys.platform == "darwin" else "libm.so.6"))
    lib_c.hypot.argtypes, lib_c.hypot.restype = [ctypes.c_double, ctypes.c_double], ctypes.c_double
    rng = np.random.default_rng(20260501)
    dx, dy = rng.uniform(-1e4, 1e4, 2_000), rng.uniform(-1e4, 1e4, 2_000)
    _igual_arr(np.hypot(dx, dy), np.array([lib_c.hypot(float(a), float(b)) for a, b in zip(dx, dy)], np.float64), tag="sonda_hypot_libm")
    for tag, (P, Tw) in (
        ("vazio_nP0", (np.zeros((0, 3), np.float64), np.zeros((0, 3), np.int64))), ("neg0", _casos_neg0()),
        ("um_tri", (np.array([[0, 0, 0], [1.3, 0.7, 1.1], [0.9, 2.1, 0.3]], np.float64), np.array([[0, 2, 1]], np.int64))),
    ):
        _igual_prep(visib_base._preparar_triangulos(P, Tw), _ref_preparar_triangulos(P, Tw), tag=f"ref_py_{tag}")
    for no in ast.walk(ast.parse(VISIB_PY.read_text(encoding="utf-8"))):
        nomes = [al.name for al in no.names] if isinstance(no, ast.Import) else ([no.module or "", *(al.name for al in no.names)] if isinstance(no, ast.ImportFrom) else [])
        assert all("visib_nativo" not in n and "obimvisib" not in n for n in nomes), f"import proibido: {nomes}"


def test_fontes_guardas_fp_cmake_fma_e_contadores():
    # Mata M1 (FMA ligado no CMake): exige -ffp-contract=off (nao-MSVC) e /fp:precise (MSVC), sem fast-math/contract.
    cpps = sorted(PASTA_NATIVO.glob("*.cpp"))
    assert cpps
    for cpp in cpps:
        assert _tem_guarda(cpp.resolve(), _GUARD_MSVC), f"falta guarda _M_FP_PRECISE em {cpp.name}"
        assert _tem_guarda(cpp.resolve(), _GUARD_FM), f"falta guarda __FAST_MATH__ em {cpp.name}"
    cmake = re.sub(r"#.*", "", (PASTA_NATIVO / "CMakeLists.txt").read_text(encoding="utf-8"))
    assert "-ffp-contract=off" in cmake and "/fp:precise" in cmake
    proib = ("-ffast-math", "/fp:fast", "-ffp-contract=fast", "-ffp-contract=on", "/fp:contract")
    for arq in [*cpps, *sorted(PASTA_NATIVO.glob("*.h")), PASTA_NATIVO / "CMakeLists.txt"]:
        txt = arq.read_text(encoding="utf-8")
        cod = re.sub(r"#.*", "", txt) if arq.name == "CMakeLists.txt" else re.sub(r"^\s*#\s*error\b.*$", "", _sem_com(txt), flags=re.M)
        assert all(f not in cod.lower() for f in proib), f"flag proibida em {arq.name}"
    chaves = visib_nativo.obter_chamadas_py()
    assert all(k in chaves for k in _TODAS_CHAVES), f"faltando em _CHAMADAS_PY: {set(_TODAS_CHAVES) - set(chaves)}"


def test_contrato_seletor_import_error_noconvert_flags_e_contadores(obimvisib_mod, monkeypatch):
    # Verifica M1 em runtime via flags_fp() do modulo compilado.
    fp = obimvisib_mod.flags_fp()
    assert ("/fp:precise" in fp) if sys.platform == "win32" else ("-ffp-contract=off" in fp), f"flags_fp: {fp!r}"
    P = np.array([[0.0, 0.0, 0.0], [1.3, 0.7, 1.1], [0.9, 2.1, 0.3], [2.0, 0.0, 0.5]], dtype=np.float64)
    Tw = np.array([[0, 1, 2], [0, 3, 1]], dtype=np.int64)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    out_py = visib_base._preparar_triangulos(P, Tw)
    assert visib_nativo.obter_chamadas_py()["preparar_triangulos"] == 1
    _igual_prep(out_py, _ref_preparar_triangulos(P, Tw), tag="contrato_py")
    for p_bad in (P.astype(np.float32), P.astype(np.int64), np.zeros(6, np.float64), np.zeros((1, 2, 3), np.float64)):
        with pytest.raises(TypeError): _chamar_preparar(obimvisib_mod, p_bad, Tw)
    for tw_bad in (Tw.astype(np.int32), Tw.astype(np.float64), np.arange(6, dtype=np.int64), np.zeros((1, 2, 3), np.int64)):
        with pytest.raises(TypeError): _chamar_preparar(obimvisib_mod, P, tw_bad)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    for fake in (None, SimpleNamespace(versao=lambda: visib_nativo.VERSAO_ESPERADA, flags_fp=lambda: "")):
        monkeypatch.setitem(sys.modules, "obimvisib", fake)
        visib_nativo.zerar_chamadas_py()
        with pytest.raises(ImportError, match=r".+"): visib_base._preparar_triangulos(P, Tw)
        assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    proxy, cnt_nat = _proxy_mod(obimvisib_mod)
    monkeypatch.setitem(sys.modules, "obimvisib", proxy)
    visib_nativo.zerar_chamadas_py()
    out_nat = visib_base._preparar_triangulos(P, Tw)
    assert cnt_nat == {"preparar": 1} and all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    _igual_prep(out_nat, out_py, tag="contrato_nat")
    _igual_prep(visib_base._preparar_triangulos(P, Tw.astype(np.int32)), out_py, tag="contrato_tw_i32")
    assert cnt_nat == {"preparar": 2} and all(v == 0 for v in visib_nativo.obter_chamadas_py().values())


def test_validacoes_p_finita_indices_formas_e_vazios(obimvisib_mod):
    P_ok = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.2], [0.0, 1.0, 0.4], [5.0, 5.0, 0.0]], dtype=np.float64)
    Tw_ok, Tw_v = np.array([[0, 1, 2]], dtype=np.int64), np.zeros((0, 3), dtype=np.int64)
    for bad_v in (np.nan, np.inf, -np.inf):
        for lin in (0, 3):  # vertice usado e nao referenciado
            Pb = P_ok.copy()
            Pb[lin, 2] = bad_v
            for tw in (Tw_ok, Tw_v):
                with pytest.raises(ValueError): _chamar_preparar(obimvisib_mod, Pb, tw)
    for tw_oob in (
        [[-1, 0, 1]], [[0, -2, 1]], [[0, 1, -1]], [[4, 0, 1]], [[0, 4, 1]], [[0, 1, 4]], [[0, 0, 4]],
        [[0, 1, 2**32 + 1]], [[0, 1, 2**32]], [[2**63 - 1, 0, 1]], [[-2**63, 0, 1]],
    ):
        with pytest.raises(IndexError): _chamar_preparar(obimvisib_mod, P_ok, np.array(tw_oob, np.int64))
    with pytest.raises(IndexError): _chamar_preparar(obimvisib_mod, np.zeros((0, 3), np.float64), np.array([[0, 0, 0]], np.int64))
    for p_bad in ((0, 2), (2, 2), (2, 4)):
        with pytest.raises(ValueError): _chamar_preparar(obimvisib_mod, np.zeros(p_bad, np.float64), Tw_v)
    for tw_bad in ((0, 2), (1, 2), (1, 4)):
        with pytest.raises(ValueError): _chamar_preparar(obimvisib_mod, P_ok, np.zeros(tw_bad, np.int64))
    for tag, P_z in (("m0_nP4", P_ok), ("m0_nP0", np.zeros((0, 3), np.float64))):
        _igual_prep(_chamar_preparar(obimvisib_mod, P_z, Tw_v), _ref_preparar_triangulos(P_z, Tw_v), tag=tag)


def test_casos_borda_e_mutantes_m1_a_m9(obimvisib_mod, monkeypatch):
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)

    def _chk(P: np.ndarray, Tw: np.ndarray, tag: str):
        esp, obt = _ref_preparar_triangulos(P, Tw), _chamar_preparar(obimvisib_mod, P, Tw)
        _igual_prep(obt, esp, tag=f"nat_{tag}")
        _igual_prep(visib_base._preparar_triangulos(P, Tw), esp, tag=f"glue_{tag}")
        return obt

    # Todos descartados (verticais + degenerado) -> 13 arrays vazios.
    P_td = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 2], [2, 0, 0]], dtype=np.float64)
    assert len(_chk(P_td, np.array([[0, 1, 2], [0, 1, 3], [1, 1, 2]], np.int64), "todos_desc")[0]) == 0
    # 1 tri (D>0 e D<0) + mata M1 (FMA em bx*cy-by*cx) + M2 (hypot vs sqrt) + M5 (B2/C2 sem D<0) + M9 (tv).
    # M2 (hypot x sqrt): o numero exato de bits que difere depende da libm; quem mata e a comparacao bit a bit dos casos aleatorios.
    P_1 = np.array([
        [0.0, 0.0, 0.0], [1.3, 0.7, 1.1], [0.9, 2.1, 0.3], [0.0, 0.0, 3.0], [0.0, 0.0, 0.5],
        [0.3, 0.2, 0.9], [0.1, 0.4, 0.2], [0.0, 0.0, 0.0], [1.0 + 2.0**-27, 1.0 + 2.0**-26, 0.3], [1.0, 1.0 + 2.0**-27, 0.7],
    ], dtype=np.float64)
    assert len(_chk(P_1, np.array([[0, 1, 2]], np.int64), "um_pos")[0]) == 1
    assert _chk(P_1, np.array([[0, 2, 1]], np.int64), "um_neg")[11].tolist() == [[0, 2, 1]]  # mata M9
    out_m = _chk(P_1, np.array([[0, 1, 3], [0, 1, 2], [0, 2, 1], [4, 5, 6], [4, 6, 5], [7, 8, 9]], np.int64), "m1_2_5_9")
    assert out_m[11].tolist() == [[0, 1, 2], [0, 2, 1], [4, 5, 6], [4, 6, 5]]
    # Nenhum descartado + mata M3 (h == 1e-12 -> ln = h, ny_ = 1.0; h < 1e-12 -> ln = 1.0, ny_ = 0.5e-12).
    P_h = np.array([[0, 0, 0], [1e-12, 0, 0], [0, 1.0, 0], [0.5e-12, 0, 0]], dtype=np.float64)
    out_h = _chk(P_h, np.array([[0, 1, 2], [0, 3, 2]], np.int64), "m3_h_1e12")
    assert len(out_h[0]) == 2 and out_h[4][0, 0] == 1.0 and out_h[4][1, 0] == 0.5e-12
    # Mata M4 (>= no ok): fronteiras exatas ln3 == 1e-14 e |D| == 1e-8 * ln3 descartadas.
    P_m4 = np.array([[0, 0, 0], [1e-14, 0, 0], [0, 1.0, 0], [1e-8, 0, 1.0]], dtype=np.float64)
    assert len(_chk(P_m4, np.array([[0, 1, 2], [0, 3, 2]], np.int64), "m4_ge_ok")[0]) == 0
    # Mata M6 (min/max com 1o no empate -0.0/+0.0 em X, Y, Z); associacao (A,(B2,C2)) com a<b?a:b e EQUIVALENTE (devolve o ultimo minimo nos dois).
    P_z0, Tw_z0 = _casos_neg0()
    out_z0 = _chk(P_z0, Tw_z0, "m6_neg0")
    assert len(out_z0[0]) == len(Tw_z0) and all(np.any(_bits(out_z0[k]) == _NEG0) and np.any(_bits(out_z0[k]) == _POS0) for k in (6, 7, 8, 9, 10))
    # Mata M7 (ln3 com outra ordem de soma): sorteio na borda |D| = 1e-8 * ln3.
    rng, n_b = np.random.default_rng(12345), 4_000
    cy, cx, cz = rng.uniform(0.99999999, 1.00000001, n_b), rng.uniform(-2e-4, 2e-4, n_b), rng.uniform(-2e-4, 2e-4, n_b)
    man, exp = np.frexp((1e-8 * np.sqrt(cy * cy + cx * cx)) / cy)
    bx = np.ldexp(man + rng.integers(-3, 4, n_b) * (2.0**-53), exp)
    P_b = np.zeros((3 * n_b, 3), dtype=np.float64)
    P_b[1::3, 0], P_b[1::3, 2], P_b[2::3, 0], P_b[2::3, 1], P_b[2::3, 2] = bx, 1.0, cx, cy, cz
    Tw_b = np.arange(3 * n_b, dtype=np.int64).reshape(-1, 3)
    n0, n1, n2 = -cy, cx - bx * cz, bx * cy
    ok_r = np.abs(n2) > 1e-8 * np.sqrt((n0 * n0 + n1 * n1) + n2 * n2)
    assert np.any(ok_r != (np.abs(n2) > 1e-8 * np.sqrt(n0 * n0 + (n1 * n1 + n2 * n2))))
    assert np.any(ok_r != (np.abs(n2) > 1e-8 * np.sqrt((n0 * n0 + n2 * n2) + n1 * n1)))
    out_b = _chk(P_b, Tw_b, "m7_borda_ln3")
    assert 0 < len(out_b[0]) < n_b
    # M8 (0.5 * D -> D / 2): EQUIVALENTE em IEEE 754 (|D| > 1e-22, sem subnormais).


def test_200k_escalas_1e_3_a_1e6_nao_contiguos_e_threads(obimvisib_mod, monkeypatch):
    rng, n_v, n_t = np.random.default_rng(20260408), 120_000, 200_000
    P = rng.uniform(-1.0, 1.0, (n_v, 3)) * (10.0 ** rng.uniform(-3.0, 6.0, (n_v, 1)))
    Tw = rng.integers(0, n_v, (n_t, 3), dtype=np.int64)
    Tw[:500, 2] = Tw[:500, 0]
    esp = _ref_preparar_triangulos(P, Tw)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    _igual_prep(visib_base._preparar_triangulos(P, Tw), esp, tag="200k_py")
    assert visib_nativo.obter_chamadas_py()["preparar_triangulos"] == 1
    _igual_prep(_chamar_preparar(obimvisib_mod, P, Tw), esp, tag="200k_nat")
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    visib_nativo.zerar_chamadas_py()
    _igual_prep(visib_base._preparar_triangulos(P, Tw), esp, tag="200k_glue")
    assert visib_nativo.obter_chamadas_py()["preparar_triangulos"] == 0
    P_s, Tw_s = P[:1_500].copy(), rng.integers(0, 1_500, (3_000, 3), dtype=np.int64)
    esp_s = _ref_preparar_triangulos(P_s, Tw_s)
    for inv_p in (False, True):
        for inv_t in (False, True):
            _igual_prep(_chamar_preparar(obimvisib_mod, _nc_ro(P_s, inv_p), _nc_ro(Tw_s, inv_t)), esp_s, tag=f"nc_{inv_p}_{inv_t}")
    p_nc, tw_nc = _nc_ro(P_s, True), _nc_ro(Tw_s, True)
    visib_nativo.zerar_chamadas_py()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        res = [(f1.result(), f2.result()) for f1, f2 in [(ex.submit(_chamar_preparar, obimvisib_mod, p_nc, tw_nc), ex.submit(visib_base._preparar_triangulos, p_nc, tw_nc)) for _ in range(8)]]
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    for r_nat, r_glue in res:
        _igual_prep(r_nat, esp_s, tag="thr_nat")
        _igual_prep(r_glue, esp_s, tag="thr_glue")


def test_pipeline_linhas_visiveis_multi_t1_e_t4(obimvisib_mod, monkeypatch):
    P0, T0 = _malha_grade(8, 8)
    P1 = np.array([[0.5, 0.5, 2.5], [3.5, 0.5, 2.8], [3.5, 3.5, 2.2], [0.5, 3.5, 2.6], [2.0, 2.0, 3.4]], dtype=np.float64)
    T1 = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [4, 1, 0], [1, 1, 2]], dtype=np.int64)
    P2 = np.array([[-0.0, -0.0, 0.0], [1.0, -0.0, 1.2], [1.0, 1.0, 1.4], [-0.0, 1.0, 1.1]], dtype=np.float64)
    T2 = np.array([[0, 2, 1], [0, 3, 2]], dtype=np.int64)
    P3, T3 = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float64), np.array([[0, 0, 1], [1, 1, 1]], dtype=np.int64)
    pecas = [(P0, T0), (P1, T1), (P2, T2), (P3, T3)]
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    ref = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=1)
    assert visib_nativo.obter_chamadas_py()["preparar_triangulos"] >= 1
    assert len(ref[0]) > 0 and len(ref[1]) > 0 and len(ref[2]) > 0 and len(ref[3]) == 0
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    for n_trab in (1, 4):
        proxy, cnt_nat = _proxy_mod(obimvisib_mod)
        monkeypatch.setitem(sys.modules, "obimvisib", proxy)
        visib_nativo.zerar_chamadas_py()
        obt = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=n_trab)
        assert all(visib_nativo.obter_chamadas_py()[k] == 0 for k in _TODAS_CHAVES)
        assert cnt_nat == {"preparar": 1}, f"t{n_trab}: {cnt_nat}"
        _igual_visib(obt, ref)
