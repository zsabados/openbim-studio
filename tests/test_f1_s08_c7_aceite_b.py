# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aceite F1-S08-C7 parte B: queda por morte de processo (os._exit(86) via OBIM_S05_MORRER_EM).

Cobre as 6 etapas de `gravacao_atomica.ETAPAS`, entre trocar `.obim` e zerar diario,
dentro da thread do autosave, durante `anotar` (`anotar_meio`) e 20 rodadas aleatorias
(`seed=20261207`), conferindo IFC intocado, .obim integro, .tmp limpo e recuperacao sem
sobrescrever o disco.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A, diario as D, gravacao_atomica as GA, obim_zip

RAIZ = Path(__file__).resolve().parent.parent
RE_PERGUNTA = re.compile(r"^Recuperar o trabalho de \d{2}:\d{2}\?$")

_SCRIPT_FILHO = r"""
import json, os, sys, time
from pathlib import Path
from openbim_app import autosave as A

cfg = json.loads(sys.argv[1])
pr = A.abrir_projeto(Path(cfg["casa"]), perguntar=lambda _m: False, pasta_base=Path(cfg["base"]))

def aplicar(acao):
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        if acao["op"] == "criar":
            t.lado.criar("notas", acao["id"], {"v": acao["val"]})
        else:
            t.lado.atualizar("notas", acao["id"], {"v": acao["val"]})

for a in cfg.get("antes", []):
    aplicar(a)
if cfg.get("salvar_antes"):
    pr.autosave.gravar_normal_somente_obim()
for a in cfg.get("depois", []):
    aplicar(a)

modo, ponto = cfg["modo"], cfg["ponto"]
if modo == "gravar_normal":
    os.environ["OBIM_S05_MORRER_EM"] = ponto
    pr.autosave.gravar_normal_somente_obim()
elif modo == "autosave_direto":
    os.environ["OBIM_S05_MORRER_EM"] = ponto
    pr.autosave.salvar_somente_obim()
elif modo == "entre_trocar_e_zerar":
    pr.diario.zerar = lambda *a, **kw: os._exit(86)
    pr.autosave.gravar_normal_somente_obim()
elif modo == "thread_autosave":
    os.environ["OBIM_S05_MORRER_EM"] = ponto
    pr.autosave._intervalo_s = 0.03
    pr.autosave.iniciar()
    time.sleep(8.0)
    pr.autosave.parar()
elif modo == "anotar":
    os.environ["OBIM_S05_MORRER_EM"] = ponto
    aplicar(cfg["acao_morte"])
sys.exit(99)
"""


def _sha256(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _criar_casa(pasta: Path) -> tuple[Path, str]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid = ifcopenshell.file(schema="IFC4"), ifcopenshell.guid.new()
    ifc.create_entity("IfcProject", GlobalId=gid, Name="CasaQueda")
    casa = pasta / "Casa.ifc"
    ifc.write(str(casa))
    return casa, gid


def _executar_filho(cfg: dict) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("OBIM_S05_FALHA_EM", "OBIM_S05_MORRER_EM")}
    py_paths = [str(RAIZ / "app"), str(RAIZ / "geometria")]
    if env.get("PYTHONPATH"):
        py_paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(py_paths)
    env["LC_ALL"] = "C"
    return subprocess.run(
        [sys.executable, "-c", _SCRIPT_FILHO, json.dumps(cfg)],
        env=env, capture_output=True, text=True, timeout=30,
    )


def _fechar_projeto(pr: A.Projeto) -> None:
    if pr.autosave is not None:
        pr.autosave.parar()
    if pr.diario is not None:
        pr.diario.fechar()
    if pr.trava is not None:
        pr.trava.soltar()
    pr.historico.encerrar()


def _notas(lat) -> dict[str, int]:
    return {ident: lat.obter("notas", ident)["v"] for ident in lat.ids("notas")}


