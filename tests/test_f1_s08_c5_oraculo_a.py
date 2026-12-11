# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C5 parte A: SessaoPastas e ControladorVisibilidade no Lateral/Historico.

Contrato exigido para F1-S08-C5 (spec secoes 1, 3 e 6):
1. `openbim_app.pastas_sessao.SessaoPastas`:
   - `vincular(sessao, historico, lateral, *, avisar=None) -> None`: liga a sessao de pastas
     ao projeto real (`SessaoModelo`, `Historico`, `Lateral`) sem encerrar o historico externo.
   - Todas as operacoes (`criar`, `renomear`, `apagar`, `adicionar_itens`, `remover_itens`,
     `reordenar`, `desfazer`, `refazer`) usam `sessao.escrever(espera=0.2)` e gravam em
     `pastas/<id>.json` via `Historico.transacao`; GUIDs fora do modelo sao preservados.
   - Em `ModeloOcupado`, nao propaga erro nem trava a tela; envia `"Modelo ocupado, tente novamente"`
     ao callback `avisar`.
2. `openbim_app.visibilidade_controle.ControladorVisibilidade`:
   - `vincular(sessao, historico, lateral, *, avisar=None) -> None`: liga o controlador ao
     projeto real. Acoes de visibilidade/Camadas gravam deltas granulares em `visibilidade/*`
     (`elem_<guid_cod>`, `cat_<classe>`, `transp_<guid_cod>`, `isolamento`) dentro de
     `sessao.escrever(espera=0.2)` + `historico.transacao(esc)`, usando `$` <-> `-` no id e
     guardando `"guid"` original no corpo JSON. Nunca cria `visibilidade/fora_modelo` e nunca
     remove entradas de GUIDs fora do modelo.
   - Em `ModeloOcupado`, reverte o motor `Visibilidade` local (sem dessincronizar do `Lateral`)
     e envia `"Modelo ocupado, tente novamente"` via `avisar` / `viewport.aviso_estado`.
   - `aplicar_estado_salvo(lateral=None) -> list[str]`: restaura `self._vis`, viewport e arvore
     a partir do `Lateral` atual (usado na abertura e apos desfazer/refazer), ignorando GUIDs
     ausentes no modelo sem apaga-los do `Lateral`.
