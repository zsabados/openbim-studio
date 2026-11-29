# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-N8b: parte inteira do preludio em C++ (`dedup_triangulos`, `agrupar_arestas`).

Contrato prescrito (escopo N8b apenas; sem `unir_vertices`/4.3 nem N8c):
1. `obimvisib.dedup_triangulos(Tw)`:
   - Arg: `Tw` int64 2D `(m, 3)`, CPU, `.noconvert()` (`TypeError` em dtype/ndim errado).
   - Validacao: `shape[1] == 3` e `m <= 2**31` (`ValueError`), todos `>= 0` inclusive em
     degenerados (`IndexError`); sem teto de `n`.
   - Saida: ndarray 1D `int64` C-contiguo com indices **estritamente crescentes** das linhas mantidas
     apos filtrar degenerados e deduplicar por trio ordenado (primeira ocorrencia); `(0, 3)` -> `(0,)`.
   - Glue: `_dedup_triangulos` em `visib_base.py` reimportado em `visibilidade.py` (sem importar
     `visib_nativo`/`obimvisib` em `visibilidade.py`). Com `OBIM_VISIB_NATIVO=1`: converte para
     `int64`, chama `obimvisib.dedup_triangulos` e devolve `Tw[keep]`; ausente -> `ImportError`.
2. `obimvisib.agrupar_arestas(Tw_ok, nP)`:
   - Args (ordem exata): `(Tw_ok, nP)` — `Tw_ok` int64 2D `(nt, 3)`, CPU, `.noconvert()`
     (`TypeError` em dtype/ndim errado); `nP` int64.
   - Validacao (mesmo com `nt == 0`): `shape[1] == 3` e `1 <= nP <= 2**31` (`ValueError`),
     `0 <= Tw_ok < nP` (`IndexError`).
   - Regra: para `f = 0..nt-1`, emite `(0,1), (1,2), (2,0)` com `lo=min`, `hi=max`,
     `chave = lo*(nP+1)+hi`, `fid = f`; ordenacao **estavel** por `chave` (LSD radix) -> `f1 <= f2`.
   - Saida: 5-tupla `(ea, eb, f1, f2, n_m1)`: `ea, eb` 1D `int64` C-contiguos tamanho `n_m1 + len(f1)`
     (`m1` = `cont==1 | cont>2` antes de `m2` = `cont==2`, cada bloco em `chave` crescente);
     `f1, f2` 1D `int64` C-contiguos de `cont == 2`; `n_m1` `int` (nao `bool`); `(0,3)` -> vazios + `0`.
   - Glue (`visib_base._arestas_candidatas`): `cross, norm, ok, n /= ln` antes no Python; se `nt > 0`
     e `OBIM_VISIB_NATIVO=1`, chama `obimvisib.agrupar_arestas` 1x e segue no Python com `einsum`,
     `clip`, `arccos`, `degrees`, `silh`, `P[ea]`, `P[eb]` (sem FP no C++); ausente -> `ImportError`.
3. `_CHAMADAS_PY`: chaves `"dedup_triangulos"` e `"agrupar_arestas"` (`0` nativo, `>= 1` Python).
4. Mutante equivalente (spec 2.3): ordenacao instavel trocando `f1`/`f2` e equivalente em
   `_arestas_candidatas` (produto float64 comuta e `einsum` soma colunas na mesma ordem); em
   `obimvisib.agrupar_arestas` direto, estabilidade e cobrada por `f1 <= f2`.
