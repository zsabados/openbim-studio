# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C2 parte A: `gravacao_par.gravar_somente_obim` e atomicidade.

Funcoes/assinaturas que o implementador deve criar:
- `openbim_app.gravacao_par.gravar_somente_obim(
      ifc_caminho, lateral, lado_id, *, ifc_meta, revisao=0,
      autosave=False, origem_ifc_sha256=None, extras=None,
      ao_concluir=None, seq=0,
  ) -> gravacao_atomica.Gravado`
  - `ifc_meta`: mapping com `ifc_sha256` (str nao vazia), `ifc_size` (int >= 0),
    `ifc_project_globalid` (str nao vazia); opcional `ifc_name` (padrao: nome do IFC).
  - Grava apenas `Path(ifc_caminho).with_suffix(".obim")` via `gravacao_atomica.gravar_atomico`
    com conferencia `_conferir_obim` e `.bak` de uma geracao; nunca abre `ifc_caminho` para escrita.
  - Preserva `SideId` de `.obim` existente valido nas gravacoes seguintes e preserva `extras`
    do ZIP existente byte a byte (mesclando com `extras` explicitos quando passados).
  - Em `autosave=True`, `ifc_caminho` pode apontar para `<pasta>/autosave/<nome>.ifc` (inexistente):
    grava apenas `<pasta>/autosave/<nome>.obim` com `autosave: true` e `origem_ifc_sha256`
    (obrigatorio), sem `.ifc` nem `gravacao.json`.
  - Chama `ao_concluir(seq)` somente depois da troca atomica do `.obim`.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import gravacao_atomica as GA
from openbim_app import gravacao_par as GP
from openbim_app import obim_zip
from openbim_app.lateral import Lateral

RAIZ = Path(__file__).resolve().parent.parent
_AUDIT_REG = False
_PROIBIDOS: set[str] = set()
_VIOLACOES: list[tuple[str, tuple]] = []


def _norm(p) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(p))))


def _audit_hook(evento: str, args: tuple) -> None:
    if not _PROIBIDOS:
        return
    if evento == "open":
        caminho, modo, flags = args
        if isinstance(caminho, (str, bytes)):
            c = caminho.decode("utf-8", "surrogateescape") if isinstance(caminho, bytes) else caminho
            mascara = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
            escrita = (isinstance(modo, str) and any(ch in modo for ch in "wax+")) or (
                isinstance(flags, int) and bool(flags & mascara)
            )
            if escrita and _norm(c) in _PROIBIDOS:
                _VIOLACOES.append((evento, (c, modo, flags)))
    elif evento in ("os.replace", "os.rename", "os.remove"):
        for item in args[:2]:
            if isinstance(item, (str, bytes)):
                c = item.decode("utf-8", "surrogateescape") if isinstance(item, bytes) else item
                if _norm(c) in _PROIBIDOS:
                    _VIOLACOES.append((evento, args))
                    break


@contextmanager
def proibir_escrita_em(*caminhos: Path):
    global _AUDIT_REG
    if not _AUDIT_REG:
        sys.addaudithook(_audit_hook)
        _AUDIT_REG = True
    _VIOLACOES.clear()
    _PROIBIDOS.update(_norm(c) for c in caminhos)
    try:
        yield _VIOLACOES
    finally:
        _PROIBIDOS.clear()


def _sha(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _criar_ifc(pasta: Path, nome: str = "Casa.ifc") -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    proj = ifc.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="Casa")
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    return destino, {
        "ifc_name": nome,
        "ifc_sha256": _sha(bruto),
        "ifc_size": len(bruto),
        "ifc_project_globalid": proj.GlobalId,
    }


@pytest.fixture(autouse=True)
def _limpar_env(monkeypatch):
    monkeypatch.delenv("OBIM_S05_FALHA_EM", raising=False)
    monkeypatch.delenv("OBIM_S05_MORRER_EM", raising=False)


