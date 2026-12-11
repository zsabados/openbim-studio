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


def test_05_recuperacao_com_ifc_trocado_na_queda_usa_escolher_divergencia(tmp_path):
    # Spec §3 e §4: IFC trocado na queda oferece via escolher_divergencia ("usar_obim" / "abrir_sem_obim"); None mantem legado sem perguntar.
    base = tmp_path / "rec"
    gid_proj = ifcopenshell.guid.new()
    guid_a, guid_b = ifcopenshell.guid.new(), ifcopenshell.guid.new()
    elem_b = f"elem_{EP.codificar_guid_id(guid_b)}"

    def preparar_queda(subpasta: str) -> tuple[Path, Path]:
        pasta = tmp_path / subpasta
        casa, _ = _criar_ifc(pasta, globalid=gid_proj, paredes=((guid_a, "PA"), (guid_b, "PB")))
        chave = D.chave_local(casa, gid_proj)
        with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
            with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
                t.lado.criar("pastas", "p1", {"nome": "P1", "ordem": 0, "ifc_guids": [guid_a, guid_b]})
            with pr.sessao.escrever() as esc, pr.historico.transacao(esc, desfazivel=False) as t:  # vista em passo proprio (F2-S01 §4.1)
                t.lado.criar("visibilidade", elem_b, {"guid": guid_b})
            assert pr.autosave.salvar_somente_obim() is True
            _tx_nota(pr, "n_extra", "apos_auto")
        # Substitui Casa.ifc por versao v2 sem guid_b (mesmo IfcProject.GlobalId)
        _criar_ifc(pasta, globalid=gid_proj, paredes=((guid_a, "PA_editada"),))
        return casa, D.pasta_projeto(chave, pasta_base=base)

    # Caso A: escolher_divergencia -> "usar_obim" recupera no IFC novo preservando GUID fora do modelo
    casa_a, _ = preparar_queda("obra_aceita")
    bytes_ifc_a = casa_a.read_bytes()
    perg_a, esc_a = [], []
    with _abrir_fechando(
        casa_a,
        perguntar=lambda m: (perg_a.append(m), True)[1],
        pasta_base=base,
        escolher_divergencia=lambda res: (esc_a.append(res), "usar_obim")[1],
    ) as pr_a:
        assert perg_a == [], f"oferta de IFC trocado deve ir por escolher_divergencia, nao perguntar: {perg_a!r}"
        assert len(esc_a) == 1 and esc_a[0].caso == "D2"
        assert pr_a.recuperado is True
        assert pr_a.lateral.obter("pastas", "p1")["ifc_guids"] == [guid_a, guid_b]
        assert pr_a.lateral.obter("visibilidade", elem_b) == {"guid": guid_b}
        assert pr_a.lateral.obter("notas", "n_extra") == {"texto": "apos_auto"}
        assert not casa_a.with_suffix(".obim").exists()
        assert casa_a.read_bytes() == bytes_ifc_a

    # Caso B: escolher_divergencia -> "abrir_sem_obim" preserva descartados e avisa o caminho
    casa_b, pasta_proj_b = preparar_queda("obra_recusa")
    perg_b, esc_b = [], []
    with _abrir_fechando(
        casa_b,
        perguntar=lambda m: (perg_b.append(m), True)[1],
        pasta_base=base,
        escolher_divergencia=lambda res: (esc_b.append(res), "abrir_sem_obim")[1],
    ) as pr_b:
        assert perg_b == []
        assert len(esc_b) == 1 and esc_b[0].caso == "D2"
        assert pr_b.recuperado is False
        assert pr_b.lateral.canonico() == b"{}"
        descartados_auto = list(pasta_proj_b.glob("autosave-descartado*"))
        descartados_diario = list((pasta_proj_b / "diario").glob("diario-descartado*.obimlog"))
        assert descartados_auto and descartados_diario
        avisos_txt = "\n".join(pr_b.avisos)
        assert any(str(p) in avisos_txt for p in descartados_auto + descartados_diario + [pasta_proj_b]), (
            f"aviso deve indicar o caminho preservado; avisos={pr_b.avisos!r}"
        )

    # Caso C: escolher_divergencia=None mantem comportamento legado (T09c): nao pergunta, nao aplica, preserva descartados
    casa_c, pasta_proj_c = preparar_queda("obra_legado")
    perg_c = []
    with _abrir_fechando(casa_c, perguntar=lambda m: (perg_c.append(m), True)[1], pasta_base=base) as pr_c:
        assert perg_c == [], f"com escolher_divergencia=None nao deve perguntar; obteve {perg_c!r}"
        assert pr_c.recuperado is False
        assert pr_c.lateral.canonico() == b"{}"
        assert pr_c.avisos
        assert list(pasta_proj_c.glob("autosave-descartado*"))
        assert list((pasta_proj_c / "diario").glob("diario-descartado*.obimlog"))


