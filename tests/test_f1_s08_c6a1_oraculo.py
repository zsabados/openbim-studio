# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a1: pendencias (a), (b), (c) e (e) fora da MainWindow.

API nova minima esperada (spec secao 6):
- `autosave.abrir_projeto(..., origem_ifc_stat=(size, mtime_ns))`: propaga o stat
  coletado junto com `ifc_sha256` para `ifc_meta["ifc_size"]` e para `Autosave`.
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A, diario as D, estado_projeto as ep, obim_zip, pastas_projeto
from openbim_app.arvore_modelo import construir_arvore
from openbim_app.arvore_painel import PainelModelo
from openbim_app.lateral import Lateral
from openbim_app.trava import TravaProjeto
from openbim_app.visibilidade_controle import ControladorVisibilidade
from test_f1_s08_c5_oraculo_a import (
    GUID_A,
    GUID_B,
    GUID_C,
    GUID_FORA,
    _PainelModeloFake,
    _ViewportFake,
    _acao_por_texto,
    _app,
    _cena_projeto,
)
from test_f1_s08_c5_oraculo_b import _painel_com_caixa


def _criar_ifc_parede(pasta: Path, nome: str = "Casa.ifc") -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    proj = ifc.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name=Path(nome).stem)
    site = ifc.create_entity("IfcSite", GlobalId=ifcopenshell.guid.new(), Name="Terreno")
    bldg = ifc.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid.new(), Name="Edificio")
    storey = ifc.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="Terreo")
    wall = ifc.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede 1")
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=proj, RelatedObjects=[site])
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=site, RelatedObjects=[bldg])
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=bldg, RelatedObjects=[storey])
    ifc.create_entity(
        "IfcRelContainedInSpatialStructure",
        GlobalId=ifcopenshell.guid.new(),
        RelatingStructure=storey,
        RelatedElements=[wall],
    )
    destino = pasta / nome
    ifc.write(str(destino))
    return destino


def _elementos_abc() -> dict[str, tuple[str, str]]:
    return {
        GUID_A: ("Parede A", "IfcWall"),
        GUID_B: ("Parede B", "IfcWall"),
        GUID_C: ("Porta C", "IfcDoor"),
    }


def _popular_vis_salva(sessao, hist) -> None:
    estado = ep.EstadoProjeto(
        visibilidade={
            "versao": 1,
            "ocultos": [GUID_B],
            "categorias_ocultas": [],
            "isolados": [GUID_A, GUID_FORA],
            "transparentes": {},
        },
        camera=None,
        corte=None,
        preferencias=None,
    )
    lat_ref = ep.gravar_estado_no_lateral(Lateral(), estado)
    with sessao.escrever() as esc, hist.transacao(esc, desfazivel=False) as t:
        for ident in lat_ref.ids("visibilidade"):
            t.lado.criar("visibilidade", ident, lat_ref.obter("visibilidade", ident))


def test_12_pendencia_a_visibilidade_vincular_nao_apaga_estado_salvo_nem_isolamento_fora(tmp_path):
    # Pendencia (a): vincular/definir_modelo em qualquer ordem preserva visibilidade salva e isolamento com GUID fora.
    _app()
    # Ordem 1: definir_modelo -> vincular (sem chamada manual a aplicar_estado_salvo)
    with _cena_projeto(tmp_path / "ord1") as (_, _, sessao, hist, lat, _, _):
        _popular_vis_salva(sessao, hist)
        ctrl = ControladorVisibilidade(_PainelModeloFake(), _ViewportFake())
        ctrl.definir_modelo(_elementos_abc(), com_desenho=[GUID_A, GUID_B, GUID_C])
        ctrl.vincular(sessao, hist, lat)

        # GUID_A esta isolado (visivel); GUID_C esta oculto pelo isolamento.
        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()

        assert lat.obter("visibilidade", f"elem_{ep.codificar_guid_id(GUID_B)}") == {"guid": GUID_B}
        assert lat.obter("visibilidade", "isolamento") == {"guids": sorted([GUID_A, GUID_FORA])}
        assert lat.obter("visibilidade", f"elem_{ep.codificar_guid_id(GUID_A)}") == {"guid": GUID_A}

    # Ordem 2: vincular -> definir_modelo (sem chamada manual a aplicar_estado_salvo)
    with _cena_projeto(tmp_path / "ord2") as (_, _, sessao, hist, lat, _, _):
        _popular_vis_salva(sessao, hist)
        ctrl = ControladorVisibilidade(_PainelModeloFake(), _ViewportFake())
        ctrl.vincular(sessao, hist, lat)
        ctrl.definir_modelo(_elementos_abc(), com_desenho=[GUID_A, GUID_B, GUID_C])

        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()

        assert lat.obter("visibilidade", f"elem_{ep.codificar_guid_id(GUID_B)}") == {"guid": GUID_B}
        assert lat.obter("visibilidade", "isolamento") == {"guids": sorted([GUID_A, GUID_FORA])}
        assert lat.obter("visibilidade", f"elem_{ep.codificar_guid_id(GUID_A)}") == {"guid": GUID_A}


