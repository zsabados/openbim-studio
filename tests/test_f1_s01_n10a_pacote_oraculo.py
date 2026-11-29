# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-N10a (empacotamento do motor nativo _obimvisib).
Especificacao: ref_l1/n10_spec.md (secoes 1a a 1d, 4 e 5).
Testes estaticos e simulados (sem rede, sem build real de pacote), lendo os arquivos reais.
OBIM_N10A_RAIZ (para mutantes) aponta outra raiz de repositorio para os arquivos lidos.
Mutantes (secao 4): M1 (app/obimvisib), M2 (RPATH absoluto), M7 (regex detecta), M8 (cache paths), M10 (prova 7)."""
import ast
import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
RAIZ = Path(os.environ.get("OBIM_N10A_RAIZ") or REPO)
BUILD_LINUX, BUILD_WIN = RAIZ / "packaging/linux/build_appimage.sh", RAIZ / "packaging/windows/build_installer.sh"
PONTE_LINUX, PONTE_WIN = RAIZ / "packaging/linux/ponte_no_pacote.py", RAIZ / "packaging/windows/ponte_no_pacote_win.py"
PROVA_LINUX, PROVA_WIN = RAIZ / "packaging/linux/test_appimage_ponte.sh", RAIZ / "packaging/windows/test_instalador_ponte.sh"
GEO_PACOTE, CI_YML = RAIZ / "packaging/geometria_no_pacote.py", RAIZ / ".github/workflows/ci.yml"


def _comandos(arq: Path) -> list[str]:
    return [ln for ln in arq.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def _elf_falso(rpath: str) -> bytes:
    """ELF 64 bits LE minimo com PT_DYNAMIC e DT_RUNPATH = rpath (lido por readelf -d e Python)."""
    dynstr, shstr, dyn = b"\0" + rpath.encode("ascii") + b"\0", b"\0.shstrtab\0.dynstr\0.dynamic\0", struct.pack("<qQqQ", 29, 1, 0, 0)
    shstr_off = 120 + len(dynstr)
    pad, dyn_off = (8 - ((shstr_off + len(shstr)) % 8)) % 8, shstr_off + len(shstr) + ((8 - ((shstr_off + len(shstr)) % 8)) % 8)
    ehdr = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01" + b"\0" * 9, 3, 62, 1, 0, 64, dyn_off + len(dyn), 0, 64, 56, 1, 64, 4, 1)
    phdr = struct.pack("<IIQQQQQQ", 2, 6, dyn_off, dyn_off, dyn_off, len(dyn), len(dyn), 8)
    secs = ((0, 0, 0, 0, 0, 0, 0, 0, 0, 0), (1, 3, 0, 0, shstr_off, len(shstr), 0, 0, 1, 0),
            (11, 3, 2, 120, 120, len(dynstr), 0, 0, 1, 0), (19, 6, 3, dyn_off, dyn_off, len(dyn), 2, 0, 8, 16))
    return ehdr + phdr + dynstr + shstr + b"\0" * pad + dyn + b"".join(struct.pack("<IIQQQQIIQQ", *s) for s in secs)


def _carregar_modulo(caminho: Path, nome: str):
    pasta_linux = str(RAIZ / "packaging/linux")
    sys.path.insert(0, pasta_linux)
    try:
        spec = importlib.util.spec_from_file_location(nome, caminho)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(pasta_linux)


def _so_linux():
    if sys.platform == "win32":
        pytest.skip("execucao de .sh com bash/ELF roda no Linux (no Windows os testes estaticos e Python cobrem)")


def _env_falso_linux(tmp_path: Path) -> Path:
    (env_dir := tmp_path / "rt-linux").joinpath("bin").mkdir(parents=True)
    (py := env_dir / "bin/python").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    py.chmod(0o755)
    return env_dir


def _env_falso_win(tmp_path: Path, lock_path: Path) -> Path:
    env_dir, txt = tmp_path / "rt-win", lock_path.read_text(encoding="utf-8")
    (meta := env_dir / "conda-meta").mkdir(parents=True)
    for pkg in ("ifcopenshell", "occt", "pyside6", "qt6-main", "vc14_runtime", "ucrt"):
        if m := re.search(rf"/{re.escape(pkg)}-[0-9][^/#\r\n]*", txt):
            (meta / f"{m.group(0).lstrip('/').removesuffix('.conda').removesuffix('.tar.bz2')}.json").write_text("{}", encoding="utf-8")
    return env_dir


def _mod_dir(pasta: Path, base: str, ext: str, init=True, rpath="$ORIGIN/../../env/lib", qtd=1) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    if init:
        (pasta / "__init__.py").write_text("# stub\n", encoding="utf-8")
    dados = _elf_falso(rpath) if ext == "so" else b"MZ" + b"\0" * 64
    suf = ".cpython-312-x86_64-linux-gnu.so" if ext == "so" else ".cp312-win_amd64.pyd"
    for i in range(qtd):
        (pasta / f"_{base}{'' if i == 0 else f'_{i}'}{suf}").write_bytes(dados)
    return pasta


def _roda_bash(args: list[str], extra_env: dict[str, str]) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("OBIMCORE_DIR", "OBIMVISIB_DIR", "RUNTIME_ENV")}
    env.update(extra_env)
    return subprocess.run(["bash", *args], capture_output=True, text=True, timeout=30, env=env)


def _bloco_ci(job: str) -> list[str]:
    linhas = CI_YML.read_text(encoding="utf-8").splitlines()
    ini = next(i for i, ln in enumerate(linhas) if ln == f"  {job}:")
    fim = next((i for i in range(ini + 1, len(linhas)) if re.match(r"  [a-z][\w-]*:$", linhas[i])), len(linhas))
    return linhas[ini:fim]


def _job_ci(job: str) -> list[str]:
    return [ln for ln in _bloco_ci(job) if not ln.lstrip().startswith("#")]


def _passos_ci(job: str) -> list[list[str]]:
    bloco = _bloco_ci(job)
    idxs = [i for i, ln in enumerate(bloco) if re.match(r"      - ", ln)] + [len(bloco)]
    return [bloco[a:b] for a, b in zip(idxs, idxs[1:])]


def _cache_paths_do_job(job: str, chave: str) -> list[str]:
    for trecho in _passos_ci(job):
        if not (any("uses: actions/cache@" in ln for ln in trecho) and any(re.match(rf"""\s*key:\s*['"]?{re.escape(chave)}['"]?\s*(#.*)?$""", ln) for ln in trecho)):
            continue
        for idx, ln in enumerate(trecho):
            if m := re.match(r"^(\s*)path:\s*(.+?)\s*$", ln):
                indent, val = len(m.group(1)), m.group(2).split("#", 1)[0].strip().strip("'\"")
                if val not in ("|", ">", "|-", ">-"):
                    return [val]
                fim = next((j for j, s in enumerate(trecho[idx + 1:]) if s.strip() and len(s) - len(s.lstrip()) <= indent), len(trecho))
                return [item for s in trecho[idx + 1:idx + 1 + fim] if (item := s.split("#", 1)[0].strip().strip("'\""))]
    return []


