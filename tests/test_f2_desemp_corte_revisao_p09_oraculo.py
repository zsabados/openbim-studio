# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo do revisor (lote F2-ENVIO-2): corte nao fica errado nem perde o aviso apos mudancas durante a coleta."""
from __future__ import annotations

import threading

from PySide6.QtWidgets import QApplication
import numpy as np
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_v2d_b2_oraculo import cx, ret
from test_f2_v2d_b3_oraculo import (  # noqa: F401
    A2_, A_, B_, K_, _aguardar, _pastas_isoladas, base, carregar, completa, corte, erros, esperar, janela7,
    nova_ligacao, peca, trocar, vista)


def _presa(t, monkeypatch, alvo):
    orig, ev_in, ev_go = t.cena.geometria, threading.Event(), threading.Event()

    def geo(g, m):
        r = orig(g, m)
        if g == alvo and not ev_go.is_set():
            ev_in.set()
            ev_go.wait(20.0)
        return r
    monkeypatch.setattr(t.cena, "geometria", geo)
    return ev_in, ev_go


@pytest.mark.parametrize("modo", ["apagar_outra", "ocultar_outra"])
@pytest.mark.parametrize("oculta", [True, False])
def test_peca_some_apos_rev_sem_fase1(corte, erros, monkeypatch, modo, oculta):
    """A editada com a coleta lenta; outra mudanca (sem peca nova) sobe _rev; a fase 2 sai sem A."""
    t, lig, w = corte, corte.lig, corte.w
    ev_in, ev_go = _presa(t, monkeypatch, t.A)
    if oculta:
        w.abas.barra.setCurrentIndex(0)
    trocar(t, {t.A: A2_})
    try:
        assert ev_in.wait(10.0)
        if modo == "apagar_outra":
            trocar(t, {}, [t.K])
        else:
            t.v.definir_ocultos((t.K,))
        if oculta:
            w.abas.barra.setCurrentIndex(w.abas.indice_da_vista(t.gid))
        assert _aguardar(lambda: lig._rev_pedida == lig._rev, 5.0)
    finally:
        ev_go.set()
    completa(lig)
    esperar(1.5)
    assert not lig.simplificada()
    vista(lig, t.A, ret(4, 5, 8, 7.8))


def test_sai_do_bloco_durante_a_primeira_coleta(base, erros, monkeypatch):
    t = base
    a, x = peca(t), peca(t)
    carregar(t, {a: A_, x: B_})
    ev_in, ev_go = _presa(t, monkeypatch, x)
    lig = nova_ligacao(t, t.gid)
    try:
        assert _aguardar(ev_in.is_set, 10.0)
        trocar(t, {x: cx(100, 104, 3, 3.2, 0, 2.8)})  # fora do bloco
    finally:
        ev_go.set()
    completa(lig)
    esperar(1.0)
    assert x not in lig.camada.guids()


def test_fase_1_que_falha_nao_some_calada(corte, erros, monkeypatch):
    """Falha so na conta da fase 1: antes a fase 2 desenhava a peca."""
    from openbim_app.planta2d import corte_ligacao as CL
    t, lig, orig = corte, corte.lig, CL.calcular

    def calc(m, *a, **k):
        if set(m) == {t.A}:
            raise ValueError("de proposito")
        return orig(m, *a, **k)
    monkeypatch.setattr(CL, "calcular", calc)
    trocar(t, {t.A: A2_})
    completa(lig)
    esperar(1.0)
    vista(lig, t.A, ret(4, 5, 8, 7.8))


def test_desenho_parcial_da_primeira_coleta_nao_fica_por_pronto(base, erros, monkeypatch):
    """Editar durante a primeira coleta: a fase 2 so com A sai antes; a coleta acaba com a aba escondida."""
    t, w = base, base.w
    a, b = peca(t), peca(t)
    carregar(t, {a: A_, b: B_})
    orig, n, entrou, solta = t.cena.geometria, [0], [threading.Event() for _ in "12"], [threading.Event() for _ in "12"]

    def geo(g, m):
        r = orig(g, m)
        if g == b and n[0] < 2:
            i, n[0] = n[0], n[0] + 1
            entrou[i].set()
            solta[i].wait(20.0)
        return r
    monkeypatch.setattr(t.cena, "geometria", geo)
    lig = nova_ligacao(t, t.gid)
    try:
        assert _aguardar(entrou[0].is_set, 10.0)
        trocar(t, {a: A2_})
        solta[0].set()
        assert _aguardar(entrou[1].is_set, 10.0)
        _aguardar(lambda: not lig.simplificada(), 3.0)
        parcial = not lig.simplificada()
        w.abas.barra.setCurrentIndex(0)
    finally:
        for e in solta:
            e.set()
    assert _aguardar(lambda: b in lig._pecas, 10.0)
    esperar(0.6)
    w.abas.barra.setCurrentIndex(w.abas.indice_da_vista(t.gid))
    esperar(1.5)
    completa(lig)
    print("PARCIAL_DADA_POR_PRONTA", parcial)
    vista(lig, b, [(3, 5, 4, 5), (3, 5, 3, 7.8), (3, 7.8, 4, 7.8)])