def _checar_pos_morte_e_recuperar(
    casa: Path, gid: str, base: Path, ifc_bytes: bytes, ifc_sha: str, ifc_mtime: int,
    esperado_notas: dict[str, int], *, deve_perguntar: bool = True,
) -> None:
    assert casa.read_bytes() == ifc_bytes
    assert _sha256(casa.read_bytes()) == ifc_sha
    assert os.stat(casa).st_mtime_ns == ifc_mtime

    obim = casa.with_suffix(".obim")
    obim_bytes_antes = obim.read_bytes() if obim.exists() else None
    obim_mtime_antes = os.stat(obim).st_mtime_ns if obim.exists() else None
    if obim.exists():
        obim_zip.ler(obim)

    pasta_proj = D.pasta_projeto(D.chave_local(casa, gid), pasta_base=base)
    auto_obim = pasta_proj / "autosave" / "Casa.obim"
    if auto_obim.exists():
        obim_zip.ler(auto_obim)

    perguntas: list[str] = []
    pr = A.abrir_projeto(casa, perguntar=lambda t: (perguntas.append(t), True)[1], pasta_base=base)
    try:
        assert not obim.with_name("Casa.obim.tmp").exists(), "Casa.obim.tmp nao foi limpo"
        assert not obim.with_name("Casa.obim.bak.tmp").exists(), "Casa.obim.bak.tmp nao foi limpo"
        if deve_perguntar:
            assert len(perguntas) == 1, f"esperava 1 pergunta, obteve {perguntas}"
            assert RE_PERGUNTA.match(perguntas[0]), f"texto inesperado: {perguntas[0]!r}"
            assert pr.recuperado is True
        elif perguntas:
            assert RE_PERGUNTA.match(perguntas[0])

        assert _notas(pr.lateral) == esperado_notas
        assert casa.read_bytes() == ifc_bytes and os.stat(casa).st_mtime_ns == ifc_mtime
        if obim_bytes_antes is None:
            assert not obim.exists(), "recuperacao criou Casa.obim no disco sem Ctrl+S"
        else:
            assert obim.read_bytes() == obim_bytes_antes, "recuperacao sobrescreveu Casa.obim"
            assert os.stat(obim).st_mtime_ns == obim_mtime_antes
    finally:
        _fechar_projeto(pr)


@pytest.mark.parametrize("etapa", GA.ETAPAS)
def test_01_morte_em_todas_as_6_etapas_gravacao_atomica(tmp_path, etapa):
    casa, gid = _criar_casa(tmp_path / f"e_{etapa}")
    base = tmp_path / f"rec_{etapa}"
    ifc_bytes = casa.read_bytes()
    ifc_sha, ifc_mtime = _sha256(ifc_bytes), os.stat(casa).st_mtime_ns
    cfg = {
        "casa": str(casa), "base": str(base),
        "antes": [{"op": "criar", "id": "n1", "val": 1}], "salvar_antes": True,
        "depois": [{"op": "criar", "id": "n2", "val": 2}],
        "modo": "gravar_normal", "ponto": etapa,
    }
    proc = _executar_filho(cfg)
    assert proc.returncode == 86, f"etapa={etapa} rc={proc.returncode} stderr={proc.stderr}"
    _checar_pos_morte_e_recuperar(casa, gid, base, ifc_bytes, ifc_sha, ifc_mtime, {"n1": 1, "n2": 2})


def test_02_morte_entre_trocar_obim_e_zerar_diario(tmp_path):
    casa, gid = _criar_casa(tmp_path / "entre")
    base = tmp_path / "rec_entre"
    ifc_bytes = casa.read_bytes()
    ifc_sha, ifc_mtime = _sha256(ifc_bytes), os.stat(casa).st_mtime_ns
    cfg = {
        "casa": str(casa), "base": str(base),
        "antes": [{"op": "criar", "id": "n1", "val": 10}], "salvar_antes": True,
        "depois": [{"op": "criar", "id": "n2", "val": 20}],
        "modo": "entre_trocar_e_zerar", "ponto": "entre_trocar_e_zerar",
    }
    proc = _executar_filho(cfg)
    assert proc.returncode == 86, f"rc={proc.returncode} stderr={proc.stderr}"
    assert _notas(obim_zip.ler(casa.with_suffix(".obim")).lateral) == {"n1": 10, "n2": 20}
    _checar_pos_morte_e_recuperar(casa, gid, base, ifc_bytes, ifc_sha, ifc_mtime, {"n1": 10, "n2": 20})