@pytest.mark.parametrize("so,caso,kwargs", [
    ("linux", "sem_var", None), ("linux", "sem_init", {"init": False}), ("linux", "zero_so", {"qtd": 0}),
    ("win", "sem_var", None), ("win", "sem_init", {"init": False}), ("win", "zero_pyd", {"qtd": 0}), ("win", "dois_pyd", {"qtd": 2}),
])
def test_build_exige_obimvisib_dir(so, caso, kwargs, tmp_path):
    _so_linux()
    ext, out = ("so" if so == "linux" else "pyd"), tmp_path / f"out_{so}_{caso}"
    extra = {"OBIMCORE_DIR": str(_mod_dir(tmp_path / "core", "obimcore", ext))}
    if kwargs is not None:
        extra["OBIMVISIB_DIR"] = str(_mod_dir(tmp_path / f"visib_{caso}", "obimvisib", ext, **kwargs))
    if so == "linux":
        extra["RUNTIME_ENV"] = str(_env_falso_linux(tmp_path))
        args, alvo = [str(BUILD_LINUX), str(out), "/bin/true"], out / "AppDir"
    else:
        args, alvo = [str(BUILD_WIN), str(_env_falso_win(tmp_path, RAIZ / "environment.win-64.lock")), str(out)], out / "pacote"
    p = _roda_bash(args, extra)
    assert p.returncode != 0 and not alvo.exists(), f"{so}/{caso} passou das guardas: rc={p.returncode}\n{p.stderr}"
    assert "obimvisib" in p.stderr.lower(), f"mensagem sem citar obimvisib ({so}/{caso}): {p.stderr}"


