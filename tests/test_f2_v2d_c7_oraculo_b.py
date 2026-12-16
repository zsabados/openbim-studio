# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C7, parte b (Opus; so o autor do oraculo edita): parcial proprio da planta sem obimcore, geracao,
pendentes acumulados, trava de leitura (espera=5.0, sem copia da sessao) e regra de thread (corta no fundo, aplica na tela).
Contrato: docs/state/reports/F2-V2D/C7-api-oraculo.md. Vigia: CamadaLeve._por/_tirar da INSTANCIA lig.camada (funil do C2),
leve.cortar_malha_no_plano (o nome que o leve usa), atualizacao_3d.lote_parcial (chamado como modulo) e sessao.ler.
Hoje: falha em w.ligacao_planta (AttributeError)."""
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from test_f2_v2d_c7_oraculo import (  # noqa: F401  (fixtures)
    DESL, TOL, _pastas_isoladas, abrir, com_cena, desenhados, erros, janela7, mover, parede)
from test_f2_v2d_c2_oraculo import _caixa

TELA = threading.main_thread


def lote(pecas, desl=DESL):
    """LoteMalha do formato real (montar_lote) com malhas dadas no espaco local."""
    from openbim_app.viewport.viewport_qrhi.carregador import montar_lote
    d, prods = np.array(desl, float), []
    for i, (g, (v, t)) in enumerate(pecas.items()):
        v = np.asarray(v, float)
        prods.append((i + 1, g, v + d, np.zeros((len(v), 3), np.float32), np.full((len(v), 4), 200, np.uint8),
                      np.asarray(t).reshape(-1).astype(np.uint32)))
    return montar_lote(0, prods, d, len(prods), len(prods))


@pytest.fixture
def espioes(janela7, monkeypatch):
    import openbim_app.viewport.atualizacao_3d as A3
    from openbim_app.planta2d import leve
    t, sess = janela7, janela7.w.projeto.sessao
    s = SimpleNamespace(cortes=[], lotes=[], leituras=[], atualizar=[], parar=None, entrou=threading.Event(), saidas=0,
                        lk=threading.Lock())
    corte0, lp0, ler0, atu0 = leve.cortar_malha_no_plano, A3.lote_parcial, sess.ler, t.v.atualizar_pecas

    def corte(*a, **k):
        s.cortes.append((threading.current_thread() is TELA(), threading.get_ident() in sess._leitores))
        with s.lk:  # so o 1o corte depois de travar() fica preso
            prende = s.parar is not None and not s.parar.is_set() and not s.entrou.is_set()
            s.entrou.set() if prende else None
        if prende:
            s.parar.wait(30)
        try:
            return corte0(*a, **k)
        finally:
            s.saidas += 1

    def lp(arq, guids, desl, *a, **k):
        s.lotes.append(SimpleNamespace(mesmo=arq is sess._arquivo, sob_ler=threading.get_ident() in sess._leitores,
                                       tela=threading.current_thread() is TELA(), desl=np.array(desl, float), guids=list(guids)))
        return lp0(arq, guids, desl, *a, **k)

    def ler(espera=None):
        quem = sys._getframe(1).f_code.co_filename.replace("\\", "/")
        s.leituras.append((quem.endswith("planta2d/ligacao.py"), espera, threading.current_thread() is TELA()))
        return ler0(espera=espera)

    monkeypatch.setattr(leve, "cortar_malha_no_plano", corte)
    monkeypatch.setattr(A3, "lote_parcial", lp)
    monkeypatch.setattr(sess, "ler", ler)
    monkeypatch.setattr(t.v, "atualizar_pecas", lambda *a: (s.atualizar.append(a), atu0(*a))[1])
    yield s
    if s.parar is not None:
        s.parar.set()


@pytest.fixture
def sem_cena(espioes, janela7, monkeypatch):
    t = janela7
    monkeypatch.setattr(t.v, "_cena", None)  # reserva sem obimcore (offscreen/xvfb)
    t.s, t.lig = espioes, abrir(t)
    return t


@pytest.fixture
def com_cena_v(espioes, com_cena):  # espioes antes da abertura da planta
    com_cena.s = espioes
    return com_cena


def vigiar(lig):
    """Registra toda mudanca da camada da ligacao (funil _por/_tirar do C2): (nome, guid, na_tela, caixa)."""
    c, reg = lig.camada, []
    for nome in ("_por", "_tirar"):
        def w(g, *a, _o=getattr(c, nome), _n=nome):
            reg.append((_n, g, threading.current_thread() is TELA(), tuple(a[0]["caixa"]) if a else None))
            return _o(g, *a)
        setattr(c, nome, w)
    return reg


def esperar_fundo(lig, limite=15.0):
    """Espera o fundo acabar SEM processar eventos: o resultado fica parado na fila da tela."""
    fim = time.monotonic() + limite
    while lig.ocupada() and time.monotonic() < fim:
        time.sleep(0.01)
    assert not lig.ocupada(), "fundo nao terminou sem a tela (o fundo nao pode esperar a tela)"


def caixa_parede(p1, p2, desl=DESL):
    from openbim_app.planta2d import leve
    r = leve.retangulo_parede(tuple(np.subtract(p1, desl[:2])), tuple(np.subtract(p2, desl[:2])), 0.15, "eixo").reshape(-1, 2)
    return (*r.min(axis=0), *r.max(axis=0))


def corte_igual(lig, g, p1, p2):
    p = lig.camada.peca(g)
    assert p is not None, f"{g} fora da planta"
    assert len(p.aneis) == 1 and not p.provisoria and not p.outro_nivel and g in desenhados(lig, "corte")
    assert np.allclose(p.caixa, caixa_parede(p1, p2), atol=TOL, rtol=0), (p.caixa, caixa_parede(p1, p2))


def test_01_sem_obimcore_planta_pede_o_proprio_parcial(sem_cena, erros):
    t, s, lig = sem_cena, sem_cena.s, sem_cena.lig
    assert t.v._cena is None and lig.camada.guids() == []
    reg = vigiar(lig)
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert lig.aguardar(15.0)
    corte_igual(lig, g, (0.0, 0.0), (4.0, 0.0))
    assert s.atualizar == [], "sem _cena ninguem chama atualizar_pecas (ele chama self._cena.atualizar)"
    assert s.lotes, "parcial proprio por atualizacao_3d.lote_parcial (chamado como modulo)"
    for x in s.lotes:
        assert x.mesmo and x.sob_ler and not x.tela, "arquivo da sessao (sem copia), sob ler, fora da tela"
        assert np.allclose(x.desl, DESL) and g in x.guids
    minhas = [x for x in s.leituras if x[0]]
    assert minhas and all(e == 5.0 and not tela for _, e, tela in minhas), minhas
    assert s.cortes and not any(tela or sob for tela, sob in s.cortes), "corte fora da tela e fora da trava"
    assert reg and all(tela for _, _, tela, _ in reg), "camada so muda na tela"
    assert erros == []


def test_02_passo_novo_descarta_resultado_velho_ja_postado(sem_cena, erros):
    t, lig = sem_cena, sem_cena.lig
    reg = vigiar(lig)
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    esperar_fundo(lig)
    assert lig.camada.peca(g) is None, "sem processar eventos nada foi aplicado"
    mover(t, [g], 2.0)  # passo novo: o resultado do 1o (parede em x=0) fica velho
    assert lig.aguardar(15.0)
    corte_igual(lig, g, (2.0, 0.0), (6.0, 0.0))
    velho = caixa_parede((0.0, 0.0), (4.0, 0.0))
    aplicados = [cx for n, gg, _, cx in reg if n == "_por" and gg == g]
    assert aplicados and not any(np.allclose(cx, velho, atol=TOL) for cx in aplicados), "resultado velho nunca aplicado"
    assert erros == []


def test_03_pendentes_acumulam_e_lote_de_duas_pecas(sem_cena):
    t, lig = sem_cena, sem_cena.lig
    g1 = parede(t, (0.0, 0.0), (4.0, 0.0))
    esperar_fundo(lig)
    g2 = parede(t, (0.0, 3.0), (4.0, 3.0))  # descarta o 1o: o 2o pedido tem de levar g1 tambem
    assert lig.aguardar(15.0)
    corte_igual(lig, g1, (0.0, 0.0), (4.0, 0.0))
    corte_igual(lig, g2, (0.0, 3.0), (4.0, 3.0))
    mover(t, [g1, g2], 1.0)  # um lote com as duas pecas (indices por primeiro_vertice)
    assert lig.aguardar(15.0)
    corte_igual(lig, g1, (1.0, 0.0), (5.0, 0.0))
    corte_igual(lig, g2, (1.0, 3.0), (5.0, 3.0))


def test_04_parcial_espera_a_trava_sem_travar_a_tela(sem_cena):
    from openbim_app import paredes as P
    t, lig, pr = sem_cena, sem_cena.lig, sem_cena.w.projeto
    geo = P.Geo(t.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None)
    g = P.criar(pr.sessao, pr.historico, geo, fabrica=("Parede 15 cm", "Bloco cerâmico"))
    segura = threading.Event()

    def escritor():
        with pr.sessao.escrever():
            segura.set()
            time.sleep(1.0)

    th = threading.Thread(target=escritor, daemon=True)
    th.start()
    assert segura.wait(5.0)
    t0 = time.monotonic()
    t.w._parede_criada(g)
    assert time.monotonic() - t0 < 0.5, "a tela nao espera a trava"
    th.join(5.0)
    assert lig.aguardar(15.0)
    corte_igual(lig, g, (0.0, 0.0), (4.0, 0.0))  # esperou ate 5 s (espera=5.0) e entrou


def test_05_corta_no_fundo_e_aplica_so_na_tela(com_cena_v, erros):
    from openbim_app.planta2d import leve
    t, s, lig = com_cena_v, com_cena_v.s, com_cena_v.lig
    assert s.cortes and not any(tela or sob for tela, sob in s.cortes), "abrir: corte no fundo, fora da trava"
    assert t.cena.fora_da_tela == [] and set(t.cena.pedidos) >= {t.A, t.B}, "geometria da cena so na tela"
    reg = vigiar(lig)
    c = parede(t, (0.0, 6.0), (4.0, 6.0))
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    corte_igual(lig, c, (0.0, 6.0), (4.0, 6.0))
    assert reg and all(tela for _, _, tela, _ in reg) and not any(tela or sob for tela, sob in s.cortes)
    x0, y0, x1, y1 = lig.camada.peca(c).caixa
    malha = {"0" * 21 + "Y": leve.Malha(*_caixa(x1 + 2, y0, -4.0, x1 + 3, y0 + 1, 0.0), lig.camada.nivel)}
    saida = {}
    th = threading.Thread(target=lambda: saida.update(calc=lig.calcular(malha)))
    th.start()
    th.join(10.0)
    assert "calc" in saida, "calcular roda fora da tela"
    n = len(reg)

    def aplicar_fora():
        try:
            saida["r"] = lig.aplicar(saida["calc"])
        except RuntimeError as e:
            saida["erro"] = e

    th = threading.Thread(target=aplicar_fora)
    th.start()
    th.join(10.0)
    assert "erro" in saida and "r" not in saida, "aplicar fora da tela tem de falhar (RuntimeError)"
    assert len(reg) == n and "0" * 21 + "Y" not in lig.camada.guids(), "nem calcular nem aplicar fora da tela mexem na camada"
    assert lig.aplicar(saida["calc"]) is True and "0" * 21 + "Y" in lig.camada.guids()
    assert all(tela for _, _, tela, _ in reg[n:])
    assert erros == [] and t.cena.fora_da_tela == []
