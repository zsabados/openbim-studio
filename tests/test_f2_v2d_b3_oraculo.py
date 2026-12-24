# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-B3, parte a (Opus; só o autor do oráculo edita): ligação do corte com o 3D. Contrato: reports/F2-V2D/spec-b3.md.
`openbim_app.planta2d.corte_ligacao`: ATRASO_VISTA_MS = 300 e LigacaoCorte(janela, vista, parent=None), subclasse de LigacaoPlanta;
  lig.quadro() -> vistas_ifc.QuadroCorte na origem da cena, ou None; lig.simplificada() = True enquanto a fase 2 está pendente.
  calcular(malhas, quadro, materiais=None, **k): mesma entrada e saída de corte2d.preparar_corte, na thread ou num processo filho
  (sonda B0). A ligação chama por este nome do módulo, numa thread de fundo que espera a resposta. Fase 1 = só as peças mexidas; fase 2 = todas as visíveis do bloco.
Contas à mão. Corte olha para +y, no plano y = 0, de x = -2 a 8, z de -5 a 8, profundidade 4: u = x + 2, v = z + 5, w = -y.
A cena tem deslocamento (10, -20, 3). Peças de prova: entidades do IFC sem geometria, com a malha dada direto ao 3D."""
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import openbim_app.vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b2_oraculo import cantos, cx, iguais, ret, solido
from test_f2_v2d_c7_oraculo import (  # noqa: F401  (fixtures)
    DESL, _aguardar, _pastas_isoladas, abrir, erros, janela7, ligar_cena, mover, parede)
from test_f2_v2d_c7_oraculo_b import lote

A_, B_, K_ = cx(0, 4, 1, 1.2, 0, 2.8), cx(1, 5, 3, 3.2, 0, 2.8), cx(-1, -.85, -2, 2, 0, 2.8)  # frente, trás, cortada
A2_ = cx(2, 6, 1, 1.2, 0, 2.8)  # A andou 2 m
B_LIVRE = ret(3, 5, 7, 7.8)
B_ATRAS_DE_A = [(6, 5, 7, 5), (7, 5, 7, 7.8), (6, 7.8, 7, 7.8)]
B_ATRAS_DE_A2 = [(3, 5, 4, 5), (3, 5, 3, 7.8), (3, 7.8, 4, 7.8)]
K_CORTE = (1, 5, 1.15, 7.8)


def gravar(t, fn, rotulo="Passo de prova"):
    """fn(ifc) numa transação; devolve (retorno, resumo). Não avisa a janela."""
    pr = t.w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo=rotulo) as tx:
        r = fn(tx.ifc)
    return r, tx.resumo


def novo_corte(t, p1=(-2., 0.), p2=(8., 0.), lado=(0., 5.), prof=4.):
    return gravar(t, lambda f: V.criar_corte(f, "Corte A", p1, p2, lado, prof, (-5., 8.)))[0]


def peca(t, classe="IfcWall", nivel=None, **atr):
    """Entidade sem geometria e, sem `nivel`, fora de qualquer pavimento."""
    import ifcopenshell.api
    import ifcopenshell.guid

    def fn(f):
        e = f.create_entity(classe, GlobalId=ifcopenshell.guid.new(), **atr)
        if nivel:
            ifcopenshell.api.run("spatial.assign_container", f, products=[e], relating_structure=f.by_guid(t.niveis[nivel]))
        return e.GlobalId
    return gravar(t, fn)[0]


def parede_unida(t, p1, p2):
    from openbim_app import paredes as P
    pr = t.w.projeto
    g = P.criar(pr.sessao, pr.historico, P.Geo(t.niveis["Térreo"], p1, p2, 0., 2.8, .15, "eixo", None), juntar=True,
                fabrica=("Parede 15 cm", "Bloco cerâmico"))
    t.w._parede_criada(g)
    return g


def malhas(pecas, desl=DESL):
    return lote({g: (np.asarray(v) - desl, tri) for g, (v, tri) in pecas.items()}, desl)


def carregar(t, pecas):
    t.v.adicionar_lote(malhas(pecas))


def trocar(t, pecas, remover=None):
    t.v.atualizar_pecas(malhas(pecas) if pecas else None, list(pecas if remover is None else remover))


def esperar(s):
    _aguardar(lambda: False, s)


def completa(lig):
    assert _aguardar(lambda: not lig.simplificada(), 15.0), "a fase 2 não chegou"
    return lig


def nova_ligacao(t, gid, tipo="CORTE"):
    """O que o B4 fará na janela: aba, ligação registrada e página trocada."""
    from openbim_app.planta2d import corte_ligacao as CL
    w, vista = t.w, {"gid": gid, "nome": "Corte A", "tipo": tipo, "escala": None}
    i = w.abas.abrir_planta(vista)
    lig = CL.LigacaoCorte(w, vista, parent=w)
    w._ligacoes[gid] = lig
    w.abas.trocar_pagina(i, lig.widget)
    QApplication.processEvents()
    assert lig.widget.isVisible() and lig.gid == gid
    return lig


def abrir_corte(t, gid=None):
    lig = nova_ligacao(t, gid or t.gid)
    assert _aguardar(lig.pronta, 15.0)
    return completa(lig)


@pytest.fixture
def base(janela7, monkeypatch):
    """Cena vazia e um corte no IFC, sem aba. t.s: espião do motor (t.s.prender(guids) True segura a chamada até t.s.soltar)."""
    from openbim_app.planta2d import corte_ligacao as CL  # hoje é o que falta
    t = janela7
    ligar_cena(t, monkeypatch)
    t.gid = novo_corte(t)
    s = t.s = SimpleNamespace(chamadas=[], ruins=[], prender=None, presa=threading.Event(), soltar=threading.Event())
    motor, sess = CL.calcular, t.w.projeto.sessao

    def espiao(m, *a, **k):
        s.chamadas.append(set(m))
        if threading.current_thread() is threading.main_thread() or threading.get_ident() in sess._leitores:
            s.ruins.append(set(m))
        if s.prender is not None and not s.presa.is_set() and s.prender(set(m)):
            s.presa.set()
            s.soltar.wait(30)
        return motor(m, *a, **k)
    monkeypatch.setattr(CL, "calcular", espiao)
    yield t
    s.soltar.set()


@pytest.fixture
def corte(base):
    """Aba aberta sobre a cena já carregada com A (na frente), B (atrás) e K (cortada)."""
    t = base
    t.A, t.B, t.K = peca(t), peca(t), peca(t)
    carregar(t, {t.A: A_, t.B: B_, t.K: K_})
    t.lig = abrir_corte(t)
    t.s.chamadas.clear()
    return t


def vista(lig, g, linhas):
    p = lig.camada.peca(g)
    assert p is not None and not len(p.segmentos) and not p.provisoria and not p.outro_nivel
    iguais(p.arestas, linhas)


def cortada(lig, g, r):
    p = lig.camada.peca(g)
    assert p is not None and len(p.aneis) == 1 and not p.provisoria and not p.outro_nivel
    assert np.allclose((*p.aneis[0].min(axis=0), *p.aneis[0].max(axis=0)), r, atol=1e-4) and len(p.aneis[0]) == 4
    iguais(p.segmentos, ret(*r))


def linhas(lig, tipo, *guids):
    """O que a tela desenha, em (u, v)."""
    w = lig.widget
    return [(*w.tela_para_mundo(*c.pontos[0]), *w.tela_para_mundo(*c.pontos[1])) for c in w.comandos_desenho()
            if c.tipo == tipo and c.guid in guids]


def com_desenho(lig, tipo):
    return {c.guid for c in lig.widget.comandos_desenho() if c.tipo == tipo}


def clicar(lig, u, v, mods=Qt.KeyboardModifier.NoModifier):
    x, y = lig.widget.mundo_para_tela(u, v)
    QTest.mouseClick(lig.widget, Qt.MouseButton.LeftButton, mods, QPoint(round(x), round(y)))
    QApplication.processEvents()


def test_01_carga_em_3_lotes_igual_a_1_e_a_cena_ja_pronta(base, erros):
    t = base
    a, b, k = peca(t), peca(t), peca(t)

    def confere(lig):
        vista(lig, a, ret(2, 5, 6, 7.8))
        vista(lig, b, B_ATRAS_DE_A)
        cortada(lig, k, K_CORTE)
        assert set(lig.camada.guids()) == {a, b, k}
    lig = nova_ligacao(t, t.gid)
    assert _aguardar(lig.pronta, 15.0) and lig.aguardar(15.0) and lig.camada.guids() == []
    for g, m in ((b, B_), (k, K_), (a, A_)):  # a de trás chega primeiro
        carregar(t, {g: m})
        assert lig.simplificada(), "peça nova: a fase 2 fica pendente já na volta do sinal"
    confere(completa(lig))
    t.v.limpar()
    QApplication.processEvents()
    assert lig.camada.guids() == []
    carregar(t, {a: A_, b: B_, k: K_})
    confere(completa(lig))
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(t.gid))
    confere(abrir_corte(t))  # aba nova sobre a cena cheia
    assert erros == [] and t.s.ruins == [], "motor fora da tela e fora da trava da sessão"


def test_02_quadro_na_origem_da_cena(corte):
    q = corte.lig.quadro()
    for lido, certo in ((q.origem, (-12, 20, -8)), (q.u, (1, 0, 0)), (q.v, (0, 0, 1)), (q.w, (0, -1, 0)), (q.janela, (0, 10, 0, 13))):
        assert tuple(lido) == pytest.approx(certo, abs=1e-6)
    assert q.profundidade == pytest.approx(4) and q.vertical


def test_03_abrir_pede_malha_so_de_quem_toca_o_bloco(base):
    t = base
    dentro, fora = {}, {}
    # corte a 45°: (0, 0) a (6, 6), olha para o lado de (0, 6), profundidade 2. u = (x + y)/√2, w = (x - y)/√2
    dentro[peca(t)] = cx(1.5, 2.5, 3.5, 4.5, 0, 1)
    for m in (cx(5.4, 5.6, .4, .6, 0, 1), cx(0, .5, 5.5, 6, 0, 1), cx(9, 10, 9.5, 10.5, 0, 1), cx(1.5, 2.5, 3.5, 4.5, 9, 10)):
        fora[peca(t)] = m  # atrás de quem olha; além da profundidade (as duas dentro da caixa x, y do bloco); ao lado; acima
    carregar(t, {**dentro, **fora})
    t.cena.pedidos.clear()
    lig = abrir_corte(t, novo_corte(t, (0., 0.), (6., 6.), (0., 6.), 2.))
    assert set(t.cena.pedidos) == set(dentro)
    (g,) = dentro
    r = 2 ** -.5
    assert lig.camada.peca(g).caixa == pytest.approx((5 * r, 5, 7 * r, 6), abs=1e-4) and lig.camada.guids() == [g]


def test_04_fase_1_so_a_peca_e_fase_2_revela_o_que_estava_atras(corte, erros):
    from openbim_app.planta2d import corte_ligacao as CL
    t, lig, s = corte, corte.lig, corte.s
    assert CL.ATRASO_VISTA_MS == 300
    s.prender = lambda g: len(g) > 1
    trocar(t, {t.A: A2_})
    assert lig.simplificada()
    assert _aguardar(s.presa.is_set, 15.0), "a fase 2 não começou"
    esperar(0.1)
    assert s.chamadas == [{t.A}, {t.A, t.B, t.K}]
    vista(lig, t.A, ret(4, 5, 8, 7.8))  # já no lugar novo
    vista(lig, t.B, B_ATRAS_DE_A)  # ainda como estava
    assert lig.simplificada(), "o aviso fica até a fase 2 chegar"
    s.soltar.set()
    completa(lig)
    vista(lig, t.B, B_ATRAS_DE_A2)
    vista(lig, t.A, ret(4, 5, 8, 7.8))
    assert erros == [] and s.ruins == []


def test_05_passos_seguidos_uma_fase_2_so(corte):
    t, lig, s = corte, corte.lig, corte.s
    for i in range(4):
        trocar(t, {t.A: cx(i, i + 4, 1, 1.2, 0, 2.8)})
        esperar(0.1)
    completa(lig)
    esperar(0.5)
    assert [g for g in s.chamadas if len(g) > 1] == [{t.A, t.B, t.K}]
    vista(lig, t.A, ret(5, 5, 9, 7.8))
    vista(lig, t.B, [(3, 5, 5, 5), (3, 5, 3, 7.8), (3, 7.8, 5, 7.8)])


def test_06_ocultar_e_mostrar_refazem_o_que_estava_atras(corte, erros):
    t, lig, s = corte, corte.lig, corte.s
    t.v.definir_ocultos((t.A,))
    assert t.A not in com_desenho(lig, "vista") and lig.simplificada()
    vista(completa(lig), t.B, B_LIVRE)
    assert s.chamadas == [{t.B, t.K}], "a escondida não tapa e ocultar não tem fase 1"
    lig.widget.enquadrar()
    clicar(lig, 4, 6.5)  # onde estava A
    assert t.v.guids_selecionados() == (t.B,)
    t.v.definir_ocultos(())
    assert t.A in com_desenho(lig, "vista"), "volta na hora"
    vista(completa(lig), t.B, B_ATRAS_DE_A)
    vista(lig, t.A, ret(2, 5, 6, 7.8))
    assert erros == []


def test_07_paredes_de_verdade_apagar_desfazer_e_mover(base, erros):
    t, w = base, base.w
    a, b = parede(t, (0., 1.), (4., 1.)), parede(t, (1., 3.), (5., 3.))
    k = parede(t, (-1., -2.), (-1., 2.))
    assert w.aguardar_3d(15.0)
    lig = abrir_corte(t)
    vista(lig, b, B_ATRAS_DE_A)
    cortada(lig, k, (.925, 5, 1.075, 7.8))
    assert all(lig.camada.peca(g).eixo is None for g in (a, b, k)), "eixo da parede é da planta (x, y)"
    t.v.definir_selecao((a,))
    w._atualizar_menu_editar()
    w.action_apagar.trigger()
    assert w.aguardar_3d(15.0)
    assert a not in com_desenho(lig, "vista"), "some na hora"
    vista(completa(lig), b, B_LIVRE)
    assert a not in lig.camada.guids()
    w.desfazer_global()
    assert w.aguardar_3d(15.0)
    vista(completa(lig), b, B_ATRAS_DE_A)
    vista(lig, a, ret(2, 5, 6, 7.8))
    mover(t, [a], 2.0)
    assert w.aguardar_3d(15.0)
    vista(completa(lig), b, B_ATRAS_DE_A2)
    assert erros == [] and t.s.ruins == []


def test_08_todas_as_classes_entram_com_a_malha_real(base, erros):
    t, pecas, certo = base, {}, {}
    # cortadas, lado a lado: x, largura 0,5 m, y de -1 a 1
    classes = [("IfcBuildingElementProxy", None, {}), ("IfcCovering", "Térreo", {"PredefinedType": "CEILING"}),
               ("IfcDoor", "Térreo", {"OverallWidth": 800., "OverallHeight": 2100.}), ("IfcWindow", "Cobertura", {}),
               ("IfcRailing", "Térreo", {}), ("IfcPlate", "Térreo", {}), ("IfcMember", None, {}), ("IfcSlab", "Cobertura", {})]
    for i, (classe, nivel, atr) in enumerate(classes):
        g = peca(t, classe, nivel, **atr)
        pecas[g], certo[g] = cx(i, i + .5, -1, 1, 6, 7), (i + 2, 11, i + 2.5, 12)
    viga = peca(t, "IfcBeam", "Térreo")
    pecas[viga] = cx(0, 4, 2, 2.2, 3, 3.4)
    carregar(t, pecas)
    lig = abrir_corte(t)
    assert set(lig.camada.guids()) == set(pecas), "nada é omitido por classe, por nível nem por falta de nível"
    for g, r in certo.items():
        cortada(lig, g, r)
    vista(lig, viga, ret(2, 8, 6, 8.4))
    assert not any(c.tracejado for c in lig.widget.comandos_desenho() if c.guid == viga)
    porta = next(g for g, c in zip(pecas, classes) if c[0] == "IfcDoor")
    trocar(t, {porta: cx(2, 2.5, -1, 1, 6, 7.5)})  # também na fase 1
    cortada(completa(lig), porta, (4, 11, 4.5, 12.5))
    assert erros == []


def test_09_hachura_so_na_parte_cortada(base):
    """Aviso da revisão do B2: `_blocos_leve` pinta hachura clara em todo `aneis_vista`; no corte, nas paredes ao fundo."""
    from openbim_app.planta2d import leve
    t = base
    k = parede(t, (-1., -2.), (-1., 2.))  # Bloco cerâmico
    assert t.w.aguardar_3d(15.0)
    b, m = peca(t), peca(t, "IfcFurniture")
    carregar(t, {b: B_, m: cx(5.5, 7, 1, 2, 0, 1)})
    lig = abrir_corte(t)
    assert all(len(lig.camada.peca(g).aneis_vista) == 1 for g in (b, m)), "a silhueta fica: é ela que pega o clique"
    assert com_desenho(lig, "hachura") == {k}
    p, mat = lig.camada.peca(k), lig.material_de(k)
    assert mat is not None and mat[1] == "brick"
    np.testing.assert_allclose(p.hachura, leve.hachura_com_teto(p.aneis, mat, 100.))
    t.v.definir_selecao((b,))
    assert com_desenho(lig, "hachura") == {k}


def test_10_uniao_so_entre_pecas_cortadas_e_sem_perder_o_fundo(base):
    from openbim_app import juncoes
    t = base
    h, v = parede(t, (0., 0.), (4., 0.)), parede_unida(t, (4., 0.), (4., 3.))
    assert t.w.aguardar_3d(15.0)
    with t.w.projeto.sessao.ler() as f:
        assert frozenset((h, v)) in juncoes.pares_unidos(f), "a prova precisa das duas unidas no IFC"
    # as duas cortadas; atrás do plano, V tem um braço para a direita
    trocar(t, {h: cx(0, 3.9, -.1, .1, 0, 2.8), v: solido((3.9, 4.1, 5), (-1, 2, 3), (0, 2.8), {(1, 0, 0)})})
    lig = abrir_corte(t)
    fundo = [(6.1, 5, 7, 5), (7, 5, 7, 7.8), (6.1, 7.8, 7, 7.8)]
    iguais(lig.camada.peca(v).arestas, fundo)
    iguais(linhas(lig, "corte", h, v), ret(2, 5, 6.1, 7.8))  # sem a emenda em u = 5,9
    iguais(linhas(lig, "vista", v), fundo)  # a parte cortada unida não apaga as linhas de trás
    # as duas em vista, mesma distância: a tela desenha as linhas visíveis do motor, sem refazer o contorno
    p = peca(t)
    trocar(t, {h: cx(0, 2, 2, 2.2, 0, 2.8), v: cx(2, 4, 2, 2.2, 0, 2), p: cx(1, 3, 1, 1.2, 0, 1)}, [h, v])
    completa(lig)
    for g, certo in ((h, [(2, 5, 3, 5), (2, 5, 2, 7.8), (2, 7.8, 4, 7.8), (4, 6, 4, 7.8)]),
                     (v, [(5, 5, 6, 5), (6, 5, 6, 7), (4, 7, 6, 7), (4, 6, 4, 7)])):
        iguais(lig.camada.peca(g).arestas, certo)
        iguais(linhas(lig, "vista", g), certo)


def test_11_o_que_a_planta_tem_e_o_corte_desliga(base, monkeypatch, erros):
    from openbim_app import camadas_parede, desenho2d
    t, pedidos = base, []
    monkeypatch.setattr(t.w.gerente_planta(), "pedir", lambda *a, **k: pedidos.append(a) or "chave")
    monkeypatch.setattr(camadas_parede, "planta", lambda *a, **k: pedidos.append("camadas") or (None, {}))
    pr = t.w.projeto
    linha = desenho2d.criar_linha(pr.sessao, pr.historico, t.gid, [(1., 2.), (3., 4.)], "media")
    a = parede(t, (0., 1.), (4., 1.))
    assert t.w.aguardar_3d(15.0)
    lig = abrir_corte(t)
    mover(t, [a], 1.0)
    assert t.w.aguardar_3d(15.0)
    completa(lig)
    esperar(1.2)  # passa do atraso do completo (800 ms)
    assert pedidos == [], "sem desenho completo e sem camadas de parede"
    assert lig.cotas_temporarias(a) == [] and lig.alcas_parede(a) == []
    n = len(t.s.chamadas)
    lig.definir_nivel_baixo(True)
    esperar(0.5)
    assert not lig.nivel_baixo_ligado() and len(t.s.chamadas) == n
    assert [d.guid for d in lig.widget._desenhos] == [linha]
    assert np.allclose(lig.widget._desenhos[0].pontos, [(1, 2), (3, 4)]), "desenho 2D do corte já está em (u, v)"
    assert erros == []


def test_12_mudar_a_profundidade_e_desfazer_refazem_a_aba(corte, erros):
    t, lig, w = corte, corte.lig, corte.w
    longe = peca(t)
    trocar(t, {longe: cx(6.5, 7.5, 8, 9, 0, 1)}, [])
    completa(lig)
    assert longe not in lig.camada.guids()

    def prof(p):
        w._aplicar_resumo(gravar(t, lambda f: V.mudar_profundidade(f, t.gid, p), "Profundidade")[1])

    def fica(p, *guids):
        assert _aguardar(lambda: lig.quadro().profundidade == pytest.approx(p) and set(lig.camada.guids()) == set(guids)
                         and not lig.simplificada(), 15.0), (lig.quadro().profundidade, lig.camada.guids())
    prof(2.)
    fica(2, t.A, t.K)
    prof(10.)  # quem estava além entra, mesmo sem nenhum lote do 3D
    fica(10, t.A, t.B, t.K, longe)
    vista(lig, longe, ret(8.5, 5, 9.5, 6))
    w.desfazer_global()
    fica(2, t.A, t.K)
    w.desfazer_global()
    fica(4, t.A, t.B, t.K)
    vista(lig, t.B, B_ATRAS_DE_A)
    assert erros == []


def test_13_malha_pesada_entra_inteira_e_sem_malha_vira_retangulo(base, monkeypatch):
    from openbim_app.viewport.captura_geometria import MAX_TRIANGULOS_CAPTURA
    t = base
    pesada, sem, b = peca(t), peca(t, "IfcFurniture"), peca(t)
    carregar(t, {pesada: solido((0, 1, 3), (1, 1.2), (0, 1, 2), {(1, 0, 1)}), sem: cx(5, 6, 1, 2, 0, 1), b: B_})
    geo = t.cena.geometria
    monkeypatch.setattr(t.cena, "geometria", lambda g, m: None if g == sem or (g == pesada and m <= MAX_TRIANGULOS_CAPTURA) else geo(g, m))
    lig = abrir_corte(t)
    vista(lig, pesada, [(2, 5, 5, 5), (5, 5, 5, 6), (5, 6, 3, 6), (3, 6, 3, 7), (3, 7, 2, 7), (2, 7, 2, 5)])
    p = lig.camada.peca(sem)
    assert p is not None and p.provisoria, "não some calada: retângulo da caixa do 3D"
    iguais(p.arestas, ret(7, 5, 8, 6))


def test_14_selecao_igual_nas_tres_vistas(corte, erros):
    t, w = corte, corte.w
    planta = abrir(t)
    w.abas.barra.setCurrentIndex(w.abas.indice_da_vista(t.gid))
    lig = completa(t.lig)
    assert w.ligacao_ativa() is lig
    lig.widget.enquadrar()

    def nas_tres(*gs):
        assert t.v.guids_selecionados() == lig.widget.selecionados() == planta.widget.selecionados() == gs
    clicar(lig, 4, 6.2)
    nas_tres(t.A)  # A na frente de B
    clicar(lig, 6.7, 6.2, Qt.KeyboardModifier.ControlModifier)
    nas_tres(t.A, t.B)
    clicar(lig, 1.07, 6.2)
    nas_tres(t.K)
    clicar(lig, 1.6, 6.2)
    nas_tres()
    planta.widget.selecao_pedida.emit((t.B,))
    nas_tres(t.B)
    assert com_desenho(lig, "selecao") == {t.B}
    assert erros == []


def test_15_anel_da_cortada_tem_os_cantos_certos(corte):
    (a,) = corte.lig.camada.peca(corte.K).aneis
    assert {tuple(p) for p in np.round(a, 3).tolist()} == set(cantos(*map(float, K_CORTE)))