@pytest.mark.parametrize("rpath_ruim", ["/opt/dev/env/lib", "$ORIGIN/../../env/lib:/opt/dev/env/lib"])
def test_build_linux_reprova_rpath_absoluto_obimvisib(rpath_ruim, tmp_path):
    # Mata M2 (RPATH absoluto no _obimvisib*.so).
    _so_linux()
    out = tmp_path / "out_rpath"
    env = {"RUNTIME_ENV": str(_env_falso_linux(tmp_path)), "OBIMCORE_DIR": str(_mod_dir(tmp_path / "core", "obimcore", "so")),
           "OBIMVISIB_DIR": str(_mod_dir(tmp_path / "visib", "obimvisib", "so", rpath=rpath_ruim))}
    p = _roda_bash([str(BUILD_LINUX), str(out), "/bin/true"], env)
    assert p.returncode != 0 and not (out / "AppDir").exists(), f"RPATH '{rpath_ruim}' devia falhar antes do AppDir: {p.stderr}"
    assert "rpath" in p.stderr.lower() and "obimvisib" in p.stderr.lower(), p.stderr


@pytest.mark.parametrize("script,dest,ext", [(BUILD_LINUX, "$APPDIR", "so"), (BUILD_WIN, "$PKG", "pyd")])
def test_build_copia_app_obimvisib(script, dest, ext):
    # Mata M1 (tirar copia de app/obimvisib) e reforca M2 (RPATH no build_appimage.sh) em qualquer SO.
    cmds = _comandos(script)
    txt, d = "\n".join(cmds), re.escape(dest)
    assert "OBIMVISIB_DIR" in txt and f"_obimvisib*.{ext}" in txt, f"{script.name} deve exigir OBIMVISIB_DIR e _obimvisib*.{ext}"
    copia = any(re.search(r"\b(cp|install)\b.*" + d + r"/app/obimvisib", ln) for ln in cmds)
    laco = "obimvisib" in txt and any(re.search(r"\bcp\b.*" + d + r"/app/\$", ln) for ln in cmds)
    assert copia or laco, f"{script.name} deve copiar __init__.py e o modulo para {dest}/app/obimvisib/"
    if script == BUILD_LINUX:
        rpath_ok = any("_obimvisib*.so" in ln and ("for " in ln or "rpath_do_modulo" in ln) for ln in cmds)
        assert rpath_ok and "$ORIGIN/../../env/lib" in txt, "build_appimage.sh deve conferir RPATH so $ORIGIN/../../env/lib no _obimvisib*.so"


def test_scripts_ponte_exigem_app_obimvisib_e_rpath(tmp_path):
    # Reforca M1 e M2 em test_appimage_ponte.sh e test_instalador_ponte.sh.
    lnx, win = "\n".join(_comandos(PROVA_LINUX)), "\n".join(_comandos(PROVA_WIN))
    assert "obimvisib" in lnx and "__init__.py" in lnx and ("_obimvisib*.so" in lnx or re.search(r"_\$\{?\w+\}?\*\.so", lnx))
    assert re.search(r"app/(obimvisib|\{[^}]*obimvisib[^}]*\}|\$\{?\w+\}?)/[^\s]*\.so", lnx) and "readelf" in lnx
    assert "obimvisib" in win and "__init__.py" in win and ("_obimvisib*." in win or re.search(r"_\$\{?\w+\}?\*\.\$EXT", win))
    if sys.platform == "win32":
        return
    for caso, rpath in (("ausente", None), ("rpath_abs", "/opt/dev/env/lib")):
        r = tmp_path / f"pkg_{caso}"
        _env_falso_linux(r).rename(r / "env")
        (r / "AppRun").write_text("#!/bin/sh\n", encoding="utf-8")
        _mod_dir(r / "app/obimcore", "obimcore", "so")
        if rpath is not None:
            _mod_dir(r / "app/obimvisib", "obimvisib", "so", rpath=rpath)
        p = _roda_bash([str(PROVA_LINUX), str(r)], {})
        saida = (p.stdout + p.stderr).lower()
        assert p.returncode != 0 and "falha" in saida and "obimvisib" in saida, f"{caso}: {p.stdout}\n{p.stderr}"
        if rpath is not None:
            assert "rpath" in saida, f"esperava erro de RPATH: {p.stdout}\n{p.stderr}"


