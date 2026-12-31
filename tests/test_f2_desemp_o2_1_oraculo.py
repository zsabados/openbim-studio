# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo O2-1: índice hash GUID em DadosCena (obimcore) e drenagem de até 8 ms/tick no AdaptadorCarga."""
from __future__ import annotations

import threading
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

obimcore = pytest.importorskip("obimcore")  # guarda: roda nos jobs com o módulo (m2)
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE
from openbim_app.viewport.viewport_qrhi import adaptador as mod_adaptador
from openbim_app.viewport.viewport_qrhi.adaptador import AdaptadorCarga, ORCAMENTO_LOTE_S
from openbim_app.viewport.viewport_qrhi.carregador import LoteMalha, ResumoCarga


def _guid(n: int) -> str:
    return f"{n:022d}"


def _lote(pecas: list[tuple[str, float, float]], lote_id: int = 0, desl=(0.0, 0.0, 0.0)) -> LoteMalha:
    """Monta LoteMalha com 1 triângulo por peça: [(guid, x0, lado), ...]."""
    n = len(pecas)
    v = np.zeros(n * 3, DTYPE_VERTICE)
    ind = np.arange(n * 3, dtype=np.uint32)
    o = np.zeros(n, DTYPE_OBJETO)
    for k, (guid, x0, lado) in enumerate(pecas):
        pts = np.array([[x0, 0.0, 0.0], [x0 + lado, 0.0, 0.0], [x0, lado, 0.0]], np.float32)
        p0 = k * 3
        v["pos"][p0 : p0 + 3] = pts
        v["normal"][p0 : p0 + 3] = (0.0, 0.0, 1.0)
        v["cor"][p0 : p0 + 3] = (200, 120, 60, 255)
        o[k] = (
            k + 1,
            guid.encode(),
            p0,
            3,
            p0,
            3,
            pts.min(0),
            pts.max(0),
        )
    return LoteMalha(lote_id, v, ind, o, np.asarray(desl, float), n, n)


def _lote_grande(pecas: list[tuple[str, float]], n_verts: int = 160_000, lote_id: int = 0) -> LoteMalha:
    """Monta LoteMalha partível onde cada peça tem `n_verts` vértices (> BYTES_SUBLOTE quando há >= 2 peças)."""
    n = len(pecas)
    v = np.zeros(n * n_verts, DTYPE_VERTICE)
    v["normal"] = (0.0, 0.0, 1.0)
    v["cor"] = (200, 120, 60, 255)
    ind = np.empty(n * 3, dtype=np.uint32)
    o = np.zeros(n, DTYPE_OBJETO)
    for k, (guid, x0) in enumerate(pecas):
        pv = k * n_verts
        pi = k * 3
        pts = np.array([[x0, 0.0, 0.0], [x0 + 1.0, 0.0, 0.0], [x0, 1.0, 0.0]], np.float32)
        v["pos"][pv : pv + 3] = pts
        ind[pi : pi + 3] = (pv, pv + 1, pv + 2)
        o[k] = (k + 1, guid.encode(), pi, 3, pv, n_verts, pts.min(0), pts.max(0))
    return LoteMalha(lote_id, v, ind, o, np.zeros(3), n, n)


def _nova_cena():
    _ = QApplication.instance() or QApplication([])
    return obimcore.Cena(False)


# ---------- 1. obimcore: índice hash GUID em DadosCena ----------


def test_geometria_o1_adicionar_atualizar_remover_e_limpar():
    c = _nova_cena()
    g0, g1, g2, g_aus = _guid(0), _guid(1), _guid(2), _guid(999)

    c.adicionar_lote(_lote([(g0, 1.0, 2.0), (g1, 10.0, 2.0)], 1))
    c.adicionar_lote(_lote([(g0, 3.5, 1.0), (g2, 20.0, 2.0)], 2))

    # g0 aparece em 2 lotes: deve juntar os 2 triângulos na ordem dos lotes
    pts, tris = c.geometria(g0, 100)
    assert pts.shape == (6, 3) and tris.shape == (2, 3)
    assert pytest.approx(float(pts[:, 0].min())) == 1.0
    assert pytest.approx(float(pts[:, 0].max())) == 4.5

    with pytest.raises(ValueError):
        c.geometria(g_aus, 100)

    # Atualiza g0 para x=100 e remove g1 explicitamente
    c.atualizar(_lote([(g0, 100.0, 3.0)], 3), [g1])
    pts_novo, tris_novo = c.geometria(g0, 100)
    assert pts_novo.shape == (3, 3) and tris_novo.shape == (1, 3)
    assert pytest.approx(float(pts_novo[:, 0].min())) == 100.0
    assert pytest.approx(float(pts_novo[:, 0].max())) == 103.0

    with pytest.raises(ValueError):
        c.geometria(g1, 100)

    # Remoção pura (lote_novo=None) de g2
    c.atualizar(None, [g2])
    with pytest.raises(ValueError):
        c.geometria(g2, 100)
    assert c.geometria(g0, 100)[0].shape == (3, 3)

    # limpar() zera o índice
    c.limpar()
    with pytest.raises(ValueError):
        c.geometria(g0, 100)


