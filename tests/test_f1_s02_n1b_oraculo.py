# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N1b (T3): PainelViewport3D (motor duplo) e ligacao na MainWindow.

CONTRATO (nao mudar sem revisao):
- Ganchos de `openbim_app.viewport.painel_3d` buscados NA construcao: `_carregar_obimcore()` (modulo ou None) e
  `_nome_plataforma()` (padrao `QGuiApplication.platformName()`). Em "offscreen" ou "minimal" nao cria Cena. Fora
  disso: `Cena(gl=sys.platform != "win32")`, `wrapInstance(cena.viewport_ptr(), QWidget)` no layout, `cena.iniciar()`.
  Modulo None ou excecao em Cena/wrapInstance/iniciar: reserva `CuboViewport(girar=False)` como UNICO widget do layout,
  sem `registro._avisar` nem `QMessageBox`; falha de `iniciar()` vai a `registro.log.warning`. Tamanho minimo positivo.
- `AdaptadorCarga(alvo, parent=painel)`; `alvo` = proxy (nem motor nem painel) que chama limpar/adicionar_lote/enquadrar
  do painel e repete `contexto_perdido` do CuboViewport so com o painel aberto. `carga_progresso(int, int)`,
  `carga_terminou(object)`, `carga_erro(str)` repetem o adaptador. `bytes_memoria`: `bytes_copia` (obimcore) ou
  `bytes_gpu` (qrhi), mais as chaves do motor.
- `fechar()` idempotente: desconecta `aboutToQuit -> adaptador.cancelar` na hora, corta o repasse, anula `_reabrir`
  enfileirado, cancela a carga ANTES de `cena.parar()`; depois disso `abrir_ifc` nao carrega.
- `MainWindow`: `closeEvent` chama `viewport_3d.fechar()`; `open_ifc` so chama `abrir_ifc` se `count_by_class` passou;
  `resumo_texto()` da o `format_summary`; `carga_erro` vai a `last_error` e `statusBar` (sem dialogo).
