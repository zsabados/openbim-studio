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
    meta = {
        "ifc_name": nome,
        "ifc_sha256": hashlib.sha256(bruto).hexdigest(),
        "ifc_size": len(bruto),
        "ifc_project_globalid": gid,
    }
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
    auto = A.Autosave(sessao, hist, lat, diario, "lado-c5-c", casa, pasta_base=base, ifc_meta=meta, chave_pasta=chave)
    ref.append(auto)
    try:
        yield casa, meta, sessao, hist, lat, diario, auto
    finally:
        auto.parar(); diario.fechar(); hist.encerrar()  # noqa: E702


class _ArvoreFake:
    def definir_visibilidade(self, _vis) -> None: pass  # noqa: E704
    def atualizar_visibilidade(self) -> None: pass  # noqa: E704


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
    def _buscar(m):
        for act in m.actions():
            if act.text().startswith(prefixo):
                return act
            sub = act.menu()
            if sub is not None:
                achada = _buscar(sub)
                if achada is not None:
                    return achada
        return None

    achada = _buscar(menu)
    if achada is None:
        raise AssertionError(f"Acao {prefixo!r} nao encontrada no menu")
    return achada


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


def _fechar_projeto(pr) -> None:
    if pr.autosave is not None:
        pr.autosave.parar()
    if pr.diario is not None:
        pr.diario.fechar()
    pr.historico.encerrar()
    if pr.trava is not None:
        pr.trava.soltar()


def test_10_visibilidade_mostrar_elemento_mostrar_tudo_e_opaco_apagam_sem_tocar_fora_modelo(tmp_path):
    # Spec §1, §3: Mostrar elemento, Mostrar tudo e 100% (opaco) apagam entradas no Lateral e preservam GUIDs fora do modelo.
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, diario, _):
        cod_a = ep.codificar_guid_id(GUID_A)
        cod_b = ep.codificar_guid_id(GUID_B)
        cod_fora = ep.codificar_guid_id(GUID_FORA)
        with sessao.escrever() as esc, hist.transacao(esc, desfazivel=False) as t:
            t.lado.criar("visibilidade", f"elem_{cod_fora}", {"guid": GUID_FORA})
            t.lado.criar("visibilidade", f"transp_{cod_fora}", {"guid": GUID_FORA, "alfa": 0.25})

        ctrl, _, vp = _controlador_vis()
        ctrl.vincular(sessao, hist, lat)
        ctrl.aplicar_estado_salvo()

        # Ocultar elemento -> Mostrar elemento apaga elem_<A> sem tocar em fora do modelo
        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()
        assert lat.obter("visibilidade", f"elem_{cod_a}") == {"guid": GUID_A}
        _acao_por_texto(ctrl.menu([GUID_A]), "Mostrar elemento").trigger()
        assert lat.obter("visibilidade", f"elem_{cod_a}") is None
        assert GUID_A not in vp.ocultos
        assert lat.obter("visibilidade", f"elem_{cod_fora}") == {"guid": GUID_FORA}
        assert lat.obter("visibilidade", f"transp_{cod_fora}") == {"guid": GUID_FORA, "alfa": 0.25}

        # 50% -> 100% (opaco) apaga transp_<B> sem tocar em transp_<fora>
        _acao_por_texto(ctrl.menu([GUID_B]), "50%").trigger()
        assert lat.obter("visibilidade", f"transp_{cod_b}") == {"guid": GUID_B, "alfa": 0.5}
        _acao_por_texto(ctrl.menu([GUID_B]), "100% (opaco)").trigger()
        assert lat.obter("visibilidade", f"transp_{cod_b}") is None
        assert GUID_B not in vp.transparencias
        assert lat.obter("visibilidade", f"transp_{cod_fora}") == {"guid": GUID_FORA, "alfa": 0.25}

        # Oculta elemento + categoria -> Mostrar tudo apaga ambos e preserva elem_<fora> e transp_<fora>
        _acao_por_texto(ctrl.menu([GUID_A]), "Ocultar elemento").trigger()
        _acao_por_texto(ctrl.menu([GUID_C]), "Ocultar categoria").trigger()
        assert lat.obter("visibilidade", f"elem_{cod_a}") == {"guid": GUID_A}
        assert lat.obter("visibilidade", "cat_IfcDoor") is not None

        _acao_por_texto(ctrl.menu([GUID_A]), "Mostrar tudo").trigger()
        assert lat.obter("visibilidade", f"elem_{cod_a}") is None
        assert lat.obter("visibilidade", "cat_IfcDoor") is None
        assert vp.ocultos == []
        assert lat.obter("visibilidade", f"elem_{cod_fora}") == {"guid": GUID_FORA}
        assert lat.obter("visibilidade", f"transp_{cod_fora}") == {"guid": GUID_FORA, "alfa": 0.25}
        assert "fora_modelo" not in lat.ids("visibilidade")

        # "Mostrar tudo" e passo de vista (F2-S01 §4.1): fora do desfazer, a remocao esta no diario
        regs, avisos = D.ler_diario(str(diario.caminho))
        assert avisos == [] and regs[-1]["ifc"] == []
        assert {(c, i) for c, i, _, novo in regs[-1]["lado"] if novo is None} == {("visibilidade", f"elem_{cod_a}"), ("visibilidade", "cat_IfcDoor")}
        assert not hist.pode_desfazer
        with sessao.escrever() as esc:
            assert hist.desfazer(esc) is None
        assert lat.obter("visibilidade", f"elem_{cod_a}") is None


def test_11_popover_camadas_grava_delta_granular_no_lateral_e_diario(tmp_path):
    # Spec §1, §3: acao no popover Camadas (sinal `mudou`) gera 1 registro granular no Lateral e no diario.
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, diario, _):
        ctrl, _, vp = _controlador_vis()
        ctrl.vincular(sessao, hist, lat)

        pop = ctrl.popover()
        assert pop is not None
        try:
            item_porta = next(
                pop.lista.item(i)
                for i in range(pop.lista.count())
                if pop.lista.item(i).data(Qt.ItemDataRole.UserRole) == "IfcDoor"
            )
            regs_antes, _ = D.ler_diario(str(diario.caminho))
            item_porta.setCheckState(Qt.CheckState.Unchecked)

            assert lat.obter("visibilidade", "cat_IfcDoor") is not None
            assert GUID_C in vp.ocultos
            regs_depois, avisos = D.ler_diario(str(diario.caminho))
            assert avisos == [] and len(regs_depois) == len(regs_antes) + 1
            chaves_op = {(c, i) for c, i, _, _ in regs_depois[-1]["lado"]}
            assert chaves_op == {("visibilidade", "cat_IfcDoor")}

            # Reexibir a categoria pelo popover remove a entrada em mais 1 registro granular
            item_porta.setCheckState(Qt.CheckState.Checked)
            assert lat.obter("visibilidade", "cat_IfcDoor") is None
            assert GUID_C not in vp.ocultos
            regs_fim, avisos = D.ler_diario(str(diario.caminho))
            assert avisos == [] and len(regs_fim) == len(regs_depois) + 1
            chaves_op2 = {(c, i) for c, i, _, _ in regs_fim[-1]["lado"]}
            assert chaves_op2 == {("visibilidade", "cat_IfcDoor")}
        finally:
            pop.close()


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
