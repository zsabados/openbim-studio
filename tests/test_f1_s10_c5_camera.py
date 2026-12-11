# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes F1-S10-C5: camera na abertura (primeiro lote, navegacao, distantes, troca/cancelar)."""
from __future__ import annotations

import multiprocessing
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent

from openbim_app import autosave as A, estado_projeto as ep
from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ / "scripts") not in sys.path:
    sys.path.insert(0, str(RAIZ / "scripts"))

from gerar_modelo_grande import gerar  # noqa: E402
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _criar_ifc_com_parede,
    _janela_isolada,
    _patch_abrir_projeto,
)
from test_f1_s10_c3_oraculo_a import _drenar

CAM_SALVA = EstadoCamera(alvo=(10.0, 20.0, 5.0), distancia=42.0, azimute=120.0, elevacao=25.0)
CAM_ANT = EstadoCamera(alvo=(3.0, 4.0, 5.0), distancia=18.0, azimute=35.0, elevacao=12.0)
_ABRIR_ORIGINAL = A.abrir_projeto


def _abrir_em_tmp(tmp_path: Path, c, *args, **kw):
    kw.setdefault("pasta_base", tmp_path)
    return _ABRIR_ORIGINAL(c, *args, **kw)


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _gravar_camera_em_pr(pr, cam: EstadoCamera) -> None:
    lat_ref = ep.gravar_estado_no_lateral(
        Lateral(),
        ep.EstadoProjeto(
            visibilidade={"versao": 1, "ocultos": [], "categorias_ocultas": [], "isolados": None, "transparentes": {}},
            corte=None,
            camera=ep.capturar_camera(cam),
            preferencias=None,
        ),
    )
    with pr.sessao.escrever(espera=1.0) as esc, pr.historico.transacao(esc, desfazivel=False) as t:
        for col in lat_ref.colecoes():
            for ident in lat_ref.ids(col):
                t.lado.criar(col, ident, lat_ref.obter(col, ident))


def _lote(guid: str, mn, mx, feitos=1, total=2, desl=(0.0, 0.0, 0.0)) -> LoteMalha:
    verts = np.zeros(3, dtype=DTYPE_VERTICE)
    verts["pos"] = [mn, [mx[0], mn[1], mn[2]], mx]
    verts["normal"] = [0.0, 0.0, 1.0]
    verts["cor"] = [255, 255, 255, 255]
    indices = np.array([0, 1, 2], dtype=np.uint32)
    objs = np.zeros(1, dtype=DTYPE_OBJETO)
    objs["id_step"] = 1
    objs["guid"] = guid.encode("ascii")
    objs["caixa_min"] = mn
    objs["caixa_max"] = mx
    objs["primeiro_vertice"] = 0
    objs["n_vertices"] = 3
    objs["primeiro_indice"] = 0
    objs["n_indices"] = 3
    return LoteMalha(
        indice_lote=0,
        vertices=verts,
        indices=indices,
        objetos=objs,
        deslocamento=np.asarray(desl, dtype=np.float64),
        produtos_feitos=feitos,
        produtos_total=total,
    )


def _entregar_lote(w, lote: LoteMalha, *, primeiro: bool) -> None:
    w.viewport_3d.adicionar_lote(lote)
    if primeiro:
        w.viewport_3d.carga_primeiro_lote.emit()
    w.viewport_3d.enquadrar()


def _cam_igual(a: EstadoCamera, b: EstadoCamera, tol: float = 1e-4) -> bool:
    return (
        np.allclose(a.alvo, b.alvo, atol=tol)
        and abs(a.distancia - b.distancia) <= tol
        and abs(a.azimute - b.azimute) <= tol
        and abs(a.elevacao - b.elevacao) <= tol
    )


def test_navegou_na_carga_api_e_resets(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        v = w.viewport_3d
        v.resize(400, 300)
        assert v.navegou_na_carga() is False

        # Programa chamando aplicar_camera/transicionar_camera nao conta
        v.aplicar_camera(CAM_SALVA)
        v.transicionar_camera(CAM_ANT, duracao_ms=0)
        assert v.navegou_na_carga() is False

        # Cubo de vistas / comando de vista conta
        v.ir_para_orientacao(45.0, 20.0)
        assert v.navegou_na_carga() is True

        # abrir_ifc zera
        monkeypatch.setattr(v._adaptador, "abrir", lambda *_a, **_k: None)
        monkeypatch.setattr(v._adaptador, "cancelar_carga", lambda: True)
        v.abrir_ifc(tmp_path / "a.ifc")
        assert v.navegou_na_carga() is False

        # Roda do mouse no viewport conta
        s = v._superficie_principal()
        ev = QWheelEvent(
            QPointF(100, 100), QPointF(100, 100),
            QPoint(0, 0), QPoint(0, 120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False,
        )
        v.eventFilter(s, ev)
        assert v.navegou_na_carga() is True

        # cancelar_carga zera
        assert v.cancelar_carga() is True
        assert v.navegou_na_carga() is False


def test_sem_obim_e_sem_toque_perspectiva_e_enquadra_tudo(tmp_path, monkeypatch):
    ifc = tmp_path / "m.ifc"
    gerar(ifc, paredes=1, por_andar=1)
    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        _patch_abrir_projeto(monkeypatch, lambda c, *args, **_k: _abrir_em_tmp(tmp_path, c, *args, **_k))
        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), timeout=15.0)
        cam = w.viewport_3d.estado_camera()
        assert w.viewport_3d.navegou_na_carga() is False
        assert cam.distancia != 3.2
        assert abs(cam.elevacao) > 1.0