def test_05b_so_diario_pendente_sem_autosave_com_ifc_trocado(tmp_path):
    # Spec §3 (Medio 1): apenas diario pendente (sem autosave) com IFC trocado tambem chama escolher_divergencia; None mantem legado.
    base = tmp_path / "rec"
    gid_proj = ifcopenshell.guid.new()

    def preparar_so_diario(subpasta: str) -> tuple[Path, Path]:
        pasta = tmp_path / subpasta
        casa, _ = _criar_ifc(pasta, globalid=gid_proj, paredes=((ifcopenshell.guid.new(), "P1"),))
        chave = D.chave_local(casa, gid_proj)
        with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
            _tx_nota(pr, "n1", "so_diario")
        pasta_proj = D.pasta_projeto(chave, pasta_base=base)
        assert not (pasta_proj / "autosave").exists()
        _criar_ifc(pasta, globalid=gid_proj, paredes=((ifcopenshell.guid.new(), "P2_nova"),))
        return casa, pasta_proj

    # Aceita recuperar via escolher_divergencia
    casa_ok, _ = preparar_so_diario("diario_aceita")
    esc_ok, perg_ok = [], []
    with _abrir_fechando(
        casa_ok,
        perguntar=lambda m: (perg_ok.append(m), True)[1],
        pasta_base=base,
        escolher_divergencia=lambda res: (esc_ok.append(res), "usar_obim")[1],
    ) as pr_ok:
        assert perg_ok == []
        assert len(esc_ok) == 1 and esc_ok[0].caso == "D2"
        assert pr_ok.recuperado is True
        assert pr_ok.lateral.obter("notas", "n1") == {"texto": "so_diario"}

    # Recusa via escolher_divergencia -> preserva diario-descartado* e avisa
    casa_nao, pasta_nao = preparar_so_diario("diario_recusa")
    esc_nao = []
    with _abrir_fechando(
        casa_nao,
        perguntar=lambda _: True,
        pasta_base=base,
        escolher_divergencia=lambda res: (esc_nao.append(res), "abrir_sem_obim")[1],
    ) as pr_nao:
        assert len(esc_nao) == 1 and esc_nao[0].caso == "D2"
        assert pr_nao.recuperado is False
        assert pr_nao.lateral.canonico() == b"{}"
        assert list((pasta_nao / "diario").glob("diario-descartado*.obimlog"))
        assert pr_nao.avisos

    # escolher_divergencia=None -> legado sem perguntar
    casa_leg, pasta_leg = preparar_so_diario("diario_legado")
    perg_leg = []
    with _abrir_fechando(casa_leg, perguntar=lambda m: (perg_leg.append(m), True)[1], pasta_base=base) as pr_leg:
        assert perg_leg == []
        assert pr_leg.recuperado is False
        assert pr_leg.lateral.canonico() == b"{}"
        assert list((pasta_leg / "diario").glob("diario-descartado*.obimlog"))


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
