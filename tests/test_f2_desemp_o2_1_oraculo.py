# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo O2-1: índice hash GUID em DadosCena (obimcore) e drenagem de até 8 ms/tick no AdaptadorCarga."""
from __future__ import annotations

import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import obimcore
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE
from openbim_app.viewport.viewport_qrhi import adaptador as mod_adaptador
from openbim_app.viewport.viewport_qrhi.adaptador import AdaptadorCarga, ORCAMENTO_LOTE_S
from openbim_app.viewport.viewport_qrhi.carregador import LoteMalha, ResumoCarga


def _guid(n: int) -> str:
    return f"{n:022d}"


def _lote(pecas: list[tuple[str, float, float]], lote_id: int = 0) -> LoteMalha:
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
    assert dt_ms < 250.0, f"2500 buscas levaram {dt_ms:.1f} ms"


# ---------- 2. AdaptadorCarga: drenagem 8 ms/tick ----------


class _CarregadorFalso:
    def __init__(self, fila):
        self._fila = list(fila)
        self.fase = "malhas"
        self.cancelado = False

    def iniciar(self):
        pass

    def obter(self, timeout=0.0):
        return self._fila.pop(0) if self._fila else None

    def produtos(self):
        return {}

    def cancelar(self):
        self.cancelado = True

    def aguardar(self, timeout=5.0):
        return True


class _ViewportFalso:
    def __init__(self):
        self.lotes = []
        self.enquadros = 0
        self.limpezas = 0

    def limpar(self):
        self.lotes.clear()
        self.limpezas += 1

    def adicionar_lote(self, lote):
        self.lotes.append(lote)

    def enquadrar(self):
        self.enquadros += 1


def _iniciar_adaptador(monkeypatch, fila):
    _ = QApplication.instance() or QApplication([])
    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    car = _CarregadorFalso(fila)
    monkeypatch.setattr(mod_adaptador, "CarregadorMalhas", lambda *a, **k: car)
    ad.abrir("fake.ifc")
    ad._timer.stop()  # controla os ticks manualmente via _passo()
    return ad, vp, car


def test_adaptador_drena_multiplos_lotes_em_um_tick(monkeypatch):
    lotes = [_lote([(_guid(i), float(i), 1.0)], i) for i in range(10)]
    ad, vp, _ = _iniciar_adaptador(monkeypatch, lotes)
    progs, primeiros = [], []
    ad.progresso.connect(lambda a, b: progs.append((a, b)))
    ad.primeiro_lote.connect(lambda: primeiros.append(1))

    ad._passo()
    assert len(vp.lotes) == 10
    assert len(progs) == 10
    assert len(primeiros) == 1 and vp.enquadros == 1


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


def test_adaptador_drena_ate_fim_erro_ou_cancelamento(monkeypatch):
    assert ORCAMENTO_LOTE_S == pytest.approx(0.008)

    # 1) Fim (concluído) após 2 lotes no mesmo tick
    lotes = [_lote([(_guid(i), float(i), 1.0)], i) for i in range(2)]
    res_ok = ResumoCarga("concluido", None, 2, 2, 2, 6, 2)
    ad, vp, _ = _iniciar_adaptador(monkeypatch, [*lotes, res_ok])
    fins = []
    ad.terminou.connect(fins.append)
    ad._passo()
    assert len(vp.lotes) == 2 and fins == [res_ok] and not ad.em_curso() and vp.enquadros == 2

    # 2) Erro após 1 lote
    res_err = ResumoCarga("erro", "boom", 2, 1, 1, 3, 1)
    ad2, vp2, _ = _iniciar_adaptador(monkeypatch, [lotes[0], res_err])
    fins2 = []
    ad2.terminou.connect(fins2.append)
    ad2._passo()
    assert len(vp2.lotes) == 1 and fins2 == [res_err] and not ad2.em_curso() and vp2.enquadros == 1

    # 3) Cancelamento durante o tick para o loop imediatamente
    lotes5 = [_lote([(_guid(i), float(i), 1.0)], i) for i in range(5)]
    ad3, vp3, car3 = _iniciar_adaptador(monkeypatch, lotes5)

    def cancelar_no_segundo(_feito, _total):
        if len(vp3.lotes) == 2:
            ad3.cancelar()

    ad3.progresso.connect(cancelar_no_segundo)
    ad3._passo()
    assert len(vp3.lotes) == 2 and car3.cancelado and not ad3.em_curso()