def test_13_pendencia_b_definir_arvore_nao_desvincula_pastas(tmp_path):
    # Pendencia (b): PainelModelo.definir_arvore nao pode chamar reiniciar() e desvincular sessao_pastas do projeto.
    _app()
    casa = _criar_ifc_parede(tmp_path / "obra")
    with _cena_projeto(tmp_path / "proj") as (_, _, sessao, hist, lat, _, _):
        with sessao.escrever() as esc, hist.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "PastaDoProjeto")

        painel = PainelModelo()
        try:
            painel.sessao_pastas.vincular(sessao, hist, lat)
            raiz = construir_arvore(ifcopenshell.open(str(casa)))
            painel.definir_arvore(raiz)

            assert [p.nome for p in painel.sessao_pastas.pastas()] == ["PastaDoProjeto"]
            painel.sessao_pastas.criar("PastaAposArvore")
            assert [p.nome for p in pastas_projeto.carregar_pastas(lat)] == [
                "PastaDoProjeto",
                "PastaAposArvore",
            ]
        finally:
            painel.limpar()
            painel.close()


def _instrumentar_lock_lateral(sessao, lat):
    """Envolve sessao.escrever e lat.ids/obter para detectar qualquer leitura do Lateral fora do lock de escrita."""
    estado = {"em_escrita": 0, "vigiar": False}
    leituras_fora: list[str] = []
    lock_cont = threading.Lock()
    orig_escrever = sessao.escrever
    orig_ids = lat.ids
    orig_obter = lat.obter

    @contextmanager
    def escrever_vigiado(*args, **kwargs):
        with orig_escrever(*args, **kwargs) as esc:
            with lock_cont:
                estado["em_escrita"] += 1
            try:
                yield esc
            finally:
                with lock_cont:
                    estado["em_escrita"] -= 1

    def checar(nome):
        with lock_cont:
            if estado["vigiar"] and estado["em_escrita"] <= 0:
                leituras_fora.append(nome)
                raise RuntimeError(f"leitura do Lateral ({nome}) fora do lock de escrita")

    def ids_vigiado(*args, **kwargs):
        checar("ids")
        return orig_ids(*args, **kwargs)

    def obter_vigiado(*args, **kwargs):
        checar("obter")
        return orig_obter(*args, **kwargs)

    sessao.escrever = escrever_vigiado
    lat.ids = ids_vigiado
    lat.obter = obter_vigiado
    return estado, leituras_fora, orig_escrever


