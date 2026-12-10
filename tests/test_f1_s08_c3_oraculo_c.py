# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C3 parte C: IfcInvalido/GlobalId e somente_leitura, IFC e SHA
unicos (incluindo Diario.abrir), fluxos D0-D6 + obim_caminho/IFC em outra pasta
e D2 com GUID fora do modelo preservado.

Contratos esperados pela spec F1-S08 v3 (secoes 1, 4 e 6):
1. `openbim_app.divergencia`:
   - `classificar(caminho, obim=None, *, arquivo_ifc=None, ifc_sha256=None)`:
     aceita `arquivo_ifc` e `ifc_sha256` opcionais sem reabrir IFC nem
     recalcular SHA-256; levanta `IfcInvalido` para IFC sem `IfcProject`,
     multiplos `IfcProject` ou `IfcProject` com `GlobalId` vazio/espacos.
   - Suporta `classificar(ifc_outra_pasta, obim=...)` retornando D1, D2 ou D5.
2. `openbim_app.autosave.abrir_projeto`:
   - Levanta `divergencia.IfcInvalido` na abertura normal para IFC sem
     `IfcProject`, multiplos `IfcProject` ou `GlobalId` vazio.
   - Com `somente_leitura=True`, abre o modelo sem diario, sem autosave e sem
     trava mesmo quando o IFC tem `GlobalId` vazio, multiplos `IfcProject` ou D2.
   - Reusa `arquivo_ifc` e `ifc_sha256` em `divergencia`, `autosave` e
     `Diario.abrir` (sem recalcular SHA nem reabrir IFC).
   - Aceita `obim_caminho` para abrir par pelo `.obim` ou com IFC em outra pasta.
"""
from __future__ import annotations

import hashlib
import shutil
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import pytest

from openbim_app import autosave as A
from openbim_app import diario as D
from openbim_app import divergencia as DIV
from openbim_app import estado_projeto as EP
from openbim_app import gravacao_par as GP
from openbim_app import obim_zip
from openbim_app.lateral import Lateral


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _criar_ifc(
    pasta: Path,
    nome: str = "Casa.ifc",
    globalid: str | None = None,
    *,
    paredes: tuple[tuple[str, str], ...] = (),
    pset: tuple[str, int] | None = None,
) -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    gid = globalid if globalid is not None else ifcopenshell.guid.new()
    proj = ifc.create_entity("IfcProject", GlobalId=gid, Name="Casa")
    for p_gid, p_nome in paredes:
        ifc.create_entity("IfcWall", GlobalId=p_gid, Name=p_nome)
    if pset is not None:
        side_id, revisao = pset
        ps = ifcopenshell.api.run("pset.add_pset", ifc, product=proj, name="OBIM_Project")
        ifcopenshell.api.run("pset.edit_pset", ifc, pset=ps, properties={"SideId": side_id, "Revision": revisao})
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    return destino, {
        "ifc_name": nome,
        "ifc_sha256": _sha(bruto),
        "ifc_size": len(bruto),
        "ifc_project_globalid": gid,
    }


def _criar_ifc_sem_project(pasta: Path, nome: str = "SemProj.ifc") -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    ifc.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Solta")
    destino = pasta / nome
    ifc.write(str(destino))
    return destino


def _criar_ifc_multiplos_projects(pasta: Path, nome: str = "DoisProj.ifc") -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    ifc.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="P1")
    ifc.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="P2")
    destino = pasta / nome
    ifc.write(str(destino))
    return destino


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


def test_07_ifc_sem_project_multiplo_globalid_invalido_e_somente_leitura(tmp_path):
    # Spec §1 e §4: abertura normal levanta IfcInvalido; somente_leitura=True abre sem diario/autosave/trava mesmo em IfcInvalido ou D2.
    base = tmp_path / "rec"
    sem_proj = _criar_ifc_sem_project(tmp_path / "sem")
    with pytest.raises(DIV.IfcInvalido) as exc_sem:
        A.abrir_projeto(sem_proj, perguntar=lambda _: False, pasta_base=base)
    assert type(exc_sem.value) is not ValueError
    assert "SemProj.ifc" in str(exc_sem.value)

    multi = _criar_ifc_multiplos_projects(tmp_path / "multi")
    with pytest.raises(DIV.IfcInvalido):
        DIV.classificar(multi)
    with pytest.raises(DIV.IfcInvalido):
        A.abrir_projeto(multi, perguntar=lambda _: False, pasta_base=base)

    gid_vazio, _ = _criar_ifc(tmp_path / "vazio", nome="GidVazio.ifc", globalid="")
    with pytest.raises(DIV.IfcInvalido):
        DIV.classificar(gid_vazio)
    with pytest.raises(DIV.IfcInvalido):
        A.abrir_projeto(gid_vazio, perguntar=lambda _: False, pasta_base=base)

    gid_espacos, _ = _criar_ifc(tmp_path / "espacos", nome="GidEspaco.ifc", globalid="   ")
    with pytest.raises(DIV.IfcInvalido):
        DIV.classificar(gid_espacos)

    # Medio 3: somente_leitura=True abre so o modelo (diario=None, autosave=None, trava=None, Lateral vazio, aviso)
    for caminho_inv in (gid_vazio, multi):
        with _abrir_fechando(caminho_inv, perguntar=lambda _: False, pasta_base=base, somente_leitura=True) as pr_ro:
            assert pr_ro.arquivo is not None
            assert pr_ro.somente_leitura is True
            assert pr_ro.diario is None and pr_ro.autosave is None and pr_ro.trava is None
            assert pr_ro.lateral.canonico() == b"{}"
            assert pr_ro.avisos

    # Medio 3 (D2 em somente_leitura=True): abre sem diario, autosave ou trava
    gid_d2 = ifcopenshell.guid.new()
    casa_d2, meta_v1 = _criar_ifc(tmp_path / "d2_ro", globalid=gid_d2, paredes=((ifcopenshell.guid.new(), "P1"),))
    GP.gravar_somente_obim(casa_d2, Lateral({"notas": {"n1": {"texto": "v1"}}}), "lado-d2", ifc_meta=meta_v1)
    _criar_ifc(tmp_path / "d2_ro", globalid=gid_d2, paredes=((ifcopenshell.guid.new(), "P2"),))
    with _abrir_fechando(casa_d2, perguntar=lambda _: False, divergencia=True, pasta_base=base, somente_leitura=True) as pr_d2:
        assert pr_d2.somente_leitura is True
        assert pr_d2.diario is None and pr_d2.autosave is None and pr_d2.trava is None
        assert pr_d2.divergencia.caso == "D2"
