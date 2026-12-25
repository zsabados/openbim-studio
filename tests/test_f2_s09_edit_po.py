# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S09 pedidos do PO: previa fantasma (MM/CC/RR/MI), MM/CC sem selecao, previa do TR e Alinhar face a face."""
import math

import pytest
from PySide6.QtCore import Qt

from openbim_app import edicao as ED, esquadrias as ES, estrutura as ET, paredes as PA
from openbim_app.planta2d import edicao_ferramentas as EF
from openbim_app.viewport.parede_controle import DesenhoMover
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07_m1_oraculo import _n0, _parede
from test_f2_s09_ui_oraculo import _cam_paredes, _lig_fake, app  # noqa: F401

ESQUEMAS = [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)]


def _pts(linhas):
    return sorted({(round(x, 3), round(y, 3)) for s in linhas for x, y in (s[:2], s[2:])})


def _cena(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w1, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    return x, w1, tp


def _ghost(ferr, tipo="previa"):
    return [s for t, linhas in ferr.previa() if t == tipo for s in linhas]


def test_previa_mover_e_copiar_seguem_o_cursor_e_o_valor_digitado(app, novo):
    x, w1, _ = _cena(novo)
    lig = _lig_fake(_cam_paredes(x, _n0(x.f)))
    base = _pts(EF.linhas_pecas(lig.camada, [w1]))
    for ferr in (EF.FerramentaMover2D(lig, DesenhoMover(0.0, "m"), lambda: None, guids=(w1,), sessao=x.s),
                 EF.FerramentaCopiar2D(lig, x.s, x.h, [w1], "m")):
        ferr.snaps.ativos = set()  # sem snap: o vetor e o do cursor
        assert ferr.previa() == []
        ferr.mouse_clicar(0.0, 0.0)
        ferr.mouse_mover(1.0, 3.0)
        assert _pts(_ghost(ferr)) == sorted((round(a + 1.0, 3), round(b + 3.0, 3)) for a, b in base)
        for ch in "5":
            ferr.tecla(Qt.Key(ord(ch)), ch)
        ferr.tecla(Qt.Key_Tab, "")
        for ch in "90":
            ferr.tecla(Qt.Key(ord(ch)), ch)
        assert _pts(_ghost(ferr)) == sorted((round(a, 3), round(b + 5.0, 3)) for a, b in base)


def test_previa_leva_porta_da_parede_e_projeta_porta_sozinha(app, novo):
    x, w1, _ = _cena(novo)
    tp = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    porta = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w1, 2.0, 0.80, 2.10, None, True, False, tp))
    with x.s.ler() as a:
        assert porta in EF.alvos_previa(a, [w1])
        (g, eixo), = EF.alvos_previa(a, [porta]).items()
    assert g == porta and eixo == pytest.approx((1.0, 0.0))


def test_previa_girar_por_cursor_e_por_angulo_digitado(app, novo):
    x, w1, _ = _cena(novo)
    lig = _lig_fake(_cam_paredes(x, _n0(x.f)))
    base = _pts(EF.linhas_pecas(lig.camada, [w1]))
    ferr = EF.FerramentaGirar2D(lig, x.s, x.h, [w1])
    ferr.mouse_clicar(0.0, -3.0)
    for ch in "90":
        ferr.tecla(Qt.Key(ord(ch)), ch)
    girado = sorted((round(-(b + 3.0), 3), round(a - 3.0, 3)) for a, b in base)
    assert _pts(_ghost(ferr)) == girado
    ferr._texto = ""
    ferr.mouse_clicar(2.0, -3.0)
    ferr.mouse_mover(0.0, -1.0)
    assert _pts(_ghost(ferr)) == girado


def test_previa_espelhar_reflete_e_mantem_comandos_do_eixo(app, novo):
    x, w1, _ = _cena(novo)
    lig = _lig_fake(_cam_paredes(x, _n0(x.f)))
    base = _pts(EF.linhas_pecas(lig.camada, [w1]))
    ferr = EF.FerramentaEspelhar2D(lig, x.s, x.h, [w1])
    ferr.mouse_clicar(0.0, 2.0)
    ferr.mouse_mover(5.0, 2.0)
    assert ferr.comandos() == [("fantasma", [(0.0, 2.0, 5.0, 2.0)])]
    assert _pts(_ghost(ferr)) == sorted((a, round(4.0 - b, 3)) for a, b in base)