@pytest.mark.parametrize("caminho,exemplo,fn_aud", [
    (PONTE_LINUX, "_obimvisib.cpython-312-x86_64-linux-gnu.so", "cmd_maps"),
    (PONTE_WIN, "_obimvisib.cp312-win_amd64.pyd", "cmd_dlls"),
])
def test_ponte_nucleo_e_exigidas_incluem_obimvisib(caminho, exemplo, fn_aud, tmp_path):
    mod = _carregar_modulo(caminho, f"_n10a_{caminho.stem}")
    assert mod.NUCLEO.search(exemplo), f"{caminho.name}: NUCLEO nao casa {exemplo}"
    assert any("obimvisib" in k.lower() and re.search(rx, exemplo, re.I) for k, rx in mod.EXIGIDAS.items()), f"{caminho.name}: EXIGIDAS sem obimvisib"
    if caminho == PONTE_WIN:
        erros, _ = mod.classificar([str(tmp_path / "fora" / exemplo)], str(tmp_path / "win"), str(tmp_path / "pkg"), [], set(), set(), set(), resolver=lambda c: c)
        assert erros, "classificar() do Windows deve reprovar _obimvisib*.pyd fora do pacote"
    funcoes = {n.name: n for n in ast.parse(caminho.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef)}
    for nome_fn in (fn_aud, "dobro"):
        assert "'obimvisib'" in ast.dump(funcoes[nome_fn]), f"{caminho.name}::{nome_fn} deve importar obimvisib"
    assert "'versao'" in ast.dump(funcoes["dobro"]), f"{caminho.name}::dobro deve chamar versao() do obimvisib"


@pytest.mark.parametrize("caminho", [PONTE_LINUX, PONTE_WIN])
def test_modulos_do_pacote_inclui_e_reprova_obimvisib_fora(caminho, tmp_path, monkeypatch):
    mod = _carregar_modulo(caminho, f"_n10a_mod_{caminho.stem}")
    raiz, fora, alvo = tmp_path / "pkg", tmp_path / "fora", "o m\u00f3dulo obimvisib n\u00e3o veio do pacote"

    def _fake(arq: Path):
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text("# stub\n", encoding="utf-8")
        m = types.ModuleType(arq.parent.name)
        m.__file__ = str(arq)
        return m

    for n, arq in (("obimcore", raiz / "app/obimcore/__init__.py"), ("ifcopenshell", raiz / "env/lib/ifc.py"), ("PySide6", raiz / "env/lib/qt.py")):
        monkeypatch.setitem(sys.modules, n, _fake(arq))
    monkeypatch.delitem(sys.modules, "obimvisib", raising=False)
    assert any(alvo in e for e in mod.modulos_do_pacote(str(raiz))), f"{caminho.name}: faltando obimvisib devia reprovar"
    monkeypatch.setitem(sys.modules, "obimvisib", _fake(fora / "obimvisib/__init__.py"))
    assert any(alvo in e for e in mod.modulos_do_pacote(str(raiz))), f"{caminho.name}: obimvisib fora do pacote devia reprovar pelo laco nomeado"
    monkeypatch.setitem(sys.modules, "obimvisib", _fake(raiz / "app/obimvisib/__init__.py"))
    assert not any("obimvisib" in e for e in mod.modulos_do_pacote(str(raiz))), f"{caminho.name}: obimvisib dentro do pacote reprovou"


@pytest.mark.parametrize("script,exigidos", [
    (BUILD_LINUX, {"ifcopenshell", "occt", "pyside6", "qt6-main", "libstdcxx", "libgcc"}),
    (BUILD_WIN, {"ifcopenshell", "occt", "pyside6", "qt6-main", "vc14_runtime", "ucrt"}),
])
def test_rabi_estatico_inclui_runtime_cpp(script, exigidos):
    achados = {tok for ln in _comandos(script) if (m := re.match(r"\s*for\s+\w+\s+in\s+([^;]+);\s*do\b", ln)) and "ifcopenshell" in m.group(1) for tok in m.group(1).split()}
    assert not (exigidos - achados), f"{script.name}: faltam no laco R-ABI: {sorted(exigidos - achados)}"


