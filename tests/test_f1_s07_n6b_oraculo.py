# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N6b: cartao junto a linha medida e nome da captura junto ao cursor. T2.

Nao editar na implementacao. Spec `docs/state/reports/F1-S07/spec.md` secao 3.3, linha N6b da tabela, secao 7 e "Ajuste de
06/12" (caminho somado mostra so o total e o trecho atual); design v4 (medida em mono, cartao pequeno junto a linha).
Reusa o duble de `Cena` e as fixtures de `test_f1_s07_n6a_oraculo.py` (a N6a ja existe e passa nele).

API fixada aqui ([ESCOLHA] = a spec deixou em aberto; listado na PERGUNTA_PO):
- `painel._medicao_ctrl.cartao` e `painel._medicao_ctrl.nome_captura`: dois `QLabel` (janelas de topo), existentes desde a
  construcao do controle (criados UMA vez; so movidos, mostrados ou escondidos; o mesmo objeto o tempo todo) [ESCOLHA].
- Flags de ambos: `Qt.Tool`, `FramelessWindowHint`, `WindowDoesNotAcceptFocus`, `WindowTransparentForInput`,
  `WA_ShowWithoutActivating`, `focusPolicy() == NoFocus`. Fonte com `styleHint() == Monospace` no cartao.
- Posicao em coordenadas GLOBAIS (sao janelas de topo): `geometry().topLeft()`.
  Cartao: canto superior esquerdo = meio do trecho atual projetado (`Cena.projetar`, convertido pela superficie) + (12, 12)
  px; se nao couber, preso dentro do retangulo do painel (nunca sai dele) [ESCOLHA: canto, nao centro, e +12 nos dois eixos].
  Nome: canto superior esquerdo = cursor + (14, 14) px (sem prender ao painel).
- Texto do cartao = o ultimo `medida_mudou` (igual ao rotulo da barra, `medicao.texto_barra`); visivel so quando esse texto
  nao e vazio e o meio do trecho projeta em ponto finito (atras da camera: NaN -> escondido) [ESCOLHA].
  Modo soma: o mesmo texto (Total e Trecho, sem delta) e o meio do ULTIMO trecho (o atual).
- Texto do nome: "Vértice", "Interseção", "Meio", "Centro", "Aresta", "Face" da captura atual (Tab troca); com trava de eixo
  "Eixo X · Vértice" (letra X, Y ou Z) [ESCOLHA: separador " · " com espacos]. Sem captura: escondido.
- Somem em `hideEvent` do painel, `fechar()`, `limpar()`, Esc que sai de Medir e `definir_ferramenta("selecionar")`;
  o Esc que so limpa a medida esconde o cartao.
- Acompanham a camera: o reposicionamento usa o caminho do timer de camera (`notificar_camera_mudou`).
Mutantes que este oraculo mata:
- cartao/nome ausentes, recriados a cada movimento ou com flags erradas (foco, mouse) -> test_janelas_*
- cartao fora do meio da linha, sem o +12, em coordenada local em vez de global, ou saindo do painel -> test_cartao_*
- texto diferente da barra, sem delta, sem unidade, sem mono; soma com delta ou sem Total/Trecho -> test_cartao_*, test_soma_*
- cartao aparece sem Medir, antes da previa, ou fica depois de limpar/Esc/sair/ocultar/fechar -> test_cartao_some_*
- cartao nao acompanha a camera, ou aparece com o meio atras da camera -> test_cartao_acompanha_*, test_cartao_atras_*
- nome com texto errado, sem trava, fora de (+14, +14), nao troca com Tab, nao some -> test_nome_*
- janelas roubam foco (Tab/Enter deixam de chegar a vista) -> test_janelas_*
- cartao em branco (nada desenhado) -> test_cartao_desenha_pixels
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f1_s07_n6a_oraculo import (  # noqa: E402,F401  (fixtures e ajudantes do molde)
    GA, P00, P10, P11, P01, CENTRO, PERTO_V11, V00, V10, V11, V01, SHIFT, _CenaMedida, _construir, _esperar, _fechar,
    _ligar, _marcar, _mover, _tecla, _txt, px, qapp,
)

DESL_CARTAO = (12, 12)
DESL_NOME = (14, 14)
TXT_MEDIDA_V10_V11 = "Distância 2 m  ΔX 0  ΔY 2  ΔZ 0"


class _CenaProj(_CenaMedida):
    """Projecao ajustavel: `desl` (pixels, simula orbitar) e `nan_meio` (ponto (1, 0) some, como atras da camera)."""

    def __init__(self):
        super().__init__()
        self.desl = (0.0, 0.0)
        self.nan_meio = False

    def projetar(self, pontos):
        a = np.asarray(super().projetar(pontos), float) + np.asarray(self.desl)
        if self.nan_meio:
            xy = np.asarray(pontos, float)[:, :2]
            a[np.all(np.isclose(xy, (1.0, 0.0)), axis=1)] = np.nan
        return a


