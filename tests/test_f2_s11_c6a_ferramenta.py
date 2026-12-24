# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C6a: ferramenta de linha e área na planta, pela ligação real (cena com deslocamento DESL)."""
import math
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from test_f2_s11_c1_oraculo import girar, mundo
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s11_c5_oraculo import mostra
from test_f2_v2d_c8c_oraculo import (  # noqa: F401  (fixtures)
    DESL, _limpa, _pastas_isoladas, abrir, erros, janela8, ligar_cena, parede)

from openbim_app import desenho2d as D
from openbim_app.planta2d.desenho2d_ferramenta import FerramentaDesenho2D

ENTER, ESC = Qt.Key_Return, Qt.Key_Escape


def opcoes(tipo="fina", contorno="fina"):
    return SimpleNamespace(_simbolo="m", tipo=lambda: tipo, contorno=lambda: contorno)


def armar(t, classe="linha", tipo="fina", lig=None):
    lig = lig or abrir(t)
    pr = t.w.projeto
    f = FerramentaDesenho2D(lig, pr.sessao, pr.historico, opcoes(tipo), classe, on_criado=t.w._ao_criar_piso)
    lig.definir_ferramenta(f)
    lig.widget.definir_vista((0.0, 0.0), 0.005)  # 5 mm por px: imã de poucos cm
    f.snaps.ativos = {"final"}
    t.avisos = []
    lig._v.aviso_estado.connect(lambda s, _ms: t.avisos.append(s))
    return lig, f


def cliques(f, *pts, **kw):
    for x, y in pts:
        f.mouse_clicar(x, y, **kw)


def gravados(t, lig):
    with t.w.projeto.sessao.ler() as a:
        return D.ler_desenhos(a, lig.gid)


def mundo_de(t, lig):  # pontos do 1º desenho no mundo, lidos crus do IFC
    [d] = gravados(t, lig)
    with t.w.projeto.sessao.ler() as a:
        return [mundo(a, d.guid, i, 1000 if a.by_type("IfcSIUnit")[0].Prefix == "MILLI" else 1)[:2] for i in range(len(d.pontos))]


def cena(pts):
    return [pytest.approx((x + DESL[0], y + DESL[1]), abs=1e-6) for x, y in pts]


def test_linha_3_cliques_e_enter_vista_girada_1_passo(janela8, erros):  # noqa: F811
    lig, f = armar(janela8)
    with janela8.w.projeto.sessao.escrever() as e, janela8.w.projeto.historico.transacao(e):
        girar(e.arquivo, e.arquivo.by_guid(lig.gid), 1000, (3000., -2000., 0.), (0., 0., 1.), (0., 1., 0.))
    pts = [(0.0, 0.0), (1.0, 0.0), (1.0, 0.5)]
    cliques(f, *pts)
    assert f.tecla(ENTER)
    [d] = gravados(janela8, lig)
    assert d.classe == "linha" and mundo_de(janela8, lig) == cena(pts)
    mostra(lig, d.guid)
    with janela8.w.projeto.sessao.escrever() as e:
        janela8.w.projeto.historico.desfazer(e)
    assert gravados(janela8, lig) == [] and erros == []


def test_area_fecha_no_1o_ponto_e_linha_fechada_repete_o_1o(janela8, erros):  # noqa: F811
    lig, f = armar(janela8, "area", "solido")
    cliques(f, (0, 0), (1, 0), (1, 1), (0, 1), (0.01, 0.01))
    [d] = gravados(janela8, lig)
    assert d.classe == "area" and len(d.pontos) == 4 and f._pontos == []
    lig, f = armar(janela8, "linha", lig=lig)
    cliques(f, (2, 0), (3, 0), (3, 1), (2, 0))
    linha = gravados(janela8, lig)[-1]
    assert len(linha.pontos) == 4 and linha.pontos[0] == pytest.approx(linha.pontos[-1]) and erros == []