@pytest.mark.parametrize("so,pkg", [("linux", "libstdcxx"), ("linux", "libgcc"), ("win", "vc14_runtime"), ("win", "ucrt")])
def test_rabi_trava_divergente_reprova(so, pkg, tmp_path):
    _so_linux()
    plat, sub, script_src, ext = ("linux-64", "linux", BUILD_LINUX, "so") if so == "linux" else ("win-64", "windows", BUILD_WIN, "pyd")
    repo, out = tmp_path / "repo", tmp_path / "out"
    (repo / "packaging" / sub).mkdir(parents=True)
    script_dst = repo / "packaging" / sub / script_src.name
    shutil.copy2(script_src, script_dst)
    shutil.copy2(RAIZ / f"environment.{plat}.lock", repo / f"environment.{plat}.lock")
    rt_lock = (RAIZ / f"packaging/runtime-environment.{plat}.lock").read_text(encoding="utf-8")
    mut = re.sub(rf"(/{re.escape(pkg)}-)([0-9][^/#\r\n]*)", r"\g<1>0.0.0-h0000000_0.conda", rt_lock, count=1)
    assert mut != rt_lock, f"pacote {pkg} nao achado na trava runtime {plat}"
    (repo / f"packaging/runtime-environment.{plat}.lock").write_text(mut, encoding="utf-8")
    env = {"OBIMCORE_DIR": str(_mod_dir(tmp_path / "core", "obimcore", ext)), "OBIMVISIB_DIR": str(_mod_dir(tmp_path / "visib", "obimvisib", ext))}
    if so == "linux":
        env["RUNTIME_ENV"], args, alvo = str(_env_falso_linux(tmp_path)), [str(script_dst), str(out), "/bin/true"], out / "AppDir"
    else:
        args, alvo = [str(script_dst), str(_env_falso_win(tmp_path, repo / f"environment.{plat}.lock")), str(out)], out / "pacote"
    p = _roda_bash(args, env)
    assert p.returncode != 0 and not alvo.exists(), f"trava divergente em {pkg} ({so}) devia reprovar: {p.stderr}"
    assert "R-ABI" in p.stderr and pkg in p.stderr, p.stderr


def test_ci_detecta_liga_com_native_obim_visib():
    # Mata M7 (tirar native/obim_visib/ do regex de detecta).
    ach = [re.search(r"""grep -qE (['"])(\^\([^'"]*)\1""", ln) for ln in _job_ci("instalador-windows")]
    regex = next(m.group(2) for m in ach if m)
    assert re.match(regex, "native/obim_visib/x.cpp") is not None, f"regex de detecta nao liga com native/obim_visib/x.cpp: {regex}"
    assert re.match(regex, "docs/leia.md") is None, f"regex de detecta ficou largo demais: {regex}"


@pytest.mark.parametrize("gravar,restaurar,chave", [
    ("linux-obimcore", "appimage", "obimcore-${{ github.run_id }}"),
    ("windows-obimcore", "instalador-windows", "obimcore-win-${{ github.run_id }}"),
])
def test_ci_cache_paths_iguais_e_contem_obimvisib(gravar, restaurar, chave):
    # Mata M8 (mudar so o path de gravar do cache).
    p_gravar, p_rest = _cache_paths_do_job(gravar, chave), _cache_paths_do_job(restaurar, chave)
    assert p_gravar and p_rest, f"cache '{chave}' ausente em {gravar} ({p_gravar}) ou {restaurar} ({p_rest})"
    assert p_gravar == p_rest, f"paths do cache '{chave}' divergem: gravar={p_gravar} != restaurar={p_rest}"
    assert any("obimcore_pacote" in p for p in p_gravar), p_gravar
    assert any("obimvisib_pacote" in p for p in p_gravar), f"falta obimvisib_pacote no cache '{chave}': {p_gravar}"


def _rpath_visib_em_passo(linhas: list[str]) -> bool:
    if any("readelf" in ln and re.search(r"""obimvisib_pacote['"]*/['"]?_obimvisib['"]*\*\.so""", ln) for ln in linhas):
        return True
    for i, ln in enumerate(linhas):
        if m := re.search(r"\bfor\s+(\w+)\s+in\b.*\bobimvisib", ln):
            fim = next((j for j in range(i, len(linhas)) if re.search(r"\bdone\b", linhas[j])), len(linhas) - 1)
            bloco = "\n".join(linhas[i:fim + 1])
            if "readelf" in bloco and re.search(rf"\$\{{?{re.escape(m.group(1))}\}}?", bloco) and "$ORIGIN/../../env/lib" in bloco:
                return True
    return False