def test_geometria_ordem_exata_e_guid_duplicado_no_mesmo_lote():
    c = _nova_cena()
    g0, g1, g2 = _guid(100), _guid(101), _guid(102)

    # g0 duplicado no lote 1 junto de g1, e g0 de novo no lote 2
    c.adicionar_lote(_lote([(g0, 1.0, 1.0), (g1, 50.0, 1.0), (g0, 2.0, 1.0)], 1))
    c.adicionar_lote(_lote([(g0, 3.0, 1.0), (g2, 80.0, 1.0)], 2))

    # Remove g1 do lote 1: g0 mantém 2 entradas do lote 1 + 1 do lote 2 na ordem exata (seq, idx)
    c.atualizar(None, [g1])
    with pytest.raises(ValueError):
        c.geometria(g1, 100)
    pts, tris = c.geometria(g0, 100)
    assert pts.shape == (9, 3)
    assert np.allclose(pts[[0, 3, 6], 0], [1.0, 2.0, 3.0])
    assert np.array_equal(tris, [[0, 1, 2], [3, 4, 5], [6, 7, 8]])

    # Remove g0 (duplicado no mesmo lote): todas as referências devem sumir do índice
    c.atualizar(None, [g0])
    with pytest.raises(ValueError):
        c.geometria(g0, 100)
    assert c.geometria(g2, 100)[0].shape == (3, 3)


def test_sublotes_acima_bytes_sublote_em_adicionar_e_atualizar():
    c = _nova_cena()
    g0, g1, g2, g3 = _guid(200), _guid(201), _guid(202), _guid(203)

    c.adicionar_lote(_lote_grande([(g0, 1.0), (g1, 10.0)], lote_id=1))
    assert c.estatisticas()["lotes"] == 2
    assert pytest.approx(float(c.geometria(g0, 10)[0][0, 0])) == 1.0
    assert pytest.approx(float(c.geometria(g1, 10)[0][0, 0])) == 10.0

    # atualizar() com lote que também parte em sub-lotes e remoção de g1
    c.atualizar(_lote_grande([(g2, 20.0), (g3, 30.0)], lote_id=2), [g1])
    assert c.estatisticas()["lotes"] >= 3
    with pytest.raises(ValueError):
        c.geometria(g1, 10)
    assert pytest.approx(float(c.geometria(g0, 10)[0][0, 0])) == 1.0
    assert pytest.approx(float(c.geometria(g2, 10)[0][0, 0])) == 20.0
    assert pytest.approx(float(c.geometria(g3, 10)[0][0, 0])) == 30.0


def test_atualizar_recusado_por_deslocamento_mantem_indice_intacto():
    c = _nova_cena()
    g0, g1, g2, g_keep = _guid(300), _guid(301), _guid(302), _guid(303)
    c.adicionar_lote(_lote([(g0, 1.0, 1.0), (g1, 5.0, 1.0), (g_keep, 8.0, 1.0)], 1, desl=(0.0, 0.0, 0.0)))

    with pytest.raises(ValueError):
        c.atualizar(_lote([(g0, 99.0, 1.0), (g2, 77.0, 1.0)], 2, desl=(10.0, 0.0, 0.0)), [g1])

    assert pytest.approx(float(c.geometria(g0, 10)[0][0, 0])) == 1.0
    assert pytest.approx(float(c.geometria(g1, 10)[0][0, 0])) == 5.0
    assert pytest.approx(float(c.geometria(g_keep, 10)[0][0, 0])) == 8.0
    with pytest.raises(ValueError):
        c.geometria(g2, 10)
    c.definir_selecao([g0, g1, g_keep])


def test_selecao_ocultos_transparencias_apos_atualizar_e_limpar():
    c = _nova_cena()
    g0, g1, g2 = _guid(10), _guid(11), _guid(12)
    c.adicionar_lote(_lote([(g0, 0.0, 1.0), (g1, 5.0, 1.0), (g2, 10.0, 1.0)]))

    c.definir_selecao([g0, g1])
    c.definir_ocultos([g1])
    c.definir_transparencias({g2: 0.5})

    # Troca g0 e remove g1: g1 deve falhar nos 3 métodos; g0 e g2 seguem válidos
    c.atualizar(_lote([(g0, 20.0, 1.0)]), [g1])
    c.definir_selecao([g0, g2])
    c.definir_ocultos([g2])
    c.definir_transparencias({g0: 0.4})

    for fn in (
        lambda: c.definir_selecao([g1]),
        lambda: c.definir_ocultos([g1]),
        lambda: c.definir_transparencias({g1: 0.5}),
    ):
        with pytest.raises(ValueError):
            fn()

    c.limpar()
    for fn in (
        lambda: c.definir_selecao([g0]),
        lambda: c.definir_ocultos([g0]),
        lambda: c.definir_transparencias({g0: 0.5}),
    ):
        with pytest.raises(ValueError):
            fn()
    c.definir_selecao([])
    c.definir_ocultos([])
    c.definir_transparencias({})


