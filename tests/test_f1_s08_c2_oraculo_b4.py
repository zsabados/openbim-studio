# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C2 complemento B4: Autosave sem ifc_meta, _chave_efetiva e trava em falha."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A, diario as D, obim_zip
from openbim_app.lateral import Lateral
from openbim_app.sessao_modelo import ReentradaProibida, SessaoModelo
from openbim_app.transacao import Historico
from openbim_app.trava import ProjetoJaAberto, TravaProjeto


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _criar_ifc(pasta: Path, nome: str = "Casa.ifc", globalid: str | None = None) -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid = ifcopenshell.file(schema="IFC4"), globalid or ifcopenshell.guid.new()
    ifc.create_entity("IfcProject", GlobalId=gid, Name="Casa")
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


@contextmanager
def _recursos(tmp_path: Path, base: Path):
    casa, meta = _criar_ifc(tmp_path / "obra")
    chave = D.chave_local(casa, meta["ifc_project_globalid"])
    sessao, lat = SessaoModelo(ifcopenshell.open(str(casa))), Lateral()
    diario = D.Diario.abrir(chave, str(casa), obim_sha256=None, pasta_base=base)
    ref: list[A.Autosave] = []
    hist = Historico(sessao, lat, codificar=D.codificar_ifc, anotar=lambda t, i, l: ref[0].anotar(t, i, l))

    def tx(chave_nota: str, texto: str):
        with sessao.escrever() as esc, hist.transacao(esc) as t:
            t.lado.criar("notas", chave_nota, {"texto": texto})

    try:
        yield casa, meta, chave, sessao, lat, diario, hist, ref, tx
    finally:
        if ref:
            ref[0].parar()
        diario.fechar()
        hist.encerrar()


def test_01_autosave_sem_ifc_meta_nao_da_reentrada_e_nao_grava_sem_meta(tmp_path):
    base = tmp_path / "rec"
    with _recursos(tmp_path, base) as (casa, meta, chave, sessao, lat, diario, hist, ref, tx):
        try:
            auto = A.Autosave(sessao, hist, lat, diario, "lado-estavel-1", casa, pasta_base=base)
        except ValueError:
            return
        ref.append(auto)

        tx("n1", "auto")
        try:
            salvou = auto.salvar_somente_obim()
        except ReentradaProibida as exc:
            pytest.fail(f"salvar_somente_obim levantou ReentradaProibida: {exc}")
        assert salvou is True

        pasta_auto = D.pasta_projeto(chave, pasta_base=base) / "autosave"
        obim_auto = pasta_auto / "Casa.obim"
        assert obim_auto.exists(), f"esperado autosave em {obim_auto}"
        man_auto = obim_zip.ler(obim_auto).manifesto
        assert man_auto.get("ifc_sha256") == meta["ifc_sha256"]
        assert man_auto.get("ifc_size") == meta["ifc_size"]
        assert man_auto.get("ifc_project_globalid") == meta["ifc_project_globalid"]
        assert man_auto.get("origem_ifc_sha256") == meta["ifc_sha256"]

        tx("n2", "ctrl_s")
        try:
            gravado = auto.gravar_normal_somente_obim()
        except ReentradaProibida as exc:
            pytest.fail(f"gravar_normal_somente_obim levantou ReentradaProibida: {exc}")
        assert gravado.caminho == casa.with_suffix(".obim")
        man_norm = obim_zip.ler(gravado.caminho).manifesto
        assert man_norm.get("ifc_sha256") == meta["ifc_sha256"]
        assert man_norm.get("ifc_size") == meta["ifc_size"]
        assert man_norm.get("ifc_project_globalid") == meta["ifc_project_globalid"]


def test_01b_gravar_normal_somente_obim_primeira_chamada_sem_ifc_meta(tmp_path):
    base = tmp_path / "rec"
    with _recursos(tmp_path, base) as (casa, meta, _chave, sessao, lat, diario, hist, ref, tx):
        try:
            auto = A.Autosave(sessao, hist, lat, diario, "lado-estavel-1", casa, pasta_base=base)
        except ValueError:
            return
        ref.append(auto)

        tx("n1", "ctrl_s")
        try:
            gravado = auto.gravar_normal_somente_obim()
        except ReentradaProibida as exc:
            pytest.fail(f"gravar_normal_somente_obim levantou ReentradaProibida: {exc}")
        assert gravado.caminho == casa.with_suffix(".obim")
        man_norm = obim_zip.ler(gravado.caminho).manifesto
        assert man_norm.get("ifc_sha256") == meta["ifc_sha256"]
        assert man_norm.get("ifc_size") == meta["ifc_size"]
        assert man_norm.get("ifc_project_globalid") == meta["ifc_project_globalid"]


def test_02_chave_efetiva_nunca_cai_para_lado_id(tmp_path):
    base = tmp_path / "rec"
    lado_id = "lado-estavel-1"
    with _recursos(tmp_path, base) as (casa, meta, chave, sessao, lat, diario, hist, ref, _tx):
        pasta_esperada = D.pasta_projeto(chave, pasta_base=base)
        pasta_lado = D.pasta_projeto(lado_id, pasta_base=base)

        auto_com_meta = A.Autosave(
            sessao, hist, lat, diario, lado_id, casa, pasta_base=base, ifc_meta=meta
        )
        assert auto_com_meta._chave_efetiva() == chave
        assert auto_com_meta._pasta_projeto() == pasta_esperada

        meta_sem_gid = {k: v for k, v in meta.items() if k != "ifc_project_globalid"}
        for kw in ({}, {"ifc_meta": meta_sem_gid}):
            try:
                auto = A.Autosave(sessao, hist, lat, diario, lado_id, casa, pasta_base=base, **kw)
            except ValueError:
                continue
            try:
                chave_ef = auto._chave_efetiva()
                pasta_ef = auto._pasta_projeto()
            except ValueError:
                continue
            assert chave_ef != lado_id and chave_ef == chave
            assert pasta_ef != pasta_lado and pasta_ef == pasta_esperada


def test_03_abrir_projeto_falha_apos_trava_solta_trava_e_somente_leitura_sem_trava(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    adquiriu = []
    adquirir_real = TravaProjeto.adquirir

    def espiao_adquirir(cls, *args, **kwargs):
        trava = adquirir_real(*args, **kwargs)
        adquiriu.append(trava)
        return trava

    monkeypatch.setattr(TravaProjeto, "adquirir", classmethod(espiao_adquirir))
    monkeypatch.setattr(
        A,
        "resolver_gravacao_pendente",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("falha interna apos trava")),
    )

    with pytest.raises(RuntimeError, match="falha interna apos trava"):
        A.abrir_projeto(casa, perguntar=lambda _: False, pasta_base=base)
    assert len(adquiriu) == 1, "a falha precisa ocorrer depois de adquirir a trava"

    monkeypatch.undo()
    try:
        with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
            assert pr.trava is not None and pr.somente_leitura is False
    except ProjetoJaAberto as exc:
        pytest.fail(f"trava ficou presa apos falha em abrir_projeto: {exc}")

    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base, somente_leitura=True) as pr_ro:
        assert pr_ro.somente_leitura is True and pr_ro.trava is None
        with TravaProjeto.adquirir(pasta_proj, ifc_caminho=casa):
            pass
