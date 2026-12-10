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


def test_09_fluxos_d0_a_d6_e_obim_orfao(tmp_path):
    # Spec §4: mapa completo D0, D1, D3, D4, D5, D6-par-ok e D6-orfao (com nome do IFC no aviso).
    base = tmp_path / "rec"

    # D0: IFC sem .obim e sem OBIM_Project
    casa_d0, _ = _criar_ifc(tmp_path / "d0")
    with _abrir_fechando(casa_d0, perguntar=lambda _: False, divergencia=True, pasta_base=base) as pr:
        assert pr.divergencia.caso == "D0" and pr.lateral.canonico() == b"{}"

    # D1 e D6-par-ok
    casa_d1, meta_d1 = _criar_ifc(tmp_path / "d1")
    GP.gravar_somente_obim(casa_d1, Lateral({"notas": {"n1": {"texto": "d1"}}}), "lado-d1", ifc_meta=meta_d1)
    with _abrir_fechando(casa_d1, perguntar=lambda _: False, divergencia=True, pasta_base=base) as pr:
        assert pr.divergencia.caso == "D1" and pr.lateral.obter("notas", "n1") == {"texto": "d1"}
    res_d6_ok = DIV.classificar(casa_d1.with_suffix(".obim"))
    assert res_d6_ok.caso == "D6" and res_d6_ok.via_obim is True and res_d6_ok.ifc == casa_d1

    # D3: .obim com Revision maior que OBIM_Project do IFC
    casa_d3, meta_d3 = _criar_ifc(tmp_path / "d3", pset=("lado-d3", 2))
    GP.gravar_somente_obim(casa_d3, Lateral(), "lado-d3", ifc_meta=meta_d3, revisao=5)
    with _abrir_fechando(casa_d3, perguntar=lambda _: False, divergencia=True, pasta_base=base) as pr:
        assert pr.divergencia.caso == "D3"

    # D4: IFC com OBIM_Project sem .obim
    casa_d4, _ = _criar_ifc(tmp_path / "d4", pset=("lado-d4", 1))
    with _abrir_fechando(casa_d4, perguntar=lambda _: False, divergencia=True, pasta_base=base) as pr:
        assert pr.divergencia.caso == "D4"

    # D5: .obim de outro projeto nao vincula
    casa_d5, _ = _criar_ifc(tmp_path / "d5")
    _, meta_outro = _criar_ifc(tmp_path / "outro")
    GP.gravar_somente_obim(casa_d5, Lateral({"notas": {"alheia": {"texto": "x"}}}), "lado-outro", ifc_meta=meta_outro)
    with _abrir_fechando(casa_d5, perguntar=lambda _: False, divergencia=True, pasta_base=base) as pr:
        assert pr.divergencia.caso == "D5" and pr.lateral.canonico() == b"{}" and pr.lateral_alheio == casa_d5.with_suffix(".obim")

    # D6-orfao: .obim sem IFC na pasta
    obim_orfao = tmp_path / "orfao" / "Sumiu.obim"
    obim_orfao.parent.mkdir()
    _, meta_orf = _criar_ifc(tmp_path / "tmp_orf", nome="Sumiu.ifc")
    GP.gravar_somente_obim(tmp_path / "orfao" / "Sumiu.ifc", Lateral(), "lado-orf", ifc_meta=meta_orf)
    res_orf = DIV.classificar(obim_orfao)
    assert res_orf.caso == "D6" and res_orf.via_obim is True and res_orf.ifc is None
    assert "Sumiu.ifc" in str(res_orf.aviso)


def test_09b_obim_caminho_d6_e_ifc_em_outra_pasta(tmp_path):
    # Spec §4 e §6 (Medio 7): abrir_projeto(..., obim_caminho=...) abre par D6-par-ok e IFC em outra pasta; classificar(ifc, obim=...) da D1/D2/D5.
    base = tmp_path / "rec"
    gid = ifcopenshell.guid.new()
    casa_a, meta_a = _criar_ifc(tmp_path / "pasta_a", globalid=gid, paredes=((ifcopenshell.guid.new(), "P1"),))
    GP.gravar_somente_obim(casa_a, Lateral({"notas": {"n1": {"texto": "par_a"}}}), "lado-a", ifc_meta=meta_a)
    obim_a = casa_a.with_suffix(".obim")

    # Abrir par via obim_caminho com IFC ao lado (D6-par-ok)
    with _abrir_fechando(casa_a, perguntar=lambda _: False, divergencia=True, pasta_base=base, obim_caminho=obim_a) as pr:
        assert pr.divergencia.caso == "D1"
        assert pr.lateral.obter("notas", "n1") == {"texto": "par_a"}

    # IFC igual em outra pasta + obim_caminho -> D1
    pasta_b = tmp_path / "pasta_b"
    pasta_b.mkdir()
    casa_b = pasta_b / "Casa.ifc"
    shutil.copy2(casa_a, casa_b)
    assert DIV.classificar(casa_b, obim=obim_a).caso == "D1"
    with _abrir_fechando(casa_b, perguntar=lambda _: False, divergencia=True, pasta_base=base, obim_caminho=obim_a) as pr_b:
        assert pr_b.divergencia.caso == "D1"
        assert pr_b.lateral.obter("notas", "n1") == {"texto": "par_a"}

    # IFC v2 (mesmo GlobalId) em outra pasta -> D2; outro projeto -> D5
    casa_v2, _ = _criar_ifc(tmp_path / "pasta_c", globalid=gid, paredes=((ifcopenshell.guid.new(), "P2"),))
    assert DIV.classificar(casa_v2, obim=obim_a).caso == "D2"
    casa_outro, _ = _criar_ifc(tmp_path / "pasta_d")
    assert DIV.classificar(casa_outro, obim=obim_a).caso == "D5"