def test_concorrencia_indice_entre_escritor_e_leitor():
    c = _nova_cena()
    g0, g1 = _guid(400), _guid(401)
    erros, parar = [], threading.Event()

    def leitor():
        while not parar.is_set():
            for g in (g0, g1):
                try:
                    pts, tris = c.geometria(g, 100)
                    assert len(pts) >= 3 and len(pts) % 3 == 0 and len(tris) == len(pts) // 3
                    assert {float(x) for x in pts[::3, 0]} <= {1.0, 5.0, 50.0}
                except ValueError:
                    pass
                except BaseException as ex:  # noqa: BLE001
                    erros.append(ex)
                    return
                try:
                    c.definir_selecao([g])
                except ValueError:
                    pass
                except BaseException as ex:  # noqa: BLE001
                    erros.append(ex)
                    return

    t = threading.Thread(target=leitor, daemon=True)
    t.start()
    try:
        for i in range(60):
            c.adicionar_lote(_lote([(g0, 1.0, 1.0), (g1, 5.0, 1.0)], i * 2 + 1))
            c.atualizar(_lote([(g0, 50.0, 1.0)], i * 2 + 2), [g1])
            if i % 5 == 0:
                c.limpar()
    finally:
        parar.set()
        t.join(5.0)
    assert not t.is_alive() and not erros


def test_geometria_escala_linear_em_muitos_lotes():
    c = _nova_cena()
    n_lotes, por_lote = 100, 25
    guids = []
    for i in range(n_lotes):
        pecas = []
        for j in range(por_lote):
            g = _guid(i * por_lote + j)
            guids.append(g)
            pecas.append((g, float(i * 10 + j), 1.0))
        c.adicionar_lote(_lote(pecas, i))

    t0 = time.perf_counter()
    for g in guids:
        pts, tris = c.geometria(g, 10)
        assert pts.shape == (3, 3) and tris.shape == (1, 3)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    assert dt_ms < 1000.0, f"2500 buscas levaram {dt_ms:.1f} ms"


# ---------- 2. AdaptadorCarga: drenagem 8 ms/tick ----------


class _CarregadorFalso:
    def __init__(self, fila, mapa_produtos=None):
        self._fila = list(fila)
        self._produtos = dict(mapa_produtos or {})
        self.fase = "malhas"
        self.cancelado = False

    def iniciar(self):
        pass

    def obter(self, timeout=0.0):
        return self._fila.pop(0) if self._fila else None

    def produtos(self):
        return dict(self._produtos)

    def cancelar(self):
        self.cancelado = True

    def aguardar(self, timeout=5.0):
        return True


class _ViewportFalso:
    def __init__(self):
        self.lotes = []
        self.enquadros = 0
        self.limpezas = 0
        self.eventos = []

    def limpar(self):
        self.lotes.clear()
        self.limpezas += 1

    def adicionar_lote(self, lote):
        self.lotes.append(lote)
        self.eventos.append("add")

    def enquadrar(self):
        self.enquadros += 1
        self.eventos.append("enquadrar")


def _iniciar_adaptador(monkeypatch, fila, mapa_produtos=None):
    _ = QApplication.instance() or QApplication([])
    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    car = _CarregadorFalso(fila, mapa_produtos)
    monkeypatch.setattr(mod_adaptador, "CarregadorMalhas", lambda *a, **k: car)
    ad.abrir("fake.ifc")
    ad._timer.stop()  # controla os ticks manualmente via _passo()
    return ad, vp, car


def test_adaptador_drena_multiplos_lotes_em_um_tick_e_emite_produtos_uma_vez(monkeypatch):
    lotes = [_lote([(_guid(i), float(i), 1.0)], i) for i in range(10)]
    prods_esperados = {_guid(0): ("IfcWall", "P1")}
    ad, vp, _ = _iniciar_adaptador(monkeypatch, lotes, prods_esperados)
    progs, primeiros, prods = [], [], []
    ad.produtos.connect(lambda d: (prods.append(d), vp.eventos.append("produtos")))
    ad.primeiro_lote.connect(lambda: (primeiros.append(1), vp.eventos.append("primeiro")))
    ad.progresso.connect(lambda a, b: (progs.append((a, b)), vp.eventos.append("prog")))

    ad._passo()
    assert len(vp.lotes) == 10
    assert len(progs) == 10
    assert prods == [prods_esperados]
    assert len(primeiros) == 1 and vp.enquadros == 1
    assert vp.eventos[:5] == ["produtos", "add", "primeiro", "enquadrar", "prog"]


