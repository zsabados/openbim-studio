# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aceite F1-S08-C7 parte C: 14 cenarios criticos obrigatorios (spec secao 8 item 3)."""
from __future__ import annotations

import errno, hashlib, json, os, re, shutil, threading, time, zipfile
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from openbim_app import (
    autosave as A, diario as D, divergencia as DIV, estado_projeto as ep,
    gravacao_atomica as GA, gravacao_par as GP, obim_zip, pastas_projeto,
)
from openbim_app.lateral import Lateral
from openbim_app.main_window import MainWindow


@contextmanager
def _aberto(casa: Path, *, perguntar=lambda _m: False, **kw):
    pr = A.abrir_projeto(casa, perguntar=perguntar, **kw)
    try:
        yield pr
    finally:
        if pr.autosave is not None:
            pr.autosave.parar()
        if pr.diario is not None:
            pr.diario.fechar()
        if pr.trava is not None:
            pr.trava.soltar()
        pr.historico.encerrar()


def _anotar_nota(pr: A.Projeto, ident: str, val: int) -> None:
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        t.lado.criar("notas", ident, {"v": val})


def _criar_ifc(pasta: Path, nome: str = "Casa.ifc", *, gid_proj: str | None = None,
               paredes: list[tuple[str, str]] | None = None) -> tuple[Path, str]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    gid = ifcopenshell.guid.new() if gid_proj is None else gid_proj
    proj = ifc.create_entity("IfcProject", GlobalId=gid, Name=Path(nome).stem)
    if paredes:
        site = ifc.create_entity("IfcSite", GlobalId=ifcopenshell.guid.new(), Name="S")
        bldg = ifc.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid.new(), Name="B")
        st = ifc.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="T")
        for p, f in ((proj, site), (site, bldg), (bldg, st)):
            ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=p, RelatedObjects=[f])
        walls = [ifc.create_entity("IfcWall", GlobalId=g, Name=n) for g, n in paredes]
        ifc.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                          RelatingStructure=st, RelatedElements=walls)
    dest = pasta / nome
    ifc.write(str(dest))
    return dest, gid


def test_01_ctrl_s_concorrente_com_autosave(tmp_path):
    casa, _ = _criar_ifc(tmp_path / "obra")
    ifc_bytes = casa.read_bytes()
    erros: list[BaseException] = []
    with _aberto(casa, pasta_base=tmp_path / "rec") as pr:
        def _loop_auto():
            try:
                for _ in range(12):
                    pr.autosave.salvar_somente_obim()
                    time.sleep(0.005)
            except BaseException as e:
                erros.append(e)
        th = threading.Thread(target=_loop_auto)
        th.start()
        for i in range(12):
            _anotar_nota(pr, f"n{i}", i)
            pr.autosave.gravar_normal_somente_obim()
        th.join(timeout=15)
        assert not th.is_alive() and erros == [] and casa.read_bytes() == ifc_bytes
        assert len(obim_zip.ler(casa.with_suffix(".obim")).lateral.ids("notas")) == 12


def test_02_ifc_alterado_em_sessao_e_recuperacao_com_ifc_alterado(tmp_path):
    casa, _ = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    with _aberto(casa, pasta_base=base) as pr:
        _anotar_nota(pr, "n1", 1)
        pr.autosave.gravar_normal_somente_obim()
        _anotar_nota(pr, "n2", 2)
        arq = ifcopenshell.open(str(casa))
        arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="ParedeExterna")
        arq.write(str(casa))
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal_somente_obim()

    escolhas: list[str] = []
    with _aberto(casa, perguntar=lambda _m: True, pasta_base=base,
                 escolher_divergencia=lambda res: (escolhas.append(res.caso), "usar_obim")[1]) as pr2:
        assert escolhas == ["D2"] and pr2.recuperado is True
        assert pr2.lateral.obter("notas", "n1") == {"v": 1} and pr2.lateral.obter("notas", "n2") == {"v": 2}
