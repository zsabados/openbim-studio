# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a parte C: pendencias herdadas (a) a (e) dos revisores."""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager

import ifcopenshell
import numpy as np
import pytest

from openbim_app import autosave as A, estado_projeto as ep, pastas_projeto
from openbim_app.arvore_modelo import construir_arvore
from openbim_app.arvore_painel import PainelModelo
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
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
from test_f1_s08_c6a_oraculo_a import _aguardar, _criar_ifc_com_parede, _janela_isolada


def _elementos_abc() -> dict[str, tuple[str, str]]:
    return {
        GUID_A: ("Parede A", "IfcWall"),
        GUID_B: ("Parede B", "IfcWall"),
        GUID_C: ("Porta C", "IfcDoor"),
    }


def _popular_vis_salva(sessao, hist) -> None:
    with sessao.escrever() as esc, hist.transacao(esc) as t:
        t.lado.criar(
            "visibilidade",
            f"elem_{ep.codificar_guid_id(GUID_B)}",
            {"versao": 1, "guid": GUID_B, "oculto": True},
        )
        t.lado.criar(
            "visibilidade",
            "isolamento",
            {"versao": 1, "guids": [GUID_A, GUID_FORA]},
        )


def test_12_pendencia_a_visibilidade_vincular_nao_apaga_estado_salvo_nem_isolamento_fora(tmp_path):
    # Pendencia (a): vincular/definir_modelo em qualquer ordem preserva visibilidade salva e isolamento com GUID fora.
    _app()
    # Ordem 1: definir_modelo -> vincular (sem chamada manual a aplicar_estado_salvo)
    with _cena_projeto(tmp_path / "ord1") as (_, _, sessao, hist, lat, _, _):
        _popular_vis_salva(sessao, hist)
        ctrl = ControladorVisibilidade(_PainelModeloFake(), _ViewportFake())
        ctrl.definir_modelo(_elementos_abc(), com_desenho=[GUID_A, GUID_B, GUID_C])
        ctrl.vincular(sessao, hist, lat)

        # 1a acao do usuario: ocultar GUID_C via menu
        menu = ctrl.menu([GUID_C])
        _acao_por_texto(menu, "Ocultar elemento").trigger()

        assert lat.obter("visibilidade", f"elem_{ep.codificar_guid_id(GUID_B)}") == {
            "versao": 1,
            "guid": GUID_B,
            "oculto": True,
        }
        assert lat.obter("visibilidade", "isolamento") == {
            "versao": 1,
            "guids": sorted([GUID_A, GUID_FORA]),
        }
        assert lat.obter("visibilidade", f"elem_{ep.codificar_guid_id(GUID_C)}") == {
            "versao": 1,
            "guid": GUID_C,
            "oculto": True,
        }

    # Ordem 2: vincular -> definir_modelo (sem chamada manual a aplicar_estado_salvo)
    with _cena_projeto(tmp_path / "ord2") as (_, _, sessao, hist, lat, _, _):
        _popular_vis_salva(sessao, hist)
        ctrl = ControladorVisibilidade(_PainelModeloFake(), _ViewportFake())
        ctrl.vincular(sessao, hist, lat)
        ctrl.definir_modelo(_elementos_abc(), com_desenho=[GUID_A, GUID_B, GUID_C])

        menu = ctrl.menu([GUID_C])
        _acao_por_texto(menu, "Ocultar elemento").trigger()

        assert lat.obter("visibilidade", f"elem_{ep.codificar_guid_id(GUID_B)}") == {
            "versao": 1,
            "guid": GUID_B,
            "oculto": True,
        }
        assert lat.obter("visibilidade", "isolamento") == {
            "versao": 1,
            "guids": sorted([GUID_A, GUID_FORA]),
        }