def test_03_morte_dentro_da_thread_do_autosave(tmp_path):
    casa, gid = _criar_casa(tmp_path / "thread_auto")
    base = tmp_path / "rec_thread"
    ifc_bytes = casa.read_bytes()
    ifc_sha, ifc_mtime = _sha256(ifc_bytes), os.stat(casa).st_mtime_ns
    cfg = {
        "casa": str(casa), "base": str(base),
        "antes": [{"op": "criar", "id": "n1", "val": 1}], "salvar_antes": True,
        "depois": [{"op": "criar", "id": "n2", "val": 7}],
        "modo": "thread_autosave", "ponto": "trocar",
    }
    proc = _executar_filho(cfg)
    assert proc.returncode == 86, f"rc={proc.returncode} stderr={proc.stderr}"
    _checar_pos_morte_e_recuperar(casa, gid, base, ifc_bytes, ifc_sha, ifc_mtime, {"n1": 1, "n2": 7})


def test_04_morte_durante_anotar_meio(tmp_path):
    casa, gid = _criar_casa(tmp_path / "anotar_meio")
    base = tmp_path / "rec_meio"
    ifc_bytes = casa.read_bytes()
    ifc_sha, ifc_mtime = _sha256(ifc_bytes), os.stat(casa).st_mtime_ns
    cfg = {
        "casa": str(casa), "base": str(base),
        "antes": [{"op": "criar", "id": "n1", "val": 100}], "salvar_antes": True,
        "depois": [{"op": "criar", "id": "n2", "val": 200}],
        "modo": "anotar", "ponto": "anotar_meio",
        "acao_morte": {"op": "criar", "id": "n3", "val": 300},
    }
    proc = _executar_filho(cfg)
    assert proc.returncode == 86, f"rc={proc.returncode} stderr={proc.stderr}"
    _checar_pos_morte_e_recuperar(casa, gid, base, ifc_bytes, ifc_sha, ifc_mtime, {"n1": 100, "n2": 200})


def test_05_vinte_rodadas_aleatorias_seed_20261207(tmp_path):
    rng = random.Random(20261207)
    cenarios = (
        [("gravar_normal", e) for e in GA.ETAPAS]
        + [("autosave_direto", e) for e in GA.ETAPAS]
        + [
            ("entre_trocar_e_zerar", "entre_trocar_e_zerar"),
            ("thread_autosave", "escrever"),
            ("thread_autosave", "trocar"),
            ("anotar", "anotar_antes"),
            ("anotar", "anotar_meio"),
            ("anotar", "anotar_depois"),
        ]
    )
    for rodada in range(20):
        modo, ponto = rng.choice(cenarios)
        salvar_antes = rng.choice([True, False])
        casa, gid = _criar_casa(tmp_path / f"r{rodada:02d}")
        base = tmp_path / f"rec_r{rodada:02d}"
        ifc_bytes = casa.read_bytes()
        ifc_sha, ifc_mtime = _sha256(ifc_bytes), os.stat(casa).st_mtime_ns
        antes = [{"op": "criar", "id": f"a{i}", "val": rodada * 10 + i} for i in range(rng.randint(1, 3))]
        depois = [{"op": "criar", "id": f"d{i}", "val": rodada * 100 + i} for i in range(rng.randint(1, 3))]
        esperado = {x["id"]: x["val"] for x in antes + depois}
        acao_morte = {"op": "criar", "id": "m0", "val": 999}
        if modo == "anotar" and ponto == "anotar_depois":
            esperado["m0"] = 999

        proc = _executar_filho({
            "casa": str(casa), "base": str(base), "antes": antes, "salvar_antes": salvar_antes,
            "depois": depois, "modo": modo, "ponto": ponto, "acao_morte": acao_morte,
        })
        assert proc.returncode == 86, f"r{rodada:02d} ({modo}/{ponto}) rc={proc.returncode} {proc.stderr}"
        # Na 1a gravacao (sem .obim previo), morte apos trocar ja deixou o .obim completo no disco.
        ja_trocou_primeiro = (not salvar_antes) and (
            (modo == "gravar_normal" and ponto == "fsync_pasta") or modo == "entre_trocar_e_zerar"
        )
        _checar_pos_morte_e_recuperar(
            casa, gid, base, ifc_bytes, ifc_sha, ifc_mtime, esperado, deve_perguntar=not ja_trocou_primeiro
        )