def test_girar_apos_primeiro_lote_fim_nao_muda_camera(tmp_path, monkeypatch):
    ifc, _, _ = _criar_ifc_com_parede(tmp_path, "g.ifc")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _patch_abrir_projeto(monkeypatch, lambda c, *args, **_k: _abrir_em_tmp(tmp_path, c, *args, **_k))
        monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda *_a, **_k: None)

        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: w.projeto is not None, timeout=5.0)

        w.viewport_3d._adaptador._timer.start(10000)
        _entregar_lote(w, _lote("G1", (0.0, 0.0, 0.0), (4.0, 4.0, 3.0), 1, 2), primeiro=True)

        # Usuario orbita pelo cubo apos o 1o lote
        w.viewport_3d._orbitar_pelo_cubo(30.0, -10.0)
        assert w.viewport_3d.navegou_na_carga() is True
        cam_usuario = w.viewport_3d.estado_camera()

        # Novo lote distante + fim da carga: nao deve enquadrar nem abrir dialogo
        w.viewport_3d._adaptador._timer.stop()
        _entregar_lote(w, _lote("G2", (5000.0, 5000.0, 0.0), (5002.0, 5002.0, 3.0), 2, 2), primeiro=False)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _drenar()

        assert w.viewport_3d._dialogo is None
        assert _cam_igual(w.viewport_3d.estado_camera(), cam_usuario)


def test_camera_salva_aplicada_no_primeiro_lote_e_mantida_no_fim(tmp_path, monkeypatch):
    ifc, _, _ = _criar_ifc_com_parede(tmp_path, "salva.ifc")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        def _fake_abrir(c, *args, **_k):
            pr = _abrir_em_tmp(tmp_path, c, *args, **_k)
            _gravar_camera_em_pr(pr, CAM_SALVA)
            return pr

        _patch_abrir_projeto(monkeypatch, _fake_abrir)
        monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda *_a, **_k: None)

        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: w.projeto is not None, timeout=5.0)

        w.viewport_3d._adaptador._timer.start(10000)
        _entregar_lote(w, _lote("S1", (0.0, 0.0, 0.0), (2.0, 2.0, 2.0), 1, 2, desl=(100.0, 200.0, 0.0)), primeiro=True)
        cam_lote1 = w.viewport_3d.estado_camera()
        assert _cam_igual(cam_lote1, CAM_SALVA)

        w.viewport_3d._adaptador._timer.stop()
        _entregar_lote(w, _lote("S2", (5000.0, 5000.0, 0.0), (5002.0, 5002.0, 2.0), 2, 2, desl=(100.0, 200.0, 0.0)), primeiro=False)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _drenar()

        assert w.viewport_3d._dialogo is None
        assert _cam_igual(w.viewport_3d.estado_camera(), cam_lote1)


def test_navegou_antes_do_ligar_ignora_camera_salva(tmp_path, monkeypatch):
    ifc, _, _ = _criar_ifc_com_parede(tmp_path, "antes.ifc")
    iniciou, liberar = threading.Event(), threading.Event()
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        def _fake_abrir(c, *args, **_k):
            iniciou.set()
            liberar.wait(timeout=5.0)
            pr = _abrir_em_tmp(tmp_path, c, *args, **_k)
            _gravar_camera_em_pr(pr, CAM_SALVA)
            return pr

        _patch_abrir_projeto(monkeypatch, _fake_abrir)
        monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda *_a, **_k: None)

        w.abrir_projeto_ui(ifc)
        assert _aguardar(iniciou.is_set, timeout=5.0)

        w.viewport_3d._adaptador._timer.start(10000)
        _entregar_lote(w, _lote("A1", (0.0, 0.0, 0.0), (4.0, 4.0, 3.0), 1, 2), primeiro=True)
        w.viewport_3d.ir_para_orientacao(90.0, 10.0)
        assert _aguardar(lambda: abs(w.viewport_3d.estado_camera().azimute - 90.0) < 1e-4, timeout=2.0)
        cam_usuario = w.viewport_3d.estado_camera()

        liberar.set()
        assert _aguardar(lambda: w.projeto is not None, timeout=5.0)
        assert _cam_igual(w.viewport_3d.estado_camera(), cam_usuario)

        w.viewport_3d._adaptador._timer.stop()
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _drenar()
        assert _cam_igual(w.viewport_3d.estado_camera(), cam_usuario)