def test_selecionar_e_enter_entrega_a_selecao(app, novo):
    x, w1, _ = _cena(novo)
    avisos, entregue, sel = [], [], []
    lig = _lig_fake(_cam_paredes(x, _n0(x.f)), avisos)
    lig._v.guids_selecionados = lambda: tuple(sel)
    lig.widget.desenhos_selecionados = lambda: ()  # VistaPlanta2D tem; o falso comum nao
    ferr = EF.FerramentaSelecionar2D(lig, entregue.append)
    lig.definir_ferramenta(ferr)
    assert not hasattr(ferr, "mouse_clicar") and not ferr.espera_ponto()  # clique/caixa seguem os da vista
    assert ferr.tecla(Qt.Key_Return) and ferr.ativa() and not entregue
    sel[:] = [w1]
    assert ferr.tecla(Qt.Key_Return) and entregue == [(w1,)] and not ferr.ativa()


def test_previa_aparar_igual_ao_resultado(app, novo):
    x, wa, tp = _cena(novo)
    wb, _ = _parede(x, (6.0, -2.0), (6.0, 4.0), tp=tp)
    lig = _lig_fake(_cam_paredes(x, _n0(x.f)), avisos := [])
    ferr = EF.FerramentaAparar2D(lig, x.s, x.h)
    ferr.mouse_clicar(1.0, 0.0)
    foto = x.foto()
    ferr.mouse_mover(6.0, 2.0)
    assert x.foto() == foto
    assert _ghost(ferr, "previa_fica") and _ghost(ferr)
    pecas, inter = ED.previa_aparar(x.s, wa, (1.0, 0.0), wb, (6.0, 2.0))
    ferr.mouse_clicar(6.0, 2.0)
    assert inter == pytest.approx((6.0, 0.0))
    for guid, _antes, depois in pecas:
        real = PA.ler(x.f, guid)
        assert (*real.p1, *real.p2) == pytest.approx((*depois.p1, *depois.p2), abs=1e-5)
    # invalido: sem previa, motivo na barra uma vez so
    wc, _ = _parede(x, (0.0, 5.0), (4.0, 5.0), tp=tp)
    lig.camada = _cam_paredes(x, _n0(x.f))
    ferr.mouse_clicar(1.0, 0.0)
    avisos.clear()
    ferr.mouse_mover(1.0, 5.0)
    ferr.mouse_mover(1.1, 5.0)
    assert ferr.previa() == []
    assert len(avisos) == 1 and "paralel" in avisos[0][0]


@pytest.mark.parametrize("esq,un,k", ESQUEMAS)
def test_alinhar_faces_paralelas_so_move(app, novo, esq, un, k):
    x = novo(casa(esq, un), k)
    w, tp = _parede(x, (1.0, 2.0), (4.0, 2.0))
    esp = PA.ler(x.f, w).espessura
    face = ((1.0, 2.0 + esp / 2), (4.0, 2.0 + esp / 2))
    n = len(x.h._lh)
    ED.alinhar(x.s, x.h, w, ((0.0, 0.0), (5.0, 0.0)), face_alvo=face)
    g = PA.ler(x.f, w)
    assert g.p1 == pytest.approx((1.0, -esp / 2), abs=1e-6) and g.p2 == pytest.approx((4.0, -esp / 2), abs=1e-6)
    assert x.f.by_guid(w) and len(x.h._lh) == n + 1
    # ref perpendicular e tampa da ponta: tambem so move, ao longo da parede
    ED.alinhar(x.s, x.h, w, ((7.0, -1.0), (7.0, 1.0)), face_alvo=((4.0, -esp), (4.0, 0.0)))
    g = PA.ler(x.f, w)
    assert g.p1 == pytest.approx((4.0, -esp / 2), abs=1e-6) and g.p2 == pytest.approx((7.0, -esp / 2), abs=1e-6)
    assert ED.alinhar(x.s, x.h, w, ((7.0, -1.0), (7.0, 1.0)), face_alvo=((7.0, -esp), (7.0, 0.0))) is None
    valido(x.f)


