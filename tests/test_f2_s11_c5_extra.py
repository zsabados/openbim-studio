# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C5, complemento do implementador: polilinha sem pontos; passo de desenho com o modelo ocupado."""
import time

from test_f2_s11_c1_oraculo import forma, linha, montar
from test_f2_s11_c5_oraculo import (  # noqa: F401  (fixtures)
    D, _aguardar, _limpa, _pastas_isoladas, abrir, erros, janela8, mostra, novo, risco, sossegar, t, vistos)


def test_polilinha_sem_pontos_so_pula_ela(novo):  # noqa: F811
    c = montar(novo)
    a, ruim, b = linha(c, c.p1), linha(c, c.p1), linha(c, c.p1)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        forma(c.f, ruim)[1].Points = ()
    assert [d.guid for d in D.ler_desenhos(c.f, c.p1)] == [a, b]


def test_passo_de_desenho_com_modelo_ocupado_nao_pede_completo(t, erros):  # noqa: F811
    lig = abrir(t)
    sossegar(t, lig)
    n, t.olho.recusas, t.olho.ocupado = len(t.ger.pedidos), 0, True
    a = risco(t)
    fim = time.monotonic() + 0.6
    assert _aguardar(lambda: t.olho.recusas > 1 and time.monotonic() > fim, 10.0)
    t.olho.ocupado = False
    mostra(lig, a)
    sossegar(t, lig)
    assert len(t.ger.pedidos) == n and erros == []


def test_preparar_com_orcamento_avanca_a_cada_chamada_e_termina():
    from openbim_app.planta2d import desenho2d_estilo as E
    anel = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0))
    areas = [E.Desenho(g, "area", anel, "sem", p) for g, p in (("s", "solido"), ("a", "45"), ("b", "45"), ("c", "45"))]
    saida, voltas, pendente = (), 0, True
    while pendente and voltas < 10:
        saida, pendente = E.preparar(areas, 100, saida, orcamento_s=-1.0)
        voltas += 1
    assert voltas == 3 and [m is not None for _, m in saida] == [False, True, True, True]
