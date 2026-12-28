# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP planta rapida, parte b (Opus; so o autor do oraculo edita): a tela de verdade.
A tela pede `por_peca` e o que ela mostra (completo + leve, com porta em simbolo e peca abaixo do corte) e igual ao de hoje.
Contrato: docs/state/reports/F2-DESEMP/spec-planta-rapida.md. Hoje falha: a tela nao pede `por_peca`."""
import json
import threading

import numpy as np
import pytest

import obim_geometria.desenho as D
import obim_geometria.faixas as F
import s06_t07_aux as S7
from openbim_app import esquadrias as ES, paredes as PA
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_desemp_planta_oraculo import Ajudantes
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, abrir, erros, janela7, ligar_cena  # noqa: F401


@pytest.fixture(autouse=True)
def _hibrido_desligado(monkeypatch):
    """Ambiente deste oraculo: moveis no motor completo. O programa com o hibrido ligado: test_f2_desemp_ligado_oraculo.py."""
    monkeypatch.setenv("OBIM_HIBRIDO_MOVEIS", "0")


def _comandos(lig):
    """Tudo o que a planta pinta, sem ordem nem sentido, em 0,01 px."""
    saida = []
    for c in lig.widget.comandos_desenho():
        p = (np.round(np.asarray(c.pontos, float), 2) + 0.0).tolist()
        fechado = len(p) > 2 and p[0] == p[-1]
        pts = sorted(tuple(sorted((tuple(a), tuple(b)))) for a, b in zip(p, p[1:])) if fechado or len(p) == 2 else min(p, p[::-1])
        saida.append((c.tipo, c.guid or "", repr(pts), c.cor))
    return sorted(saida)


def _de_hoje(t, lig):
    """Completo do mesmo estado pelo caminho de hoje, sem faixas nem `por_peca`, no formato que a ligacao guarda."""
    from openbim_app.desenho.gerente import _motor_padrao
    from openbim_app.planta2d import completo
    from openbim_app.planta2d.vista import calcular_hachuras
    d = _motor_padrao("planta", t.w.projeto.sessao._arquivo, lig.gid,
                      {"sem_projecao": True, "threads": 1, "executor": lambda q: D.processar(json.loads(json.dumps(q)))},
                      cancelar=threading.Event(), progresso=lambda *_: None, cache=None)
    p = completo.ler(d["svg"], DESL[:2])
    return p.grupos, calcular_hachuras(p.grupos, dict(lig.materiais), lig.camada.escala_denominador)


def test_a_tela_pede_por_peca_e_mostra_o_mesmo(janela7, monkeypatch, erros):  # noqa: F811
    t = janela7
    ligar_cena(t, monkeypatch)
    pr = t.w.projeto

    def parede(p1, p2):
        g = PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], p1, p2, 0.0, 2.8, .15, "eixo", None),
                     fabrica=("Parede 15 cm", "Bloco cerâmico"), juntar=True)
        t.w._parede_criada(g)
        return g
    A, B, X = parede((0, 0), (4, 0)), parede((4, 0), (4, 3)), parede((10, 0), (14, 4))
    porta = ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", A, 2.0, .80, 2.10, None, True, True, None),
                     fabrica=("Porta 80", "Madeira"))
    t.w._aplicar_resumo(pr.historico.ultimo_resumo)
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="moveis"):
        f = esc.arquivo
        k = PA._k(f)
        c = lambda *m: S7.caixa(f, "IfcFurniture", "movel", *(v * k for v in m))  # noqa: E731
        ms = c(12, 1.4, 0, .8, .6, .7), c(1, 5, 0, 1, .5, .7), c(8, 20, 0, .8, .6, 2), c(3, 5, 1.6, 1, .5, .5)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), *ms)
        barrado, solto, armario, aereo = (e.GlobalId for e in ms)
    t.w._aplicar_resumo(pr.historico.ultimo_resumo)
    assert t.w.aguardar_3d(15.0)

    ger, pedidos = t.w.gerente_planta(), []
    original = ger.pedir

    def pedir(tipo, *a, **k):
        pedidos.append((tipo, dict(k)))
        return original(tipo, *a, **k)
    monkeypatch.setattr(ger, "pedir", pedir)
    lig = abrir(t)
    assert _aguardar(lambda: lig._completo is not None and lig._chave is None and not lig._timer.isActive() and not lig.ocupada(), 40.0)
    assert lig.aguardar(15.0) and not lig.simplificada()
    assert pedidos and all(tp == "planta" and k.get("por_peca") is True and k.get("sem_projecao") is True for tp, k in pedidos)

    na_tela = _comandos(lig)
    assert {A, B, X, armario, solto} <= set(lig.widget._completo), "pre-condicao: vem do completo"
    assert not {porta, barrado, aereo} & set(lig.widget._completo), "pre-condicao: a leve e que mostra"
    assert {porta, barrado} <= {c[1] for c in na_tela}, "porta e movel baixo aparecem"
    with monkeypatch.context() as m:
        m.setattr(F, "rodar_filho", Ajudantes())
        m.setattr(D, "LIMIAR_MEGAGRUPO_FRACAO", 9.0)
        grupos, hach = _de_hoje(t, lig)
    assert porta in grupos, "hoje a porta e calculada e jogada fora"
    lig._completo, lig._hach = (lig._completo[0], grupos), hach
    lig._trocar()
    assert lig.aguardar(15.0)
    assert _comandos(lig) == na_tela
    assert erros == []