@pytest.mark.parametrize("esq,un,k", ESQUEMAS)
def test_alinhar_face_inclinada_gira_pilar_e_viga(app, novo, esq, un, k):
    x = novo(casa(esq, un), k)
    n0 = _n0(x.f)
    pil = ET.criar_pilar(x.s, x.h, ET.GeoPilar(n0, (1.0, 1.0), 0.0, 2.8, "retangular", 0.2, 0.4, None, 0.0, True, None), fabrica=("P", "Concreto"))
    vig = ET.criar_viga(x.s, x.h, ET.GeoViga(n0, (0.0, 3.0), (2.0, 3.0), 0.0, 0.2, 0.4, None), fabrica=("V", "Concreto"))
    # pilar: face de cima (y=1.2) paralela -> so move
    ED.alinhar(x.s, x.h, pil, ((0.0, 0.0), (5.0, 0.0)), face_alvo=((0.9, 1.2), (1.1, 1.2)))
    g = ET.ler_pilar(x.f, pil)
    assert g.ponto == pytest.approx((1.0, -0.2), abs=1e-6) and g.rotacao == pytest.approx(0.0)
    # pilar: ref a 45 graus -> gira e encosta a face na reta y = x
    ED.alinhar(x.s, x.h, pil, ((0.0, 0.0), (5.0, 5.0)), face_alvo=((0.9, 0.0), (1.1, 0.0)))
    g = ET.ler_pilar(x.f, pil)
    assert g.rotacao % (math.pi / 2) == pytest.approx(math.pi / 4, abs=1e-6)
    assert abs(g.ponto[1] - g.ponto[0]) / math.sqrt(2) == pytest.approx(0.2, abs=1e-6)
    # viga: face de baixo (y=2.9) na reta y=0
    ED.alinhar(x.s, x.h, vig, ((0.0, 0.0), (5.0, 0.0)), face_alvo=((0.0, 2.9), (2.0, 2.9)))
    g = ET.ler_viga(x.f, vig)
    assert g.p1 == pytest.approx((0.0, 0.1), abs=1e-6) and g.p2 == pytest.approx((2.0, 0.1), abs=1e-6)
    valido(x.f)


def test_ferramenta_alinhar_usa_a_face_clicada_e_realca(app, novo):
    x, _w1, tp = _cena(novo)
    w2, _ = _parede(x, (1.0, 2.0), (4.0, 2.0), tp=tp)
    esp = PA.ler(x.f, w2).espessura
    lig = _lig_fake(_cam_paredes(x, _n0(x.f)))
    ferr = EF.FerramentaAlinhar2D(lig, x.s, x.h)
    ferr.mouse_clicar(2.0, esp / 2)  # face de cima de w1
    ferr.mouse_mover(2.0, 2.0 - esp / 2)
    assert _ghost(ferr, "previa_fica")
    ferr.mouse_clicar(2.0, 2.0 - esp / 2)  # face de baixo de w2
    assert PA.ler(x.f, w2).p1[1] == pytest.approx(esp, abs=1e-5)


def test_face_partida_na_malha_vale_inteira(app):
    from types import SimpleNamespace

    import numpy as np
    peca = SimpleNamespace(aneis=(), arestas=np.empty((0, 4)), eixo=None,
                           segmentos=np.array([(0.0, 0.0, 2.0, 0.0), (4.0, 0.0, 2.0, 0.0), (0.0, 1.0, 4.0, 1.0)]))
    for x in (0.2, 3.8):
        assert EF._face_clicada(peca, x, 0.0, 0.01) == ((0.0, 0.0), (4.0, 0.0))


def test_previa_aparar_corta_parede_cruzada_e_viga(app, novo):
    x, wa, tp = _cena(novo)
    wb, _ = _parede(x, (3.0, -2.0), (3.0, 4.0), tp=tp)
    lig = _lig_fake(_cam_paredes(x, _n0(x.f)))
    ferr = EF.FerramentaAparar2D(lig, x.s, x.h)
    ferr.mouse_clicar(1.0, 0.0)
    ferr.mouse_mover(3.0, 2.0)
    fica = _ghost(ferr, "previa_fica")
    assert max(s[0] for s in fica[:4]) == pytest.approx(3.0) and not _ghost(ferr)
    assert ferr.comandos() == [] and ferr.guias() == ()
    vig = ET.criar_viga(x.s, x.h, ET.GeoViga(_n0(x.f), (5.0, -1.0), (5.0, 1.0), 0.0, 0.2, 0.4, None), fabrica=("V", "Concreto"))
    pecas, inter = ED.previa_aparar(x.s, wa, (1.0, 0.0), vig, (5.0, 0.8))
    assert inter == pytest.approx((5.0, 0.0))
    ED.aparar_estender(x.s, x.h, wa, (1.0, 0.0), vig, (5.0, 0.8))
    g = ET.ler_viga(x.f, vig)
    assert (*g.p1, *g.p2) == pytest.approx((*pecas[1][2].p1, *pecas[1][2].p2), abs=1e-5)


