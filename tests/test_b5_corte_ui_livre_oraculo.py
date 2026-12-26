# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo B5: coleta de geometria e copia de caixas no corte sem travar a thread da UI."""
from __future__ import annotations

import threading
import time

import numpy as np

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b2_oraculo import cx, ret
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A2_, A_, B_, B_ATRAS_DE_A, B_ATRAS_DE_A2, B_LIVRE, K_, _aguardar, _pastas_isoladas, abrir_corte, base, carregar,
    completa, corte, erros, janela7, malhas, nova_ligacao, peca, trocar, vista,
)
from test_f2_v2d_b3_oraculo_b import gravar
import openbim_app.vistas_ifc as V


def test_b5_zero_geometria_e_copia_caixas_na_ui(base, erros, monkeypatch):
    t = base
    a, b, k = peca(t), peca(t), peca(t)
    carregar(t, {a: A_, b: B_, k: K_})

    chamadas_gp_ui = []
    chamadas_geo_ui = []
    chamadas_geo_bg = []
    orig_gp = t.v.geometria_peca
    orig_geo = t.cena.geometria

    def spy_gp(*args, **kwargs):
        if threading.current_thread() is threading.main_thread():
            chamadas_gp_ui.append(args[0])
        return orig_gp(*args, **kwargs)

    def spy_geo(g, m):
        if threading.current_thread() is threading.main_thread():
            chamadas_geo_ui.append(g)
        else:
            chamadas_geo_bg.append(g)
        return orig_geo(g, m)

    monkeypatch.setattr(t.v, "geometria_peca", spy_gp)
    monkeypatch.setattr(t.cena, "geometria", spy_geo)

    assert hasattr(t.v, "_caixas_lock")
    lig = abrir_corte(t)
    trocar(t, {a: A2_})
    completa(lig)
    vista(lig, a, ret(4, 5, 8, 7.8))
    vista(lig, b, B_ATRAS_DE_A2)

    assert chamadas_gp_ui == []
    assert chamadas_geo_ui == []
    assert {a, b, k} <= set(chamadas_geo_bg)
    assert erros == []


def test_b5_stress_concorrente_sem_runtime_error_e_sem_ressuscitar(corte, erros, monkeypatch):
    t, lig = corte, corte.lig
    orig_geo = t.cena.geometria

    def geo_lenta(g, m):
        time.sleep(0.01)
        return orig_geo(g, m)

    monkeypatch.setattr(t.cena, "geometria", geo_lenta)

    # Dispara releitura de quadro para rodar _coletar_tudo enquanto _caixas sofre mutacoes concorrentes.
    t.w._aplicar_resumo(gravar(t, lambda f: V.mudar_profundidade(f, t.gid, 6.0), "Profundidade")[1])

    parar = threading.Event()
    falhas = []

    def mutar_caixas():
        i = 0
        try:
            while not parar.is_set() and i < 80:
                with t.v._caixas_lock:
                    k_tmp = f"TMP_{i}"
                    t.v._caixas[k_tmp] = (np.array([100.0, 100.0, 100.0]), np.array([101.0, 101.0, 101.0]))
                    t.v._caixas.pop(k_tmp, None)
                i += 1
                time.sleep(0.001)
        except Exception as exc:
            falhas.append(exc)

    th = threading.Thread(target=mutar_caixas, daemon=True)
    th.start()
    try:
        trocar(t, {t.A: A2_})
        trocar(t, {}, [t.B])  # B removida nao pode ressuscitar por coleta em voo
        completa(lig)
    finally:
        parar.set()
        th.join(timeout=2.0)

    assert falhas == []
    assert erros == []
    assert t.B not in lig.camada.guids()
    assert t.B not in lig._pecas
    vista(lig, t.A, ret(4, 5, 8, 7.8))


def test_b5_compativel_duble_sem_cena_e_sem_lock(base, erros, monkeypatch):
    from types import SimpleNamespace
    from test_f2_v2d_b3_oraculo import DESL, nova_ligacao
    t = base
    a = peca(t)
    carregar(t, {a: A_})
    v_duble = SimpleNamespace(
        _caixas=dict(t.v._caixas),
        _adaptador=t.v._adaptador,
        escondidos=t.v.escondidos,
        guids_selecionados=t.v.guids_selecionados,
        pecas_mudaram=t.v.pecas_mudaram,
        cena_limpa=t.v.cena_limpa,
        selecao_mudou=t.v.selecao_mudou,
        escondidos_mudaram=t.v.escondidos_mudaram,
        parede_ativa=t.v.parede_ativa,
    )
    with monkeypatch.context() as m:
        m.setattr(t.w, "viewport_3d", v_duble)
        lig = nova_ligacao(t, t.gid)
    assert _aguardar(lig.pronta, 15.0)
    completa(lig)
    p = lig.camada.peca(a)
    assert p is not None and p.provisoria
    mn, mx = np.asarray(A2_[0]).min(0) - DESL, np.asarray(A2_[0]).max(0) - DESL
    v_duble._caixas[a] = (mn, mx)
    lig._ao_lote(malhas({a: A2_}), ())
    completa(lig)
    p2 = lig.camada.peca(a)
    assert p2 is not None and p2.provisoria
    assert erros == []
