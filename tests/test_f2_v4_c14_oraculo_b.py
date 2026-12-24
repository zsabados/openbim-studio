# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C14, parte b (Opus; so o autor do oraculo edita). Revisto em 24/12 pela decisao do PO (subjacencia): a
referencia gruda (ima) mas o cursor nao a seleciona (clique, Tab, caixa, arrastar); peca de outro nivel que o corte atravessa
continua selecionavel. Selecionada por fora (3D, arvore), Propriedades, mover e Delete seguem valendo e a camada acompanha.
Escolha: lista "combo_subjacencia" do popover Camadas, por planta, padrao Nenhum, gravada (fechar e abrir mantem), fora do
desfazer; sem lista com o 3D na frente. O completo e so do nivel aberto: grupo do completo de peca do nivel de referencia e
ignorado (a referencia segue na camada leve, esmaecida). Contrato e fixtures na parte a.
Mutantes (spec C14 (g)) e o teste que mata cada um (conferido com um esboco fora do repositorio, 18/12):
  M1 faixa de baixo ignorada (so a faixa do nivel pede malha): a::test_05, a::test_07, a::test_08 (e a parte b inteira).
  M2 nivel de cima tratado como de baixo (faixa_referencia devolve o de cima): a::test_04 a a::test_08.
  M3 (invertido em 24/12) referencia clicavel (selecao2d.candidatos ou caixa nao pula): b::test_01 a b::test_04.
  M4 desligar sem tirar do indice (so esconde no desenho ou tira de _p e deixa a grade): a::test_07, b::test_05.
  M5 referencia indo para o completo (o grupo do completo troca a referencia ou se pede o completo do nivel de baixo): b::test_06.
  Extra: qualquer outro nivel tratado como referencia: a::test_02; padrao ligado dentro da camada: a::test_01 e oraculos C2/C7."""
import numpy as np
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QComboBox

from test_f2_v2d_c7_oraculo import abrir, mover, parede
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


def _cruza(t, y):
    """Parede do Terreo alta (0..5 m): o corte da Cobertura a atravessa, entao nao e subjacencia."""
    g = parede(t, (0.0, y), (4.0, y), altura=5.0)
    assert t.w.aguardar_3d(15.0) and t.lig.aguardar(15.0)
    p = t.lig.camada.peca(g)
    assert p.outro_nivel and len(p.segmentos)
    return g


def test_01_clique_nao_seleciona_a_referencia_mas_o_ima_pega(ref, erros):
    from openbim_app.planta2d import snaps2d
    t, lig = ref, ref.lig
    alta = _cruza(t, 11.0)
    for g, sel in ((t.P, (t.P,)), (t.R, ()), (alta, (alta,))):
        cx, cy = _centro(lig, g)
        enquadrar(lig, cx, cy)
        clicar_mundo(lig, cx, cy)
        assert t.v.guids_selecionados() == sel == lig.widget.selecionados()
        assert tuple(t.w._ctrl_propriedades._guids) == sel
    r = lig.camada.peca(t.R)
    assert snaps2d.candidatos({t.R: r}, r.caixa[2:], 0.02), "gruda"
    t.v.definir_selecao((t.R,))  # pelo 3D ou pela arvore
    QApplication.processEvents()
    assert lig.widget.selecionados() == (t.R,) == tuple(t.w._ctrl_propriedades._guids)
    assert erros == []


def test_02_tab_pula_a_referencia_e_chega_na_cortada_de_outro_nivel(ref, erros):
    t, lig = ref, ref.lig
    alta = _cruza(t, 0.0)  # mesmo lugar de P (Cobertura) e Q (referencia)
    cx, cy = _centro(lig, t.P)
    enquadrar(lig, cx, cy)
    mover_mouse(lig, cx, cy)
    assert lig.widget.preselecionado() == t.P, "peca do nivel vem primeiro"
    vistos = []
    for _ in range(3):
        tecla(lig, K.Key_Tab)
        vistos.append(lig.widget.preselecionado())
    assert vistos == [alta, t.P, alta], "Tab nunca para em Q"
    clicar_mundo(lig, cx, cy)
    assert t.v.guids_selecionados() == (alta,)
    assert erros == []


def test_03_caixa_nao_pega_a_referencia(ref, erros):
    t, lig = ref, ref.lig
    alta = _cruza(t, 11.0)
    for alvo, sel in ((t.R, ()), (t.P, (t.P,)), (alta, (alta,))):  # em volta de P tambem esta Q
        x0, y0, x1, y1 = lig.camada.peca(alvo).caixa
        a, b = (x0 - 0.5, y0 - 0.5), (x1 + 0.5, y1 + 0.5)
        for p0, p1 in ((a, b), (b, a)):  # janela e cruzamento
            enquadrar(lig, (x0 + x1) / 2, (y0 + y1) / 2)
            apertar(lig, *p0)
            arrastar(lig, *p1)
            soltar(lig, *p1)
            assert t.v.guids_selecionados() == sel == lig.widget.selecionados()
    assert erros == []


def _arrastar_1m(t, g):
    lig = t.lig
    cx, cy = _centro(lig, g)
    enquadrar(lig, cx, cy)
    t.v.definir_selecao((g,))
    QApplication.processEvents()
    apertar(lig, cx, cy)
    arrastar(lig, cx + 0.5, cy)
    arrastar(lig, cx + 1.0, cy)
    soltar(lig, cx + 1.0, cy)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)


def test_04_arrastar_nao_move_a_referencia_e_ela_segue_mover_e_delete(ref, erros):
    from openbim_app.planta2d import ligacao as LG
    t, lig, w = ref, ref.lig, ref.w
    h = w.projeto.historico
    alta = _cruza(t, 11.0)
    n0, p0, c0 = passos(t), pos_peca(t, t.R), lig.camada.peca(t.R).caixa
    _arrastar_1m(t, t.R)
    assert passos(t) == n0 and np.allclose(pos_peca(t, t.R), p0), "arrastar nao pega a referencia"
    a0, k0 = pos_peca(t, alta), lig.camada.peca(alta).caixa
    _arrastar_1m(t, alta)
    assert passos(t) == n0 + 1 and h.rotulo_desfazer.startswith("Mover"), "cortada de outro nivel: mover = 1 passo"
    d = pos_peca(t, alta) - a0
    assert abs(d[0] - 1.0) < 0.1 and abs(d[1]) < 0.1 and abs(d[2]) < 1e-9
    with w.projeto.sessao.ler() as a:
        assert LG.niveis_das_pecas(a, [alta])[alta] == t.ter, "continua no nivel dela"
    assert abs((lig.camada.peca(alta).caixa[0] - k0[0]) - d[0]) < 1e-3, "camada segue o passo"
    mover(t, [t.R], 1.0)
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    with w.projeto.sessao.ler() as a:
        assert LG.niveis_das_pecas(a, [t.R])[t.R] == t.ter
    assert abs(_ref(lig, t.R, t.ter).caixa[0] - c0[0] - 1.0) < 1e-3, "referencia segue o passo"
    t.v.definir_selecao((t.R,))
    lig.widget.setFocus()
    w._atualizar_menu_editar()
    assert w.action_apagar.isEnabled()
    w.action_apagar.trigger()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert lig.camada.peca(t.R) is None and t.R not in set(lig.camada.consultar_caixa(*TUDO))
    assert h.rotulo_desfazer.startswith("Apagar") and passos(t) == n0 + 3
    w.desfazer_global()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    _ref(lig, t.R, t.ter)
    assert erros == []


def _combo(w):
    w._abrir_camadas()
    return w.controle_visibilidade._popover.findChild(QComboBox, "combo_subjacencia")


def _escolher(w, i):
    c = _combo(w)
    c.setCurrentIndex(i)
    c.activated.emit(i)


def test_05_escolha_por_planta_padrao_nenhum_e_gravada(ref, erros):
    import ifcopenshell.api
    from openbim_app import vistas_ifc as V
    t, w, lig = ref, ref.w, ref.lig
    pr = w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        f = tx.ifc
        gid2 = V.criar_vista(f, "Planta Cobertura B", "PLANTA")
        ifcopenshell.api.run("spatial.assign_container", f, products=[f.by_guid(gid2)],
                             relating_structure=f.by_guid(t.niveis["Cobertura"]))
    t.vistas["Planta Cobertura B"] = {"gid": gid2, "nome": "Planta Cobertura B"}
    lig_b = abrir(t, "Planta Cobertura B", "Cobertura")
    c = _combo(w)
    assert w.ligacao_ativa() is lig_b and [c.itemText(i) for i in range(c.count())] == ["Nenhum", "Térreo"]
    assert c.isEnabled() and c.currentIndex() == 0 and not lig_b.nivel_baixo_ligado(), "padrao Nenhum"
    assert lig_b.camada.peca(t.R) is None and t.R not in set(lig_b.camada.consultar_caixa(*TUDO))
    _ref(lig, t.R, t.ter)
    n0 = passos(t)
    _escolher(w, 1)
    assert lig_b.aguardar(15.0) and lig.aguardar(15.0)
    _ref(lig_b, t.R, t.ter)
    _escolher(w, 0)
    assert lig_b.aguardar(15.0) and lig.aguardar(15.0)
    assert not lig_b.nivel_baixo_ligado() and lig.nivel_baixo_ligado(), "so a planta da frente"
    assert lig_b.camada.peca(t.R) is None and t.R not in set(lig_b.camada.consultar_caixa(*TUDO))
    _ref(lig, t.R, t.ter)
    assert passos(t) == n0, "opcao de vista: nao e passo"
    w.abrir_planta(t.vistas["Planta Cobertura"])
    QApplication.processEvents()
    assert w.ligacao_ativa() is lig and _combo(w).currentIndex() == 1
    w.abrir_planta(t.vistas["Planta Cobertura B"])
    QApplication.processEvents()
    assert w.ligacao_ativa() is lig_b and _combo(w).currentIndex() == 0
    cx, cy = _centro(lig, t.R)
    enquadrar(lig_b, cx, cy)
    clicar_mundo(lig_b, cx, cy)
    assert t.v.guids_selecionados() == (), "Nenhum: o clique nao acha a referencia"

    def reabrir():
        w.abas.barra.setCurrentIndex(w.abas.indice_3d())
        QApplication.processEvents()
        assert w.abas.aba_3d_ativa() and _combo(w) is None, "3D na frente: sem lista"
        assert w.fechar_aba(w.abas.indice_da_vista(gid2))
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()
        assert w.ligacao_planta(gid2) is None
        return abrir(t, "Planta Cobertura B", "Cobertura")
    lig_b2 = reabrir()
    assert not lig_b2.nivel_baixo_ligado() and _combo(w).currentIndex() == 0 and lig_b2.camada.peca(t.R) is None
    _escolher(w, 1)
    assert lig_b2.aguardar(15.0)
    lig_b3 = reabrir()
    assert lig_b3.nivel_baixo_ligado() and _combo(w).currentIndex() == 1, "reabrir mantem a escolha"
    _ref(lig_b3, t.R, t.ter)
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