MUTANTES -> teste que mata. test_offscreen_nao_cria_cena_e_nao_abre_dialogo: M1 Cena antes da plataforma, Ma sem
"minimal", Mc sem girar=False, M8 dialogo. test_gl_por_plataforma: M2 gl fixo, Md gl so no linux.
test_fechar_desconecta_about_to_quit_e_idempotente: M3 aboutToQuit vazado, Mf parar antes de cancelar.
test_close_event_chama_fechar: M4. test_carga_passa_pelo_proxy_do_painel: M5. test_contexto_perdido_reabre_*:
M6 `_reabrir` vivo, Me repasse sem guarda. test_estatisticas_*: M7 sem bytes_memoria, Mb bytes_copia no qrhi.
test_fechar_durante_carga_real_sem_orfao: M9. test_reserva_*: Ra iniciar falho deixa 2 widgets ou nao loga.
test_open_ifc_invalido_sem_filho: Rb carga_erro solto na janela.
"""
import gc
import importlib
import multiprocessing
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import SIGNAL, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from openbim_app import registro
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi import adaptador as mod_adaptador
from openbim_app.viewport.viewport_qrhi.adaptador import AdaptadorCarga
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport


@pytest.fixture
def gerar_ifc(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent / "scripts"))
    return importlib.import_module("gerar_modelo_grande").gerar


def _painel_mod():
    try:
        return importlib.import_module("openbim_app.viewport.painel_3d")
    except ImportError as exc:
        pytest.fail(f"openbim_app.viewport.painel_3d ausente: {exc}")


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def novo(qapp):
    criados = []
    yield lambda m=None: criados.append((m or _painel_mod()).PainelViewport3D()) or criados[-1]
    for p in criados:
        if shiboken6.isValid(p):
            p.fechar()
            p.deleteLater()
    _rodar(qapp, 0.05)


def _esperar(app, cond, seg=60.0):
    fim = time.perf_counter() + seg
    while not cond() and time.perf_counter() < fim:
        app.processEvents()
        time.sleep(0.005)
    return cond()


def _rodar(app, seg): _esperar(app, lambda: False, seg)  # noqa: E704


def _receptores_quit(app):
    gc.collect()
    return app.receivers(SIGNAL("aboutToQuit()"))


def _lote(desl=(0.0, 0.0, 0.0)):
    """1 objeto, 3 vertices, 1 triangulo, caixa local de (0,0,0) a (2,2,0)."""
    v = np.zeros(3, dtype=DTYPE_VERTICE)
    v["pos"] = [(0, 0, 0), (2, 0, 0), (0, 2, 0)]
    o = np.zeros(1, dtype=DTYPE_OBJETO)
    o[0] = (7, b"0" * 22, 0, 3, 0, 3, (0, 0, 0), (2, 2, 0))
    return LoteMalha(0, v, np.array([0, 1, 2], np.uint32), o, np.array(desl, np.float64), 1, 1)


class _CenaFalsa:
    """Imita obimcore.Cena: contem um QWidget real (sem pai) para o wrapInstance."""
    criadas, ordem = [], []
    falhar = falhar_iniciar = False

    def __init__(self, *args, **kw):
        if _CenaFalsa.falhar:
            raise RuntimeError("sem placa")
        self.gl = kw["gl"] if "gl" in kw else args[0]
        self.w = QWidget()
        self.chamadas, self.lotes, self.cameras = [], [], []
        _CenaFalsa.criadas.append(self)

    def viewport_ptr(self): return shiboken6.getCppPointer(self.w)[0]  # noqa: E704
    def adicionar_lote(self, lote): return self.lotes.append(lote) or len(self.lotes)  # noqa: E704
    def definir_camera(self, *a, **kw): self.cameras.append(kw.get("alvo", a[0] if a else None))  # noqa: E704

    def estatisticas(self):
        n = len(self.lotes)
        return {"bytes_copia": 1234 * n, "bytes_gpu": 99, "lotes": n, "triangulos": n, "vertices": 3 * n, "geracao": 9}

    def __getattr__(self, nome):  # so os metodos da Cena real que o painel usa; nada de sinal inventado
        if nome not in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao"):
            raise AttributeError(nome)
        if nome == "iniciar" and _CenaFalsa.falhar_iniciar:  # erro do C++ ao ligar a thread de desenho
            return lambda: (_ for _ in ()).throw(RuntimeError("iniciar falhou"))
        return lambda *a, **k: (self.chamadas.append(nome), _CenaFalsa.ordem.append(nome))


def _com_obimcore(monkeypatch, plataforma="xcb"):
    m = _painel_mod()
    _CenaFalsa.criadas, _CenaFalsa.ordem, _CenaFalsa.falhar, _CenaFalsa.falhar_iniciar = [], [], False, False
    if plataforma:
        monkeypatch.setattr(m, "_nome_plataforma", lambda: plataforma)
    monkeypatch.setattr(m, "_carregar_obimcore", lambda: SimpleNamespace(Cena=_CenaFalsa))
    return m


class _CarregadorFalso:
    instancias = []

    def __init__(self, caminho, **opcoes):
        self.saidas = [_lote(), ResumoCarga("concluido", None, 1, 1, 1, 3, 1)]
        _CarregadorFalso.instancias.append(self)

    def iniciar(self): pass  # noqa: E704
    def cancelar(self): self.saidas = _CenaFalsa.ordem.append("cancelar") or []  # noqa: E704
    def aguardar(self, timeout=None): return True  # noqa: E704
    def obter(self, timeout=0.0): return self.saidas.pop(0) if self.saidas else None  # noqa: E704


@pytest.fixture
def carregador_falso(monkeypatch):
    _CarregadorFalso.instancias = []
    monkeypatch.setattr(mod_adaptador, "CarregadorMalhas", _CarregadorFalso)
    return _CarregadorFalso


def _sem_orfaos():
    vivas = [t for t in threading.enumerate() if t.name == "carregador-malhas" and t.is_alive()]
    return vivas == [] and multiprocessing.active_children() == []


def _espia(monkeypatch, cls, nome):
    original, chamadas = getattr(cls, nome), []
    monkeypatch.setattr(cls, nome, lambda self, *a, **k: (chamadas.append(a), original(self, *a, **k))[1])
    return chamadas


@pytest.mark.parametrize("plataforma", ["offscreen", "minimal"])
def test_offscreen_nao_cria_cena_e_nao_abre_dialogo(qapp, novo, monkeypatch, plataforma):
    m = _com_obimcore(monkeypatch, plataforma=plataforma)
    dialogos = []
    monkeypatch.setattr(registro, "_avisar", lambda *a: dialogos.append(a))
    for nome in ("critical", "warning", "information", "exec", "open"):
        monkeypatch.setattr(QMessageBox, nome, lambda *a, **k: dialogos.append(a))
    assert m._nome_plataforma() == plataforma
    p = novo(m)
    assert _CenaFalsa.criadas == [], "em offscreen a Cena nao pode ser instanciada (QOffscreenSurface no construtor)"
    assert p.motor_ativo() == "qrhi"
    cubos = p.findChildren(CuboViewport)
    assert len(cubos) == 1 and p.isAncestorOf(cubos[0]) and cubos[0].isVisibleTo(p)
    assert not [t for t in cubos[0].findChildren(QTimer) if t.isActive()], "CuboViewport deve nascer com girar=False"
    assert dialogos == [], f"a reserva abriu dialogo: {dialogos}"
    assert not [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]
    assert p.resumo_texto() == ""


@pytest.mark.parametrize(("plataforma", "gl"), [("linux", True), ("darwin", True), ("win32", False)])
def test_gl_por_plataforma(qapp, novo, monkeypatch, plataforma, gl):
    m = _com_obimcore(monkeypatch)
    with monkeypatch.context() as mp:
        mp.setattr(sys, "platform", plataforma)
        p = novo(m)
    (cena,) = _CenaFalsa.criadas
    assert cena.gl is gl, f"{plataforma}: esperado gl={gl}, obtido {cena.gl}"
    assert p.motor_ativo() == "obimcore" and "iniciar" in cena.chamadas
    assert cena.viewport_ptr() in [shiboken6.getCppPointer(w)[0] for w in p.findChildren(QWidget)], "sem wrapInstance"
    assert p.isAncestorOf(cena.w) and p.findChildren(CuboViewport) == []


@pytest.mark.parametrize("modo", ["sem_modulo", "cena_levanta", "iniciar_falha"])
def test_reserva_sem_obimcore_ou_com_falha(qapp, novo, monkeypatch, modo):
    m = _com_obimcore(monkeypatch)
    avisos, dialogos = [], []
    monkeypatch.setattr(registro.log, "warning", lambda *a, **k: avisos.append(a))
    monkeypatch.setattr(registro, "_avisar", lambda *a: dialogos.append(a))
    if modo == "sem_modulo":
        monkeypatch.setattr(m, "_carregar_obimcore", lambda: None)
    _CenaFalsa.falhar, _CenaFalsa.falhar_iniciar = modo == "cena_levanta", modo == "iniciar_falha"
    p = novo(m)
    assert p.motor_ativo() == "qrhi" and dialogos == []
    assert p.layout().count() == 1 and isinstance(p.layout().itemAt(0).widget(), CuboViewport), "so a reserva no layout"
    if modo == "iniciar_falha":
        assert avisos, "falha de cena.iniciar() deve ir a registro.log.warning"


def test_estatisticas_e_repasse_qrhi(qapp, novo, monkeypatch):
    p = novo()
    cubo = p.findChildren(CuboViewport)[0]
    monkeypatch.setattr(cubo, "estatisticas", lambda o=cubo.estatisticas: {**o(), "bytes_gpu": 555}, raising=False)
    p.adicionar_lote(_lote())
    s = p.estatisticas()
    assert (s["lotes"], s["triangulos"], s["vertices"]) == (1, 1, 3)
    assert s["bytes_memoria"] == 555, "no qrhi bytes_memoria vem de bytes_gpu"
    assert all(isinstance(s[k], int) for k in ("lotes", "triangulos", "vertices", "bytes_memoria"))
    assert "buffers_criados" in s, "chaves extras do motor devem ser mantidas"
    p.limpar()
    assert p.estatisticas()["lotes"] == 0 and cubo.estatisticas()["lotes"] == 0


def test_estatisticas_e_repasse_obimcore(qapp, novo, monkeypatch):
    p = novo(_com_obimcore(monkeypatch))
    cena = _CenaFalsa.criadas[0]
    p.adicionar_lote(lote := _lote(desl=(5.0e6, 7.0e6, 100.0)))
    assert cena.lotes and cena.lotes[-1] is lote
    s = p.estatisticas()
    assert s["bytes_memoria"] == 1234 and (s["lotes"], s["triangulos"], s["vertices"]) == (1, 1, 3)
    assert s["geracao"] == 9, "chaves extras do motor devem ser mantidas"
    p.enquadrar()
    assert cena.cameras and "enquadrar" not in cena.chamadas, "enquadrar() nao deve chamar Cena.enquadrar()"
    assert all(a is not None and np.allclose(a, (1.0, 1.0, 0.0)) for a in cena.cameras), f"alvo fora do espaco local: {cena.cameras}"
    p.limpar()
    assert "limpar" in cena.chamadas


@pytest.mark.parametrize("motor", ["qrhi", "obimcore"])
def test_carga_passa_pelo_proxy_do_painel(qapp, novo, carregador_falso, monkeypatch, motor):
    m = _com_obimcore(monkeypatch) if motor == "obimcore" else _painel_mod()
    limpos = _espia(monkeypatch, m.PainelViewport3D, "limpar")
    adics = _espia(monkeypatch, m.PainelViewport3D, "adicionar_lote")
    contagem = _espia(monkeypatch, m.PainelViewport3D, "enquadrar")
    p = novo(m)
    assert p.motor_ativo() == motor and len(ads := p.findChildren(AdaptadorCarga)) == 1, "adaptador filho do painel"
    motor_obj = _CenaFalsa.criadas[0] if motor == "obimcore" else p.findChildren(CuboViewport)[0]
    proxy = ads[0].viewport
    assert proxy is not motor_obj and proxy is not p, "o alvo deve ser o proxy interno"
    proxy_chamadas = {}
    for nome in ("limpar", "adicionar_lote", "enquadrar"):
        orig, reg = getattr(proxy, nome), proxy_chamadas.setdefault(nome, [])
        monkeypatch.setattr(proxy, nome, lambda *a, _o=orig, _r=reg, **k: (_r.append(a), _o(*a, **k))[1])
    prog, fim, erros = [], [], []
    p.carga_progresso.connect(lambda a, b: prog.append((a, b)))
    p.carga_terminou.connect(fim.append)
    p.carga_erro.connect(erros.append)
    p.abrir_ifc("modelo.ifc")
    assert _esperar(qapp, lambda: fim, 10.0), "carga_terminou nao repetido"
    assert fim[0].estado == "concluido" and prog == [(1, 1)]
    assert len(proxy_chamadas["limpar"]) >= 1 and len(limpos) >= 1, "limpar() deve passar pelo proxy e painel"
    assert len(proxy_chamadas["adicionar_lote"]) == 1 and len(adics) == 1, "adicionar_lote() deve passar pelo proxy e painel"
    assert len(proxy_chamadas["enquadrar"]) >= 2 and len(contagem) >= 2, "os enquadrar() automaticos do adaptador devem passar pelo proxy e painel"
    assert p.estatisticas()["lotes"] == 1
    if motor == "obimcore":
        cena = _CenaFalsa.criadas[0]
        assert "enquadrar" not in cena.chamadas and cena.cameras, "obimcore nao pode usar Cena.enquadrar()"
    ads[0].erro.emit("falhou")
    assert erros == ["falhou"]


def test_contexto_perdido_reabre_so_com_painel_aberto(qapp, novo, carregador_falso):
    p = novo()
    cubo = p.findChildren(CuboViewport)[0]
    p.carga_terminou.connect((fim := []).append)
    p.findChildren(AdaptadorCarga)[0].viewport.contexto_perdido.connect(lambda: repasses.append(1))
    repasses = []
    p.abrir_ifc("modelo.ifc")
    assert _esperar(qapp, lambda: len(fim) == 1, 10.0)
    cubo.contexto_perdido.emit()  # aberto: reabre sozinho (P17)
    assert _esperar(qapp, lambda: len(fim) == 2, 10.0), "contexto_perdido deve reabrir com o painel aberto"
    assert len(carregador_falso.instancias) == 2
    cubo.contexto_perdido.emit()  # _reabrir ja enfileirado (singleShot 0) quando o fechar chega
    p.fechar()
    _rodar(qapp, 0.2)
    assert len(carregador_falso.instancias) == 2, "_reabrir tardio reabriu depois de fechar()"
    assert shiboken6.isValid(cubo)
    cubo.contexto_perdido.emit()
    _rodar(qapp, 0.2)
    assert len(repasses) == 2, "o proxy repetiu contexto_perdido depois de fechar()"
    assert len(carregador_falso.instancias) == 2, "contexto_perdido depois de fechar() reabriu"
    p.abrir_ifc("outro.ifc")
    _rodar(qapp, 0.1)
    assert len(carregador_falso.instancias) == 2, "abrir_ifc depois de fechar() nao deve carregar"


@pytest.mark.parametrize("motor", ["qrhi", "obimcore"])
def test_fechar_desconecta_about_to_quit_e_idempotente(qapp, novo, carregador_falso, monkeypatch, motor):
    m = _com_obimcore(monkeypatch) if motor == "obimcore" else _painel_mod()
    n0 = _receptores_quit(qapp)
    p = novo(m)
    assert _receptores_quit(qapp) > n0, "o AdaptadorCarga liga aboutToQuit (adaptador.py:33)"
    p.abrir_ifc("modelo.ifc")  # carga em curso (sem processEvents) quando o fechar chega
    p.fechar()
    assert qapp.receivers(SIGNAL("aboutToQuit()")) == n0, "fechar() deve desconectar aboutToQuit na hora"
    p.fechar()
    if motor == "obimcore":
        o = _CenaFalsa.ordem
        assert o.count("parar") == 1 and "cancelar" in o and o.index("cancelar") < o.index("parar"), f"ordem errada: {o}"
    assert _sem_orfaos()


@pytest.fixture
def janela(qapp):
    from openbim_app.main_window import MainWindow
    w = MainWindow()
    w.show_error_dialogs = False
    yield w
    w.close()
    w.deleteLater()
    _rodar(qapp, 0.05)


def test_close_event_chama_fechar(qapp, monkeypatch):
    from openbim_app.main_window import MainWindow
    m = _painel_mod()
    chamadas = _espia(monkeypatch, m.PainelViewport3D, "fechar")
    n0 = _receptores_quit(qapp)
    w = MainWindow()
    w.show_error_dialogs = False
    try:
        assert isinstance(w.viewport_3d, m.PainelViewport3D)
        assert w.centralWidget() is not w.viewport_3d and w.centralWidget().isAncestorOf(w.viewport_3d)
        assert w.abas is w.centralWidget() and w.abas.aba_3d_ativa()
        w.show()
        _rodar(qapp, 0.05)
        assert w.close() is True and w.close() is True
        assert chamadas, "closeEvent deve chamar viewport_3d.fechar()"
        assert qapp.receivers(SIGNAL("aboutToQuit()")) == n0
    finally:
        w.close()
        w.deleteLater()
        _rodar(qapp, 0.05)


def test_open_ifc_valido_carrega_de_verdade(qapp, tmp_path, janela, gerar_ifc):
    gerar_ifc(caminho := tmp_path / "m5.ifc", paredes=5, por_andar=5)
    w, fim = janela, []
    w.viewport_3d.carga_terminou.connect(fim.append)
    assert w.open_ifc(caminho) is None and w.last_error is None
    assert "IfcWall: 5" in w.viewport_3d.resumo_texto()
    assert caminho.name in w.statusBar().currentMessage()
    assert _esperar(qapp, lambda: fim, 120.0), "a carga real nao terminou"
    assert fim[0].estado == "concluido", fim[0]
    s = w.viewport_3d.estatisticas()
    assert {"lotes", "triangulos", "vertices", "bytes_memoria"} <= set(s) and s["vertices"] > 0
    assert s["lotes"] >= 1 and s["triangulos"] == 60  # 12 triangulos por parede
    w.close()
    assert _sem_orfaos()


def test_open_ifc_invalido_sem_filho(qapp, tmp_path, carregador_falso, monkeypatch, janela):
    chamadas, abertos = [], []
    monkeypatch.setattr(QMessageBox, "open", lambda *a, **k: abertos.append(a))
    monkeypatch.setattr(_painel_mod().PainelViewport3D, "abrir_ifc", lambda self, *a, **k: chamadas.append(a))
    (ruim := tmp_path / "ruim.ifc").write_text("lixo")
    for p in (ruim, tmp_path / "nada.ifc"):
        msg = janela.open_ifc(p)
        assert msg and janela.last_error == msg and p.name in janela.statusBar().currentMessage()
    _rodar(qapp, 0.1)
    assert chamadas == [] and carregador_falso.instancias == [], "IFC invalido nao pode iniciar carga"
    assert multiprocessing.active_children() == []
    janela.viewport_3d.carga_erro.emit("a carga falhou")  # erro da carga (adaptador) chega a janela
    assert janela.last_error == "a carga falhou" and "a carga falhou" in janela.statusBar().currentMessage()
    assert abertos == [], "com show_error_dialogs = False nao abre dialogo"


def test_fechar_durante_carga_real_sem_orfao(qapp, novo, tmp_path, monkeypatch, gerar_ifc):
    import ifcopenshell
    p = novo()
    gerar_ifc(caminho := tmp_path / "m5.ifc", paredes=5, por_andar=5)
    guid = ifcopenshell.open(str(caminho)).by_type("IfcWall")[0].GlobalId
    monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{guid}=30")
    p.abrir_ifc(caminho)
    assert _esperar(qapp, lambda: multiprocessing.active_children() != [], 20.0), "o filho de carga nao nasceu"
    t0 = time.perf_counter()
    p.fechar()
    assert time.perf_counter() - t0 < 8.0, "fechar() travou"
    assert _sem_orfaos(), "fechar() deixou thread do carregador ou processo filho vivos"
    p.fechar()