def test_01_grava_somente_obim_ifc_intocado_e_zero_escrita_audit(tmp_path):
    casa, meta = _criar_ifc(tmp_path / "proj")
    bytes_antes, mtime_antes = casa.read_bytes(), casa.stat().st_mtime_ns
    lat = Lateral({"notas": {"n1": {"texto": "somente obim"}}})

    with proibir_escrita_em(casa) as violacoes:
        gravado = GP.gravar_somente_obim(casa, lat, "lado-inicial-1", ifc_meta=meta)

    assert violacoes == [], f"Casa.ifc foi aberto para escrita/alteracao: {violacoes}"
    obim = casa.with_suffix(".obim")
    assert isinstance(gravado, GA.Gravado) and gravado.caminho == obim and gravado.bak is None
    assert obim.exists() and gravado.sha256 == _sha(obim.read_bytes()) and gravado.tamanho == obim.stat().st_size
    assert casa.read_bytes() == bytes_antes and _sha(casa.read_bytes()) == meta["ifc_sha256"]
    assert casa.stat().st_mtime_ns == mtime_antes
    assert "OBIM_Project" not in [p.Name for p in ifcopenshell.open(str(casa)).by_type("IfcPropertySet")]
    assert {p.name for p in casa.parent.iterdir()} == {"Casa.ifc", "Casa.obim"}


def test_02_manifesto_completo_e_preservacao_sideid(tmp_path):
    casa, meta = _criar_ifc(tmp_path / "proj")
    GP.gravar_somente_obim(casa, Lateral({"notas": {"n1": {"texto": "v1"}}}), "lado-fixo-abc", ifc_meta=meta)

    m1 = obim_zip.ler(casa.with_suffix(".obim")).manifesto
    assert m1["format"] == "obim-lateral" and m1["format_version"] == "0.2.0"
    assert m1["SideId"] == "lado-fixo-abc" and m1["Revision"] == 0 and m1["ifc_name"] == "Casa.ifc"
    assert m1["ifc_sha256"] == meta["ifc_sha256"] and m1["ifc_size"] == meta["ifc_size"]
    assert m1["ifc_project_globalid"] == meta["ifc_project_globalid"]
    assert m1["program_version"] == GP.VERSAO_PROGRAMA
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", m1["date"])
    assert not ({"provisorio", "autosave", "origem_ifc_sha256"} & set(m1))

    GP.gravar_somente_obim(casa, Lateral({"notas": {"n1": {"texto": "v2"}}}), "lado-outro", ifc_meta=meta, revisao=3)
    lido2 = obim_zip.ler(casa.with_suffix(".obim"))
    assert lido2.manifesto["SideId"] == "lado-fixo-abc" and lido2.manifesto["Revision"] == 3
    assert lido2.lateral.obter("notas", "n1") == {"texto": "v2"}


@pytest.mark.parametrize(
    "caso,ajuste",
    [
        ("globalid_vazio", lambda c, m: (c, {**m, "ifc_project_globalid": ""}, {}, Lateral())),
        ("globalid_espacos", lambda c, m: (c, {**m, "ifc_project_globalid": "   "}, {}, Lateral())),
        ("globalid_none", lambda c, m: (c, {**m, "ifc_project_globalid": None}, {}, Lateral())),
        ("caminho_obim", lambda c, m: (c.with_suffix(".obim"), m, {}, Lateral())),
        ("autosave_sem_origem", lambda c, m: (c, m, {"autosave": True, "origem_ifc_sha256": None}, Lateral())),
        ("autosave_origem_vazia", lambda c, m: (c, m, {"autosave": True, "origem_ifc_sha256": ""}, Lateral())),
        ("lateral_invalido", lambda c, m: (c, m, {}, Lateral({"views": {"v1": {"view_guid": ""}}}))),
    ],
)
def test_03_recusa_parametros_invalidos_sem_tocar_disco(tmp_path, caso, ajuste):
    casa, meta = _criar_ifc(tmp_path / caso)
    alvo, meta_uso, kwargs, lat = ajuste(casa, meta)
    with pytest.raises(ValueError):
        GP.gravar_somente_obim(alvo, lat, "lado-err", ifc_meta=meta_uso, **kwargs)
    assert {p.name for p in casa.parent.iterdir()} == {"Casa.ifc"}


def test_04_bak_uma_geracao_do_obim(tmp_path):
    casa, meta = _criar_ifc(tmp_path / "proj")
    obim, bak = casa.with_suffix(".obim"), casa.with_name("Casa.obim.bak")

    g1 = GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 1}}}), "lado-bak", ifc_meta=meta)
    assert g1.bak is None and not bak.exists()
    b1 = obim.read_bytes()

    g2 = GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 2}}}), "lado-bak", ifc_meta=meta)
    assert g2.bak == bak and bak.read_bytes() == b1
    b2 = obim.read_bytes()
    assert b2 != b1

    g3 = GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 3}}}), "lado-bak", ifc_meta=meta)
    assert g3.bak == bak and bak.read_bytes() == b2
    assert {p.name for p in casa.parent.iterdir()} == {"Casa.ifc", "Casa.obim", "Casa.obim.bak"}


