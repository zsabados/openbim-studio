# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C5 parte B: PainelViewport3D (corte 3D no Historico, camera fora) e `*`.

Contrato exigido para F1-S08-C5 (spec secoes 1, 2, 3 e 6):
1. `openbim_app.viewport.painel_3d.PainelViewport3D`:
   - `estado_corte_completo() -> dict`: retorna dict JSON puro no formato de `corte/atual.json`:
     `{"versao": 1, "ativo": bool, "modo": "caixa"|"plano", "caixa": {"min": [x,y,z], "max": [x,y,z]}|None, "plano": [nx,ny,nz,d]|None}`.
   - `restaurar_corte(dados: dict | None) -> None`: restaura `_corte_ativo`, `_corte_modo`,
     `_corte_caixa` e `_corte_plano` a partir do formato de `corte/atual.json` (ou neutro se None),
     aplica ao motor/botoes e NAO grava novo passo no `Historico`.
   - `vincular_corte(sessao, historico, lateral, *, avisar=None) -> None`: grava `corte/atual`
     no `Lateral` via `sessao.escrever(espera=0.2)` + `historico.transacao(esc)` sempre que o
     corte mudar de forma consolidada (ligar, desligar, redefinir, plano definido, e UMA unica
     vez ao soltar o mouse no arraste de alca — nunca durante `MouseMove`).
   - Em `ModeloOcupado`, nao trava a tela, nao corrompe o `Lateral`, reverte o corte no painel
     para o estado do `Lateral` e envia `"Modelo ocupado, tente novamente"` em `aviso_estado`
     (e `avisar` se informado).
   - Movimentos de camera (`aplicar_camera`, `ir_para_orientacao`, `_orbitar_pelo_cubo`) ficam
     FORA do `Historico`, fora do diario e NAO marcam modificado (`*`).
2. `openbim_app.autosave.Autosave`:
   - Propriedade `modificado: bool` (`*`): `False` ao abrir limpo; vira `True` quando entra
     transacao de visibilidade/corte/pastas via `anotar`; continua `True` apos autosave
     (`salvar_somente_obim`); volta para `False` apos `gravar_normal_somente_obim()` (Ctrl+S);
     nunca vira `True` por movimento de camera.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import numpy as np
import pytest
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from openbim_app import autosave as A, diario as D
from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral
from openbim_app.pastas_sessao import SessaoPastas
from openbim_app.sessao_modelo import SessaoModelo
from openbim_app.transacao import Historico
from openbim_app.viewport import corte_3d
from openbim_app.viewport.painel_3d import PainelViewport3D
from openbim_app.visibilidade_controle import ControladorVisibilidade

GUID_A = "ab$cdefghijklmnopqr$st"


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
    auto = A.Autosave(sessao, hist, lat, diario, "lado-c5-b", casa, pasta_base=base, ifc_meta=meta, chave_pasta=chave)
    ref.append(auto)
    try:
        yield casa, meta, sessao, hist, lat, diario, auto
    finally:
        auto.parar(); diario.fechar(); hist.encerrar()  # noqa: E702


class _CenaFake:
    def __init__(self) -> None:
        self.planos, self.linhas = [], None

    def definir_corte(self, planos) -> None: self.planos = list(planos)  # noqa: E704
    def definir_linhas(self, seg, cor) -> None: self.linhas = (seg, cor)  # noqa: E704
    def definir_camera(self, *_a) -> None: pass  # noqa: E704
    def parar(self) -> None: pass  # noqa: E704

    def raio(self, x: float, _y: float):
        # Raio obliquo que passa por (x, 5.0, 5.0) com t=10 e |d_x|=0.5 (dentro de [0.05, 0.98])
        return ((float(x) + 5.0, 13.66, 5.0), (-0.5, -0.866, 0.0))


@contextmanager
def _painel_com_caixa():
    _app()
    painel = PainelViewport3D()
    painel.mostrar_dialogos = False
    painel._cena = _CenaFake()
    painel._caixas[GUID_A] = (np.array([0.0, 0.0, 0.0]), np.array([10.0, 10.0, 10.0]))
    try:
        yield painel
    finally:
        painel.fechar()


def _ev_mouse(tipo, x: float, button, buttons) -> QMouseEvent:
    pt = QPointF(x, 5.0)
    return QMouseEvent(tipo, pt, pt, button, buttons, Qt.KeyboardModifier.NoModifier)


