# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S05-UI1: C7 (THIRD_PARTY shapely), C9 (PI/Coluna/Barra), C10 (Contorno/faixa), C11 (Comodo/cache), D4/D5."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from openbim_app import pisos, paredes
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.planta2d import leve, ligacao, piso_ferramenta, piso_opcoes, selecao2d
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import _caixa, _casa_2_comodos, _niveis

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_c7_third_party_cita_shapely_bsd3():
    txt = (RAIZ / "THIRD_PARTY.md").read_text(encoding="utf-8")
    assert "shapely" in txt and "BSD-3-Clause" in txt and "2.2.0" in txt


def test_c9_coluna_quatro_botoes_e_barra_opcoes(app, novo):
    col = ColunaFerramentas()
    assert "piso" in col._acoes
    assert len(col._divisorias) == 2  # piso divide o grupo Modelar com parede (v4-c6)
    for w in (44, 76, 148):
        col.definir_largura(w)
        col.resize(w, col.sizeHint().height())
        col.show()
        app.processEvents()
        assert col.width() == w
    assert col.widgetForAction(col._acoes["piso"]).isVisible()

    # BarraOpcoesPiso: nivel travado, fabrica, topo 0,00, D3 vincular, D5 solo auto no mais baixo
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    ns = piso_opcoes.ler_niveis_validos(x.s)
    ts = piso_opcoes.ler_tipos(x.s)
    assert len(ns) >= 2 and ts == []
    b = piso_opcoes.BarraOpcoesPiso()
    b.recarregar(ns, ts, "m")
    assert b.fabrica() is not None and b.deslocamento() == pytest.approx(0.0)
    assert b.forma() == "comodo" and b.borda() == "face_interna" and b.vincular() is True
    b.travar_nivel(ns[0].guid)
    assert b.nivel() == ns[0].guid and not b._cb_n.isEnabled() and b.solo() is True
    # desmarcar manualmente no mesmo nivel nao remarca
    b.definir_solo(False)
    b.travar_nivel(ns[0].guid)
    assert b.solo() is False
    # trocar para nivel de cima desmarca automaticamente
    b.definir_solo(True)
    b.travar_nivel(ns[1].guid)
    assert b.solo() is False
    # contorno desliga borda e esconde vincular (D3)
    b.definir_forma("contorno")
    assert not b._cb_borda.isEnabled() and not b._ck_vinc.isVisible()


def test_c9_comando_pi_no_3d_avisa(app):
    from openbim_app.main_window import MainWindow
    avisos = []
    fake = SimpleNamespace(
        ligacao_ativa=lambda: None,
        _avisar_edicao=lambda msg: avisos.append(msg),
        _barra_piso_visivel=lambda _v: None,
        _barra_parede_visivel=lambda _v: None,
        coluna_ferramentas=ColunaFerramentas(),
        tr=lambda s: s,
    )
    assert MainWindow._iniciar_piso(fake) is False
    assert avisos == ["Abra uma planta para desenhar piso."]
    assert fake.coluna_ferramentas.ferramenta() == "selecionar"


class _WidgetFalso:
    def __init__(self, mpp=0.01):
        self._mpp = mpp
        self.updates = 0

    def metros_por_px(self):
        return self._mpp

    def escondidos(self):
        return ()

    def update(self):
        self.updates += 1