"""
from __future__ import annotations

import hashlib
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from openbim_app import autosave as A, diario as D, estado_projeto as ep, obim_zip, pastas_projeto
from openbim_app.lateral import Lateral
from openbim_app.pastas_sessao import SessaoPastas
from openbim_app.sessao_modelo import SessaoModelo
from openbim_app.transacao import Historico
from openbim_app.visibilidade_controle import ControladorVisibilidade

GUID_A = "ab$cdefghijklmnopqr$st"
GUID_B = "0123456789ABCDEFGH$JKL"
GUID_C = "ZYXWVUTSRQPONMLKJIHGF0"
GUID_FORA = "$fora_modelo_guid_000$"


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _criar_ifc(pasta: Path, nome: str = "Casa.ifc") -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid = ifcopenshell.file(schema="IFC4"), ifcopenshell.guid.new()
    ifc.create_entity("IfcProject", GlobalId=gid, Name="Casa")
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    meta = {"ifc_name": nome, "ifc_sha256": hashlib.sha256(bruto).hexdigest(), "ifc_size": len(bruto), "ifc_project_globalid": gid}
    return destino, meta


@contextmanager
def _cena_projeto(tmp_path: Path):
    casa, meta = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    chave = D.chave_local(casa, meta["ifc_project_globalid"])
    sessao, lat = SessaoModelo(ifcopenshell.open(str(casa))), Lateral()
    diario = D.Diario.abrir(chave, str(casa), obim_sha256=None, pasta_base=base)
    ref: list[A.Autosave] = []
    hist = Historico(sessao, lat, codificar=D.codificar_ifc, anotar=lambda t, i, l: ref[0].anotar(t, i, l))
    auto = A.Autosave(sessao, hist, lat, diario, "lado-c5-1", casa, pasta_base=base, ifc_meta=meta, chave_pasta=chave)
    ref.append(auto)
    try:
        yield casa, meta, sessao, hist, lat, diario, auto
    finally:
        auto.parar(); diario.fechar(); hist.encerrar()  # noqa: E702


class _ArvoreFake:
    def __init__(self) -> None:
        self.vis = None
        self.atualizacoes = 0

    def definir_visibilidade(self, vis) -> None:
        self.vis = vis

    def atualizar_visibilidade(self) -> None:
        self.atualizacoes += 1


class _PainelModeloFake(QObject):
    menu_contexto_pedido = Signal(tuple, object)

    def __init__(self) -> None:
        super().__init__()
        self._arvore = _ArvoreFake()

    def modelo_arvore(self) -> _ArvoreFake:
        return self._arvore


class _ViewportFake(QObject):
    corte_mudou = Signal()
    aviso_estado = Signal(str, int)

    def __init__(self) -> None:
        super().__init__()
        self.ocultos: list[str] = []
        self.transparencias: dict[str, float] = {}

    def definir_ocultos(self, guids) -> None:
        self.ocultos = list(guids)

    def definir_transparencias(self, itens) -> None:
        self.transparencias = dict(itens)


def _acao_por_texto(menu, prefixo: str):
    for act in menu.actions():
        if act.text().startswith(prefixo):
            return act
        sub = act.menu()
        if sub is not None:
            achada = _acao_por_texto(sub, prefixo)
            if achada is not None:
                return achada
    raise AssertionError(f"Acao {prefixo!r} nao encontrada no menu")


def _controlador_vis():
    _app()
    painel = _PainelModeloFake()
    vp = _ViewportFake()
    ctrl = ControladorVisibilidade(painel, vp)
    elementos = {
        GUID_A: ("Parede A", "IfcWall"),
        GUID_B: ("Parede B", "IfcWall"),
        GUID_C: ("Porta C", "IfcDoor"),
    }
    ctrl.definir_modelo(elementos, com_desenho=list(elementos))
    return ctrl, painel, vp


def test_01_sessao_pastas_vincula_ao_lateral_diario_e_preserva_guids_fora_do_modelo(tmp_path):
    # Spec §1, §3, §6: SessaoPastas vinculada grava em pastas/<id>.json no Historico/diario e preserva GUIDs fora do modelo.
    with _cena_projeto(tmp_path) as (casa, _, sessao, hist, lat, diario, auto):
        sp = SessaoPastas()
        sp.vincular(sessao, hist, lat)

        pid = sp.criar("Estrutura")
        sp.adicionar_itens(pid, [GUID_A, GUID_FORA])
        sp.renomear(pid, "Estrutura Principal")
        sp.adicionar_itens(pid, [GUID_B])

        assert lat.ids("pastas") == [pid]
        assert lat.obter("pastas", pid) == {
            "nome": "Estrutura Principal",
            "ordem": 0,
            "ifc_guids": [GUID_A, GUID_FORA, GUID_B],
        }
        assert pastas_projeto.sem_modelo(sp.pastas(), {GUID_A, GUID_B}) == {pid: [GUID_FORA]}

        regs, avisos = D.ler_diario(str(diario.caminho))
        assert avisos == [] and len(regs) == 5  # base + 4 transacoes

        # Desfazer e refazer restauram o estado no mesmo Historico do projeto
        sp.desfazer()
        assert lat.obter("pastas", pid)["ifc_guids"] == [GUID_A, GUID_FORA]
        sp.refazer()
        assert lat.obter("pastas", pid)["ifc_guids"] == [GUID_A, GUID_FORA, GUID_B]

        # Grava Casa.obim e recarrega em nova SessaoPastas: GUIDs fora do modelo preservados
        auto.gravar_normal_somente_obim()
        lido = obim_zip.ler(casa.with_suffix(".obim"))
        assert lido.lateral.obter("pastas", pid) == {
            "nome": "Estrutura Principal",
            "ordem": 0,
            "ifc_guids": [GUID_A, GUID_FORA, GUID_B],
        }
        sp2 = SessaoPastas()
        sessao2 = SessaoModelo(ifcopenshell.open(str(casa)))
        hist2 = Historico(sessao2, lido.lateral)
        try:
            sp2.vincular(sessao2, hist2, lido.lateral)
            assert [(p.id, p.nome, p.ifc_guids) for p in sp2.pastas()] == [
                (pid, "Estrutura Principal", (GUID_A, GUID_FORA, GUID_B))
            ]
        finally:
            hist2.encerrar()


def test_02_visibilidade_granular_no_lateral_diario_fora_do_desfazer(tmp_path):
    # Spec §1, §3, §6: visibilidade grava deltas granulares no Lateral e diario; fora do desfazer (F2-S01 §4.1).
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, diario, _):
        ctrl, _, vp = _controlador_vis()
        ctrl.vincular(sessao, hist, lat)

        cod_a = ep.codificar_guid_id(GUID_A)
        cod_b = ep.codificar_guid_id(GUID_B)

        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()
        assert lat.obter("visibilidade", f"elem_{cod_a}") == {"guid": GUID_A}
        assert "$" not in f"elem_{cod_a}" and ep.decodificar_guid_id(cod_a) == GUID_A

        _acao_por_texto(ctrl.menu([GUID_B]), "50%").trigger()
        assert lat.obter("visibilidade", f"transp_{cod_b}") == {"guid": GUID_B, "alfa": 0.5}
        assert lat.obter("visibilidade", f"elem_{cod_a}") == {"guid": GUID_A}

        # Delta granular: ocultar GUID_B cria so elem_<cod_b>, sem tocar em elem_<cod_a> no diario
        regs_antes, _ = D.ler_diario(str(diario.caminho))
        _acao_por_texto(ctrl.menu([GUID_C]), "Ocultar categoria").trigger()
        assert lat.obter("visibilidade", "cat_IfcDoor") is not None
        regs_depois, avisos = D.ler_diario(str(diario.caminho))
        assert avisos == [] and len(regs_depois) == len(regs_antes) + 1
        chaves_op = {(c, i) for c, i, _, _ in regs_depois[-1]["lado"]}
        assert chaves_op == {("visibilidade", "cat_IfcDoor")}

        # Isolamento tambem entra como entrada granular `isolamento`
        _acao_por_texto(ctrl.menu([GUID_B]), "Isolar elemento").trigger()
        assert lat.obter("visibilidade", "isolamento") is not None
        assert GUID_B not in ctrl.vis.ocultos() and GUID_C in ctrl.vis.ocultos()

        # Passos de vista (F2-S01 §4.1): cada um no diario, nenhum no desfazer; o estado fica
        regs_fim, avisos = D.ler_diario(str(diario.caminho))
        assert avisos == [] and len(regs_fim) == len(regs_depois) + 1 and regs_fim[-1]["ifc"] == []
        assert ("visibilidade", "isolamento") in {(c, i) for c, i, _, _ in regs_fim[-1]["lado"]}
        assert not hist.pode_desfazer and not hist.pode_refazer
        with sessao.escrever() as esc:
            assert hist.desfazer(esc) is None
        ctrl.aplicar_estado_salvo()
        assert lat.obter("visibilidade", "isolamento") is not None and lat.obter("visibilidade", "cat_IfcDoor") is not None
        assert vp.transparencias == {GUID_B: 0.5} and GUID_B not in vp.ocultos


def test_03_visibilidade_preserva_guids_fora_do_modelo_sem_entrada_fora_modelo(tmp_path):
    # Spec §1: mecanismo unico de GUIDs fora do modelo — sem `visibilidade/fora_modelo`, preservados intactos ao salvar.
    with _cena_projeto(tmp_path) as (casa, _, sessao, hist, lat, _, auto):
        cod_fora = ep.codificar_guid_id(GUID_FORA)
        with sessao.escrever() as esc, hist.transacao(esc, desfazivel=False) as t:
            t.lado.criar("visibilidade", f"elem_{cod_fora}", {"guid": GUID_FORA})
            t.lado.criar("visibilidade", f"transp_{cod_fora}", {"guid": GUID_FORA, "alfa": 0.25})

        ctrl, _, vp = _controlador_vis()
        ctrl.vincular(sessao, hist, lat)
        ctrl.aplicar_estado_salvo()

        assert GUID_FORA not in vp.ocultos and GUID_FORA not in vp.transparencias
        assert "fora_modelo" not in lat.ids("visibilidade")

        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()
        assert lat.obter("visibilidade", f"elem_{cod_fora}") == {"guid": GUID_FORA}
        assert lat.obter("visibilidade", f"transp_{cod_fora}") == {"guid": GUID_FORA, "alfa": 0.25}
        assert "fora_modelo" not in lat.ids("visibilidade")

        auto.gravar_normal_somente_obim()
        lido = obim_zip.ler(casa.with_suffix(".obim"))
        assert lido.lateral.obter("visibilidade", f"elem_{cod_fora}") == {"guid": GUID_FORA}
        assert lido.lateral.obter("visibilidade", f"transp_{cod_fora}") == {"guid": GUID_FORA, "alfa": 0.25}
        assert "fora_modelo" not in lido.lateral.ids("visibilidade")


def test_04_espera_limitada_sessao_ocupada_avisa_modelo_ocupado(tmp_path):
    # Spec §3, §6: acoes de Pastas e Visibilidade usam `sessao.escrever(espera=0.2)` e avisam "Modelo ocupado, tente novamente".
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, _, _):
        avisos_pastas: list[str] = []
        sp = SessaoPastas()
        sp.vincular(sessao, hist, lat, avisar=avisos_pastas.append)

        avisos_vis: list[str] = []
        ctrl, _, vp = _controlador_vis()
        vp.aviso_estado.connect(lambda msg, _ms: avisos_vis.append(msg))
        ctrl.vincular(sessao, hist, lat, avisar=avisos_vis.append)

        segurou = threading.Event()
        soltar = threading.Event()

        def travar_sessao():
            with sessao.escrever():
                segurou.set()
                soltar.wait(timeout=5.0)

        t = threading.Thread(target=travar_sessao, daemon=True)
        t.start()
        assert segurou.wait(timeout=2.0)
        try:
            t0 = time.monotonic()
            sp.criar("Nao Deve Entrar")
            dt_pasta = time.monotonic() - t0
            assert 0.15 <= dt_pasta < 0.8
            assert any("Modelo ocupado, tente novamente" in m for m in avisos_pastas)
            assert lat.ids("pastas") == []

            t1 = time.monotonic()
            _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()
            dt_vis = time.monotonic() - t1
            assert 0.15 <= dt_vis < 0.8
            assert any("Modelo ocupado, tente novamente" in m for m in avisos_vis)
            assert lat.ids("visibilidade") == []
            assert GUID_A not in ctrl.vis.ocultos() and GUID_A not in vp.ocultos
        finally:
            soltar.set()
            t.join(timeout=5.0)