def _montar(qapp, tmp_path, monkeypatch, tam=None):
    p = _construir(qapp, tmp_path, monkeypatch, cena_cls=_CenaProj)
    ctrl = getattr(p, "_medicao_ctrl", None)
    for nome in ("cartao", "nome_captura"):
        if ctrl is None or getattr(ctrl, nome, None) is None:
            _fechar(p)
            pytest.fail(f"PainelViewport3D._medicao_ctrl.{nome} ausente (nasce na N6b)")
    if tam is not None:
        p.resize(*tam)
        _esperar()
    return p


@pytest.fixture
def painel(qapp, tmp_path, monkeypatch):
    p = _montar(qapp, tmp_path, monkeypatch)
    yield p
    _fechar(p)


@pytest.fixture
def painel_pequeno(qapp, tmp_path, monkeypatch):
    p = _montar(qapp, tmp_path, monkeypatch, tam=(320, 320))
    yield p
    _fechar(p)


# ---------- ajudantes ----------
def _cartao(p):
    return p._medicao_ctrl.cartao


def _nome(p):
    return p._medicao_ctrl.nome_captura


def _global(p, xy):
    """Pixel da superficie em coordenada global (a das janelas de topo)."""
    return p._superficies[0].mapToGlobal(QPoint(round(xy[0]), round(xy[1])))


def _perto(pt, esperado, tol=1):
    return abs(pt.x() - esperado.x()) <= tol and abs(pt.y() - esperado.y()) <= tol


def _canto(p, xy, desl):
    g = _global(p, xy)
    return QPoint(g.x() + desl[0], g.y() + desl[1])


def _area(p):
    return QRect(p.mapToGlobal(QPoint(0, 0)), p.size())


def _medir_v10_v11(p):
    """Dois pontos concluidos: V10 -> V11 (meio em (2, 1, 2) = pixel (300, 200))."""
    _ligar(p)
    _marcar(p, P10)
    _marcar(p, P11)
    assert p.medidas[-1] == TXT_MEDIDA_V10_V11


MEIO_V10_V11 = px(2, 1)  # (300, 200)


# ======================= regua: roda hoje, sem o controle =======================
def test_regua_numeros_assumidos():
    assert MEIO_V10_V11 == (300.0, 200.0)
    assert _txt([V10, V11]) == TXT_MEDIDA_V10_V11
    assert _txt([V00, V10, V11], "soma") == "Total 4 m  Trecho 2 m  (3 pontos)"
    assert _txt([V10, V11], simbolo="mm", mpu=0.001) == "Distância 2000 mm  ΔX 0  ΔY 2000  ΔZ 0"


# ======================= janelas: criadas uma vez, sem foco, sem mouse =======================
def test_janelas_flags_sem_foco_e_sem_mouse(painel):
    for w in (_cartao(painel), _nome(painel)):
        assert w.windowType() == Qt.Tool
        f = w.windowFlags()
        assert f & Qt.FramelessWindowHint
        assert f & Qt.WindowDoesNotAcceptFocus
        assert f & Qt.WindowTransparentForInput
        assert w.testAttribute(Qt.WA_ShowWithoutActivating)
        assert w.focusPolicy() == Qt.NoFocus
        assert not w.isVisible()  # com Medir desligada nada aparece
    assert _cartao(painel).font().styleHint() == QFont.StyleHint.Monospace


def test_janelas_sao_criadas_uma_vez_e_nao_roubam_foco(painel):
    c0, n0 = _cartao(painel), _nome(painel)
    _ligar(painel)
    _marcar(painel, P10)
    _mover(painel, *P11)
    _esperar()
    assert _cartao(painel).isVisible() and _nome(painel).isVisible()
    for _ in range(3):
        _mover(painel, *P10)
        _esperar()
        _mover(painel, *P11)
        _esperar()
    assert _cartao(painel) is c0 and _nome(painel) is n0
    assert _tecla(painel, Qt.Key_Tab) is True  # Tab continua chegando a vista com as janelas abertas


def test_sem_medir_nada_aparece(painel):
    _mover(painel, *P11)
    _esperar()
    _mover(painel, *CENTRO)
    _esperar()
    assert not _cartao(painel).isVisible() and not _nome(painel).isVisible()