@pytest.mark.parametrize("esq,un,k", ESQUEMAS)
def test_alinhar_face_com_giro_parede_direita_com_porta(app, novo, esq, un, k):
    x = novo(casa(esq, un), k)
    n0 = _n0(x.f)
    w, tp = _parede(x, (1.0, 2.0), (4.0, 2.0))
    geo = PA.ler(x.f, w)
    d = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 5.0), (4.0, 5.0), 0.0, 2.8, geo.espessura, "direita", tp))
    tpp = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    porta = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", d, 2.0, 0.80, 2.10, None, True, False, tpp))
    pos, n, foto = ES.ler(x.f, porta).pos_m, len(x.h._lh), x.foto()
    # "direita" (corpo a direita de p1->p2): a face de baixo fica em y = 5 - espessura
    y = 5.0 - geo.espessura
    ED.alinhar(x.s, x.h, d, ((0.0, 0.0), (5.0, 5.0)), face_alvo=((0.0, y), (4.0, y)))
    g = PA._analisar(x.f, d, permitir_abertura=True)[1]
    u = ((g.p2[0] - g.p1[0]) / 4.0, (g.p2[1] - g.p1[1]) / 4.0)
    assert u == pytest.approx((math.sqrt(0.5), math.sqrt(0.5)), abs=1e-6)
    face = (g.p1[0] + geo.espessura * u[1], g.p1[1] - geo.espessura * u[0])  # face na reta y = x
    assert face[0] == pytest.approx(face[1], abs=1e-6)
    assert ES.ler(x.f, porta).pos_m == pytest.approx(pos, abs=1e-5) and len(x.h._lh) == n + 1
    valido(x.f)
    with x.s.escrever() as esc:
        x.h.desfazer(esc)
    assert PA._analisar(x.f, d, permitir_abertura=True)[1].p1 == pytest.approx((0.0, 5.0), abs=1e-6) and ES.ler(x.f, porta).pos_m == pytest.approx(pos)


def test_ferramenta_alinhar_face_de_pilar_e_viga(app, novo):
    x, _w, _tp = _cena(novo)
    n0 = _n0(x.f)
    pil = ET.criar_pilar(x.s, x.h, ET.GeoPilar(n0, (1.0, 2.0), 0.0, 2.8, "retangular", 0.2, 0.4, None, 0.0, True, None), fabrica=("P", "Concreto"))
    vig = ET.criar_viga(x.s, x.h, ET.GeoViga(n0, (2.0, 3.0), (4.0, 3.0), 0.0, 0.2, 0.4, None), fabrica=("V", "Concreto"))
    cam = _cam_paredes(x, n0)
    from test_f2_s05_ui1_oraculo import _caixa_malha
    cam.adicionar({pil: _caixa_malha(0.9, 1.8, 0.0, 1.1, 2.2, 2.8, n0), vig: _caixa_malha(2.0, 2.9, 2.4, 4.0, 3.1, 2.8, n0)})
    ferr = EF.FerramentaAlinhar2D(_lig_fake(cam), x.s, x.h)
    esp = PA.ler(x.f, _w).espessura
    for alvo in ((1.05, 1.8), (3.5, 2.9)):
        ferr.mouse_clicar(1.0, esp / 2)
        ferr.mouse_clicar(*alvo)
    assert ET.ler_pilar(x.f, pil).ponto[1] == pytest.approx(esp / 2 + 0.2, abs=1e-5)
    assert ET.ler_viga(x.f, vig).p1[1] == pytest.approx(esp / 2 + 0.1, abs=1e-5)
