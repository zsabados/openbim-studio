# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C9, parte a (sonnet; so o autor do oraculo edita): parede desenhada na aba da planta.
Contrato fixado aqui (b: snaps, letras, cartao; c: ferramenta reutilizavel, nivel travado, textos):
  openbim_app.planta2d.ferramentas.FerramentaPontos2D(ligacao, desenho, despachar)   # novo; Qt, nao importa a janela
    .desenho (DesenhoParede ou DesenhoMover, C7a/S04: clicar, mover, enter, tab, esc, fantasma...), .snaps (SnapsPlanta de snaps2d),
    .ativa(), .espera_ponto(), .tecla_snap(letra), .cartao_info() -> (texto, invalido), .parar().
    Recebe mouse (mover, clique, duplo clique, Shift = ortogonal) e teclas (digitos, Backspace, Tab e Key_Backtab, Enter, Esc)
    da lig.widget (Qt, via lig.definir_ferramenta). Esc em camadas: letra de snap, texto, ponto, sai (parar; lig.ferramenta = None).
    `despachar()` (sem argumento) roda depois de todo clique, duplo clique e Enter; le desenho.paredes_pedidas (ou vetores_pedidos).
    Avisos pelo sinal viewport_3d.aviso_estado(texto, ms); letra sem candidato bloqueia o clique com aviso.
  janela._iniciar_parede() com a aba de planta na frente: ferramenta = FerramentaPontos2D em lig.ferramenta (3D nao entra);
    BarraOpcoesParede com Nivel = nivel da planta, travado (combo desligado). Cada pedido vira paredes.criar (1 passo), soma
    viewport_3d._eixos_desl (planta em coordenadas locais da cena), emite viewport_3d.parede_criada(guid) e poe a forma provisoria
    (camada.trocar_provisoria, retangulo da Geo) na hora; o lote parcial do 3D troca pela malha real (C7).