def test_05_extras_zip_preservados_byte_a_byte_e_versao_futura_recusada(tmp_path):
    casa, meta = _criar_ifc(tmp_path / "proj")
    obim = casa.with_suffix(".obim")
    ex1, ex2, ex3 = b"texto\x00binario\xff\n", bytes(range(256)), b"\xde\xad\xbe\xef"

    GP.gravar_somente_obim(
        casa, Lateral({"notas": {"n": {"v": 1}}}), "lado-ex", ifc_meta=meta,
        extras={"anexos/nota.txt": ex1, "bin/prev.dat": ex2},
    )
    GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 2}}}), "lado-ex", ifc_meta=meta)
    assert obim_zip.ler(obim).extras == {"anexos/nota.txt": ex1, "bin/prev.dat": ex2}

    GP.gravar_somente_obim(
        casa, Lateral({"notas": {"n": {"v": 3}}}), "lado-ex", ifc_meta=meta,
        extras={"anexos/extra2.bin": ex3},
    )
    lido2 = obim_zip.ler(obim)
    assert lido2.extras == {"anexos/nota.txt": ex1, "bin/prev.dat": ex2, "anexos/extra2.bin": ex3}

    man_futuro = {**lido2.manifesto, "format_version": "1.0.0"}
    with zipfile.ZipFile(obim, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(man_futuro).encode("utf-8"))
    bytes_futuro = obim.read_bytes()
    with pytest.raises(ValueError):
        GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 4}}}), "lado-ex", ifc_meta=meta)
    assert obim.read_bytes() == bytes_futuro


def test_06_ao_concluir_depois_da_troca_e_nao_chamado_em_falha(tmp_path, monkeypatch):
    casa, meta = _criar_ifc(tmp_path / "proj")
    obim = casa.with_suffix(".obim")
    GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 1}}}), "lado-cb", ifc_meta=meta)
    bytes_v1, eventos, chamadas_erro = obim.read_bytes(), [], []

    def ao_concluir(seq_val):
        assert seq_val == 7 and not obim.with_name("Casa.obim.tmp").exists()
        eventos.append((seq_val, obim_zip.ler(obim).lateral.obter("notas", "n")))

    GP.gravar_somente_obim(
        casa, Lateral({"notas": {"n": {"v": 2}}}), "lado-cb", ifc_meta=meta, ao_concluir=ao_concluir, seq=7
    )
    assert eventos == [(7, {"v": 2})]

    monkeypatch.setenv("OBIM_S05_FALHA_EM", "conferir")
    with pytest.raises(GA.FalhaGravacao):
        GP.gravar_somente_obim(
            casa, Lateral({"notas": {"n": {"v": 3}}}), "lado-cb", ifc_meta=meta,
            ao_concluir=chamadas_erro.append, seq=8,
        )
    assert chamadas_erro == []
    assert obim_zip.ler(obim).lateral.obter("notas", "n") == {"v": 2}
    assert obim.with_name("Casa.obim.bak").read_bytes() == bytes_v1
    assert not obim.with_name("Casa.obim.tmp").exists()


def test_07_autosave_true_somente_obim_sem_ifc_nem_gravacao_json(tmp_path):
    casa, meta = _criar_ifc(tmp_path / "proj")
    bytes_ifc, mtime_ifc = casa.read_bytes(), casa.stat().st_mtime_ns
    pasta_auto = tmp_path / "rec" / "projetos" / "chave-1" / "autosave"
    pasta_auto.mkdir(parents=True)

    with proibir_escrita_em(casa) as violacoes:
        gravado = GP.gravar_somente_obim(
            pasta_auto / "Casa.ifc", Lateral({"notas": {"a1": {"texto": "auto"}}}), "lado-auto",
            ifc_meta=meta, autosave=True, origem_ifc_sha256=meta["ifc_sha256"],
        )

    assert violacoes == []
    auto_obim = pasta_auto / "Casa.obim"
    assert gravado.caminho == auto_obim and {p.name for p in pasta_auto.iterdir()} == {"Casa.obim"}
    lido = obim_zip.ler(auto_obim)
    assert lido.manifesto["autosave"] is True and lido.manifesto["origem_ifc_sha256"] == meta["ifc_sha256"]
    assert lido.manifesto["ifc_name"] == "Casa.ifc" and lido.lateral.obter("notas", "a1") == {"texto": "auto"}
    assert casa.read_bytes() == bytes_ifc and casa.stat().st_mtime_ns == mtime_ifc
    assert not casa.with_suffix(".obim").exists()


