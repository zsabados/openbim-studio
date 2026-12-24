# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C5 (Opus; só o autor do oráculo edita): desenho 2D do IFC na aba da vista (spec F2-S11 §6 C5; revisões do C1 e do C2). [P] = escolha do oráculo.
Contrato: a ligação (`LigacaoPlanta`) lê NO FUNDO, sob `projeto.sessao.ler`, chamando `desenho2d.ler_desenhos(arquivo, gid)` PELO MÓDULO [P], e entrega NA TELA a
  `lig.widget.definir_desenhos([desenho2d_estilo.Desenho, ...])`, na ordem de criação. Lê ao abrir a aba e depois de `_aplicar_resumo` (passo, desfazer, refazer).
Conversão do lido (C1) para o pintado (C4): linha -> tipo; área -> preenchimento = tipo lido ("linhas_45" vira "45") e tipo = contorno.
  Pontos: (u, v) da vista -> mundo (ObjectPlacement da vista, com giro) -> menos o deslocamento da cena; deslocamento novo reposiciona.
Aba que não é dona, ou cuja lista não mudou, não recebe `definir_desenhos` por um passo de outra. [P]
Passo só de desenho 2D (criar, mover, apagar, desfazer, refazer), em qualquer aba: nenhuma malha vai ao 3D e nenhum desenho completo é pedido. Passo misto pede.
Modelo ocupado no fundo: tenta de novo sozinha. Resultado velho nunca aparece depois do novo. Aba fechada com leitura em voo: nada é entregue.
Desenho corrompido é pulado com aviso (logger "openbim...", com o GlobalId); os outros da vista aparecem.
Não fixado: arquivo e nome da camada, se `aguardar` conta a leitura dos desenhos, planta de forro."""
import threading
import time
from contextlib import contextmanager

import numpy as np
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s11_c1_oraculo import HACHURAS, QUAD, area, forma, girar, linha, montar, mundo
from test_f2_v2d_c8c_oraculo import (  # noqa: F401  (fixtures)
    DESL, _pastas_isoladas, abrir, erros, janela8, ligar_cena, parede)

from openbim_app import desenho2d as D
from openbim_app.planta2d import desenho2d_estilo as E, ligacao as L
from openbim_app.planta2d.vista import VistaPlanta
from openbim_app.transacao import Resumo

TRACO = ((0., 0.), (2., 0.), (2., 1.))
TERREO, COBERTURA = "Planta Térreo", "Planta Cobertura"
DEFEITOS = ("ponto de 1 coordenada", "polilinha vazia", "curva indexada", "forma vazia", "sem forma")


class Olho:
    """Entregas à tela e leituras do fundo. `ocupado`: ler() fora da tela recusa. `segurar`: a próxima leitura de desenhos para DEPOIS de soltar a trava."""

    def __init__(self, t, mp):
        self.entregas, self.leituras, self.recusas = [], [], 0  # (widget, desenhos, na tela?), (vista, na tela?)
        self.ocupado, self.segurar, self.presa, self.solta = False, False, threading.Event(), threading.Event()
        sessao, tl = t.w.projeto.sessao, threading.local()
        ler, ler_desenhos, definir = sessao.ler, D.ler_desenhos, VistaPlanta.definir_desenhos

        def na_tela():
            return threading.current_thread() is threading.main_thread()

        def definir2(widget, desenhos):
            desenhos = tuple(desenhos)
            self.entregas.append((widget, desenhos, na_tela()))
            return definir(widget, desenhos)

        def ler_desenhos2(arquivo, vista):
            tl.leu = True
            self.leituras.append((vista, na_tela()))
            return ler_desenhos(arquivo, vista)

        @contextmanager
        def ler2(espera=None):
            from openbim_app.sessao_modelo import ModeloOcupado
            if self.ocupado and not na_tela():
                self.recusas += 1
                raise ModeloOcupado("ocupado (teste)")
            tl.leu = False
            with ler(espera=espera) as a:
                yield a
            if tl.leu and self.segurar and not na_tela():
                self.segurar = False
                self.presa.set()
                self.solta.wait(20.0)
        mp.setattr(D, "ler_desenhos", ler_desenhos2)
        mp.setattr(VistaPlanta, "definir_desenhos", definir2)
        mp.setattr(sessao, "ler", ler2)

    def de(self, lig):
        return [d for w, d, _ in self.entregas if w is lig.widget]


@pytest.fixture
def t(janela8, monkeypatch):  # noqa: F811
    monkeypatch.setattr(L, "ATRASO_COMPLETO_MS", 50)
    janela8.olho = Olho(janela8, monkeypatch)
    yield janela8
    janela8.olho.solta.set()


def faz(t, nome, *a, **kw):
    """Ação do módulo (1 passo) e o resumo dela pela janela, como a ferramenta fará."""
    h = t.w.projeto.historico
    r = getattr(D, nome)(t.w.projeto.sessao, h, *a, **kw)
    t.w._aplicar_resumo(h.ultimo_resumo)
    return r


def risco(t, vista=TERREO, pts=TRACO, tipo="fina"):
    return faz(t, "criar_linha", t.vistas[vista]["gid"], pts, tipo)


def vistos(lig):
    return [d.guid for d in lig.widget._desenhos]


def mostra(lig, *guids):
    assert _aguardar(lambda: vistos(lig) == list(guids), 10.0), f"na tela: {vistos(lig)}; esperado: {list(guids)}"


def sossegar(t, *ligs, s=0.4):  # fim do que estiver em voo, para provar que algo NÃO aconteceu
    fim = time.monotonic() + s
    assert t.w.aguardar_3d(15.0) and all(lig.aguardar(15.0) for lig in ligs)
    _aguardar(lambda: time.monotonic() > fim, s + 5.0)
    assert t.w.aguardar_3d(15.0) and all(lig.aguardar(15.0) for lig in ligs)


def escala(t):
    import ifcopenshell.util.unit as UU
    return 1.0 / UU.calculate_unit_scale(t.w.projeto.sessao._arquivo)


def no_lugar(t, lig, desl=DESL):
    """Cada ponto na tela = ponto do IFC no mundo (lido cru, sem o módulo) menos o deslocamento da cena."""
    f, k = t.w.projeto.sessao._arquivo, escala(t)
    return all(np.allclose(d.pontos, [np.subtract(mundo(f, d.guid, i, k)[:2], desl[:2]) for i in range(len(d.pontos))], atol=1e-6)
               for d in lig.widget._desenhos)


def test_01_abrir_criar_mover_apagar_desfazer_e_refazer(t, erros):  # noqa: F811
    a = risco(t)  # antes de abrir a aba
    lig = abrir(t)
    mostra(lig, a)
    b = faz(t, "criar_area", t.vistas[TERREO]["gid"], QUAD, "solido", "sem")
    mostra(lig, a, b)
    assert no_lugar(t, lig)
    antes = lig.widget._desenhos[0].pontos
    faz(t, "mover_desenhos", [a], (1.5, -0.5))
    assert _aguardar(lambda: np.allclose(lig.widget._desenhos[0].pontos, np.add(antes, (1.5, -0.5))), 10.0) and no_lugar(t, lig)
    faz(t, "apagar_desenhos", [a])
    mostra(lig, b)
    t.w.desfazer_global()
    mostra(lig, a, b)
    t.w.desfazer_global()
    assert _aguardar(lambda: np.allclose(lig.widget._desenhos[0].pontos, antes), 10.0), "desfazer o mover"
    t.w.desfazer_global()
    mostra(lig, a)
    t.w.desfazer_global(refazer=True)
    mostra(lig, a, b)
    assert all(tela for *_, tela in t.olho.entregas), "definir_desenhos só na tela"
    assert t.olho.leituras and not any(tela for _, tela in t.olho.leituras), "ler_desenhos só no fundo"
    assert erros == []


def test_02_tipos_chegam_a_pintura(t):
    vista = t.vistas[TERREO]["gid"]
    lin = [risco(t, tipo=x) for x in D.LINHAS]
    are = {x: faz(t, "criar_area", vista, QUAD, x, c) for x, c in zip(D.PREENCHIMENTOS, ("sem", "fina", "media", "grossa", "tracejada") * 2)}
    lig = abrir(t)
    mostra(lig, *lin, *are.values())
    por = {d.guid: d for d in lig.widget._desenhos}
    assert all(isinstance(d, E.Desenho) for d in por.values())
    assert [(por[g].classe, por[g].tipo, por[g].preenchimento) for g in lin] == [("linha", x, None) for x in D.LINHAS]
    assert [(por[g].classe, por[g].tipo, len(por[g].pontos)) for g in are.values()] == \
        [("area", c, 4) for c in (("sem", "fina", "media", "grossa", "tracejada") * 2)[:len(are)]]
    assert E.PREENCHIMENTOS[por[are["solido"]].preenchimento] == E.COR_SOLIDO
    assert E.PREENCHIMENTOS[por[are["mascara"]].preenchimento] == E.COR_MASCARA
    for x in HACHURAS:  # chave do IFC sem tradução cairia calada em "só contorno"
        assert por[are[x]].preenchimento == {"linhas_45": "45"}.get(x, x)
        assert E.hachura_area(por[are[x]].pontos, por[are[x]].preenchimento, 100) is not None


@pytest.mark.parametrize("em_voo", [False, True], ids=["parado", "leitura_em_voo"])
def test_03_vista_girada_e_deslocamento_novo_da_cena(t, erros, em_voo):  # noqa: F811
    pr, vista, k = t.w.projeto, t.vistas[COBERTURA]["gid"], escala(t)
    with pr.sessao.escrever() as e, pr.historico.transacao(e):
        girar(e.arquivo, e.arquivo.by_guid(vista), k, (5., 3., 3.), (0., 0., 1.), (0., 1., 0.))
    a = risco(t, COBERTURA)
    lig = abrir(t, COBERTURA)
    mostra(lig, a)
    # u aponta para +y e v para -x do mundo, origem (5, 3): (2, 1) -> (4, 5)
    assert np.allclose(lig.widget._desenhos[0].pontos, np.subtract([(5, 3), (5, 5), (4, 5)], DESL[:2]), atol=1e-6)
    lig.widget.definir_vista((4.5 - DESL[0], 4.0 - DESL[1]), 0.01)
    guids = [a]
    if em_voo:
        t.olho.segurar = True
        guids.append(risco(t, COBERTURA))
        assert _aguardar(t.olho.presa.is_set, 10.0)
    outro = (100.0, 50.0, 0.0)  # 3D recarregado: limpa a cena e volta com outro deslocamento
    t.v._adaptador.deslocamento = np.array(outro)
    t.v.cena_limpa.emit()
    t.v.pecas_mudaram.emit(None, ())
    t.olho.solta.set()
    assert _aguardar(lambda: vistos(lig) == guids and no_lugar(t, lig, outro), 10.0), lig.widget._desenhos
    sossegar(t, lig)
    assert vistos(lig) == guids and no_lugar(t, lig, outro) and erros == []


def test_04_duas_abas_so_a_dona_atualiza(t):
    a, b = risco(t), risco(t, COBERTURA)
    lt, lc = abrir(t), abrir(t, COBERTURA)
    mostra(lt, a)
    mostra(lc, b)
    sossegar(t, lt, lc)
    n = len(t.olho.de(lc))
    c = risco(t)
    mostra(lt, a, c)
    sossegar(t, lt, lc)
    faz(t, "apagar_desenhos", [a])
    mostra(lt, c)
    t.w.desfazer_global()
    mostra(lt, a, c)
    sossegar(t, lt, lc)
    assert vistos(lc) == [b] and len(t.olho.de(lc)) == n, "a outra aba não é refeita"
    d = risco(t, COBERTURA)  # aba de trás ou da frente: vale a vista dona
    mostra(lc, b, d)
    assert vistos(lt) == [a, c]


def test_05_resultado_velho_nao_cobre_o_novo(t, erros):  # noqa: F811
    lig = abrir(t)
    sossegar(t, lig)
    t.olho.segurar = True
    a = risco(t)
    assert _aguardar(t.olho.presa.is_set, 10.0), "a leitura do passo saiu no fundo"
    faz(t, "mover_desenhos", [a], (3.0, 0.0))
    novo_x = 3.0 - DESL[0]

    def em_dia(ds):
        return len(ds) == 1 and np.isclose(ds[0].pontos[0][0], novo_x)
    _aguardar(lambda: em_dia(lig.widget._desenhos), 1.0)  # quem lê em paralelo já mostra; quem usa fila espera a velha
    t.olho.solta.set()
    assert _aguardar(lambda: em_dia(lig.widget._desenhos), 10.0)
    sossegar(t, lig)
    ok = [em_dia(ds) for ds in t.olho.de(lig)]
    assert em_dia(lig.widget._desenhos) and all(ok[ok.index(True):]), "o velho apareceu depois do novo"
    assert erros == []


def test_06_modelo_ocupado_tenta_de_novo(t, erros):  # noqa: F811
    lig = abrir(t)
    sossegar(t, lig)
    t.olho.recusas, t.olho.ocupado = 0, True
    a = risco(t)
    fim = time.monotonic() + 0.6
    assert _aguardar(lambda: t.olho.recusas > 0 and time.monotonic() > fim, 10.0)
    assert vistos(lig) == []
    t.olho.ocupado = False
    mostra(lig, a)
    assert erros == []


def test_07_fechar_com_leitura_em_voo(t, erros):  # noqa: F811
    lig = abrir(t)
    sossegar(t, lig)
    t.olho.segurar = True
    a = risco(t)
    assert _aguardar(t.olho.presa.is_set, 10.0)
    n, w = len(t.olho.entregas), t.w
    w.fechar_aba(w.abas.indice_da_vista(lig.gid))
    t.olho.solta.set()
    fim = time.monotonic() + 0.4
    _aguardar(lambda: time.monotonic() > fim, 5.0)
    assert len(t.olho.entregas) == n and erros == []
    mostra(abrir(t), a)  # reabrir lê de novo


def test_08_passo_so_de_desenho_nao_refaz_peca_nem_pede_completo(t, monkeypatch, erros):  # noqa: F811
    from openbim_app.viewport import atualizacao_3d as A3
    ligar_cena(t, monkeypatch)
    p = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert t.w.aguardar_3d(15.0) and p in t.cena.malhas
    lt, lc = abrir(t), abrir(t, COBERTURA)
    sossegar(t, lt, lc)
    lotes, atualizar = [], t.cena.atualizar
    monkeypatch.setattr(t.cena, "atualizar", lambda lote, rem: (lotes.append((lote, tuple(rem))), atualizar(lote, rem))[1])
    n, malhas, camada = len(t.ger.pedidos), set(t.cena.malhas), set(lt.camada.guids())
    a = risco(t)
    b = faz(t, "criar_area", t.vistas[TERREO]["gid"], QUAD, "mascara", "sem")
    ultimo = t.w.projeto.historico.ultimo_resumo
    af = A3.afetados(t.w.projeto.sessao._arquivo, ultimo)
    assert not af.refazer and p not in af.remover
    for passo in (lambda: None, lambda: faz(t, "mover_desenhos", [a], (1.0, 0.0)), lambda: faz(t, "apagar_desenhos", [b]),
                  t.w.desfazer_global, t.w.desfazer_global, t.w.desfazer_global, lambda: t.w.desfazer_global(refazer=True)):
        passo()
        sossegar(t, lt, lc, s=0.2)
        assert len(t.ger.pedidos) == n, "passo só de desenho pediu o desenho completo"
    mostra(lt, a, b)
    assert all(lote is None and p not in rem for lote, rem in lotes), "peça refeita no 3D"
    assert set(t.cena.malhas) == malhas and set(lt.camada.guids()) == camada, "desenho virou peça"
    assert not {a, b} & (set(t.w._produtos_3d) | set(lc.camada.guids()))
    c = D.criar_linha(t.w.projeto.sessao, t.w.projeto.historico, t.vistas[TERREO]["gid"], TRACO, "fina")
    t.w._aplicar_resumo(Resumo((c,), (p,), (), (), (), ()))  # misto: desenho e parede no mesmo passo
    mostra(lt, a, b, c)
    assert _aguardar(lambda: len(t.ger.da_vista(lt.gid)) > 1, 10.0), "passo misto pede o completo"
    assert erros == []


def estragar(f, gid, defeito):
    d, pl, _ = forma(f, gid)
    rep = d.Representation.Representations[0]
    if defeito == "ponto de 1 coordenada":
        pl.Points = [f.createIfcCartesianPoint((0.0,)), *pl.Points[1:]]
    elif defeito == "polilinha vazia":
        rep.Items = [f.create_entity("IfcPolyline")]
    elif defeito == "curva indexada":
        rep.Items = [f.createIfcIndexedPolyCurve(f.createIfcCartesianPointList2D(((0.0, 0.0), (1.0, 0.0))), None, False)]
    elif defeito == "forma vazia":
        rep.Items = ()
    else:
        d.Representation = None


@pytest.mark.parametrize("defeito", DEFEITOS)
def test_09_leitura_pula_so_o_corrompido(novo, caplog, defeito):  # noqa: F811
    c = montar(novo)
    a, ruim, b = linha(c, c.p1), linha(c, c.p1), area(c, c.p1)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        estragar(c.f, ruim, defeito)
    with caplog.at_level("WARNING"):
        assert [d.guid for d in D.ler_desenhos(c.f, c.p1)] == [a, b]
    assert any(ruim in r.getMessage() and r.name.startswith("openbim") for r in caplog.records)


def test_10_corrompidos_nao_derrubam_os_outros_na_tela(t, erros):  # noqa: F811
    a, *ruins = [risco(t) for _ in range(len(DEFEITOS) + 1)]
    pr = t.w.projeto
    with pr.sessao.escrever() as e, pr.historico.transacao(e):
        for g, x in zip(ruins, DEFEITOS):
            estragar(e.arquivo, g, x)
    lig = abrir(t)
    mostra(lig, a)
    b = risco(t)
    mostra(lig, a, b)
    assert erros == []


def test_11_quinhentos_desenhos_sem_travar_a_tela(t):
    """Meta do cartão: a tela nunca para mais de 100 ms. Melhor de 3 passos, para a carga da máquina não reprovar; -s mostra a medida."""
    pr, lig = t.w.projeto, abrir(t)
    gid = t.vistas[TERREO]["gid"]
    todos = [D.criar_linha(pr.sessao, pr.historico, gid, TRACO, "tracejada"), D.criar_area(pr.sessao, pr.historico, gid, QUAD, "linhas_45", "fina")]
    for i in range(8):  # 2 -> 512
        todos += D.copiar_desenhos(pr.sessao, pr.historico, todos, (0.0, 2.0 ** i))
    lig.widget.definir_vista((1.0 - DESL[0], 5.0 - DESL[1]), 0.02)
    maiores = []
    for _ in range(3):
        n, batidas = len(t.olho.de(lig)), []
        pulso = QTimer(interval=5)
        pulso.timeout.connect(lambda: batidas.append(time.perf_counter()))
        pulso.start()
        _aguardar(lambda: len(batidas) > 3, 5.0)
        lig.passo(pr.historico.ultimo_resumo)
        if not maiores:
            assert _aguardar(lambda: len(vistos(lig)) == 512, 20.0)
        else:  # lista igual pode não ser entregue: muda um desenho
            faz(t, "mover_desenhos", todos[:1], (0.0, 0.01))
            assert _aguardar(lambda: len(t.olho.de(lig)) > n, 20.0)
        m = len(batidas)
        _aguardar(lambda: len(batidas) > m + 5, 5.0)  # inclui a pintura
        pulso.stop()
        maiores.append(max(np.diff(batidas)) * 1000.0)
    QApplication.processEvents()
    print("maior pausa da tela (ms), por passo:", [round(x) for x in maiores])
    assert min(maiores) <= 100.0, maiores
    assert not any(tela for _, tela in t.olho.leituras)
