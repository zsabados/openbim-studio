# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C3 parte B: IFC trocado na queda (com autosave e so diario
pendente) via escolher_divergencia, ErroCaminho com edicao real e D2 em sessao.

Contratos esperados pela spec F1-S08 v3 (secoes 3, 4 e 6):
1. `openbim_app.autosave.abrir_projeto(..., escolher_divergencia=None)`:
   - Recuperacao com IFC trocado durante a queda (tanto com autosave quanto
     com apenas diario pendente, sem autosave): a oferta/recusa vai pelo
     callback `escolher_divergencia(res)` (NAO por `perguntar`), recebendo
     objeto com `caso == "D2"` e dados do IFC registrado.
     - `"usar_obim"`: aplica o estado recuperado do Lateral sobre o IFC novo
       preservando GUIDs fora do modelo (`recuperado=True`, sem gravar disco).
     - `"abrir_sem_obim"`: recusa, preserva arquivos em `autosave-descartado*`
       / `diario-descartado*` e inclui aviso em `pr.avisos` com o caminho.
     - `escolher_divergencia=None`: mantem o comportamento legado dos oraculos
       T09c — NAO chama `perguntar`, nao aplica nada, preserva descartados e
       registra aviso.
2. `ErroCaminho` ao resolver `pasta_recuperacao()` (ex.: `config.json` invalido
   com `pasta_base=None`) NAO bloqueia `abrir_projeto` (nem normal nem
   `somente_leitura=True`): abre com `diario=None`, `autosave=None`, aviso em
   `pr.avisos`, e permite transacoes normais sem levantar erro nem gravar na
   pasta do usuario.
3. `openbim_app.autosave.IfcAlteradoNaSessao(Exception)`: levantada por
   `Autosave.gravar_normal_somente_obim()` quando `Casa.ifc` mudou no disco
   durante a sessao (`(size, mtime_ns)` alterou e SHA-256 difere de
   `origem_ifc_sha256`), impedindo sobrescrita silenciosa de `Casa.obim`.
"""
from __future__ import annotations

import hashlib
import os
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A
from openbim_app import diario as D
from openbim_app import estado_projeto as EP
from openbim_app import obim_zip


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _criar_ifc(
    pasta: Path,
    nome: str = "Casa.ifc",
    globalid: str | None = None,
    *,
    paredes: tuple[tuple[str, str], ...] = (),
) -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    gid = globalid or ifcopenshell.guid.new()
    ifc.create_entity("IfcProject", GlobalId=gid, Name="Casa")
    for p_gid, p_nome in paredes:
        ifc.create_entity("IfcWall", GlobalId=p_gid, Name=p_nome)
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    return destino, {
        "ifc_name": nome,
        "ifc_sha256": _sha(bruto),
        "ifc_size": len(bruto),
        "ifc_project_globalid": gid,
    }


@contextmanager
def _abrir_fechando(*args, **kwargs):
    pr = A.abrir_projeto(*args, **kwargs)
    try:
        yield pr
    finally:
        pr.autosave and pr.autosave.parar()
        pr.diario and pr.diario.fechar()
        pr.historico.encerrar()
        getattr(pr, "trava", None) and pr.trava.soltar()


def _tx_nota(pr, chave: str, texto: str) -> None:
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        t.lado.criar("notas", chave, {"texto": texto})


def test_06_erro_caminho_config_invalido_nao_bloqueia_abrir(tmp_path, monkeypatch):
    # Spec §3 (Medio 4): ErroCaminho por config.json invalido nao bloqueia abrir_projeto, permite edicao e nao grava na pasta real do usuario.
    home_fake = tmp_path / "home_fake"
    home_fake.mkdir()
    monkeypatch.setenv("HOME", str(home_fake))
    monkeypatch.setenv("USERPROFILE", str(home_fake))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home_fake / "xdg_cfg"))
    monkeypatch.setenv("APPDATA", str(home_fake / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(home_fake / "localappdata"))

    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text("{json-invalido", encoding="utf-8")
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(cfg_dir))
    monkeypatch.delenv("OBIM_PASTA_RECUPERACAO", raising=False)
    monkeypatch.delenv("OBIM_PASTA_LOCAL", raising=False)

    casa, _ = _criar_ifc(tmp_path / "obra")
    with _abrir_fechando(casa, perguntar=lambda _: False) as pr:
        assert pr.arquivo is not None
        assert pr.diario is None and pr.autosave is None
        assert pr.avisos, "deve registrar aviso ao seguir sem autosave local por ErroCaminho"
        # Edicao real (transacao) nao pode quebrar quando autosave/diario sao None
        _tx_nota(pr, "n1", "editado_sem_autosave")
        assert pr.lateral.obter("notas", "n1") == {"texto": "editado_sem_autosave"}
        assert pr.historico.pode_desfazer is True
    assert list(home_fake.iterdir()) == [], "nao deve recuar e gravar na pasta do usuario"

    with _abrir_fechando(casa, perguntar=lambda _: False, somente_leitura=True) as pr_ro:
        assert pr_ro.somente_leitura is True
        assert pr_ro.diario is None and pr_ro.autosave is None


def test_11_d2_em_sessao_detecta_ifc_alterado_antes_de_sobrescrever(tmp_path):
    # Spec §4: no Ctrl+S, mudanca de (size, mtime_ns) + SHA diferente no IFC interrompe gravacao silenciosa (D2 em sessao).
    # Nota (Medio 8): o fluxo pos-IfcAlteradoNaSessao (reabrir/gravar via D2 apos o erro) fica no C6b-or.
    base = tmp_path / "rec"
    gid_proj = ifcopenshell.guid.new()
    pasta = tmp_path / "obra_sessao"
    casa, meta_v1 = _criar_ifc(pasta, globalid=gid_proj, paredes=((ifcopenshell.guid.new(), "P1"),))
    obim = casa.with_suffix(".obim")

    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n1", "inicial")
        pr.autosave.gravar_normal_somente_obim()

        st = casa.stat()
        os.utime(casa, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        _tx_nota(pr, "n2", "mesmo_sha")
        pr.autosave.gravar_normal_somente_obim()
        bytes_obim_ok = obim.read_bytes()

        _criar_ifc(pasta, globalid=gid_proj, paredes=((ifcopenshell.guid.new(), "P_externa"),))
        _tx_nota(pr, "n3", "nao_sobrescrever")

        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal_somente_obim()

        assert obim.read_bytes() == bytes_obim_ok
        assert obim_zip.ler(obim).manifesto["ifc_sha256"] == meta_v1["ifc_sha256"]
