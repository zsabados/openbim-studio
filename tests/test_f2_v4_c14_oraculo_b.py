# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C14, parte b (Opus; so o autor do oraculo edita): a referencia age como peca do nivel (clique, Tab, caixa,
Delete, mover), menu Vista > Mostrar nivel de baixo e desenho completo. Contrato e fixtures na parte a.
Menu: w.acao_nivel_baixo, QAction marcavel com o texto "Mostrar nível de baixo", dentro do menu Vista. Espelha a ligacao da
aba da frente (marcada = lig.nivel_baixo_ligado()); acionar troca so a ligacao da frente; desabilitada com o 3D na frente.
Vale por planta e so na memoria: fechar e abrir de novo volta ligada. O completo e so do nivel aberto: grupo do completo de
peca do nivel de referencia e ignorado (a referencia segue na camada leve, esmaecida).
Mutantes (spec C14 (g)) e o teste que mata cada um (conferido com um esboco fora do repositorio, 18/12):
  M1 faixa de baixo ignorada (so a faixa do nivel pede malha): a::test_05, a::test_07, a::test_08 (e a parte b inteira).
  M2 nivel de cima tratado como de baixo (faixa_referencia devolve o de cima): a::test_04 a a::test_08.
  M3 referencia nao clicavel (selecao2d.candidatos pula a referencia): b::test_01, b::test_02, b::test_04.
  M4 desligar sem tirar do indice (so esconde no desenho ou tira de _p e deixa a grade): a::test_07, b::test_05.
  M5 referencia indo para o completo (o grupo do completo troca a referencia ou se pede o completo do nivel de baixo): b::test_06.
  Extra: qualquer outro nivel tratado como referencia: a::test_02; padrao ligado dentro da camada: a::test_01 e oraculos C2/C7."""
import numpy as np
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QMenu

from test_f2_v2d_c7_oraculo import abrir, parede
from test_f2_v2d_c8c_oraculo import DESL, _pastas_isoladas, completo_de, erros, janela8, leve_de, retangulo_svg, svg_de  # noqa: F401
from test_f2_v2d_c9_oraculo import K, clicar_mundo, enquadrar, mover_mouse, tecla
from test_f2_v2d_c10b_oraculo import apertar, arrastar, passos, pos_peca, soltar
from test_f2_v4_c14_oraculo_a import TUDO, _ref, t14  # noqa: F401  (fixture)


def _centro(lig, g):
    x0, y0, x1, y1 = lig.camada.peca(g).caixa
    return (x0 + x1) / 2, (y0 + y1) / 2


@pytest.fixture
def ref(t14):
    """Planta da Cobertura com R (Terreo, isolada) e o par sobreposto P (Cobertura) / Q (Terreo) no mesmo lugar."""
    t = t14
    t.R = parede(t, (0.0, 6.0), (4.0, 6.0))
    t.P = parede(t, (0.0, 0.0), (4.0, 0.0), nivel="Cobertura")
    t.Q = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t, "Planta Cobertura")
    t.lig.definir_nivel_baixo(True)
    assert t.lig.aguardar(15.0)
    t.ter = t.niveis["Térreo"]
    for g in (t.R, t.Q):
        _ref(t.lig, g, t.ter)
    return t


def test_01_clique_seleciona_a_referencia_no_3d_e_propriedades(ref, erros):
    t, lig = ref, ref.lig
    cx, cy = _centro(lig, t.R)
    enquadrar(lig, cx, cy)
    clicar_mundo(lig, cx, cy)
    assert t.v.guids_selecionados() == (t.R,) == lig.widget.selecionados()
    assert t.w._ctrl_propriedades._guids == (t.R,)
    assert erros == []


def test_02_tab_chega_na_referencia_sob_a_peca_do_nivel(ref, erros):
    t, lig = ref, ref.lig
    cx, cy = _centro(lig, t.P)
    enquadrar(lig, cx, cy)
    mover_mouse(lig, cx, cy)
    assert lig.widget.preselecionado() == t.P, "peca do nivel (corte) vem primeiro"
    tecla(lig, K.Key_Tab)
    assert lig.widget.preselecionado() == t.Q, "Tab chega na referencia"
    clicar_mundo(lig, cx, cy)
    assert t.v.guids_selecionados() == (t.Q,)
    assert erros == []


def test_03_caixa_pega_a_referencia(ref, erros):
    t, lig = ref, ref.lig
    x0, y0, x1, y1 = lig.camada.peca(t.R).caixa
    enquadrar(lig, (x0 + x1) / 2, (y0 + y1) / 2)
    apertar(lig, x0 - 0.5, y0 - 0.5)
    arrastar(lig, x1 + 0.5, y1 + 0.5)
    soltar(lig, x1 + 0.5, y1 + 0.5)
    assert t.v.guids_selecionados() == (t.R,) == lig.widget.selecionados(), "janela da esquerda para a direita"
    assert erros == []


def test_04_delete_e_mover_na_referencia(ref, erros):
    from openbim_app.planta2d import ligacao as LG
    t, lig, w = ref, ref.lig, ref.w
    h = w.projeto.historico
    cx, cy = _centro(lig, t.R)
    enquadrar(lig, cx, cy)
    t.v.definir_selecao((t.R,))
    QApplication.processEvents()
    n0, p0, c0 = passos(t), pos_peca(t, t.R), lig.camada.peca(t.R).caixa
    apertar(lig, cx, cy)
    arrastar(lig, cx + 0.5, cy)
    arrastar(lig, cx + 1.0, cy)
    soltar(lig, cx + 1.0, cy)
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert passos(t) == n0 + 1 and h.rotulo_desfazer.startswith("Mover"), "mover = 1 passo"
    d = pos_peca(t, t.R) - p0
    assert abs(d[0] - 1.0) < 0.1 and abs(d[1]) < 0.1 and abs(d[2]) < 1e-9
    with w.projeto.sessao.ler() as a:
        assert LG.niveis_das_pecas(a, [t.R])[t.R] == t.ter, "continua no nivel dela"
    c1 = _ref(lig, t.R, t.ter).caixa
    assert abs((c1[0] - c0[0]) - d[0]) < 1e-3, "camada segue o passo"
    t.v.definir_selecao((t.R,))
    lig.widget.setFocus()
    w._atualizar_menu_editar()
    assert w.action_apagar.isEnabled()
    w.action_apagar.trigger()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert lig.camada.peca(t.R) is None and t.R not in set(lig.camada.consultar_caixa(*TUDO))
    assert h.rotulo_desfazer.startswith("Apagar") and passos(t) == n0 + 2
    w.desfazer_global()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    _ref(lig, t.R, t.ter)
    assert erros == []


def _menu_vista(w):
    return next(m for m in w.menuBar().findChildren(QMenu) if m.title().replace("&", "") == "Vista")


def test_05_menu_por_planta_na_memoria(ref, erros):
    import ifcopenshell.api
    from openbim_app import vistas_ifc as V
    t, w, lig = ref, ref.w, ref.lig
    a = w.acao_nivel_baixo
    assert a.isCheckable() and a.text().replace("&", "") == "Mostrar nível de baixo" and a in _menu_vista(w).actions()
    pr = w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        f = tx.ifc
        gid2 = V.criar_vista(f, "Planta Cobertura B", "PLANTA")
        ifcopenshell.api.run("spatial.assign_container", f, products=[f.by_guid(gid2)],
                             relating_structure=f.by_guid(t.niveis["Cobertura"]))
    t.vistas["Planta Cobertura B"] = {"gid": gid2, "nome": "Planta Cobertura B"}
    lig_b = abrir(t, "Planta Cobertura B", "Cobertura")
    assert w.ligacao_ativa() is lig_b and a.isEnabled() and a.isChecked(), "ligada por padrao"
    rev = pr.historico.revisao
    a.trigger()
    assert lig_b.aguardar(15.0) and lig.aguardar(15.0)
    assert not lig_b.nivel_baixo_ligado() and lig.nivel_baixo_ligado(), "so a planta da frente"
    assert lig_b.camada.peca(t.R) is None and t.R not in set(lig_b.camada.consultar_caixa(*TUDO))
    _ref(lig, t.R, t.ter)
    assert pr.historico.revisao == rev, "na memoria: nao e passo"
    w.abrir_planta(t.vistas["Planta Cobertura"])
    QApplication.processEvents()
    assert w.ligacao_ativa() is lig and a.isChecked()
    w.abrir_planta(t.vistas["Planta Cobertura B"])
    QApplication.processEvents()
    assert w.ligacao_ativa() is lig_b and not a.isChecked()
    cx, cy = _centro(lig, t.R)
    enquadrar(lig_b, cx, cy)
    clicar_mundo(lig_b, cx, cy)
    assert t.v.guids_selecionados() == (), "desligada: o clique nao acha a referencia"
    w.abas.barra.setCurrentIndex(w.abas.indice_3d())
    QApplication.processEvents()
    assert w.abas.aba_3d_ativa() and not a.isEnabled()
    assert w.fechar_aba(w.abas.indice_da_vista(gid2))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    assert w.ligacao_planta(gid2) is None
    lig_b2 = abrir(t, "Planta Cobertura B", "Cobertura")
    assert lig_b2.nivel_baixo_ligado() and a.isChecked(), "reabrir volta ligada (nao grava)"
    _ref(lig_b2, t.R, t.ter)
    assert erros == []


def test_06_completo_e_so_do_nivel_aberto(ref, erros):
    from openbim_app.planta2d.vista import OPACIDADE_OUTRO_NIVEL
    t, lig, ger = ref, ref.lig, ref.ger
    assert len(ger.pedidos) == 1 and ger.pedidos[0].vista == lig.gid, "1 pedido, so da planta aberta"
    (p,) = ger.da_vista(lig.gid)
    r = lig.camada.peca(t.R).caixa
    ger.responder(p, svg_de(lig, [t.P], extra=retangulo_svg(t.R, *r)))  # SVG com um grupo da referencia
    assert lig.aguardar(15.0)
    assert completo_de(lig, t.P), "a peca do nivel troca pelo completo"
    assert completo_de(lig, t.R) == [], "a referencia nao troca pelo completo"
    cmds = leve_de(lig, t.R)
    assert cmds and all(c.opacidade == OPACIDADE_OUTRO_NIVEL for c in cmds)
    for v in (False, True):
        lig.definir_nivel_baixo(v)
        assert lig.aguardar(15.0)
    assert len(ger.pedidos) == 1 and completo_de(lig, t.R) == [] and leve_de(lig, t.R)
    assert completo_de(lig, t.P), "ligar/desligar nao derruba o completo do nivel"
    assert erros == []


def test_07_desenho_da_referencia_esmaecido_e_sem_corte(ref):
    from openbim_app.planta2d.vista import OPACIDADE_OUTRO_NIVEL
    t, lig = ref, ref.lig
    cmds = [c for c in lig.widget.comandos_desenho() if c.guid == t.R and c.camada == "leve"]
    assert cmds and {c.tipo for c in cmds} == {"vista"} and all(c.opacidade == OPACIDADE_OUTRO_NIVEL for c in cmds)
    assert np.isclose(OPACIDADE_OUTRO_NIVEL, 0.4)