def test_sem_dialogo_distantes_durante_carga_e_com_camera_salva(tmp_path, monkeypatch):
    ifc, _, _ = _criar_ifc_com_parede(tmp_path, "dist.ifc")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = True
        w.viewport_3d.mostrar_dialogos = True
        _patch_abrir_projeto(monkeypatch, lambda c, *args, **_k: _abrir_em_tmp(tmp_path, c, *args, **_k))
        monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda *_a, **_k: None)

        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: w.projeto is not None, timeout=5.0)

        # Durante a carga (_timer ativo): mesmo com distantes no 1o lote, sem dialogo
        w.viewport_3d._adaptador._timer.start(10000)
        w.viewport_3d.adicionar_lote(_lote("D1", (0.0, 0.0, 0.0), (2.0, 2.0, 2.0), 1, 2))
        _entregar_lote(w, _lote("D2", (9000.0, 9000.0, 0.0), (9002.0, 9002.0, 2.0), 2, 2), primeiro=True)
        assert w.viewport_3d._dialogo is None

        w.viewport_3d._adaptador._timer.stop()
        w.viewport_3d._orbitar_pelo_cubo(15.0, 5.0)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _drenar()
        w.viewport_3d.enquadrar()
        assert w.viewport_3d._dialogo is None


def test_troca_e_cancelar_voltam_com_camera_anterior(tmp_path, monkeypatch):
    ifc_a, _, _ = _criar_ifc_com_parede(tmp_path, "a.ifc")
    ifc_b, _, _ = _criar_ifc_com_parede(tmp_path, "b.ifc")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        def _fake_abrir(c, *args, **_k):
            pr = _abrir_em_tmp(tmp_path, c, *args, **_k)
            if Path(c).name == "b.ifc":
                _gravar_camera_em_pr(pr, CAM_SALVA)
            return pr

        _patch_abrir_projeto(monkeypatch, _fake_abrir)
        monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda *_a, **_k: None)

        w.abrir_projeto_ui(ifc_a)
        assert _aguardar(lambda: w.projeto is not None, timeout=5.0)
        _entregar_lote(w, _lote("A1", (0.0, 0.0, 0.0), (2.0, 2.0, 2.0), 1, 1), primeiro=True)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _drenar()

        w.viewport_3d.aplicar_camera(CAM_ANT)
        assert _cam_igual(w.viewport_3d.estado_camera(), CAM_ANT)

        # Troca para B: no 1o lote de B aplica CAM_SALVA; ao cancelar, volta para A com CAM_ANT
        w.abrir_projeto_ui(ifc_b)
        assert _aguardar(lambda: w.projeto is not None and Path(w.projeto.caminho).name == "b.ifc", timeout=5.0)
        _entregar_lote(w, _lote("B1", (0.0, 0.0, 0.0), (3.0, 3.0, 3.0), 1, 2), primeiro=True)
        assert _cam_igual(w.viewport_3d.estado_camera(), CAM_SALVA)

        assert w.cancelar_abertura() is True
        assert w.projeto is not None and Path(w.projeto.caminho).name == "a.ifc"

        _entregar_lote(w, _lote("A1", (0.0, 0.0, 0.0), (2.0, 2.0, 2.0), 1, 1), primeiro=True)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _drenar()
        assert _cam_igual(w.viewport_3d.estado_camera(), CAM_ANT)


def test_fio_real_camera_salva_no_primeiro_lote(tmp_path, monkeypatch):
    ifc = tmp_path / "fio.ifc"
    gerar(ifc, paredes=1, por_andar=1)  # precisa de geometria: o carregador real tem de gerar lote
    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        pr = _abrir_em_tmp(tmp_path, ifc, lambda *_a, **_k: False)
        _gravar_camera_em_pr(pr, CAM_SALVA)
        pr.autosave.gravar_normal()
        w._encerrar_projeto(pr)
        assert ifc.with_suffix(".obim").is_file()
        _patch_abrir_projeto(monkeypatch, lambda c, *args, **_k: _abrir_em_tmp(tmp_path, c, *args, **_k))

        # Segura o passo real ate o projeto ligar: senao o fim da carga poderia mascarar o 1o lote
        ad = w.viewport_3d._adaptador
        ad._timer.timeout.disconnect()
        ad._timer.timeout.connect(lambda: w.projeto is not None and ad._passo())
        cams = []  # progresso sai logo apos o 1o lote, antes do fim da carga
        ad.progresso.connect(lambda *_: cams.append(w.viewport_3d.estado_camera()))

        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: cams and not w.abertura_em_curso(), timeout=15.0)
        assert _cam_igual(cams[0], CAM_SALVA)
        assert _cam_igual(w.viewport_3d.estado_camera(), CAM_SALVA)