# ======================= cartao =======================
def test_cartao_so_depois_da_previa_com_texto_da_barra_e_no_meio_da_linha(painel):
    _ligar(painel)
    _marcar(painel, P10)
    assert painel.medidas[-1] == "" and not _cartao(painel).isVisible()  # 1 ponto, sem previa: sem cartao
    _mover(painel, *P11)
    _esperar()
    cartao = _cartao(painel)
    assert painel.medidas[-1] == TXT_MEDIDA_V10_V11  # previa
    assert cartao.isVisible() and cartao.text() == painel.medidas[-1]
    assert _perto(cartao.geometry().topLeft(), _canto(painel, MEIO_V10_V11, DESL_CARTAO))
    assert _area(painel).contains(cartao.geometry())
    # o cartao fica depois de concluir e o texto e o da barra
    _mover(painel, *P11)
    _esperar()
    from PySide6.QtTest import QTest
    QTest.mouseClick(painel._superficies[0], Qt.LeftButton, Qt.NoModifier, QPoint(*map(round, P11)))
    _esperar()
    assert cartao.isVisible() and cartao.text() == painel.medidas[-1] == TXT_MEDIDA_V10_V11


def test_cartao_usa_a_unidade_do_projeto(painel):
    painel.definir_unidade_comprimento("mm", 0.001)
    _medir_v10_v11_mm = "Distância 2000 mm  ΔX 0  ΔY 2000  ΔZ 0"
    _ligar(painel)
    _marcar(painel, P10)
    _marcar(painel, P11)
    assert painel.medidas[-1] == _medir_v10_v11_mm
    assert _cartao(painel).text() == _medir_v10_v11_mm


def test_cartao_desenha_pixels(painel):
    _medir_v10_v11(painel)
    img = _cartao(painel).grab().toImage()
    assert not img.isNull() and img.width() > 20 and img.height() > 8
    cores = {img.pixel(x, y) for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)}
    assert len(cores) >= 2  # fundo e texto: nao esta em branco


def test_cartao_preso_dentro_do_painel(painel_pequeno):
    p = painel_pequeno
    _medir_v10_v11(p)  # meio em (300, 200): +12 passaria da borda de 320 px
    cartao = _cartao(p)
    assert cartao.isVisible()
    assert _area(p).contains(cartao.geometry())
    assert cartao.geometry().width() > 0 and cartao.geometry().height() > 0


def test_cartao_acompanha_a_camera_ao_orbitar(painel):
    _medir_v10_v11(painel)
    antes = _cartao(painel).geometry().topLeft()
    painel._cena.desl = (40.0, 0.0)  # a projecao muda: como depois de orbitar
    painel.aplicar_camera(dataclasses.replace(painel.estado_camera(), azimute=painel.estado_camera().azimute + 5))
    _esperar(150)
    depois = _cartao(painel).geometry().topLeft()
    assert _perto(depois, QPoint(antes.x() + 40, antes.y()))
    assert _area(painel).contains(_cartao(painel).geometry())


def test_cartao_atras_da_camera_fica_escondido(painel):
    _ligar(painel)
    _marcar(painel, P10)
    _marcar(painel, P00)  # meio do trecho: (1, 0, 2), pixel (200, 300)
    assert _cartao(painel).isVisible()
    painel._cena.nan_meio = True
    painel.aplicar_camera(dataclasses.replace(painel.estado_camera(), azimute=painel.estado_camera().azimute + 5))
    _esperar(150)
    assert not _cartao(painel).isVisible()
    painel._cena.nan_meio = False
    painel.aplicar_camera(dataclasses.replace(painel.estado_camera(), azimute=painel.estado_camera().azimute + 5))
    _esperar(150)
    assert _cartao(painel).isVisible()


def test_soma_cartao_mostra_total_e_trecho_atual_no_meio_do_ultimo_trecho(painel):
    painel.definir_modo_medicao("soma")
    _ligar(painel)
    _marcar(painel, P00)
    _marcar(painel, P10)
    _mover(painel, *P11)
    _esperar()
    cartao = _cartao(painel)
    esperado = _txt([V00, V10, V11], "soma")
    assert esperado == "Total 4 m  Trecho 2 m  (3 pontos)"
    assert painel.medidas[-1] == esperado and cartao.text() == esperado
    assert "Total" in cartao.text() and "Trecho" in cartao.text() and "ΔX" not in cartao.text()
    assert _perto(cartao.geometry().topLeft(), _canto(painel, MEIO_V10_V11, DESL_CARTAO))  # meio de V10 -> V11
    assert _tecla(painel, Qt.Key_Return) is True  # Enter conclui sem o ponto da previa: o ultimo trecho e V00 -> V10
    _esperar()
    assert cartao.isVisible() and cartao.text() == painel.medidas[-1] != esperado
    assert _perto(cartao.geometry().topLeft(), _canto(painel, px(1, 0), DESL_CARTAO))


# ======================= cartao e nome somem =======================
def _com_tudo_visivel(p):
    _ligar(p)
    _marcar(p, P10)
    _mover(p, *P11)
    _esperar()
    assert _cartao(p).isVisible() and _nome(p).isVisible()