def test_c10_contorno_e_regra_da_faixa(app, novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    ns = piso_opcoes.ler_niveis_validos(x.s)
    b = piso_opcoes.BarraOpcoesPiso()
    b.recarregar(ns, [], "m")
    b.travar_nivel(ns[0].guid)
    b.definir_forma("contorno")
    b.digitar_topo("-0,05")
    assert b.deslocamento() == pytest.approx(-0.05)

    cam = leve.CamadaLeve(ns[0].guid, 1.2, (0.0, 3.0))
    lig = SimpleNamespace(camada=cam, widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    ferr = piso_ferramenta.FerramentaPiso2D(lig, x.s, x.h, b, on_criado=criados.append)
    for pt in ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)):
        ferr.mouse_mover(*pt)
        ferr.mouse_clicar(*pt)
    assert ferr.comandos()  # fantasma desenhado antes de fechar
    assert ferr.tecla(Qt.Key_Return)
    assert len(criados) == 1
    geo = pisos.ler(x.f, criados[0])
    assert geo.deslocamento == pytest.approx(-0.05) and geo.solo is True
    assert pisos.ler_vinculo(x.h, criados[0]) is None
    valido(x.f)

    # Regra da faixa: piso inteiro abaixo de z0 (z=[-0.15, -0.05]) do proprio nivel permanece na camada
    verts = np.array([[0, 0, -0.15], [4, 0, -0.15], [4, 3, -0.15], [0, 3, -0.15],
                      [0, 0, -0.05], [4, 0, -0.05], [4, 3, -0.05], [0, 3, -0.05]], float)
    tris = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
                     [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
                     [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], int)
    m_proprio = leve.Malha(verts, tris, ns[0].guid, (0, 0, -0.15, 4, 3, -0.05), True)
    m_outro = leve.Malha(verts, tris, ns[1].guid, (0, 0, -0.15, 4, 3, -0.05), True)
    calc = ligacao.LigacaoPlanta._calcular(SimpleNamespace(), {"p1": m_proprio, "p2": m_outro}, (), (ns[0].guid, 1.2, (0.0, 3.0), 0.0), 0, 0)
    assert "p1" in calc.preparado and "p2" in calc.remover


def test_c11_comodo_previa_vinculo_d3_e_cache(app, novo, monkeypatch):
    x, n0, tp_w, ws = _casa_2_comodos(novo)
    ns = piso_opcoes.ler_niveis_validos(x.s)
    b = piso_opcoes.BarraOpcoesPiso()
    b.recarregar(ns, [], "m")
    b.travar_nivel(n0)
    b.definir_forma("comodo")
    b.definir_borda("face_interna")
    b.definir_vincular(True)

    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    lig = SimpleNamespace(camada=cam, widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    ferr = piso_ferramenta.FerramentaPiso2D(lig, x.s, x.h, b, on_criado=criados.append)

    chamadas = []
    orig_peg = pisos._pegadas_nivel
    monkeypatch.setattr(pisos, "_pegadas_nivel", lambda f, ng: (chamadas.append(ng), orig_peg(f, ng))[1])
    ferr.mouse_mover(1.5, 1.5)
    ferr.mouse_mover(1.6, 1.4)
    assert len(chamadas) == 1  # cacheado na mesma revisao
    assert ferr.comandos()  # previa do comodo
    ferr.mouse_clicar(1.5, 1.5)
    assert len(criados) == 1
    assert pisos.ler_vinculo(x.h, criados[0]) is not None
    assert _caixa(pisos.ler(x.f, criados[0]).regioes[0].contorno) == pytest.approx((0.075, 0.075, 2.925, 2.925), abs=1e-6)

    # D3: desmarcar vincular cria piso solto mesmo no modo comodo
    b.definir_vincular(False)
    ferr.mouse_mover(4.5, 1.5)
    ferr.mouse_clicar(4.5, 1.5)
    assert len(criados) == 2
    assert pisos.ler_vinculo(x.h, criados[1]) is None
    valido(x.f)


def _caixa_malha(x0, y0, z0, x1, y1, z1, nivel, eh_piso=False):
    v = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    t = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
                  [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
                  [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], int)
    return leve.Malha(v, t, nivel, (x0, y0, z0, x1, y1, z1), eh_piso)


def test_d4_d5_selecao_fallback_area_e_ordem_sobrepostos():
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.adicionar({
        "laje": _caixa_malha(0, 0, -0.14, 4, 3, -0.04, "n0", eh_piso=True),
        "acab": _caixa_malha(0, 0, -0.04, 4, 3, 0.00, "n0", eh_piso=True),
        "parede": _caixa_malha(0, 0, 0.0, 4, 0.15, 2.8, "n0", eh_piso=False),
    })
    # Na aresta: parede em corte sempre ganha do fallback dos pisos
    cands_aresta = selecao2d.candidatos(cam, 2.0, 0.0, 0.01)
    assert cands_aresta[0].guid == "parede"
    # Na area interna vazia: acabamento (z_topo=0.00) vem antes da laje (z_topo=-0.04) e Tab cicla
    ciclo = selecao2d.Ciclo()
    ciclo.atualizar(cam, 2.0, 1.5, 0.01)
    assert [c.guid for c in ciclo.candidatos] == ["acab", "laje"]
    assert ciclo.atual == "acab"
    ciclo.proximo()
    assert ciclo.atual == "laje"
