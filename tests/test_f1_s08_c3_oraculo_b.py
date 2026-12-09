# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C3 parte B: IfcInvalido/GlobalId, IFC e SHA unicos,
fluxos D0-D6, D2 com GUID fora do modelo preservado e D2 em sessao.

Contratos esperados pela spec F1-S08 v3 (secoes 1, 4 e 6):
1. `openbim_app.divergencia`:
   - `classificar(caminho, obim=None, *, arquivo_ifc=None, ifc_sha256=None)`:
     aceita `arquivo_ifc` e `ifc_sha256` opcionais sem reabrir IFC nem
     recalcular SHA-256; levanta `IfcInvalido` para IFC sem `IfcProject`,
     multiplos `IfcProject` ou `IfcProject` com `GlobalId` vazio/espacos.
   - Cobre todos os casos D0, D1, D2, D3, D4, D5, D6-par-ok (`via_obim=True`,
     `ifc != None`) e D6-orfao (`via_obim=True`, `ifc is None`).
2. `openbim_app.autosave`:
   - `IfcAlteradoNaSessao(Exception)`: levantada por
     `Autosave.gravar_normal_somente_obim()` quando `Casa.ifc` mudou no disco
     durante a sessao (`(size, mtime_ns)` alterou e SHA-256 difere de
     `origem_ifc_sha256`), impedindo sobrescrita silenciosa de `Casa.obim`.
     Toque de `mtime_ns` sem mudanca de bytes (SHA igual) NAO levanta erro.
   - `abrir_projeto(ifc_caminho, perguntar, divergencia=False, *,
     obim_caminho=None, pasta_base=None, somente_leitura=False,
     arquivo_ifc=None, ifc_sha256=None, escolher_divergencia=None) -> Projeto`:
     - Levanta `divergencia.IfcInvalido` (com nome/caminho e texto pt-BR,
       nao `ValueError` cru) quando IFC nao tem `IfcProject`, tem multiplos
       `IfcProject` ou `GlobalId` vazio.
     - Reusa `arquivo_ifc` e `ifc_sha256` quando passados (ou abre o IFC no
       maximo 1 vez).
     - Em D2, invoca `escolher_divergencia(resultado)`: `"usar_obim"` carrega
       o `.obim` antigo preservando GUIDs fora do modelo e atualiza
       `ifc_sha256`/`ifc_size` ao salvar; `"abrir_sem_obim"` abre com
       `Lateral()` vazio mantendo `Casa.obim` intacto no disco.