def test_cartao_some_ao_ocultar_o_painel(painel):
    _com_tudo_visivel(painel)
    painel.hide()
    _esperar()
    assert not _cartao(painel).isVisible() and not _nome(painel).isVisible()


def test_cartao_some_ao_fechar(painel):
    _com_tudo_visivel(painel)
    painel._cena = None  # como `_fechar` do molde: o duble nao tem `parar`
    painel.fechar()
    assert not _cartao(painel).isVisible() and not _nome(painel).isVisible()


def test_cartao_some_ao_limpar(painel):
    _com_tudo_visivel(painel)
    painel.limpar()
    _esperar()
    assert not _cartao(painel).isVisible() and not _nome(painel).isVisible()


def test_cartao_some_ao_sair_de_medir(painel):
    _com_tudo_visivel(painel)
    painel.definir_ferramenta("selecionar")
    _esperar()
    assert not _cartao(painel).isVisible() and not _nome(painel).isVisible()


def test_cartao_some_com_esc_em_dois_niveis(painel):
    _medir_v10_v11(painel)
    assert _tecla(painel, Qt.Key_Escape) is True  # 1o Esc: limpa a medida
    _esperar()
    assert painel.medidas[-1] == "" and not _cartao(painel).isVisible()
    assert _tecla(painel, Qt.Key_Escape) is True  # 2o Esc: sai de Medir
    _esperar()
    assert painel.ferramentas == ["selecionar"]
    assert not _cartao(painel).isVisible() and not _nome(painel).isVisible()


# ======================= nome da captura =======================
@pytest.mark.parametrize("xy, texto", [
    (P11, "Vértice"),
    (CENTRO, "Centro"),
    (px(1.0, 0.0), "Meio"),
    (px(0.5, 0.03), "Aresta"),
    (px(0.5, 1.5), "Face"),
])
def test_nome_do_snap_junto_ao_cursor(painel, xy, texto):
    _ligar(painel)
    _mover(painel, *xy)
    _esperar()
    nome = _nome(painel)
    assert nome.isVisible() and nome.text() == texto
    assert _perto(nome.geometry().topLeft(), _canto(painel, xy, DESL_NOME))


def test_nome_interseccao(painel):
    """Duas arestas finas em cruz em (0.5, 0.5): vertice e a unica coisa com prioridade maior."""
    h = [(0.2, 0.5, 2.0), (0.8, 0.5, 2.0), (0.5, 0.501, 2.0)]
    v = [(0.5, 0.2, 2.0), (0.5, 0.8, 2.0), (0.501, 0.5, 2.0)]
    painel._cena.malhas[GA] = (np.array(h + v, float), np.array([(0, 1, 2), (3, 4, 5)], np.uint32))
    _ligar(painel)
    _mover(painel, *px(0.5, 0.5))
    _esperar()
    assert _nome(painel).isVisible() and _nome(painel).text() == "Interseção"


def test_nome_acompanha_o_cursor_e_some_fora_do_modelo(painel):
    _ligar(painel)
    for xy in (P11, P00, P10):
        _mover(painel, *xy)
        _esperar()
        assert _perto(_nome(painel).geometry().topLeft(), _canto(painel, xy, DESL_NOME))
    _mover(painel, 500.0, 380.0)  # fora do modelo: sem captura
    _esperar()
    assert not _nome(painel).isVisible()


def test_nome_troca_com_tab(painel):
    _ligar(painel)
    _marcar(painel, P00)
    _mover(painel, *PERTO_V11)  # pilha: vertice, aresta, aresta, face
    _esperar()
    vistos = [_nome(painel).text()]
    for _ in range(4):
        assert _tecla(painel, Qt.Key_Tab) is True
        _esperar()
        vistos.append(_nome(painel).text())
    assert vistos == ["Vértice", "Aresta", "Aresta", "Face", "Vértice"]
    assert _perto(_nome(painel).geometry().topLeft(), _canto(painel, PERTO_V11, DESL_NOME))


def test_nome_com_trava_de_eixo(painel):
    _ligar(painel)
    _marcar(painel, P00)
    _mover(painel, 297.0, 298.0, mods=SHIFT)  # perto do vertice V10, a direita de p0: trava o eixo X
    _esperar()
    assert _nome(painel).isVisible() and _nome(painel).text() == "Eixo X · Vértice"
    assert _perto(_nome(painel).geometry().topLeft(), _canto(painel, (297.0, 298.0), DESL_NOME))
    _mover(painel, 297.0, 298.0)  # soltou o Shift: sem trava
    _esperar()
    assert _nome(painel).text() == "Vértice"


def test_nome_some_so_nao_apaga_o_cartao_ao_sair_do_modelo(painel):
    _ligar(painel)
    _marcar(painel, P10)
    _mover(painel, *P11)
    _esperar()
    _mover(painel, 500.0, 380.0)
    _esperar()
    assert not _nome(painel).isVisible()