def test_05_corte_arraste_consolida_ao_soltar_mouse_e_desfazer_refazer(tmp_path):
    # Spec §3, §6: arraste de alca consolida 1 transacao no Historico/diario ao soltar o mouse; desfazer/refazer restauram corte.
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, diario, _), _painel_com_caixa() as painel:
        painel.vincular_corte(sessao, hist, lat)
        painel.ligar_corte("caixa")
        estado_inicial = painel.estado_corte_completo()
        assert lat.obter("corte", "atual") == estado_inicial

        regs_apos_ligar, avisos = D.ler_diario(str(diario.caminho))
        assert avisos == [] and len(regs_apos_ligar) == 2  # base + ligar_corte

        x_face = estado_inicial["caixa"]["max"][0]
        assert painel._processar_evento_alca(
            _ev_mouse(QEvent.Type.MouseButtonPress, x_face, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        )
        # 5 movimentos durante o arraste: ZERO novos registros no diario/Historico
        for passo in range(1, 6):
            assert painel._processar_evento_alca(
                _ev_mouse(QEvent.Type.MouseMove, x_face - passo, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
            )
            regs_meio, _ = D.ler_diario(str(diario.caminho))
            assert len(regs_meio) == len(regs_apos_ligar)

        # Soltar o mouse consolida EXATAMENTE 1 transacao no Historico e no diario
        assert painel._processar_evento_alca(
            _ev_mouse(QEvent.Type.MouseButtonRelease, x_face - 5.0, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        )
        regs_fim, avisos = D.ler_diario(str(diario.caminho))
        assert avisos == [] and len(regs_fim) == len(regs_apos_ligar) + 1
        estado_arrastado = painel.estado_corte_completo()
        assert estado_arrastado["caixa"]["max"][0] == pytest.approx(x_face - 5.0, abs=1e-4)
        assert lat.obter("corte", "atual") == estado_arrastado

        # Desfazer volta a caixa inicial; refazer volta a caixa arrastada
        with sessao.escrever() as esc:
            hist.desfazer(esc)
        painel.restaurar_corte(lat.obter("corte", "atual"))
        assert painel.estado_corte_completo() == estado_inicial

        with sessao.escrever() as esc:
            hist.refazer(esc)
        painel.restaurar_corte(lat.obter("corte", "atual"))
        assert painel.estado_corte_completo() == estado_arrastado


def test_06_corte_espera_limitada_sessao_ocupada_avisa_modelo_ocupado(tmp_path):
    # Spec §3, §6: corte usa `sessao.escrever(espera=0.2)`; sessao ocupada avisa "Modelo ocupado, tente novamente".
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, _, _), _painel_com_caixa() as painel:
        avisos: list[str] = []
        painel.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
        painel.vincular_corte(sessao, hist, lat, avisar=avisos.append)

        segurou = threading.Event()
        soltar = threading.Event()

        def travar():
            with sessao.escrever():
                segurou.set()
                soltar.wait(timeout=5.0)

        t = threading.Thread(target=travar, daemon=True)
        t.start()
        assert segurou.wait(timeout=2.0)
        try:
            t0 = time.monotonic()
            painel.ligar_corte("caixa")
            dt = time.monotonic() - t0
            assert 0.15 <= dt < 0.8
            assert any("Modelo ocupado, tente novamente" in m for m in avisos)
            assert lat.obter("corte", "atual") is None
            assert not hist.pode_desfazer
            assert painel.estado_corte()["ativo"] is False
            assert painel.estado_corte()["planos"] == []
        finally:
            soltar.set()
            t.join(timeout=5.0)


def test_07_ida_e_volta_estado_corte_completo_restaurar_corte_e_corte_atual_json(tmp_path):
    # Spec §1, §6: ida e volta de estado_corte_completo/restaurar_corte igual ao corte/atual.json em Casa.obim.
    with _cena_projeto(tmp_path) as (casa, _, sessao, hist, lat, _, auto), _painel_com_caixa() as p1, _painel_com_caixa() as p2:
        p1.vincular_corte(sessao, hist, lat)
        p1.ligar_corte("caixa")
        esperado_caixa = p1.estado_corte_completo()
        assert set(esperado_caixa) == {"versao", "ativo", "modo", "caixa", "plano"}
        assert esperado_caixa["versao"] == 1 and esperado_caixa["ativo"] is True
        assert esperado_caixa["modo"] == "caixa" and esperado_caixa["plano"] is None
        assert set(esperado_caixa["caixa"]) == {"min", "max"}

        auto.gravar_normal_somente_obim()
        with zipfile.ZipFile(casa.with_suffix(".obim")) as zf:
            no_zip = json.loads(zf.read("corte/atual.json").decode("utf-8"))
        assert no_zip == esperado_caixa

        p2.vincular_corte(sessao, hist, lat)
        rev_antes = hist.revisao
        p2.restaurar_corte(no_zip)
        assert p2.estado_corte_completo() == esperado_caixa
        assert p2.estado_corte()["planos"] == corte_3d.planos_da_caixa(
            esperado_caixa["caixa"]["min"], esperado_caixa["caixa"]["max"]
        )
        assert hist.revisao == rev_antes  # restaurar_corte nao gera transacao

        # Tambem cobre modo "plano" e corte desligado
        plano_dados = {
            "versao": 1,
            "ativo": True,
            "modo": "plano",
            "caixa": esperado_caixa["caixa"],
            "plano": [0.0, 1.0, 0.0, -2.5],
        }
        p2.restaurar_corte(plano_dados)
        assert p2.estado_corte_completo() == plano_dados
        assert p2.estado_corte()["planos"] == [(0.0, 1.0, 0.0, -2.5)]

        p2.restaurar_corte({**plano_dados, "ativo": False})
        assert p2.estado_corte_completo()["ativo"] is False
        assert p2.estado_corte()["planos"] == []


def test_08_camera_fora_do_historico_e_sem_marcar_modificado(tmp_path):
    # Spec §1, §3: mover camera nao cria passo no Historico, nao grava no diario, nao marca `*`, e Ctrl+Z nao desfaz camera.
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, diario, auto), _painel_com_caixa() as painel:
        painel.vincular_corte(sessao, hist, lat)
        cam_nova = EstadoCamera(alvo=(1.0, 2.0, 3.0), distancia=15.0, azimute=60.0, elevacao=25.0)
        painel.aplicar_camera(cam_nova)
        painel._orbitar_pelo_cubo(10.0, -5.0)

        assert hist.pode_desfazer is False
        assert auto.modificado is False
        assert lat.obter("camera", "atual") is None
        regs, avisos = D.ler_diario(str(diario.caminho))
        assert avisos == [] and len(regs) == 1  # apenas registro base

        # Faz passo de corte, move camera de novo, desfaz: corte volta, camera permanece
        painel.ligar_corte("caixa")
        cam_pos_corte = EstadoCamera(alvo=(4.0, 5.0, 6.0), distancia=20.0, azimute=-30.0, elevacao=40.0)
        painel.aplicar_camera(cam_pos_corte)
        with sessao.escrever() as esc:
            hist.desfazer(esc)
        painel.restaurar_corte(lat.obter("corte", "atual"))
        assert painel.estado_corte()["ativo"] is False
        assert painel.estado_camera().alvo == pytest.approx(cam_pos_corte.alvo)
        assert painel.estado_camera().azimute == pytest.approx(cam_pos_corte.azimute)


class _ArvMin:
    def definir_visibilidade(self, _v) -> None: pass  # noqa: E704
    def atualizar_visibilidade(self) -> None: pass  # noqa: E704


class _PainelMin(QObject):
    menu_contexto_pedido = Signal(tuple, object)
    def modelo_arvore(self): return _ArvMin()  # noqa: E704


class _VpMin(QObject):
    corte_mudou = Signal()
    aviso_estado = Signal(str, int)
    def definir_ocultos(self, _g) -> None: pass  # noqa: E704
    def definir_transparencias(self, _t) -> None: pass  # noqa: E704


def test_09_modificado_liga_por_pastas_visibilidade_corte_limpa_ao_salvar_nao_marca_por_camera(tmp_path):
    # Spec §2, §3: `*` (modificado) marca em pastas/visibilidade/corte, autosave nao limpa, salvar limpa, camera nao marca.
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, _, auto), _painel_com_caixa() as painel:
        sp = SessaoPastas()
        sp.vincular(sessao, hist, lat)
        ctrl = ControladorVisibilidade(_PainelMin(), _VpMin())
        ctrl.definir_modelo({GUID_A: ("Parede", "IfcWall")}, com_desenho=[GUID_A])
        ctrl.vincular(sessao, hist, lat)
        painel.vincular_corte(sessao, hist, lat)

        assert auto.modificado is False
        painel.aplicar_camera(EstadoCamera(alvo=(2.0, 0.0, 0.0), distancia=8.0, azimute=10.0, elevacao=15.0))
        assert auto.modificado is False

        sp.criar("Pavimento 1")
        assert auto.modificado is True
        assert auto.salvar_somente_obim() is True
        assert auto.modificado is True  # autosave de 5 min nao limpa `*`
        auto.gravar_normal_somente_obim()
        assert auto.modificado is False

        menu = ctrl.menu([GUID_A])
        next(a for a in menu.actions() if a.text().startswith("Ocultar elemento")).trigger()
        assert auto.modificado is True
        auto.gravar_normal_somente_obim()
        assert auto.modificado is False

        painel.ligar_corte("caixa")
        assert auto.modificado is True
        auto.gravar_normal_somente_obim()
        assert auto.modificado is False

        painel.aplicar_camera(EstadoCamera(alvo=(9.0, 1.0, 1.0), distancia=12.0, azimute=45.0, elevacao=20.0))
        assert auto.modificado is False