def test_ci_compila_e_passa_obimvisib_dir_aos_dois_builds():
    lnx_b, win_b = "\n".join(_job_ci("linux-obimcore")), "\n".join(_job_ci("windows-obimcore"))
    assert "native/obim_visib/build.sh" in lnx_b and "obimvisib_pacote" in lnx_b
    passos_lnx = [[ln for ln in p if not ln.lstrip().startswith("#")] for p in _passos_ci("linux-obimcore")]
    assert any(_rpath_visib_em_passo(p) and "$ORIGIN/../../env/lib" in "\n".join(p) for p in passos_lnx), "linux-obimcore: readelf no passo de entrega deve conferir RPATH do _obimvisib*.so"
    win_pyd = bool(re.search(r"""obimvisib_pacote['"]*/['"]?_obimvisib['"]*\*\.pyd""", win_b)) or (bool(re.search(r"\bfor\s+\w+\s+in\b.*\bobimvisib", win_b)) and "*.pyd" in win_b)
    assert "native/obim_visib/build.sh" in win_b and "obimvisib_pacote" in win_b and win_pyd
    ai, inst = "\n".join(_job_ci("appimage")), "\n".join(_job_ci("instalador-windows"))
    assert re.search(r"OBIMVISIB_DIR=.*obimvisib_pacote", ai) and "build_appimage.sh" in ai
    assert re.search(r"OBIMVISIB_DIR=.*obimvisib_pacote", inst) and "build_installer.sh" in inst


def test_prova7_vcrt_reprova_obimvisib_ligador_mais_novo(tmp_path):
    # Mata M10 (prova 7 so com obimcore).
    mod = _carregar_modulo(PONTE_WIN, "_n10a_ponte_win_p7")

    def montar(pasta: Path, lig_core, lig_visib, rt=(14, 44, 0, 0)):
        for sub in ("env", "app/obimcore", "app/obimvisib"):
            (pasta / sub).mkdir(parents=True)
        for dll in ("vcruntime140.dll", "msvcp140.dll"):
            (pasta / "env" / dll).write_bytes(mod.pe_falso(versao=rt))
        for rel, lig in (("app/obimcore/_obimcore.cp312-win_amd64.pyd", lig_core), ("app/obimvisib/_obimvisib.cp312-win_amd64.pyd", lig_visib)):
            if lig is not None:
                (pasta / rel).write_bytes(mod.pe_falso(ligador=lig))
        return str(pasta)

    assert mod.cmd_vcrt(montar(tmp_path / "ok", (14, 44), (14, 44))) == []
    assert mod.cmd_vcrt(montar(tmp_path / "core_novo", (14, 50), (14, 44))), "prova 7 deve reprovar _obimcore*.pyd mais novo"
    assert mod.cmd_vcrt(montar(tmp_path / "visib_novo", (14, 44), (14, 50))), "prova 7 deve reprovar _obimvisib*.pyd mais novo (M10)"
    assert mod.cmd_vcrt(montar(tmp_path / "visib_falta", (14, 44), None)), "prova 7 deve reprovar ausencia de _obimvisib*.pyd"


def test_prova7_autoteste_cobre_os_dois_modulos():
    # Mata M10 tambem no proprio --autoteste de ponte_no_pacote_win.py.
    assert _carregar_modulo(PONTE_WIN, "_n10a_ponte_win_auto").cmd_autoteste() == []
    src = PONTE_WIN.read_text(encoding="utf-8")
    trecho = ast.get_source_segment(src, next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "cmd_autoteste")) or ""
    assert "obimcore" in trecho and "obimvisib" in trecho and "cmd_vcrt" in trecho, "cmd_autoteste() deve exercitar cmd_vcrt com obimcore e obimvisib"


