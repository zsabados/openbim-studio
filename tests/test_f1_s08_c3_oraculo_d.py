# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C3 parte D (bugs e mutantes da revisao):
B1. D2 "abrir_sem_obim" + edicao + fechar sem salvar ou queda (os._exit)
    deve perguntar "Recuperar o trabalho de HH:MM?" na reabertura e restaurar
    o trabalho sem sobrescrever o disco.
B2. "Nao" na recuperacao seguido de escolha D2 invalida ou callback que
    levanta erro nao pode mover autosave para autosave-descartado* nem perder
    a recuperacao na reabertura seguinte; escolha invalida levanta ValueError
    e nao abre como "usar_obim" (mutante M11).
M1. IFC trocado (conteudo, tamanho e mtime_ns) enquanto a pergunta
    "Recuperar?" esta aberta deve ser detectado no Ctrl+S
    (gravar_normal_somente_obim), levantando IfcAlteradoNaSessao sem gravar.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A
from openbim_app import diario as D
from openbim_app import gravacao_par as GP
from openbim_app import obim_zip
from openbim_app.lateral import Lateral
from test_f1_s08_c3_oraculo_a import (
    RAIZ,
    _RE_PERGUNTA_REC,
    _abrir_fechando,
    _criar_ifc,
    _tx_nota,
)

_FILHO_QUEDA_SEM_OBIM = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from openbim_app import autosave as A

casa, base = Path(sys.argv[2]), Path(sys.argv[3])
pr = A.abrir_projeto(
    casa,
    perguntar=lambda _: False,
    divergencia=True,
    pasta_base=base,
    escolher_divergencia=lambda _: "abrir_sem_obim",
)
with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
    t.lado.criar("notas", "queda", {"texto": "antes_do_exit"})