def test_enter_e_duplo_com_poucos_pontos_nao_gravam_e_esc_volta_um(janela8):  # noqa: F811
    lig, f = armar(janela8, "area", "solido")
    cliques(f, (0, 0), (1, 0))
    f.tecla(ENTER)
    f.mouse_duplo(1, 0)
    assert gravados(janela8, lig) == [] and len(f._pontos) == 2
    f.tecla(ESC)
    assert len(f._pontos) == 1 and f.ativa()
    f.tecla(ESC)
    assert f._pontos == [] and f.ativa()
    f.tecla(ESC)
    assert not f.ativa() and lig.ferramenta is None


def test_shift_trava_e_comprimento_digitado(janela8):  # noqa: F811
    lig, f = armar(janela8)
    cliques(f, (0, 0))
    cliques(f, (1.0, 0.3), shift=True)
    assert f._pontos[-1] == pytest.approx((1.0, 0.0))
    f.mouse_mover(1.0, 2.0)
    for c in "2,50":
        assert f.tecla(Qt.Key_0, c)
    f.tecla(ENTER)
    assert f._pontos[-1] == pytest.approx((1.0, 2.5)) and gravados(janela8, lig) == []


@pytest.mark.parametrize("prefixo,k", [("MILLI", 1000), ("CENTI", 100), (None, 1)], ids=["mm", "cm", "m"])
def test_2_50_digitado_grava_2_5_m(janela8, prefixo, k):  # noqa: F811
    lig, f = armar(janela8)
    with janela8.w.projeto.sessao.escrever() as e, janela8.w.projeto.historico.transacao(e):
        next(u for u in e.arquivo.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT").Prefix = prefixo
    cliques(f, (0, 0))
    f.mouse_mover(1.0, 0.0)
    for c in "2,50":
        f.tecla(Qt.Key_0, c)
    f.tecla(ENTER)
    f.tecla(ENTER)
    [d] = gravados(janela8, lig)
    with janela8.w.projeto.sessao.ler() as a:
        p, q = (mundo(a, d.guid, i, k)[:2] for i in (0, 1))
    assert math.dist(p, q) == pytest.approx(2.5)


def test_ima_em_parede_e_em_desenho(janela8, monkeypatch):  # noqa: F811
    ligar_cena(janela8, monkeypatch)
    parede(janela8, (DESL[0] + 0.0, DESL[1] + 3.0), (DESL[0] + 4.0, DESL[1] + 3.0))
    assert janela8.w.aguardar_3d(15.0)
    lig, f = armar(janela8)
    canto = min((tuple(p) for a in lig.camada.peca(lig.camada.guids()[0]).aneis for p in a), key=sum)
    cliques(f, (canto[0] + 0.02, canto[1] - 0.02))
    assert f._pontos == [pytest.approx(canto)]
    cliques(f, (1, 0))
    f.tecla(ENTER)
    mostra(lig, gravados(janela8, lig)[0].guid)
    cliques(f, (1.02, 0.02))
    assert f._pontos == [pytest.approx((1.0, 0.0))]


def test_contorno_cruzado_avisa_e_mantem_os_pontos(janela8):  # noqa: F811
    lig, f = armar(janela8, "area", "solido")
    cliques(f, (0, 0), (1, 1), (1, 0), (0, 1), (0, 0))
    assert gravados(janela8, lig) == [] and len(f._pontos) == 4 and "cruzado" in janela8.avisos[-1]
    f.tecla(ENTER)
    assert len(f._pontos) == 4 and "cruzado" in janela8.avisos[-1]


def test_trocar_de_aba_nao_grava(janela8):  # noqa: F811
    lig, f = armar(janela8)
    cliques(f, (0, 0), (1, 0))
    janela8.w.abrir_planta(janela8.vistas["Planta Cobertura"])
    assert gravados(janela8, lig) == []
    janela8.w._parar_ferramentas_planta()
    assert gravados(janela8, lig) == [] and not f.ativa()
