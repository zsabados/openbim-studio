# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C6b, parte 4 (rodada 3, após o lote Opus REV3b; só o autor do oráculo edita). Fixture `c6`, `espiao` e
auxiliares nos oráculos c6b e c6b2. Fixado aqui (vermelho no commit 1839d11):
  Peça só alterada (mover, renomear, Ctrl+Z de um mover): o parcial troca a peça na cena e atualiza w._produtos_3d
      (classe, nome novo), mas NÃO remonta a árvore (painel_modelo.carregar_sessao) nem a visibilidade
      (controle_visibilidade.definir_modelo) e o filtro de classes da árvore (painel_modelo._classes_ativas) fica como o
      usuário deixou. Só peça nova (ou que volta: apagada e desfeita) remonta: já fixado em c6b test_01 e c6b3 r5/g3.
  Deslocamento da cena mudou entre o pedido do parcial e o resultado (recarga inteira terminou no meio): o lote com o
      deslocamento velho nunca vai à cena; o passo chega ao 3D por um lote com o deslocamento atual ou pela recarga de hoje.
  Exceção em cena.atualizar (nanobind) ao aplicar o parcial: não sobe crua (sys.excepthook vazio); cai na recarga de hoje
      e o passo seguinte volta ao parcial.
Fora deste oráculo: guarda de _produtos_3d vazio no _aplicar_resumo (baixo 3 do REV3b; texto do c6b fica como está até o
líder decidir); itens 5 e 6 do REV3b (registro, sem comportamento novo)."""
import sys
import threading

import numpy as np
import pytest

from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  (fixtures)
from test_f2_s04_c6b2_oraculo import espiao  # noqa: F401  (fixture)
from test_f2_s04_c6b_oraculo import DESL, c6, gl, guid, mover, ok, passo  # noqa: F401  (c6 = fixture)


@pytest.fixture
def contadores(c6, monkeypatch):
    """Conta remontagens da árvore e da visibilidade depois que as duas ficaram prontas (a carga inicial não conta)."""
    w = c6.w
    assert _aguardar(lambda: w.controle_visibilidade.vis is not None and w.painel_modelo._raiz_original is not None, 10)
    _aguardar(lambda: False, 0.3)
    pm, cv, cont = w.painel_modelo, w.controle_visibilidade, {"arvore": 0, "vis": 0}

    def conta(obj, nome, chave):
        orig = getattr(obj, nome)

        def falso(*a, **k):
            cont[chave] += 1
            return orig(*a, **k)
        monkeypatch.setattr(obj, nome, falso)
    conta(pm, "carregar_sessao", "arvore")
    conta(cv, "definir_modelo", "vis")
    return cont


def _sem_remontar(cont):
    _aguardar(lambda: cont["arvore"] or cont["vis"], 3.0)  # negativa assíncrona: dá tempo de a remontagem aparecer
    assert cont == {"arvore": 0, "vis": 0}, f"peça só alterada remontou árvore/visibilidade: {cont}"


# ---------------------------------------------------------------- médio 1 do REV3b

def test_m1_mover_e_desfazer_nao_remontam_nem_zeram_o_filtro(c6, contadores):
    w = c6.w
    pm, a_ = w.painel_modelo, guid(c6, "A")
    assert "IfcWall" in pm._classes_ativas
    pm._alternar_classe("IfcWall", False)  # o usuário desmarca paredes no filtro da árvore
    passo(c6, mover("A"))
    ok(c6)
    assert c6.cena.at and a_ in gl(c6.cena.at[-1][0]), "o mover não chegou à cena pelo parcial"
    assert w._produtos_3d.get(a_, ("",))[0] == "IfcWall", "peça movida saiu de _produtos_3d"
    n = len(c6.cena.at)
    w.action_desfazer.trigger()  # Ctrl+Z de um mover também é só alteração
    ok(c6)
    assert len(c6.cena.at) == n + 1 and a_ in gl(c6.cena.at[-1][0]), "o Ctrl+Z não chegou à cena pelo parcial"
    assert w._produtos_3d.get(a_, ("",))[0] == "IfcWall"
    _sem_remontar(contadores)
    assert "IfcWall" not in pm._classes_ativas, "filtro de classe da árvore perdido depois de mover"
    assert c6.lotes == [], "mover não recarrega o 3D"


def test_m2_renomear_nao_remonta_e_atualiza_o_nome(c6, contadores):
    from openbim_app import edicao
    w = c6.w
    pr, a_ = w.projeto, guid(c6, "A")
    r = edicao.renomear(pr.sessao, pr.historico, a_, "A2")
    w._aplicar_resumo(r)
    ok(c6)
    assert c6.cena.at and a_ in gl(c6.cena.at[-1][0]), "o renomear não chegou à cena pelo parcial"
    assert w._produtos_3d.get(a_) == ("IfcWall", "A2"), w._produtos_3d.get(a_)
    _sem_remontar(contadores)
    assert c6.lotes == []


# ---------------------------------------------------------------- baixo 2 do REV3b

def test_b2_lote_com_deslocamento_velho_nao_vai_a_cena(c6, espiao):
    w = c6.w
    v, a_ = w.viewport_3d, guid(c6, "A")
    espiao.sessao, espiao.solta = w.projeto.sessao, threading.Event()
    passo(c6, mover("A"))
    assert _aguardar(lambda: bool(espiao.chamadas), 10)
    novo = np.array((DESL[0], DESL[1], DESL[2] + 1.0))
    v._adaptador.deslocamento = novo.copy()  # recarga inteira terminou com outro deslocamento antes do resultado
    espiao.solta.set()
    ok(c6)
    _aguardar(lambda: False, 0.5)
    for lote, _, _ in c6.cena.at:
        assert lote is None or np.allclose(lote.deslocamento, novo), f"lote com deslocamento velho: {lote.deslocamento}"
    chegou = any(lote is not None and a_ in gl(lote) for lote, _, _ in c6.cena.at)
    assert chegou or _aguardar(lambda: bool(c6.lotes), 10), "o passo se perdeu: nem lote novo nem recarga"
    _aguardar(lambda: w._grav_cancel is None, 10)


# ---------------------------------------------------------------- baixo 4 do REV3b

def test_b4_excecao_na_cena_cai_na_recarga_sem_subir_crua(c6, monkeypatch):
    w = c6.w
    a_, erros, orig = guid(c6, "A"), [], c6.cena.atualizar
    monkeypatch.setattr(sys, "excepthook", lambda *a: erros.append(a))
    monkeypatch.setattr(threading, "excepthook", lambda a: erros.append(a))
    falhar = [True]

    def atualizar(lote, remover):
        if falhar[0]:
            falhar[0] = False
            raise RuntimeError("nanobind: cena recusou o lote")
        return orig(lote, remover)
    monkeypatch.setattr(c6.cena, "atualizar", atualizar)
    passo(c6, mover("A"))
    ok(c6)
    _aguardar(lambda: False, 0.3)
    assert not falhar[0], "a cena não foi chamada"
    assert erros == [], f"exceção da cena subiu crua: {erros}"
    assert _aguardar(lambda: bool(c6.lotes), 10), "exceção na cena: recarga de hoje"
    _aguardar(lambda: w._grav_cancel is None, 10)
    n = len(c6.lotes)
    passo(c6, mover("A"))
    ok(c6)
    assert c6.cena.at and a_ in gl(c6.cena.at[-1][0]), "o passo seguinte não voltou ao parcial"
    assert len(c6.lotes) == n