os._exit(87)
"""


def _preparar_d2(pasta: Path, gid_proj: str | None = None) -> tuple[Path, Path, str, bytes, bytes]:
    gid = gid_proj or ifcopenshell.guid.new()
    casa, meta_v1 = _criar_ifc(pasta, globalid=gid, paredes=((ifcopenshell.guid.new(), "P1"),))
    GP.gravar_somente_obim(
        casa, Lateral({"notas": {"antiga": {"texto": "do_obim_v1"}}}), "lado-v1", ifc_meta=meta_v1
    )
    obim = casa.with_suffix(".obim")
    bytes_obim_v1 = obim.read_bytes()
    _criar_ifc(pasta, globalid=gid, paredes=((ifcopenshell.guid.new(), "P2_nova"),))
    return casa, obim, gid, bytes_obim_v1, casa.read_bytes()


def test_b1_abrir_sem_obim_fechar_sem_salvar_ou_queda_recupera(tmp_path):
    # B1: base do diario vazia com mesmo IFC deve oferecer recuperacao em vez de descartar.
    base = tmp_path / "rec"

    # Subcaso A: fechar sem salvar
    casa_a, obim_a, gid_a, bytes_obim_a, bytes_ifc_a = _preparar_d2(tmp_path / "b1_fechar")
    pasta_proj_a = D.pasta_projeto(D.chave_local(casa_a, gid_a), pasta_base=base)
    with _abrir_fechando(
        casa_a,
        perguntar=lambda _: False,
        divergencia=True,
        pasta_base=base,
        escolher_divergencia=lambda _: "abrir_sem_obim",
    ) as pr1:
        assert pr1.divergencia.caso == "D2" and pr1.lateral.canonico() == b"{}"
        _tx_nota(pr1, "nova", "trabalho_sem_obim")

    perg_a = []
    with _abrir_fechando(
        casa_a,
        perguntar=lambda m: (perg_a.append(m), True)[1],
        divergencia=True,
        pasta_base=base,
        escolher_divergencia=lambda _: "abrir_sem_obim",
    ) as pr2:
        assert len(perg_a) == 1 and _RE_PERGUNTA_REC.match(perg_a[0]), f"esperava pergunta de recuperacao, obteve {perg_a!r}"
        assert pr2.recuperado is True
        assert pr2.lateral.obter("notas", "nova") == {"texto": "trabalho_sem_obim"}
        assert "antiga" not in pr2.lateral.ids("notas")
        assert not any("descartado" in av.lower() for av in pr2.avisos), f"aviso indevido: {pr2.avisos!r}"
        assert not list((pasta_proj_a / "diario").glob("diario-descartado*.obimlog"))
    assert obim_a.read_bytes() == bytes_obim_a
    assert casa_a.read_bytes() == bytes_ifc_a

    # Subcaso B: queda brusca (os._exit)
    casa_b, obim_b, gid_b, bytes_obim_b, bytes_ifc_b = _preparar_d2(tmp_path / "b1_queda")
    pasta_proj_b = D.pasta_projeto(D.chave_local(casa_b, gid_b), pasta_base=base)
    proc = subprocess.run(
        [sys.executable, "-c", _FILHO_QUEDA_SEM_OBIM, str(RAIZ / "app"), str(casa_b), str(base)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 87, proc.stderr

    perg_b = []
    with _abrir_fechando(
        casa_b,
        perguntar=lambda m: (perg_b.append(m), True)[1],
        divergencia=True,
        pasta_base=base,
        escolher_divergencia=lambda _: "abrir_sem_obim",
    ) as pr_q:
        assert len(perg_b) == 1 and _RE_PERGUNTA_REC.match(perg_b[0]), f"esperava pergunta apos queda, obteve {perg_b!r}"
        assert pr_q.recuperado is True
        assert pr_q.lateral.obter("notas", "queda") == {"texto": "antes_do_exit"}
        assert "antiga" not in pr_q.lateral.ids("notas")
        assert not list((pasta_proj_b / "diario").glob("diario-descartado*.obimlog"))
    assert obim_b.read_bytes() == bytes_obim_b
    assert casa_b.read_bytes() == bytes_ifc_b


def test_b2_recusar_recuperacao_com_d2_invalido_ou_erro_nao_toca_autosave(tmp_path):
    # B2 + M11: "Nao" na recuperacao + D2 invalido ou erro no callback nao move autosave nem bloqueia recuperacao futura.
    base = tmp_path / "rec"

    def preparar_com_autosave(nome: str) -> tuple[Path, Path]:
        casa, _, gid, _, _ = _preparar_d2(tmp_path / nome)
        pasta_proj = D.pasta_projeto(D.chave_local(casa, gid), pasta_base=base)
        with _abrir_fechando(
            casa,
            perguntar=lambda _: False,
            divergencia=True,
            pasta_base=base,
            escolher_divergencia=lambda _: "usar_obim",
        ) as pr:
            _tx_nota(pr, "n_auto", "no_autosave")
            assert pr.autosave.salvar_somente_obim() is True
            _tx_nota(pr, "n_diario", "no_diario")
        assert (pasta_proj / "autosave" / "Casa.obim").exists()
        return casa, pasta_proj

    # Subcaso A: escolha invalida apos "Nao" levanta ValueError (mata M11) e preserva autosave/diario
    casa_inv, proj_inv = preparar_com_autosave("b2_invalido")
    with pytest.raises(ValueError):
        A.abrir_projeto(
            casa_inv,
            perguntar=lambda _: False,
            divergencia=True,
            pasta_base=base,
            escolher_divergencia=lambda _: "opcao_invalida",
        )
    assert (proj_inv / "autosave" / "Casa.obim").exists(), "autosave nao pode ser movido antes de validar escolha D2"
    assert list(proj_inv.glob("autosave-descartado*")) == []
    assert list((proj_inv / "diario").glob("diario-descartado*.obimlog")) == []

    perg_inv = []
    with _abrir_fechando(
        casa_inv, perguntar=lambda m: (perg_inv.append(m), True)[1], divergencia=True, pasta_base=base
    ) as pr_ok:
        assert len(perg_inv) == 1 and _RE_PERGUNTA_REC.match(perg_inv[0])
        assert pr_ok.recuperado is True
        assert pr_ok.lateral.obter("notas", "n_auto") == {"texto": "no_autosave"}
        assert pr_ok.lateral.obter("notas", "n_diario") == {"texto": "no_diario"}

    # Subcaso B: callback escolher_divergencia levanta erro -> propaga erro sem mover autosave
    casa_err, proj_err = preparar_com_autosave("b2_erro")

    def falhar_callback(_res):
        raise RuntimeError("usuario cancelou dialogo D2")

    with pytest.raises(RuntimeError, match="cancelou"):
        A.abrir_projeto(
            casa_err,
            perguntar=lambda _: False,
            divergencia=True,
            pasta_base=base,
            escolher_divergencia=falhar_callback,
        )
    assert (proj_err / "autosave" / "Casa.obim").exists(), "autosave nao pode ser descartado se callback falhar"
    assert list(proj_err.glob("autosave-descartado*")) == []
    assert list((proj_err / "diario").glob("diario-descartado*.obimlog")) == []

    perg_err = []
    with _abrir_fechando(
        casa_err, perguntar=lambda m: (perg_err.append(m), True)[1], divergencia=True, pasta_base=base
    ) as pr_ok2:
        assert len(perg_err) == 1 and _RE_PERGUNTA_REC.match(perg_err[0])
        assert pr_ok2.recuperado is True
        assert pr_ok2.lateral.obter("notas", "n_auto") == {"texto": "no_autosave"}
        assert pr_ok2.lateral.obter("notas", "n_diario") == {"texto": "no_diario"}

    # Subcaso C (M11): escolha invalida em D2 direto tambem levanta ValueError e nao abre como "usar_obim"
    casa_m11, _, _, _, _ = _preparar_d2(tmp_path / "b2_m11")
    for invalido in ("qualquer_coisa", "", None):
        with pytest.raises(ValueError):
            A.abrir_projeto(
                casa_m11,
                perguntar=lambda _: False,
                divergencia=True,
                pasta_base=base,
                escolher_divergencia=lambda _res, v=invalido: v,
            )


def test_m1_ifc_trocado_durante_pergunta_recuperacao_detectado_no_ctrl_s(tmp_path):
    # M1: size e mtime_ns devem ser lidos junto com o SHA (antes de perguntar), detectando troca durante o dialogo.
    base = tmp_path / "rec"
    gid = ifcopenshell.guid.new()
    pasta = tmp_path / "m1_obra"
    casa, meta_v1 = _criar_ifc(pasta, globalid=gid, paredes=((ifcopenshell.guid.new(), "P1"),))
    obim = casa.with_suffix(".obim")

    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr1:
        _tx_nota(pr1, "n1", "salvo_v1")
        pr1.autosave.gravar_normal_somente_obim()
        _tx_nota(pr1, "n2", "pendente_v1")

    bytes_obim_antes = obim.read_bytes()
    perguntas = []

    def perguntar_trocando_ifc(msg: str) -> bool:
        perguntas.append(msg)
        st_antes = casa.stat()
        _criar_ifc(
            pasta,
            globalid=gid,
            paredes=((ifcopenshell.guid.new(), "P2_trocada"), (ifcopenshell.guid.new(), "P3_extra")),
        )
        st_depois = casa.stat()
        os.utime(casa, ns=(st_depois.st_atime_ns, max(st_depois.st_mtime_ns, st_antes.st_mtime_ns) + 2_000_000_000))
        assert casa.stat().st_size != st_antes.st_size
        return True

    with _abrir_fechando(casa, perguntar=perguntar_trocando_ifc, pasta_base=base) as pr2:
        assert len(perguntas) == 1 and _RE_PERGUNTA_REC.match(perguntas[0])
        assert pr2.recuperado is True
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr2.autosave.gravar_normal_somente_obim()

    assert obim.read_bytes() == bytes_obim_antes
    assert obim_zip.ler(obim).manifesto["ifc_sha256"] == meta_v1["ifc_sha256"]