def test_14_pendencia_c_leitura_lateral_dentro_do_lock_e_modelo_ocupado_sem_leitura(tmp_path):
    # Pendencia (c): delta de visibilidade e corte le Lateral DENTRO de sessao.escrever; sob ModeloOcupado nao le fora.
    _app()
    # 1) Visibilidade
    with _cena_projeto(tmp_path / "vis") as (_, _, sessao, hist, lat, _, _):
        ctrl = ControladorVisibilidade(_PainelModeloFake(), _ViewportFake())
        avisos: list[str] = []
        ctrl.definir_modelo(_elementos_abc(), com_desenho=[GUID_A, GUID_B, GUID_C])
        ctrl.vincular(sessao, hist, lat, avisar=avisos.append)

        estado, leituras_fora, orig_escrever = _instrumentar_lock_lateral(sessao, lat)
        estado["vigiar"] = True

        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()
        assert leituras_fora == [], f"visibilidade leu Lateral fora do lock: {leituras_fora}"

        segurou, soltar = threading.Event(), threading.Event()

        def travar():
            with orig_escrever():
                segurou.set()
                soltar.wait(timeout=10.0)

        t = threading.Thread(target=travar, daemon=True)
        t.start()
        try:
            assert segurou.wait(timeout=10.0)
            _acao_por_texto(ctrl.menu([GUID_B]), "Ocultar elemento").trigger()
        finally:
            soltar.set()
            t.join(timeout=10.0)

        assert leituras_fora == [], f"visibilidade sob ModeloOcupado leu Lateral fora do lock: {leituras_fora}"
        assert any("ocupado" in a.casefold() for a in avisos)

    # 2) Corte 3D
    with _cena_projeto(tmp_path / "corte") as (_, _, sessao, hist, lat, _, _), _painel_com_caixa() as painel:
        avisos_c: list[str] = []
        painel.vincular_corte(sessao, hist, lat, avisar=avisos_c.append)

        estado, leituras_fora, orig_escrever = _instrumentar_lock_lateral(sessao, lat)
        estado["vigiar"] = True

        painel.ligar_corte("caixa")
        assert leituras_fora == [], f"corte leu Lateral fora do lock: {leituras_fora}"

        segurou, soltar = threading.Event(), threading.Event()

        def travar():
            with orig_escrever():
                segurou.set()
                soltar.wait(timeout=10.0)

        t = threading.Thread(target=travar, daemon=True)
        t.start()
        try:
            assert segurou.wait(timeout=10.0)
            painel.desligar_corte()
        finally:
            soltar.set()
            t.join(timeout=10.0)

        assert leituras_fora == [], f"corte sob ModeloOcupado leu Lateral fora do lock: {leituras_fora}"
        assert any("ocupado" in a.casefold() for a in avisos_c)


def test_16_pendencia_e_abrir_projeto_usa_origem_ifc_stat_com_sha_precalculado(tmp_path):
    # Pendencia (e): abrir_projeto aceita origem_ifc_stat junto com ifc_sha256 e detecta IfcAlteradoNaSessao.
    casa = _criar_ifc_parede(tmp_path / "obra")
    base = tmp_path / "rec"

    st1 = os.stat(casa)
    sha1 = A._sha256(casa)
    arq1 = ifcopenshell.open(str(casa))

    arq2 = ifcopenshell.open(str(casa))
    arq2.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Externa")
    arq2.write(str(casa))
    st2 = os.stat(casa)
    os.utime(casa, ns=(st2.st_atime_ns, st1.st_mtime_ns + 5_000_000_000))

    pr = A.abrir_projeto(
        casa,
        perguntar=lambda _m: False,
        pasta_base=base,
        arquivo_ifc=arq1,
        ifc_sha256=sha1,
        origem_ifc_stat=(st1.st_size, st1.st_mtime_ns),
    )
    try:
        assert pr.autosave._ifc_meta["ifc_size"] == st1.st_size
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal_somente_obim()
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()


def test_17_abrir_projeto_somente_leitura_com_obim_versao_futura(tmp_path):
    # .obim de versao futura aberto com somente_leitura=True abre sem diario, autosave e trava, com .obim intacto.
    casa = _criar_ifc_parede(tmp_path / "obra", "Futuro.ifc")
    base = tmp_path / "rec"

    pr0 = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr0.sessao.escrever() as esc, pr0.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "PastaFutura")
        pr0.autosave.gravar_normal_somente_obim()
    finally:
        pr0.diario.fechar()
        pr0.trava.soltar()
        pr0.historico.encerrar()

    obim = casa.with_suffix(".obim")
    lido = obim_zip.ler(obim)
    obim_zip.escrever(obim, lido.lateral, {**lido.manifesto, "format_version": "9.0.0"})
    obim_bytes = obim.read_bytes()
    obim_mtime = os.stat(obim).st_mtime_ns
    pasta_proj = D.pasta_projeto(D.chave_local(casa, lido.manifesto["ifc_project_globalid"]), pasta_base=base)

    pr = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=base, somente_leitura=True)
    try:
        assert pr.somente_leitura is True
        assert pr.diario is None
        assert pr.autosave is None
        assert pr.trava is None
        trava_teste = TravaProjeto.adquirir(pasta_proj, ifc_caminho=casa)
        trava_teste.soltar()
        assert obim.read_bytes() == obim_bytes
        assert os.stat(obim).st_mtime_ns == obim_mtime
    finally:
        if pr.diario is not None:
            pr.diario.fechar()
        if pr.trava is not None:
            pr.trava.soltar()
        pr.historico.encerrar()