Hoje: ModuleNotFoundError / AttributeError (planta2d.ferramentas e lig.ferramenta nao existem; _iniciar_parede e so 3D)."""
import dataclasses
import threading

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, abrir, erros, ligar_cena, parede  # noqa: F401  (fixtures)

K = Qt.Key
SEM = Qt.KeyboardModifier.NoModifier


class _Pacote:
    pass


def _owner_2x3(mp):
    import ifcopenshell.api.owner.settings as S
    mp.setattr(S, "get_user", lambda f: (f.by_type("IfcPersonAndOrganization") or [f.createIfcPersonAndOrganization(
        f.createIfcPerson(Id="u", FamilyName="u"), f.createIfcOrganization(Name="o"))])[0])
    mp.setattr(S, "get_application", lambda f: (f.by_type("IfcApplication") or [f.createIfcApplication(
        f.by_type("IfcOrganization")[0], "1", "t", "t")])[0])


@pytest.fixture
def janela9(request, tmp_path, monkeypatch):
    esquema = getattr(request, "param", "IFC4")
    obra = tmp_path / "obra"
    obra.mkdir()
    mod = NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json")
    if esquema == "IFC2X3":
        mod = dataclasses.replace(mod, schema="IFC2X3", materials=())
        with pytest.MonkeyPatch.context() as mp:  # so para nascer
            _owner_2x3(mp)
            casa = NP.criar_par(mod, obra / "Casa.ifc", "pt_BR")
    else:
        casa = NP.criar_par(mod, obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        t = _Pacote()
        t.w, t.v, t.esquema = w, w.viewport_3d, esquema
        t.v._adaptador.deslocamento = np.array(DESL)
        t.v._eixos_desl = np.array(DESL)  # como o app real (painel_3d.py:605): 3D e planta usam o mesmo deslocamento
        with w.projeto.sessao.ler() as a:
            t.vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
            t.niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
            t.antes = {x.GlobalId for x in a.by_type("IfcWall")}
        ligar_cena(t, monkeypatch)
        t.criadas, t.avisos = [], []
        t.v.parede_criada.connect(t.criadas.append)
        t.v.aviso_estado.connect(lambda txt, ms: t.avisos.append(txt))
        yield t


# --- ajudas de tela (coordenadas locais da cena, em metros) ---
def enquadrar(lig, cx, cy, mpp=0.02):  # (cx, cy) e todo ponto a multiplos de mpp dele caem num pixel inteiro: clique exato
    QApplication.processEvents()  # a barra de opcoes aparece com a ferramenta e muda a altura: enquadrar depois de iniciar
    w = lig.widget
    w.definir_vista((cx - (w.width() % 2) * mpp / 2, cy + (w.height() % 2) * mpp / 2), mpp)
    QApplication.processEvents()


def pos(lig, x, y):
    px, py = lig.widget.mundo_para_tela(x, y)
    return QPoint(round(px), round(py))


def mover_mouse(lig, x, y, mods=SEM):  # evento proprio: QTest.mouseMove nao entrega se o cursor ja esta nesse ponto
    p = QPointF(pos(lig, x, y))
    QApplication.sendEvent(lig.widget, QMouseEvent(QEvent.Type.MouseMove, p, lig.widget.mapToGlobal(p), Qt.MouseButton.NoButton,
                                                   Qt.MouseButton.NoButton, mods))
    QApplication.processEvents()


def clicar_mundo(lig, x, y, mods=SEM):
    QTest.mouseClick(lig.widget, Qt.MouseButton.LeftButton, mods, pos(lig, x, y))
    QApplication.processEvents()


def duplo_clique_mundo(lig, x, y):  # sequencia real do Qt: press, release, duplo clique, release
    clicar_mundo(lig, x, y)
    p = QPointF(pos(lig, x, y))
    QApplication.sendEvent(lig.widget, QMouseEvent(QEvent.Type.MouseButtonDblClick, p, lig.widget.mapToGlobal(p), Qt.MouseButton.LeftButton,
                                                   Qt.MouseButton.LeftButton, SEM))
    QTest.mouseRelease(lig.widget, Qt.MouseButton.LeftButton, SEM, pos(lig, x, y))
    QApplication.processEvents()


def tecla(lig, k, mods=SEM):
    QTest.keyClick(lig.widget, k, mods)
    QApplication.processEvents()


def digitar(lig, texto):
    QTest.keyClicks(lig.widget, texto)
    QApplication.processEvents()


def esperar(t, lig):
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)


def iniciar(t, lig):
    from openbim_app.planta2d.ferramentas import FerramentaPontos2D
    lig.widget.setFocus()
    assert t.w.ligacao_ativa() is lig and t.w._iniciar_parede() is True
    assert isinstance(lig.ferramenta, FerramentaPontos2D) and lig.ferramenta.ativa() and not t.v.parede_ativa()
    return lig.ferramenta


def paredes_do_modelo(t):
    with t.w.projeto.sessao.ler() as a:
        return {x.GlobalId for x in a.by_type("IfcWall")}


def geos(t, guids):
    from openbim_app import paredes as P
    with t.w.projeto.sessao.ler() as a:
        return [P.ler(a, g) for g in guids]


def valido(t):
    import ifcopenshell.validate as VAL
    log = VAL.json_logger()
    with t.w.projeto.sessao.ler() as a:
        assert a.schema == t.esquema
        VAL.validate(a, log, express_rules=True)
    assert not (e := [x for x in log.statements if x.get("level") != "info"]), e[:5]


def retangulo_5x4(t, lig):
    """5 Enter (distancia), Tab, angulo, Enter: 4 paredes em volta de (1,1)..(6,5) locais; devolve os pontos esperados."""
    f = iniciar(t, lig)
    enquadrar(lig, 3.5, 3.0)
    mover_mouse(lig, 1.0, 1.0)
    clicar_mundo(lig, 1.0, 1.0)
    for cursor, dist, ang, usa_tab in (((3.0, 1.0), "5", "0", K.Key_Tab), ((6.0, 3.0), "4", "90", K.Key_Tab),
                                       ((3.0, 5.0), "5", "180", K.Key_Tab), ((1.0, 3.0), "4", "270", K.Key_Backtab)):
        mover_mouse(lig, *cursor)
        digitar(lig, dist)
        tecla(lig, usa_tab)
        digitar(lig, ang)
        tecla(lig, K.Key_Return)
        esperar(t, lig)
    return f, [(1.0, 1.0), (6.0, 1.0), (6.0, 5.0), (1.0, 5.0), (1.0, 1.0)]


def esperado(t, loc):  # local da cena -> mundo (z fora)
    return (loc[0] + DESL[0], loc[1] + DESL[1])


@pytest.mark.parametrize("janela9,planta", [("IFC4", "Planta Térreo"), ("IFC4", "Planta Cobertura"), ("IFC2X3", "Planta Térreo")],
                         indirect=["janela9"])
def test_01_retangulo_5x4_da_4_paredes_no_nivel_da_planta_e_valida(janela9, planta, erros):
    t = janela9
    lig = abrir(t, planta)
    _, pts = retangulo_5x4(t, lig)
    novas = paredes_do_modelo(t) - t.antes
    assert len(t.criadas) == 4 and set(t.criadas) == novas, "4 paredes, cada uma com parede_criada"
    nivel = t.niveis[planta.removeprefix("Planta ")]
    for g, a, b in zip(geos(t, t.criadas), pts, pts[1:]):
        assert g.nivel == nivel and g.base == pytest.approx(0.0, abs=1e-6), "gravada no nivel da planta, base 0"
        assert np.allclose(g.p1, esperado(t, a), atol=1e-6) and np.allclose(g.p2, esperado(t, b), atol=1e-6), (g.p1, g.p2)
        assert np.hypot(g.p2[0] - g.p1[0], g.p2[1] - g.p1[1]) == pytest.approx(5.0 if a[1] == b[1] else 4.0, abs=1e-6)
    valido(t)
    assert erros == []


def test_02_ctrl_z_tira_a_ultima_e_ela_some_da_planta_e_do_3d(janela9):
    t = janela9
    lig = abrir(t, "Planta Térreo")
    f, _ = retangulo_5x4(t, lig)
    assert f.desenho.fantasma() is not None, "cadeia ainda aberta (encadear padrao)"
    assert t.w.projeto.historico.rotulo_desfazer == "Criar parede"
    t.w.desfazer_global()
    esperar(t, lig)
    assert paredes_do_modelo(t) - t.antes == set(t.criadas[:3]), "so a ultima sai"
    assert t.criadas[3] not in lig.camada.guids() and t.criadas[3] not in t.cena.malhas
    assert f.desenho.fantasma() is None, "Ctrl+Z na cadeia termina a cadeia (S04 §4.2)"
    valido(t)


def test_03_provisoria_na_planta_antes_do_lote_parcial_e_malha_real_no_3d_depois(janela9, monkeypatch):
    from openbim_app.viewport import atualizacao_3d as A3
    t = janela9
    lig = abrir(t, "Planta Térreo")
    solta, original = threading.Event(), A3.lote_parcial

    def lote_lento(*a, **kw):
        assert solta.wait(20.0), "teste nao liberou o lote"
        return original(*a, **kw)
    monkeypatch.setattr(A3, "lote_parcial", lote_lento)
    iniciar(t, lig)
    enquadrar(lig, 3.5, 3.0)
    try:
        clicar_mundo(lig, 1.0, 1.0)
        clicar_mundo(lig, 6.0, 1.0)
        [g] = t.criadas
        assert g not in t.cena.malhas, "o 3D ainda nao recebeu o lote"
        p = lig.camada.peca(g)
        assert p is not None and p.provisoria and len(p.segmentos) == 4, "forma provisoria na hora (retangulo da Geo)"
        meia = t.w.barra_parede.molde().espessura / 2
        assert p.caixa == pytest.approx((1.0, 1.0 - meia, 6.0, 1.0 + meia), abs=1e-6), "corpo pela espessura do molde, linha de eixo, locais"
        assert all(c.tracejado for c in lig.widget.comandos_desenho() if c.guid == g), "provisoria desenha tracejada"
        provisoria = p.caixa
    finally:
        solta.set()
    esperar(t, lig)
    assert g in t.cena.malhas and g in t.v._caixas, "no 3D depois do lote parcial"
    real = lig.camada.peca(g)
    assert not real.provisoria and len(real.aneis) == 1
    assert real.caixa == pytest.approx(provisoria, abs=1e-3), "sem pulo na troca (1 mm)"