def test_selftest_imprime_motor_de_linhas_antes_do_ok(monkeypatch, capsys):
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0")
    from openbim_app.main import main
    rc = main(["openbim", "--selftest"])
    linhas = [ln.strip() for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert rc == 0 and linhas and linhas[-1] == "OK", f"a ultima linha do --selftest tem de ser OK: {linhas}"
    motores = [i for i, ln in enumerate(linhas) if re.match(r"^motor de linhas:\s*(nativo|python)\b", ln)]
    assert motores and motores[-1] < len(linhas) - 1, f"faltou linha 'motor de linhas: ...' antes do OK: {linhas}"


@pytest.mark.parametrize("script", [BUILD_LINUX, BUILD_WIN])
def test_nota_de_licenca_obimvisib_nos_dois_scripts(script):
    for lic in ("nanobind-BSD-3-Clause.txt", "tsl-robin-map-MIT.txt"):
        assert (RAIZ / "packaging/licenses-texts" / lic).is_file(), lic
    notas = [ln for ln in _comandos(script) if "INVENTARIO.md" in ln and re.search(r"app[/\\]+obimvisib", ln)]
    assert notas, f"{script.name}: falta nota de licenca em INVENTARIO.md para app/obimvisib"
    nota = "\n".join(notas)
    assert "nanobind" in nota and "BSD-3" in nota, f"{script.name}: nota sem nanobind BSD-3: {nota}"
    assert re.search(r"robin[_-]map", nota) and "MIT" in nota, f"{script.name}: nota sem robin_map MIT: {nota}"


def _eh_chave(no: ast.AST, chave: str) -> bool:
    return ((isinstance(no, ast.Subscript) and isinstance(no.slice, ast.Constant) and no.slice.value == chave)
            or (isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "get" and bool(no.args) and isinstance(no.args[0], ast.Constant) and no.args[0].value == chave))


def test_geometria_no_pacote_prova_planta_nativo_e_python():
    arv = ast.parse(GEO_PACOTE.read_text(encoding="utf-8"))
    mortas = {id(n.value) for n in ast.walk(arv) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    consts = lambda no: {n.value for n in ast.walk(no) if isinstance(n, ast.Constant) and id(n) not in mortas}
    assert {"OBIM_VISIB_NATIVO", "1", "0"} <= consts(arv), "geometria_no_pacote.py sem constantes OBIM_VISIB_NATIVO/'1'/'0' fora de docstring"
    atrib, col_svg = {}, set()
    for n in ast.walk(arv):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    atrib.setdefault(t.id, []).append(n.value)
                elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and _eh_chave(n.value, "svg"):
                    col_svg.add(t.value.id)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "append" and isinstance(n.func.value, ast.Name) and n.args and _eh_chave(n.args[0], "svg"):
            col_svg.add(n.func.value.id)
    pares = lambda no: [(a, b) for c in ast.walk(no) if isinstance(c, ast.Compare)
                        for a, op, b in zip([c.left, *c.comparators], c.ops, c.comparators) if isinstance(op, (ast.Eq, ast.NotEq))]
    outros = lambda no: [y for a, b in pares(no) for x, y in ((a, b), (b, a)) if _eh_chave(x, "visib_motor")]
    alvo_iter = lambda f: consts(f.iter) | {v for n in ast.walk(f.iter) if isinstance(n, ast.Name) for rhs in atrib.get(n.id, ()) for v in consts(rhs)}
    motor_ok = ({"nativo", "python"} <= {x.value for x in outros(arv) if isinstance(x, ast.Constant)}
                or any({"nativo", "python"} <= consts(rhs) for x in outros(arv) if isinstance(x, ast.Name) for rhs in atrib.get(x.id, ()))
                or any({"nativo", "python"} <= alvo_iter(f) and any(isinstance(x, ast.Name) and x.id in {n.id for n in ast.walk(f.target) if isinstance(n, ast.Name)} for x in outros(f))
                       for f in ast.walk(arv) if isinstance(f, ast.For))
                or any(any(isinstance(x, ast.Name) and x.id in {a.arg for a in fn.args.args} for x in outros(fn))
                       and {"nativo", "python"} <= {v for c in ast.walk(arv) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == fn.name for v in consts(c)}
                       for fn in ast.walk(arv) if isinstance(fn, ast.FunctionDef)))
    assert motor_ok, "geometria_no_pacote.py deve comparar ['visib_motor'] com 'nativo' e 'python'"
    eh_svg = lambda n: (_eh_chave(n, "svg") or (isinstance(n, ast.Name) and any(_eh_chave(v, "svg") for v in atrib.get(n.id, ())))
                        or (isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in col_svg))
    assert any(eh_svg(a) and eh_svg(b) and ast.dump(a) != ast.dump(b) for a, b in pares(arv)), "geometria_no_pacote.py deve comparar dois ['svg']"
    for sh in (RAIZ / "packaging/linux/test_appimage_auxiliar.sh", RAIZ / "packaging/windows/test_instalador_auxiliar.sh"):
        assert "geometria_no_pacote.py" in "\n".join(_comandos(sh)), f"{sh.name} deve chamar geometria_no_pacote.py"
