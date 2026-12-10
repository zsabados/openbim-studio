# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C5 parte C: complemento de Visibilidade (apagar/Camadas) e `*` na recuperacao.

Contrato exigido para F1-S08-C5 (spec secoes 1, 2, 3 e 6):
1. `ControladorVisibilidade` vinculado ao `Lateral`/`Historico`:
   - Acoes que limpam estado ("Mostrar elemento", "Mostrar tudo", transparencia "100% (opaco)")
     removem as respectivas entradas (`elem_*`, `cat_*`, `transp_*`) do `Lateral` via `Historico`,
     sem nunca remover entradas de GUIDs fora do modelo.
   - Acoes via `ctrl.popover()` (Camadas, sinal `mudou`) gravam deltas granulares no `Lateral`
     e no diario como as acoes do menu de contexto.
2. `Autosave.modificado` (`*`):
   - Apos responder "Sim" na recuperacao (`pr.recuperado is True`), `pr.autosave.modificado`
     deve ser `True`, inclusive quando a recuperacao vem somente do autosave (diario na base
     sem registros extras), voltando para `False` apos `gravar_normal_somente_obim()`.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from openbim_app import autosave as A, diario as D, estado_projeto as ep
from openbim_app.lateral import Lateral
from openbim_app.sessao_modelo import SessaoModelo
from openbim_app.transacao import Historico
from openbim_app.visibilidade_controle import ControladorVisibilidade

GUID_A = "ab$cdefghijklmnopqr$st"
GUID_B = "0123456789ABCDEFGH$JKL"


def _criar_ifc(pasta: Path, nome: str = "Casa.ifc") -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid = ifcopenshell.file(schema="IFC4"), ifcopenshell.guid.new()
    ifc.create_entity("IfcProject", GlobalId=gid, Name="Casa")
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    meta = {
        "ifc_name": nome,
        "ifc_sha256": hashlib.sha256(bruto).hexdigest(),
        "ifc_size": len(bruto),
        "ifc_project_globalid": gid,
    }
    return destino, meta


def _fechar_projeto(pr) -> None:
    if pr.autosave is not None:
        pr.autosave.parar()
    if pr.diario is not None:
        pr.diario.fechar()
    pr.historico.encerrar()
    if pr.trava is not None:
        pr.trava.soltar()


def test_12_modificado_true_apos_recuperacao_inclusive_somente_autosave(tmp_path):
    # Spec §3: responder "Sim" na recuperacao marca `*` (`modificado is True`), mesmo recuperando so do autosave.
    casa, _ = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"

    # Sessao 1: grava pasta no diario, faz autosave (zera diario na base) e fecha sem Ctrl+S
    pr1 = A.abrir_projeto(casa, perguntar=lambda _: False, pasta_base=base)
    try:
        with pr1.sessao.escrever() as esc, pr1.historico.transacao(esc) as t:
            t.lado.criar("pastas", "p1", {"nome": "Estrutura", "ordem": 0, "ifc_guids": [GUID_A]})
        assert pr1.autosave.salvar_somente_obim() is True
    finally:
        _fechar_projeto(pr1)

    # Sessao 2: recupera somente do autosave (diario so tem registro base) -> modificado deve ser True
    pr2 = A.abrir_projeto(casa, perguntar=lambda _: True, pasta_base=base)
    try:
        assert pr2.recuperado is True
        assert pr2.lateral.obter("pastas", "p1") == {"nome": "Estrutura", "ordem": 0, "ifc_guids": [GUID_A]}
        assert pr2.autosave.modificado is True

        pr2.autosave.gravar_normal_somente_obim()
        assert pr2.autosave.modificado is False

        # Nova edicao sem autosave e sem Ctrl+S (so diario pendente)
        with pr2.sessao.escrever() as esc, pr2.historico.transacao(esc) as t:
            t.lado.criar("pastas", "p2", {"nome": "Arquitetura", "ordem": 1, "ifc_guids": [GUID_B]})
    finally:
        _fechar_projeto(pr2)

    # Sessao 3: recupera do diario pendente -> modificado tambem deve ser True ate Ctrl+S
    pr3 = A.abrir_projeto(casa, perguntar=lambda _: True, pasta_base=base)
    try:
        assert pr3.recuperado is True
        assert pr3.lateral.obter("pastas", "p2") is not None
        assert pr3.autosave.modificado is True

        pr3.autosave.gravar_normal_somente_obim()
        assert pr3.autosave.modificado is False
    finally:
        _fechar_projeto(pr3)