_FILHO_QUEDA = """import json, os, sys
from pathlib import Path
cfg = json.loads(sys.argv[1]); sys.path.insert(0, cfg["app"])
from openbim_app import gravacao_par as GP
from openbim_app.lateral import Lateral
os.environ["OBIM_S05_MORRER_EM"] = cfg["etapa"]
GP.gravar_somente_obim(Path(cfg["casa"]), Lateral({"notas": {"n": {"versao": 2, "p": "novo" * 20}}}),
                       "lado-queda", ifc_meta=cfg["meta"], revisao=2)
"""


@pytest.mark.parametrize("etapa", GA.ETAPAS)
def test_08_morte_de_processo_em_todas_etapas_de_gravacao_atomica(tmp_path, etapa):
    casa, meta = _criar_ifc(tmp_path / f"queda_{etapa}")
    obim = casa.with_suffix(".obim")
    GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"versao": 1}}}), "lado-queda", ifc_meta=meta, revisao=1)
    bytes_ifc, mtime_ifc = casa.read_bytes(), casa.stat().st_mtime_ns

    cfg = {"app": str(RAIZ / "app"), "casa": str(casa), "meta": meta, "etapa": etapa}
    env = {k: v for k, v in os.environ.items() if k not in ("OBIM_S05_FALHA_EM", "OBIM_S05_MORRER_EM")}
    res = subprocess.run([sys.executable, "-c", _FILHO_QUEDA, json.dumps(cfg)],
                         capture_output=True, text=True, timeout=60, env=env)
    assert res.returncode == 86, f"etapa={etapa} rc={res.returncode} stderr={res.stderr[-1500:]}"

    lido = obim_zip.ler(obim)
    assert lido.lateral.obter("notas", "n")["versao"] == (2 if etapa == "fsync_pasta" else 1)
    assert casa.read_bytes() == bytes_ifc and casa.stat().st_mtime_ns == mtime_ifc

    GA.limpar_temporarios(obim)
    assert {p.name for p in casa.parent.iterdir()} - {"Casa.ifc", "Casa.obim", "Casa.obim.bak"} == set()


def test_09_pasta_somente_leitura_e_disco_cheio_preservam_obim_antigo(tmp_path, monkeypatch):
    casa, meta = _criar_ifc(tmp_path / "erros")
    obim = casa.with_suffix(".obim")
    GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 1}}}), "lado-err", ifc_meta=meta)
    bytes_antigo = obim.read_bytes()

    with monkeypatch.context() as mp:
        mp.setattr(obim_zip, "escrever", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOSPC, "cheio")))
        with pytest.raises(GA.FalhaGravacao) as exc:
            GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 2}}}), "lado-err", ifc_meta=meta)
    assert exc.value.motivo == "disco_cheio" and "Casa.obim" in str(exc.value)
    assert obim.read_bytes() == bytes_antigo and not obim.with_name("Casa.obim.tmp").exists()

    # guarda: no Windows (e como root) o chmod nao impede gravar; simula a recusa do SO
    eh_root = sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0)
    if eh_root:
        with monkeypatch.context() as mp:
            mp.setattr(obim_zip, "escrever", lambda *a, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "ro")))
            with pytest.raises(GA.FalhaGravacao) as exc_ro:
                GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 3}}}), "lado-err", ifc_meta=meta)
    else:
        os.chmod(casa.parent, 0o555)
        try:
            with pytest.raises(GA.FalhaGravacao) as exc_ro:
                GP.gravar_somente_obim(casa, Lateral({"notas": {"n": {"v": 3}}}), "lado-err", ifc_meta=meta)
        finally:
            os.chmod(casa.parent, 0o755)
    assert exc_ro.value.motivo in ("sem_permissao", "arquivo_em_uso") and "Casa.obim" in str(exc_ro.value)
    assert obim.read_bytes() == bytes_antigo and obim_zip.ler(obim).lateral.obter("notas", "n") == {"v": 1}
