# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S02-N10b: se a placa nao aceita o passe de ID (sem SSBO ou gl_PrimitiveID), o pick volta as caixas e avisa UMA vez."""
from __future__ import annotations

import logging
from dataclasses import replace

import numpy as np
import pytest
import shiboken6
from n10_apoio import ALT, FORA, LARG, GEO, sala
from PySide6.QtWidgets import QApplication

from openbim_app.localidade import criar_aplicacao
from openbim_app.viewport.viewport_qrhi.camera import Camera
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport
from openbim_app.viewport.viewport_qrhi.selecao import CaixasObjetos, pick_caixas


class _Recurso:
    def __init__(self, ok):
        self.ok = ok

    def create(self):
        return self.ok

    def setBindings(self, _):
        pass


class _RhiCreateFalso:  # create() devolve False (a placa recusa o recurso, sem excecao)
    def newBuffer(self, *a):
        return _Recurso(False)

    def newShaderResourceBindings(self):
        return _Recurso(False)


class _RhiQueNaoAceita:
    def newBuffer(self, *a):
        raise RuntimeError("sem buffer de armazenamento")


def test_falha_do_pipeline_de_id_avisa_uma_vez_e_usa_caixas(caplog):
    QApplication.instance() or criar_aplicacao([])
    w = CuboViewport(girar=False)
    try:
        w.resize(LARG, ALT)
        lotes = sala(GEO)
        for lt in lotes:
            w.adicionar_lote(lt)
        with caplog.at_level(logging.WARNING, logger="openbim"):
            for _ in range(3):
                w._criar_pipeline_id(_RhiQueNaoAceita(), None)
        avisos = [r for r in caplog.records if "pick por pixel indisponível" in r.getMessage()]
        assert w._pip_id is None and len(avisos) == 1, f"pipeline {w._pip_id}, {len(avisos)} avisos"
        caixas = CaixasObjetos(replace(lt, deslocamento=np.zeros(3)) for lt in lotes)
        al, dist, az, el = FORA[0]
        c = w.camera
        c.alvo, c.distancia, c.azimute, c.elevacao = np.array(al, float), dist, az, el
        for x, y in ((200.5, 150.5), (100.5, 80.5), (5.5, 5.5)):
            assert w.pick_objeto(x, y) == pick_caixas(caixas, c, x, y, w.width(), w.height())
    finally:
        w.close(), shiboken6.delete(w)


def _novo(lotes_):
    QApplication.instance() or criar_aplicacao([])
    w = CuboViewport(girar=False)
    w.resize(LARG, ALT)
    w._passo_d = 256  # o resto do recurso falso so falha em create()
    for lt in lotes_:
        w.adicionar_lote(lt)
    return w


def _confere_caixas(w, lotes_):
    caixas = CaixasObjetos(replace(lt, deslocamento=np.zeros(3)) for lt in lotes_)
    c = w.camera
    c.alvo, c.distancia, c.azimute, c.elevacao = np.array(FORA[0][0], float), FORA[0][1], FORA[0][2], FORA[0][3]
    for x, y in ((200.5, 150.5), (100.5, 80.5), (5.5, 5.5)):
        assert w.pick_objeto(x, y) == pick_caixas(caixas, c, x, y, w.width(), w.height())


def test_create_devolvendo_false_cai_nas_caixas(caplog):
    lotes = sala(GEO)
    w = _novo(lotes)
    try:
        with caplog.at_level(logging.WARNING, logger="openbim"):
            w._criar_pipeline_id(_RhiCreateFalso(), None)
        assert w._pip_id is None and sum("pick por pixel" in r.getMessage() for r in caplog.records) == 1
        _confere_caixas(w, lotes)
    finally:
        w.close(), shiboken6.delete(w)


def test_falha_no_crescimento_do_buffer_cai_nas_caixas(caplog):
    lotes = sala(GEO)
    w = _novo(lotes)
    try:
        w._pip_id = object()  # como se o pipeline tivesse sido criado
        w._id_trabalho = (2, [({}, np.ones((2, 4), np.uint32))], (5, 5))
        with caplog.at_level(logging.WARNING, logger="openbim"):
            assert w._passe_id(None, None, _RhiCreateFalso(), None, np.zeros(16, np.float32)) is False
        assert w._pip_id is None and sum("pick por pixel" in r.getMessage() for r in caplog.records) == 1
        w._id_trabalho = None
        _confere_caixas(w, lotes)
    finally:
        w.close(), shiboken6.delete(w)
