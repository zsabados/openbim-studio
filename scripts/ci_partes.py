# SPDX-License-Identifier: AGPL-3.0-or-later
"""Divisão dos testes do CI em partes (jobs `linux-testes` e `windows-testes`).

    python scripts/ci_partes.py linux|windows N          imprime os argumentos do pytest da parte N
    python scripts/ci_partes.py linux|windows --conferir  prova que as partes somam a coleta inteira, sem repetir nem perder

Teste novo cai sozinho na parte 1 (no Windows, s06 novo cai nas partes por nome). Para tirar um arquivo lento
dela, ponha-o em .github/ci/parte-N.txt (Linux) ou win-N.txt (Windows) e some o N na matriz do ci.yml.
"""
import collections
import fnmatch
import glob
import os
import re
import subprocess
import sys
from pathlib import Path

from conferir_ci_windows import trabalhos

RAIZ = Path(__file__).resolve().parent.parent
LENTOS = [  # medem tempo ou memória: rodam sozinhos numa parte própria
    "tests/test_s06_t19j4a2_degrau_oraculo.py::test_desempenho_cilindro_nao_e_quadratico",
    "tests/test_s06_t24q_grade_2o_nivel_oraculo_b.py::test_desempenho_peca_densa_grande_ate_35_porcento",
    "tests/test_s06_t24q_grade_2o_nivel_oraculo_c.py::test_memoria_subgrade_tres_pecas_densas",
]
S04 = ["tests/test_s04_metas.py", "tests/test_s04_t29b_reinicio_oraculo.py", "tests/test_s04_abertura.py"]


def listas(prefixo):
    """{N: arquivos} de .github/ci/<prefixo>-N.txt."""
    return {
        int(p.stem.split("-")[1]): p.read_text(encoding="utf-8").split()
        for p in (RAIZ / ".github/ci").glob(prefixo + "-*.txt")
    }


def _glob(*padroes):
    return sorted(f.replace("\\", "/") for p in padroes for f in glob.glob("tests/" + p))


def partes(so):
    """{N: argumentos do pytest}. Chamar com a raiz do repositório como pasta atual."""
    desel = [f"--deselect={n}" for n in LENTOS]
    if so == "linux":
        ls = listas("parte")
        fora = S04 + [f for v in ls.values() for f in v]
        res = {1: ["tests"] + [f"--ignore={f}" for f in fora] + desel, 2: S04 + LENTOS}
        res.update({n: v + desel for n, v in ls.items()})
        return res
    ls = listas("win")
    movidos = [f for v in ls.values() for f in v]
    # --deselect (e não --ignore) nas partes por nome: o arquivo chega a elas como argumento explícito
    sem = [f"--deselect={f}" for f in movidos]
    proprios = S04 + ["tests/test_s04_t15g_postador.py", "tests/test_viewport_processo.py"]
    res = {
        1: ["tests"] + [f"--ignore={f}" for f in proprios + movidos] + ["--ignore-glob=tests/test_s06_*"] + desel,
        2: S04[:2],
        3: [S04[2], "tests/test_s04_t15g_postador.py", "tests/test_viewport_processo.py", LENTOS[0], LENTOS[2]],
        4: _glob("test_s06_t24[a-q]*.py") + desel[1:] + sem,
        5: _glob("test_s06_t24[r-z]*.py") + sem,
        6: [LENTOS[1]],
        7: _glob("test_s06_t0*.py", "test_s06_t1[0-5]*.py") + sem,
        8: _glob("test_s06_t1[6-9]*.py", "test_s06_t2[0-3]*.py", "test_s06_t2[5-9]*.py") + desel[:1] + sem,
    }
    res.update({n: v + desel for n, v in ls.items()})
    return res


def cobre(arquivo, args):
    if arquivo in args or any(a.startswith(arquivo + "::") for a in args):
        return f"--deselect={arquivo}" not in args
    fora = [a.split("=", 1)[1] for a in args if a.startswith("--ignore")]
    return "tests" in args and not any(fnmatch.fnmatch(arquivo, p) for p in fora)


def coletar(args):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        # sem GITHUB_STEP_SUMMARY: o conftest escreveria "0 passaram" no resumo do job a cada coleta
        env={**{k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"}, "QT_QPA_PLATFORM": "offscreen"},
    )
    if r.returncode not in (0, 5):
        sys.exit(f"coleta falhou ({r.returncode}):\n{r.stdout[-3000:]}{r.stderr[-3000:]}")
    return [ln for ln in r.stdout.splitlines() if ln.startswith("tests/") and "::" in ln]


def conferir(so):
    todas = partes(so)
    job = "\n".join(trabalhos((RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8"))[f"{so}-testes"])
    grupos = re.findall(r'partes:\s*"([\d ]+)"', job)
    if grupos:
        matriz = {int(n) for g in grupos for n in g.split()}
        if so == "linux":
            matriz -= {3, 4, 5, 6, 7}
    elif so == "linux":  # as partes 3 a 7 são os passos com o módulo, fora desta divisão
        matriz = {int(n) for n in re.search(r"parte: \[([\d, ]+)\]", job).group(1).split(",")} - {3, 4, 5, 6, 7}
    else:
        matriz = {int(n) for n in re.findall(r"- \{parte: (\d+)", job)}
    erros = [] if matriz == set(todas) else [f"matriz do ci.yml {sorted(matriz)} difere das partes {sorted(todas)}"]
    inteira = collections.Counter(coletar(["tests"]))
    soma = collections.Counter()
    for n, args in sorted(todas.items()):
        itens = coletar(args)
        print(f"{so} parte {n}: {len(itens)} testes")
        soma.update(itens)
    erros += [f"perdido: {i}" for i in sorted(inteira - soma)]
    erros += [f"repetido ou a mais: {i}" for i in sorted(soma - inteira)]
    # arquivo que pula inteiro na coleta não gera item: conferir também por arquivo
    erros += [f"arquivo sem parte: {f}" for f in _glob("test_*.py") if not any(cobre(f, a) for a in todas.values())]
    print(f"{so}: soma das partes {sum(soma.values())}, coleta inteira {sum(inteira.values())}, erros {len(erros)}")
    for e in erros[:50]:
        print(f"::error title=partes do CI::{e}")
    return 1 if erros else 0


if __name__ == "__main__":
    os.chdir(RAIZ)
    so, o_que = sys.argv[1], sys.argv[2]
    if o_que == "--conferir":
        sys.exit(conferir(so))
    sys.stdout.write(" ".join(partes(so)[int(o_que)]))  # sem fim de linha: no Windows o \r sujaria o último argumento