"""
from __future__ import annotations

import ast, concurrent.futures, importlib, os, re, shutil, subprocess, sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from obim_geometria import visib_base, visib_nativo, visibilidade

RAIZ = Path(__file__).resolve().parent.parent
PASTA_NATIVO = RAIZ / "native" / "obim_visib"
BUILD_SH, VISIB_PY = PASTA_NATIVO / "build.sh", RAIZ / "geometria" / "obim_geometria" / "visibilidade.py"
_GUARD_MSVC = re.compile(r"#\s*(?:if\b[^\n]*_M_FP_PRECISE|ifndef\s+_M_FP_PRECISE\b)(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_GUARD_FM = re.compile(r"#\s*(?:ifdef\s+__FAST_MATH__\b|if\s+defined(?:\s*\(\s*__FAST_MATH__\s*\)|\s+__FAST_MATH__\b))(?:(?!#\s*(?:else|elif|endif)\b)[\s\S])*?#\s*error\b")
_TODAS_CHAVES = (
    "unir_intervalos", "filtrar_e_recortar", "expandir_celulas", "subseg_cels",
    "filtrar_arestas_mapa_z", "pares_celulas", "subgrade_celulas_densas",
    "dedup_triangulos", "agrupar_arestas",
)


def _bits(a: np.ndarray) -> np.ndarray:
    assert a.dtype == np.float64
    return np.ascontiguousarray(a).view(np.uint64)


def _igual_arr(obt: np.ndarray, esp: np.ndarray, *, c_contig: bool = False, tag: str = "") -> None:
    assert isinstance(obt, np.ndarray) and obt.shape == esp.shape and obt.dtype == esp.dtype, f"{tag}: {obt.shape}/{obt.dtype} != {esp.shape}/{esp.dtype}"
    assert (not c_contig) or obt.flags["C_CONTIGUOUS"], f"{tag}: nao C-contiguo"
    assert (np.array_equal(_bits(obt), _bits(esp)) if esp.dtype == np.float64 else np.array_equal(obt, esp)), f"{tag}: divergencia bit a bit"


def _igual_tupla(obt: tuple, esp: tuple, *, c_contig: bool = False, tag: str = "") -> None:
    assert isinstance(obt, tuple) and len(obt) == len(esp), f"{tag}: len {len(obt)} != {len(esp)}"
    for i, (ao, ae) in enumerate(zip(obt, esp)):
        _igual_arr(ao, ae, c_contig=c_contig, tag=f"{tag}[{i}]")


def _igual_visib(obt: list, esp: list) -> None:
    assert len(obt) == len(esp)
    for i, (po, pe) in enumerate(zip(obt, esp)):
        assert len(po) == len(pe), f"peca {i}: {len(po)} != {len(pe)}"
        for j, (so, se) in enumerate(zip(po, pe)):
            _igual_arr(so, se, tag=f"visib[{i}][{j}]")


# Helpers unicos de chamada nativa (ordem de argumentos do contrato acima).
def _chamar_dedup(mod, Tw: np.ndarray) -> np.ndarray: return mod.dedup_triangulos(Tw)
def _chamar_agrupar(mod, Tw_ok: np.ndarray, nP: int): return mod.agrupar_arestas(Tw_ok, nP)
def _sem_com(txt: str) -> str: return re.sub(r"//.*", "", re.sub(r"/\*.*?\*/", "", txt, flags=re.S))


def _ref_dedup_keep(Tw: np.ndarray) -> np.ndarray:
    idx_ok = np.nonzero((Tw[:, 0] != Tw[:, 1]) & (Tw[:, 1] != Tw[:, 2]) & (Tw[:, 0] != Tw[:, 2]))[0] if len(Tw) else np.zeros(0, np.int64)
    if len(idx_ok) == 0:
        return np.zeros(0, dtype=np.int64)
    _, u = np.unique(np.sort(Tw[idx_ok], axis=1), axis=0, return_index=True)
    return np.ascontiguousarray(idx_ok[np.sort(u)], dtype=np.int64)


def _ref_agrupar_arestas(Tw_ok: np.ndarray, nP: int):
    nt = len(Tw_ok)
    if nt == 0:
        z = np.zeros(0, dtype=np.int64)
        return z, z, z, z, 0
    u, v = np.stack([Tw_ok[:, 0], Tw_ok[:, 1], Tw_ok[:, 2]], 1).ravel(), np.stack([Tw_ok[:, 1], Tw_ok[:, 2], Tw_ok[:, 0]], 1).ravel()
    fid, lo, hi = np.repeat(np.arange(nt, dtype=np.int64), 3), np.minimum(u, v), np.maximum(u, v)
    ordem = np.argsort(lo.astype(np.int64) * np.int64(int(nP) + 1) + hi, kind="stable")
    ch_o = (lo.astype(np.int64) * np.int64(int(nP) + 1) + hi)[ordem]
    fid_o = fid[ordem]
    idx = np.nonzero(np.concatenate([[True], ch_o[1:] != ch_o[:-1]]))[0]
    cont = np.diff(np.concatenate([idx, [len(ch_o)]]))
    m1, m2 = (cont == 1) | (cont > 2), np.nonzero(cont == 2)[0]
    sel = np.concatenate([idx[m1], idx[m2]])
    return (
        np.ascontiguousarray(lo[ordem][sel], np.int64), np.ascontiguousarray(hi[ordem][sel], np.int64),
        np.ascontiguousarray(fid_o[idx[m2]], np.int64), np.ascontiguousarray(fid_o[idx[m2] + 1], np.int64), int(m1.sum()),
    )


def _igual_agrupar(obt, esp, tag: str = "") -> None:
    assert isinstance(obt, tuple) and len(obt) == 5, f"{tag}: esperava 5-tupla"
    assert isinstance(obt[4], int) and not isinstance(obt[4], bool) and obt[4] == esp[4], f"{tag}: n_m1 {obt[4]!r} != {esp[4]}"
    for k in range(4):
        _igual_arr(obt[k], esp[k], c_contig=True, tag=f"{tag}[{k}]")
    assert len(obt[0]) == len(obt[1]) == obt[4] + len(obt[2]) and len(obt[2]) == len(obt[3])
    assert np.all(obt[2] <= obt[3]), f"{tag}: ordenacao nao estavel (f1 > f2)"


def _malha_grade_1234(nx: int = 12, ny: int = 12) -> tuple[np.ndarray, np.ndarray]:
    """Malha em grade 3D com muitas arestas de 2 faces e arestas de 1, 3 e 4 faces (+ silhueta)."""
    us, vs = np.meshgrid(np.arange(nx + 1), np.arange(ny + 1), indexing="xy")
    zs = 0.4 * np.sin(0.9 * us.ravel()) * np.cos(0.7 * vs.ravel()) + 0.15 * ((us.ravel() + vs.ravel()) % 2)
    pts = np.column_stack([us.ravel() * 0.5, vs.ravel() * 0.5, zs]).tolist()
    vid = lambda u, v: v * (nx + 1) + u
    tris = [t for v in range(ny) for u in range(nx) for t in ([vid(u, v), vid(u + 1, v), vid(u + 1, v + 1)], [vid(u, v), vid(u + 1, v + 1), vid(u, v + 1)])]
    for u in (0, 2, 4):  # abas sob v=0 (n_z < 0) -> arestas de 2 faces com silh=True
        pts.append([u * 0.5 + 0.25, 0.35, -0.8])
        tris.append([vid(u, 0), len(pts) - 1, vid(u + 1, 0)])
    for u, v, zs_a in ((2, 2, [1.5]), (5, 5, [1.6]), (3, 7, [1.7, -1.2]), (7, 3, [1.8, -1.3])):  # 3 e 4 faces
        for za in zs_a:
            pts.append([u * 0.5 + 0.25, v * 0.5, za])
            tris.append([vid(u, v), vid(u + 1, v), len(pts) - 1])
    return np.asarray(pts, dtype=np.float64), np.asarray(tris, dtype=np.int64)


def _nc_ro(x: np.ndarray, inv: bool) -> np.ndarray:
    arr = np.asfortranarray((x[::-1, ::-1] if inv else x).repeat(2, 0).repeat(2, 1))
    out = arr[::-2, ::-2] if inv else arr[::2, ::2]
    out.setflags(write=False)
    return out


def _proxy_mod(mod):
    cnt, attrs = {"dedup": 0, "agrupar": 0}, {k: getattr(mod, k) for k in dir(mod) if not k.startswith("__")}
    od, oa = mod.dedup_triangulos, mod.agrupar_arestas
    attrs["dedup_triangulos"] = lambda *a, **kw: (cnt.__setitem__("dedup", cnt["dedup"] + 1), od(*a, **kw))[1]
    attrs["agrupar_arestas"] = lambda *a, **kw: (cnt.__setitem__("agrupar", cnt["agrupar"] + 1), oa(*a, **kw))[1]
    return SimpleNamespace(**attrs), cnt


def _tem_guarda(arq: Path, pat: re.Pattern[str], vistos: set[Path] | None = None) -> bool:
    vistos = set() if vistos is None else vistos
    if arq in vistos or not arq.is_file():
        return False
    vistos.add(arq)
    cod = _sem_com(arq.read_text(encoding="utf-8"))
    return bool(pat.search(cod)) or any(_tem_guarda((arq.parent / inc).resolve(), pat, vistos) for inc in re.findall(r'#\s*include\s*"([^"]+)"', cod))


def _comparar_glue_ar(mod, monkeypatch, P: np.ndarray, Tw: np.ndarray, tag: str):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    esp = visib_base._arestas_candidatas(P, Tw)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", mod)
    obt = visib_base._arestas_candidatas(P, Tw)
    _igual_tupla(obt, esp, c_contig=True, tag=tag)
    return obt


@pytest.fixture(scope="module")
def obimvisib_mod(tmp_path_factory):
    bash = shutil.which("bash")
    if os.environ.get("OBIM_VISIB_BUILD") != "1" or not os.environ.get("CONDA_PREFIX") or shutil.which("cmake") is None or bash is None:
        pytest.skip("requer OBIM_VISIB_BUILD=1, CONDA_PREFIX, cmake e bash no PATH")
    assert BUILD_SH.is_file(), f"ausente: {BUILD_SH}"
    out = tmp_path_factory.mktemp("obimvisib_n8b")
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


def test_fontes_guardas_fp_contrato_e_contadores():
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
    assert getattr(visib_base, "_dedup_triangulos", None) is visibilidade._dedup_triangulos and callable(visib_base._arestas_candidatas)
    chaves = visib_nativo.obter_chamadas_py()
    assert all(k in chaves for k in _TODAS_CHAVES), f"faltando em _CHAMADAS_PY: {set(_TODAS_CHAVES) - set(chaves)}"


def test_contrato_seletor_import_error_noconvert_e_contadores(obimvisib_mod, monkeypatch):
    P = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0.3], [0, 1, 0]], dtype=np.float64)
    Tw = np.array([[0, 1, 2], [2, 1, 0], [0, 2, 3], [1, 1, 2]], dtype=np.int64)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    tw_py = visibilidade._dedup_triangulos(Tw)
    ar_py = visib_base._arestas_candidatas(P, tw_py)
    cnt_py = visib_nativo.obter_chamadas_py()
    assert cnt_py["dedup_triangulos"] == 1 and cnt_py["agrupar_arestas"] == 1
    for bad in (Tw.astype(np.int32), Tw.astype(np.float64), np.arange(6, dtype=np.int64), np.zeros((1, 2, 3), np.int64)):
        with pytest.raises(TypeError): _chamar_dedup(obimvisib_mod, bad)
        with pytest.raises(TypeError): _chamar_agrupar(obimvisib_mod, bad, len(P))
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    for fake in (None, SimpleNamespace(versao=lambda: visib_nativo.VERSAO_ESPERADA, flags_fp=lambda: "")):
        monkeypatch.setitem(sys.modules, "obimvisib", fake)
        visib_nativo.zerar_chamadas_py()
        with pytest.raises(ImportError, match=r".+"): visibilidade._dedup_triangulos(Tw)
        with pytest.raises(ImportError, match=r".+"): visib_base._arestas_candidatas(P, tw_py)
        assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    proxy, cnt_nat = _proxy_mod(obimvisib_mod)
    monkeypatch.setitem(sys.modules, "obimvisib", proxy)
    visib_nativo.zerar_chamadas_py()
    tw_nat = visibilidade._dedup_triangulos(Tw)
    ar_nat = visib_base._arestas_candidatas(P, tw_nat)
    assert cnt_nat == {"dedup": 1, "agrupar": 1} and all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    _igual_arr(tw_nat, tw_py, tag="contrato_dedup")
    _igual_tupla(ar_nat, ar_py, c_contig=True, tag="contrato_ar")
    tw_i32 = visibilidade._dedup_triangulos(Tw.astype(np.int32))
    ar_i32 = visib_base._arestas_candidatas(P, tw_i32)
    assert tw_i32.dtype == np.int32 and np.array_equal(tw_i32, tw_py)
    assert ar_i32[5].dtype == np.int64 and ar_i32[6].dtype == np.int64 and np.array_equal(ar_i32[5], ar_py[5])
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())


def test_validacoes_dedup_e_agrupar(obimvisib_mod):
    for tw_oob in (np.array([[0, -1, 2]], np.int64), np.array([[-1, 0, 1]], np.int64), np.array([[-3, -3, 0]], np.int64)):
        with pytest.raises(IndexError): _chamar_dedup(obimvisib_mod, tw_oob)
    m_over = np.broadcast_to(np.array([[0, 1, 2]], np.int64), ((1 << 31) + 1, 3))
    for tw_bad in (np.zeros((0, 2), np.int64), np.zeros((2, 2), np.int64), np.zeros((2, 4), np.int64), m_over):
        with pytest.raises(ValueError): _chamar_dedup(obimvisib_mod, tw_bad)
    for tw_oob in (np.array([[-1, 0, 1]], np.int64), np.array([[0, 1, -2]], np.int64), np.array([[0, 1, 3]], np.int64), np.array([[3, 0, 1]], np.int64)):
        with pytest.raises(IndexError): _chamar_agrupar(obimvisib_mod, tw_oob, 3)
    tw_ok, tw_vaz = np.array([[0, 1, 2]], np.int64), np.zeros((0, 3), np.int64)
    for tw_t in (tw_ok, tw_vaz):
        for np_bad in (0, -1, (1 << 31) + 1):
            with pytest.raises(ValueError): _chamar_agrupar(obimvisib_mod, tw_t, np_bad)
    for tw_bad in (np.zeros((0, 2), np.int64), np.zeros((1, 2), np.int64), np.zeros((1, 4), np.int64)):
        with pytest.raises(ValueError): _chamar_agrupar(obimvisib_mod, tw_bad, 5)
    _igual_agrupar(_chamar_agrupar(obimvisib_mod, tw_vaz, 1), _ref_agrupar_arestas(tw_vaz, 1), tag="agrupar_vazio")


def test_dedup_enrolamento_degenerados_n_grande_e_mutantes_m1_m2(obimvisib_mod, monkeypatch):
    for tw in (np.zeros((0, 3), np.int64), np.array([[0, 0, 1], [1, 2, 2], [3, 4, 3], [5, 5, 5]], np.int64)):
        _igual_arr(_chamar_dedup(obimvisib_mod, tw), _ref_dedup_keep(tw), c_contig=True, tag="dedup_vaz_deg")
    # Mata M2 (saida nao crescente) e verifica enrolamento oposto (mantem primeira ocorrencia).
    tw_m2 = np.array([[5, 6, 7], [0, 1, 2], [9, 9, 8], [2, 1, 0], [4, 5, 3], [7, 5, 6], [3, 4, 5]], np.int64)
    keep_m2 = _chamar_dedup(obimvisib_mod, tw_m2)
    _igual_arr(keep_m2, np.array([0, 1, 4], np.int64), c_contig=True, tag="dedup_m2")
    assert np.all(np.diff(keep_m2) > 0)
    # Sem teto de n: acima de 2**21 (par de colisao 2**22 da N8a) e indices 62-bit.
    tw_big = np.array([
        [1, 1 << 21, (1 << 22) - 1], [1 + (1 << 20), 1 << 21, (1 << 22) - 1], [(1 << 22) - 1, 1 << 21, 1],
        [(1 << 62) - 3, (1 << 62) - 2, (1 << 62) - 1], [(1 << 62) - 1, (1 << 62) - 2, (1 << 62) - 3],
    ], np.int64)
    _igual_arr(_chamar_dedup(obimvisib_mod, tw_big), np.array([0, 1, 3], np.int64), c_contig=True, tag="dedup_n_grande")
    # Mata M1 (hash que nao compara os 3 valores): 100k trios aleatorios (~17k+ colisoes em tabela aberta)
    # + duplicatas com enrolamento oposto + degenerados + trios que compartilham 2 dos 3 valores.
    rng = np.random.default_rng(20260428)
    tw_rand = rng.integers(0, 200_000, size=(100_000, 3), dtype=np.int64)
    tw_near = np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3], [0, 1, 2 + (1 << 16)], [0, 1, 2 + (1 << 20)], [0, 1, 2 + (1 << 30)]], np.int64)
    tw_100k = np.vstack([tw_near, tw_rand, tw_rand[:2_000, ::-1], np.column_stack([tw_rand[:500, 0], tw_rand[:500, 0], tw_rand[:500, 1]])])
    keep_100k = _chamar_dedup(obimvisib_mod, tw_100k)
    _igual_arr(keep_100k, _ref_dedup_keep(tw_100k), c_contig=True, tag="dedup_m1_100k")
    assert len(keep_100k) > 95_000 and np.all(np.diff(keep_100k) > 0)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    py_out = visibilidade._dedup_triangulos(tw_100k)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    _igual_arr(visibilidade._dedup_triangulos(tw_100k), py_out, tag="dedup_100k_glue")


def test_agrupar_grade_1234_faces_n_grande_e_mutantes_m3_m4_m5(obimvisib_mod, monkeypatch):
    P_v = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], dtype=np.float64)
    for tw_v in (np.zeros((0, 3), np.int64), np.array([[0, 1, 2]], np.int64)):
        _comparar_glue_ar(obimvisib_mod, monkeypatch, P_v, tw_v, "ar_vazio")
    # Grade 12x12 + aletas: muitas arestas de 2 faces e arestas de 1, 3 e 4 faces (+ silh True/False).
    # Mata M3 (m2 antes de m1), M4 (f2 = idx + 2) e cobra estabilidade (f1 <= f2) na ponte direta.
    P_g, Tw_g = _malha_grade_1234(12, 12)
    obt_g = _chamar_agrupar(obimvisib_mod, Tw_g, len(P_g))
    _igual_agrupar(obt_g, _ref_agrupar_arestas(Tw_g, len(P_g)), tag="agrupar_grade")
    assert obt_g[4] >= 48 and len(obt_g[2]) >= 300
    e_all = np.vstack([Tw_g[:, [0, 1]], Tw_g[:, [1, 2]], Tw_g[:, [2, 0]]])
    _, cnts = np.unique(np.minimum(e_all[:, 0], e_all[:, 1]) * (len(P_g) + 1) + np.maximum(e_all[:, 0], e_all[:, 1]), return_counts=True)
    assert {1, 2, 3, 4}.issubset(set(cnts.tolist()))
    ar_nat = _comparar_glue_ar(obimvisib_mod, monkeypatch, P_g, Tw_g, "ar_grade_nat_py")
    assert np.any(ar_nat[3]) and np.any(~ar_nat[3][obt_g[4]:])
    # M5 (ordenacao instavel trocando f1 <-> f2): EQUIVALENTE em _arestas_candidatas (spec 2.3).
    n = np.cross(P_g[Tw_g[:, 1]] - P_g[Tw_g[:, 0]], P_g[Tw_g[:, 2]] - P_g[Tw_g[:, 0]])
    n /= np.linalg.norm(n, axis=1)[:, None]
    f1, f2 = obt_g[2], obt_g[3]
    _igual_arr(np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n[f1], n[f2]), -1.0, 1.0))),
               np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n[f2], n[f1]), -1.0, 1.0))), tag="m5_equiv_ang")
    assert np.array_equal(n[f1, 2] * n[f2, 2] < 0, n[f2, 2] * n[f1, 2] < 0)
    # Caso dirigido M3/M4: cont==2 seguido de cont==1 de outra face + cont==2 no fim (idx+2 OOB).
    P_m4 = np.array([[0, 0, 0], [1, 0, 0], [0.5, 1, 0.4], [0.5, -1, 0.2], [2, 0, 0.5], [1.5, 1, -0.3]], dtype=np.float64)
    Tw_m4 = np.array([[0, 1, 2], [0, 3, 1], [1, 4, 5], [2, 4, 5]], dtype=np.int64)
    _igual_agrupar(_chamar_agrupar(obimvisib_mod, Tw_m4, len(P_m4)), _ref_agrupar_arestas(Tw_m4, len(P_m4)), tag="agrupar_m4")
    _comparar_glue_ar(obimvisib_mod, monkeypatch, P_m4, Tw_m4, "ar_m4")
    # nP > 2**21 e no teto 2**31 (chaves > 32 bits, todos os passes do radix sem estouro).
    for nP_big in ((1 << 22) + 5, 1 << 31):
        b = nP_big - 4
        tw_b = np.array([[b, b + 1, b + 2], [b, b + 2, b + 3], [0, 1, b + 3]], dtype=np.int64)
        _igual_agrupar(_chamar_agrupar(obimvisib_mod, tw_b, nP_big), _ref_agrupar_arestas(tw_b, nP_big), tag=f"agrupar_nP_{nP_big}")


def test_nao_contiguos_invertidos_somente_leitura_e_threads(obimvisib_mod, monkeypatch):
    P_g, Tw_g = _malha_grade_1234(8, 8)
    Tw_dup = np.vstack([Tw_g, Tw_g[:20, ::-1], np.array([[0, 0, 1], [2, 3, 3]], np.int64)])
    esp_d, esp_a = _ref_dedup_keep(Tw_dup), _ref_agrupar_arestas(Tw_g, len(P_g))
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    esp_d_py, esp_a_py = visibilidade._dedup_triangulos(Tw_dup), visib_base._arestas_candidatas(P_g, Tw_g)
    for inv in (False, True):
        _igual_arr(_chamar_dedup(obimvisib_mod, _nc_ro(Tw_dup, inv)), esp_d, c_contig=True, tag=f"nc_dedup_{inv}")
        _igual_agrupar(_chamar_agrupar(obimvisib_mod, _nc_ro(Tw_g, inv), len(P_g)), esp_a, tag=f"nc_agrupar_{inv}")
    tw_d_nc, tw_a_nc, p_nc = _nc_ro(Tw_dup, True), _nc_ro(Tw_g, True), _nc_ro(P_g, False)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", obimvisib_mod)
    visib_nativo.zerar_chamadas_py()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [
            (ex.submit(_chamar_dedup, obimvisib_mod, tw_d_nc), ex.submit(_chamar_agrupar, obimvisib_mod, tw_a_nc, len(P_g)),
             ex.submit(visibilidade._dedup_triangulos, tw_d_nc), ex.submit(visib_base._arestas_candidatas, p_nc, tw_a_nc))
            for _ in range(8)
        ]
        res = [tuple(f.result() for f in row) for row in futs]
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    for rd, ra, rgd, rga in res:
        _igual_arr(rd, esp_d, c_contig=True, tag="thr_dedup")
        _igual_agrupar(ra, esp_a, tag="thr_agrupar")
        _igual_arr(rgd, esp_d_py, tag="thr_glue_dedup")
        _igual_tupla(rga, esp_a_py, c_contig=True, tag="thr_glue_ar")


def test_pipeline_linhas_visiveis_multi_t1_e_t4(obimvisib_mod, monkeypatch):
    P0, T0 = _malha_grade_1234(8, 8)
    P1 = np.array([[0.5, 0.5, 2.5], [3.5, 0.5, 2.8], [3.5, 3.5, 2.2], [0.5, 3.5, 2.6], [2.0, 2.0, 3.4]], dtype=np.float64)
    T1 = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [4, 1, 0], [1, 1, 2]], dtype=np.int64)
    P2 = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 1.2], [1.0, 1.0, 1.4], [0.0, 1.0, 1.1]], dtype=np.float64)
    T2 = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    P3, T3 = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float64), np.array([[0, 0, 1], [1, 1, 1]], dtype=np.int64)
    pecas = [(P0, T0), (P1, T1), (P2, T2), (P3, T3)]
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    ref = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=1)
    cnt_py = visib_nativo.obter_chamadas_py()
    assert cnt_py["dedup_triangulos"] >= 1 and cnt_py["agrupar_arestas"] >= 1
    assert len(ref[0]) > 0 and len(ref[1]) > 0 and len(ref[2]) > 0 and len(ref[3]) == 0
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    for n_trab in (1, 4):
        proxy, cnt_nat = _proxy_mod(obimvisib_mod)
        monkeypatch.setitem(sys.modules, "obimvisib", proxy)
        visib_nativo.zerar_chamadas_py()
        obt = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=n_trab)
        assert all(visib_nativo.obter_chamadas_py()[k] == 0 for k in _TODAS_CHAVES)
        # 4 pecas passam _limpar_malha (dedup x4) + 1 dedup em Tw_comb = 5; 3 pecas nao-vazias chamam agrupar_arestas.
        assert cnt_nat == {"dedup": 5, "agrupar": 3}, f"t{n_trab}: {cnt_nat}"
        _igual_visib(obt, ref)