def test_adaptador_para_ao_estourar_orcamento_8ms_e_garante_minimo_1(monkeypatch):
    # Relógio sintético avança 5 ms por adicionar_lote: 1º tick drena 2 lotes (10 ms >= 8 ms) e para.
    lotes = [_lote([(_guid(i), float(i), 1.0)], i) for i in range(5)]
    ad, vp, _ = _iniciar_adaptador(monkeypatch, lotes)
    relogio = [0.0]

    def add_lento(lote):
        vp.lotes.append(lote)
        relogio[0] += 0.005

    vp.adicionar_lote = add_lento
    monkeypatch.setattr(mod_adaptador.time, "perf_counter", lambda: relogio[0])

    ad._passo()
    assert len(vp.lotes) == 2

    # Mesmo se o 1º lote já estourar 8 ms (20 ms), garante >= 1 lote no tick e para logo após ele.
    relogio[0] = 0.0
    vp.adicionar_lote = lambda lote: (vp.lotes.append(lote), relogio.__setitem__(0, relogio[0] + 0.020))
    ad._passo()
    assert len(vp.lotes) == 3


def test_adaptador_drena_ate_fim_erro_cancelado_ou_reentrancia(monkeypatch):
    assert ORCAMENTO_LOTE_S == pytest.approx(0.008)

    # 1) Fim (concluído) após 2 lotes no mesmo tick
    lotes = [_lote([(_guid(i), float(i), 1.0)], i) for i in range(2)]
    res_ok = ResumoCarga("concluido", None, 2, 2, 2, 6, 2)
    ad, vp, _ = _iniciar_adaptador(monkeypatch, [*lotes, res_ok])
    fins = []
    ad.terminou.connect(fins.append)
    ad._passo()
    assert len(vp.lotes) == 2 and fins == [res_ok] and not ad.em_curso() and vp.enquadros == 2

    # 2) Concluído com 0 lotes ainda emite produtos 1x
    ad0, vp0, _ = _iniciar_adaptador(monkeypatch, [res_ok], {"g": ("IfcSlab", "Laje")})
    prods0, fins0 = [], []
    ad0.produtos.connect(prods0.append)
    ad0.terminou.connect(fins0.append)
    ad0._passo()
    assert prods0 == [{"g": ("IfcSlab", "Laje")}] and fins0 == [res_ok] and not ad0.em_curso() and vp0.enquadros == 1

    # 3) Erro após 1 lote
    res_err = ResumoCarga("erro", "boom", 2, 1, 1, 3, 1)
    ad2, vp2, _ = _iniciar_adaptador(monkeypatch, [lotes[0], res_err])
    fins2 = []
    ad2.terminou.connect(fins2.append)
    ad2._passo()
    assert len(vp2.lotes) == 1 and fins2 == [res_err] and not ad2.em_curso() and vp2.enquadros == 1

    # 4) ResumoCarga("cancelado") sem lotes: encerra sem enquadrar
    res_canc = ResumoCarga("cancelado", None, 0, 0, 0, 0, 0)
    adc, vpc, _ = _iniciar_adaptador(monkeypatch, [res_canc])
    finsc = []
    adc.terminou.connect(finsc.append)
    adc._passo()
    assert finsc == [res_canc] and not adc.em_curso() and vpc.enquadros == 0

    # 5) Reentrância: cancelar_carga dentro de adicionar_lote para imediatamente
    lotes5 = [_lote([(_guid(i), float(i), 1.0)], i) for i in range(5)]
    ad3, vp3, car3 = _iniciar_adaptador(monkeypatch, lotes5)
    progs3 = []
    ad3.progresso.connect(lambda a, b: progs3.append((a, b)))
    orig_add = vp3.adicionar_lote

    def add_que_cancela(lote):
        orig_add(lote)
        ad3.cancelar_carga()

    vp3.adicionar_lote = add_que_cancela
    ad3._passo()
    assert car3.cancelado and not ad3.em_curso() and vp3.lotes == [] and progs3 == [] and vp3.enquadros == 0

    # 6) Reentrância: cancelar_carga dentro de primeiro_lote não chama enquadrar nem progresso
    ad4, vp4, car4 = _iniciar_adaptador(monkeypatch, lotes5)
    progs4 = []
    ad4.progresso.connect(lambda a, b: progs4.append((a, b)))
    ad4.primeiro_lote.connect(ad4.cancelar_carga)
    ad4._passo()
    assert car4.cancelado and not ad4.em_curso() and vp4.lotes == [] and progs4 == [] and vp4.enquadros == 0