def test_13_pendencia_b_definir_arvore_nao_desvincula_pastas(tmp_path):
    # Pendencia (b): PainelModelo.definir_arvore nao pode chamar reiniciar() e desvincular sessao_pastas do projeto.
    _app()
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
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
    # Pendencia (c): delta de visibilidade e corte le Lateral DENTRO de sessao.escrever; sob ModeloOcupado nao le fora do lock.
    _app()
    # 1) Visibilidade
    with _cena_projeto(tmp_path / "vis") as (_, _, sessao, hist, lat, _, _):
        ctrl = ControladorVisibilidade(_PainelModeloFake(), _ViewportFake())
        avisos: list[str] = []
        ctrl.definir_modelo(_elementos_abc(), com_desenho=[GUID_A, GUID_B, GUID_C])
        ctrl.vincular(sessao, hist, lat, avisar=avisos.append)

        estado, leituras_fora, orig_escrever = _instrumentar_lock_lateral(sessao, lat)
        estado["vigiar"] = True

        # Acao normal: toda leitura do Lateral ocorre dentro de sessao.escrever
        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()
        assert leituras_fora == [], f"visibilidade leu Lateral fora do lock: {leituras_fora}"

        # Sob ModeloOcupado: nenhuma leitura fora do lock e nenhuma excecao escapa
        segurou, soltar = threading.Event(), threading.Event()

        def travar():
            with orig_escrever():
                segurou.set()
                soltar.wait(timeout=5.0)

        t = threading.Thread(target=travar, daemon=True)
        t.start()
        assert segurou.wait(timeout=2.0)
        try:
            _acao_por_texto(ctrl.menu([GUID_B]), "Ocultar elemento").trigger()
        finally:
            soltar.set()
            t.join(timeout=2.0)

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
                soltar.wait(timeout=5.0)

        t = threading.Thread(target=travar, daemon=True)
        t.start()
        assert segurou.wait(timeout=2.0)
        try:
            painel.desligar_corte()
        finally:
            soltar.set()
            t.join(timeout=2.0)

        assert leituras_fora == [], f"corte sob ModeloOcupado leu Lateral fora do lock: {leituras_fora}"
        assert any("ocupado" in a.casefold() for a in avisos_c)


def test_15_pendencia_d_ctrl_z_pastas_desfaz_visibilidade_e_corte_na_tela(tmp_path, monkeypatch):
    # Pendencia (d): Ctrl+Z do painel Pastas desfazendo passo de visibilidade ou corte atualiza visibilidade e corte na tela.
    casa, _, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        w.abrir_projeto_ui(str(casa))
        w.viewport_3d._caixas[guid_wall] = (np.array([0.0, 0.0, 0.0]), np.array([4.0, 4.0, 4.0]))
        w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))

        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None and w.controle_visibilidade.vis is not None,
            timeout=3.0,
        )

        # Passo 1: ocultar parede (entra no Historico compartilhado)
        _acao_por_texto(w.controle_visibilidade.menu([guid_wall]), "Ocultar elemento").trigger()
        assert guid_wall in w.controle_visibilidade.vis.ocultos()
        assert guid_wall in w.viewport_3d._guids_ocultos

        # Passo 2: ligar corte 3D (entra no mesmo Historico compartilhado)
        w.viewport_3d.ligar_corte("caixa")
        assert w.viewport_3d.estado_corte_completo()["ativo"] is True

        # 1o Ctrl+Z no painel Pastas desfaz o corte e atualiza viewport_3d
        w.painel_modelo.sessao_pastas.desfazer()
        assert w.viewport_3d.estado_corte_completo()["ativo"] is False

        # 2o Ctrl+Z no painel Pastas desfaz a visibilidade e atualiza controle_visibilidade + viewport_3d
        w.painel_modelo.sessao_pastas.desfazer()
        assert guid_wall not in w.controle_visibilidade.vis.ocultos()
        assert guid_wall not in w.viewport_3d._guids_ocultos


def test_16_pendencia_e_abrir_projeto_usa_origem_ifc_stat_com_sha_precalculado(tmp_path):
    # Pendencia (e): abrir_projeto aceita origem_ifc_stat junto com ifc_sha256 e detecta IfcAlteradoNaSessao se IFC mudar antes.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    base = tmp_path / "rec"

    # Leitura inicial pela tela (v1): abre IFC, calcula SHA e coleta (size, mtime_ns)
    st1 = os.stat(casa)
    sha1 = A._sha256(casa)
    arq1 = ifcopenshell.open(str(casa))

    # Antes de abrir_projeto rodar, outro programa modifica o IFC no disco (v2)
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
        assert pr.autosave._origem_ifc_size == st1.st_size
        assert pr.autosave._origem_ifc_mtime_ns == st1.st_mtime_ns
        assert pr.autosave._ifc_meta["ifc_size"] == st1.st_size
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal_somente_obim()
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()