"""
from __future__ import annotations

import hashlib
import os
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import pytest

from openbim_app import autosave as A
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


def test_07_ifc_sem_project_multiplo_e_globalid_invalido(tmp_path):
    # Spec §1 e §4: IFC sem IfcProject, multiplos IfcProject ou GlobalId vazio levanta IfcInvalido (nao ValueError cru) com nome/caminho em pt-BR.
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


def test_08_abrir_projeto_e_classificar_reusam_arquivo_ifc_e_sha_unicos(tmp_path, monkeypatch):
    # Spec §4 e §6: classificar e abrir_projeto aceitam arquivo_ifc e ifc_sha256 unicos sem reabrir IFC nem recalcular SHA-256.
    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    GP.gravar_somente_obim(casa, Lateral({"notas": {"n1": {"texto": "ok"}}}), "lado-1", ifc_meta=meta)

    arq_unico = ifcopenshell.open(str(casa))
    aberturas = []
    open_real = ifcopenshell.open

    def contar_open(caminho, *a, **k):
        aberturas.append(str(caminho))
        return open_real(caminho, *a, **k)

    monkeypatch.setattr(ifcopenshell, "open", contar_open)
    monkeypatch.setattr(DIV, "_sha256", lambda p: pytest.fail(f"divergencia recalculou sha256 de {p}"))

    res = DIV.classificar(casa, arquivo_ifc=arq_unico, ifc_sha256=meta["ifc_sha256"])
    assert res.caso == "D1" and aberturas == []

    monkeypatch.setattr(A, "_sha256", lambda p: pytest.fail(f"abrir_projeto recalculou sha256 de {p}"))
    with _abrir_fechando(
        casa,
        perguntar=lambda _: False,
        divergencia=True,
        pasta_base=base,
        arquivo_ifc=arq_unico,
        ifc_sha256=meta["ifc_sha256"],
    ) as pr:
        assert pr.arquivo is arq_unico
        assert pr.divergencia.caso == "D1"
        assert aberturas == []

    # Sem passar arquivo_ifc, abrir_projeto deve abrir o IFC no maximo uma vez
    monkeypatch.setattr(A, "_sha256", lambda p: _sha(Path(p).read_bytes()))
    aberturas.clear()
    with _abrir_fechando(casa, perguntar=lambda _: False, divergencia=True, pasta_base=base) as pr2:
        assert pr2.divergencia.caso == "D1"
        assert len(aberturas) == 1, f"esperava 1 abertura de IFC, obteve {len(aberturas)}"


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


def test_10_d2_abertura_e_guid_fora_do_modelo_preservado_ida_e_volta(tmp_path):
    # Spec §1 e §4: D2 -> usar .obim antigo -> salvar -> restaurar IFC antigo preserva GUIDs ausentes (sem visibilidade/fora_modelo).
    base = tmp_path / "rec"
    gid_proj = ifcopenshell.guid.new()
    guid_a = "1AbC23$456789012345678"
    guid_b = "2XyZ$9$876543210987654"
    id_a, id_b = f"elem_{EP.codificar_guid_id(guid_a)}", f"elem_{EP.codificar_guid_id(guid_b)}"

    pasta = tmp_path / "obra_d2"
    casa, meta_v1 = _criar_ifc(pasta, globalid=gid_proj, paredes=((guid_a, "PA"), (guid_b, "PB")))
    bytes_v1 = casa.read_bytes()
    lat_inicial = Lateral({
        "pastas": {"p1": {"nome": "P1", "ordem": 0, "ifc_guids": [guid_a, guid_b]}},
        "visibilidade": {
            id_a: {"versao": 1, "guid": guid_a, "oculto": True},
            id_b: {"versao": 1, "guid": guid_b, "oculto": True},
        },
    })
    GP.gravar_somente_obim(casa, lat_inicial, "lado-d2", ifc_meta=meta_v1)
    obim = casa.with_suffix(".obim")
    bytes_obim_v1 = obim.read_bytes()

    # Substitui por IFC v2 sem guid_b
    _, meta_v2 = _criar_ifc(pasta, globalid=gid_proj, paredes=((guid_a, "PA_v2"),))

    # Subcaso A: abrir sem o .obim mantem Lateral vazio e Casa.obim intacto no disco
    escolhas_a = []
    with _abrir_fechando(
        casa,
        perguntar=lambda _: False,
        divergencia=True,
        pasta_base=base,
        escolher_divergencia=lambda res: (escolhas_a.append(res.caso), "abrir_sem_obim")[1],
    ) as pr_sem:
        assert escolhas_a == ["D2"]
        assert pr_sem.lateral.canonico() == b"{}"
        assert obim.read_bytes() == bytes_obim_v1

    # Subcaso B: usar o .obim antigo no IFC novo e salvar -> atualiza hash/size e preserva guid_b
    escolhas_b = []
    with _abrir_fechando(
        casa,
        perguntar=lambda _: False,
        divergencia=True,
        pasta_base=base,
        escolher_divergencia=lambda res: (escolhas_b.append(res.caso), "usar_obim")[1],
    ) as pr_usar:
        assert escolhas_b == ["D2"]
        assert pr_usar.lateral.obter("pastas", "p1")["ifc_guids"] == [guid_a, guid_b]
        assert pr_usar.lateral.obter("visibilidade", id_b)["guid"] == guid_b
        pr_usar.autosave.gravar_normal_somente_obim()

    lido_v2 = obim_zip.ler(obim)
    assert lido_v2.manifesto["ifc_sha256"] == meta_v2["ifc_sha256"]
    assert lido_v2.manifesto["ifc_size"] == meta_v2["ifc_size"]
    assert lido_v2.lateral.obter("pastas", "p1")["ifc_guids"] == [guid_a, guid_b]
    assert lido_v2.lateral.obter("visibilidade", id_b)["guid"] == guid_b
    assert "fora_modelo" not in lido_v2.lateral.ids("visibilidade")

    # Restaura IFC v1 no disco e reabre -> guid_b continua intacto
    casa.write_bytes(bytes_v1)
    with _abrir_fechando(
        casa,
        perguntar=lambda _: False,
        divergencia=True,
        pasta_base=base,
        escolher_divergencia=lambda _: "usar_obim",
    ) as pr_volta:
        assert pr_volta.lateral.obter("pastas", "p1")["ifc_guids"] == [guid_a, guid_b]
        assert pr_volta.lateral.obter("visibilidade", id_b)["guid"] == guid_b


def test_11_d2_em_sessao_detecta_ifc_alterado_antes_de_sobrescrever(tmp_path):
    # Spec §4: no Ctrl+S, mudanca de (size, mtime_ns) + SHA diferente no IFC interrompe gravacao silenciosa (D2 em sessao).
    base = tmp_path / "rec"
    gid_proj = ifcopenshell.guid.new()
    pasta = tmp_path / "obra_sessao"
    casa, meta_v1 = _criar_ifc(pasta, globalid=gid_proj, paredes=((ifcopenshell.guid.new(), "P1"),))
    obim = casa.with_suffix(".obim")

    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            t.lado.criar("notas", "n1", {"texto": "inicial"})
        pr.autosave.gravar_normal_somente_obim()

        # Apenas muda mtime_ns sem mudar bytes (SHA igual) -> deve salvar normalmente
        st = casa.stat()
        os.utime(casa, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            t.lado.criar("notas", "n2", {"texto": "mesmo_sha"})
        pr.autosave.gravar_normal_somente_obim()
        bytes_obim_ok = obim.read_bytes()

        # Agora altera Casa.ifc no disco (novo conteudo e novo SHA)
        _criar_ifc(pasta, globalid=gid_proj, paredes=((ifcopenshell.guid.new(), "P_externa"),))
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            t.lado.criar("notas", "n3", {"texto": "nao_sobrescrever"})

        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal_somente_obim()

        assert obim.read_bytes() == bytes_obim_ok
        assert obim_zip.ler(obim).manifesto["ifc_sha256"] == meta_v1["ifc_sha256"]
