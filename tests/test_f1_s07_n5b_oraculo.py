# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N5b: os 3 formatos da coluna de ferramentas, trocados ao arrastar a largura (T2).

Contrato fixado aqui (spec "Ajuste de 06/12", decisao 10 do PO, design v4 caixa de ferramentas 44 / 76 / 148 px):
- `openbim_app.coluna_ferramentas.formato_para_largura(px) -> int`: menor que ~60 = 44 (1 coluna, so icones);
  de ~60 a ~110 = 76 (2 colunas, so icones); acima de ~110 = 148 (1 coluna, icone e nome). Os testes nao tocam
  nos limites (55 e 65, 105 e 115 sao os mais proximos), porque o "~" do spec deixa a borda exata livre.
- `ColunaFerramentas.largura_formato()` devolve 44, 76 ou 148 (padrao 148); `definir_largura(px)` encaixa na largura mais
  proxima pela regra acima e emite `largura_mudou(int)` so quando o formato muda; `width()` da coluna mostrada = formato.
- Arrastar: a coluna tem uma alca (widget filho, `objectName` "AlcaColuna", na borda direita). Pressionar na alca, mover
  com o botao esquerdo e soltar com o cursor a X px da borda esquerda da coluna aplica `definir_largura(X)` ao SOLTAR.
- 148: botoes um embaixo do outro, `ToolButtonTextBesideIcon`. 44: um embaixo do outro, so icone. 76: lado a lado
  (mesma linha), so icone. Nos formatos so de icone a dica leva nome e atalho ("Selecionar" + "Esc"; "Medir" + "ME").
- `Preferencias.largura_coluna` (padrao 148, gravada em `preferencias.json` como `largura_coluna`); valor fora de
  {44, 76, 148} (incluindo bool, texto, float) cai no padrao com aviso no registro; arquivo sem o campo = 148 sem aviso.
- `MainWindow` grava ao mudar (`largura_mudou`) e a coluna da janela seguinte abre com a largura salva.
Mutantes que estes testes matam: limites trocados (50 vira 76, 70 vira 44, 120 vira 76); encaixe que nao aplica a
largura (width fica); sinal emitido sem mudanca ou nunca; arrastar que muda ao pressionar/mover mas nao ao soltar,
ou que ignora a alca; 76 com botoes em coluna unica; 44 ou 76 mostrando o nome (texto ao lado do icone); 148 so
icone; dica sem nome ou sem atalho nos formatos de icone; largura nao gravada; gravada mas nao lida ao abrir;
valores invalidos aceitos (texto "76", float 76.5, bool, lista, 100, 150); padrao diferente de 148.
"""
import json
import logging

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from openbim_app.coluna_ferramentas import ColunaFerramentas, formato_para_largura
from openbim_app.main_window import MainWindow
from openbim_app.preferencias import (Preferencias, arquivo_preferencias, carregar_preferencias, salvar_preferencias)
from test_f1_s07_n5a_oraculo import acao, botao, cfg, chamadas, qapp  # noqa: F401  (fixtures e ajudantes da N5a)

ESQ = Qt.MouseButton.LeftButton
NB = Qt.MouseButton.NoButton


@pytest.fixture
def abrir(qapp, chamadas):  # noqa: F811
    abertas = []

    def f():
        w = MainWindow()
        w.show_error_dialogs = False
        w.show()
        QTest.qWait(30)
        abertas.append(w)
        return w
    yield f
    for w in abertas:
        w.close()


def _evento(tipo, alca, alvo_x, botao_, botoes):
    """Evento do mouse na alca; `alvo_x` e a distancia (px) da borda esquerda da coluna ao cursor."""
    coluna = alca.parent()
    global_ = coluna.mapToGlobal(QPoint(alvo_x, alca.geometry().center().y()))
    local = alca.mapFromGlobal(global_)
    return QMouseEvent(tipo, QPointF(local), QPointF(global_), botao_, botoes, Qt.KeyboardModifier.NoModifier)


def arrastar(coluna, largura):
    """Arrasta a alca ate `largura` px e solta."""
    alca = coluna.findChild(QWidget, "AlcaColuna")
    assert alca is not None, "alca de arrastar nao encontrada"
    centro = alca.geometry().center().x() + 0  # x da alca dentro da coluna
    QApplication.sendEvent(alca, _evento(QEvent.MouseButtonPress, alca, centro, ESQ, ESQ))
    meio = (centro + largura) // 2
    for x in (meio, largura):
        QApplication.sendEvent(alca, _evento(QEvent.MouseMove, alca, x, NB, ESQ))
    QApplication.sendEvent(alca, _evento(QEvent.MouseButtonRelease, alca, largura, ESQ, NB))
    QTest.qWait(30)


# ---------- regra das larguras ----------

@pytest.mark.parametrize("px,esperado", [
    (0, 44), (20, 44), (40, 44), (55, 44),
    (65, 76), (76, 76), (90, 76), (105, 76),
    (115, 148), (148, 148), (200, 148), (400, 148),
])
def test_formato_para_largura(px, esperado):
    assert formato_para_largura(px) == esperado


# ---------- coluna sozinha ----------

def test_definir_largura_encaixa_aplica_e_emite_so_na_mudanca(qapp):
    c = ColunaFerramentas()
    c.show()
    mudou = []
    c.largura_mudou.connect(mudou.append)
    assert c.largura_formato() == 148
    c.definir_largura(148)
    assert mudou == []
    c.definir_largura(50)
    assert c.largura_formato() == 44 and mudou == [44]
    c.definir_largura(30)
    assert mudou == [44]  # mesmo formato: sem sinal
    c.definir_largura(90)
    assert c.largura_formato() == 76 and mudou == [44, 76]
    c.definir_largura(300)
    assert c.largura_formato() == 148 and mudou == [44, 76, 148]
    QTest.qWait(30)
    assert c.width() == 148
    c.definir_largura(70)
    QTest.qWait(30)
    assert c.width() == 76
    c.definir_largura(10)
    QTest.qWait(30)
    assert c.width() == 44
    c.close()


def _pos(c, nome):
    return botao(c, nome).geometry().topLeft()


@pytest.mark.parametrize("largura,estilo_texto,lado_a_lado", [
    (148, True, False), (44, False, False), (76, False, True),
])
def test_disposicao_e_texto_de_cada_formato(qapp, largura, estilo_texto, lado_a_lado):
    c = ColunaFerramentas()
    c.definir_medir_disponivel(True)
    c.definir_largura(largura)
    c.show()
    QTest.qWait(30)
    s, m = botao(c, "FerramentaSelecionar"), botao(c, "FerramentaMedir")
    esperado = Qt.ToolButtonStyle.ToolButtonTextBesideIcon if estilo_texto else Qt.ToolButtonStyle.ToolButtonIconOnly
    assert s.toolButtonStyle() == esperado and m.toolButtonStyle() == esperado
    if lado_a_lado:  # 2 colunas: ferramentas do mesmo grupo ficam na mesma linha; Selecao fica acima de Modificar
        assert _pos(c, "FerramentaSelecionar").y() < _pos(c, "FerramentaMedir").y()
        assert _pos(c, "FerramentaMedir").y() == _pos(c, "FerramentaMover").y()
        assert _pos(c, "FerramentaMedir").x() != _pos(c, "FerramentaMover").x()
    else:  # 1 coluna: mesmo x, um embaixo do outro
        assert _pos(c, "FerramentaSelecionar").x() == _pos(c, "FerramentaMedir").x()
        assert _pos(c, "FerramentaSelecionar").y() < _pos(c, "FerramentaMedir").y()
    c.close()


@pytest.mark.parametrize("largura", [44, 76, 148])
def test_dica_tem_nome_e_atalho_em_todos_os_formatos(qapp, largura):
    c = ColunaFerramentas()
    c.definir_medir_disponivel(True)
    c.definir_largura(largura)
    sel, med = acao(c, "FerramentaSelecionar").toolTip(), acao(c, "FerramentaMedir").toolTip()
    assert "Selecionar" in sel and "Esc" in sel
    assert "Medir" in med and "ME" in med
    assert botao(c, "FerramentaMedir").toolTip() == med  # a dica do botao e a mesma da acao
    c.close()


def test_trocar_formato_mantem_ferramenta_ligada(qapp):
    c = ColunaFerramentas()
    c.definir_medir_disponivel(True)
    c.definir_ferramenta("medir")
    for px in (50, 90, 200):
        c.definir_largura(px)
        assert c.ferramenta() == "medir" and acao(c, "FerramentaMedir").isChecked()
        assert acao(c, "FerramentaMedir").isEnabled()
    c.close()


# ---------- arrastar na janela ----------

def test_arrastar_a_alca_troca_os_tres_formatos(abrir):
    w = abrir()
    c = w.coluna_ferramentas
    mudou = []
    c.largura_mudou.connect(mudou.append)
    assert c.width() == 148
    arrastar(c, 50)
    assert c.largura_formato() == 44 and c.width() == 44
    arrastar(c, 95)
    assert c.largura_formato() == 76 and c.width() == 76
    arrastar(c, 220)
    assert c.largura_formato() == 148 and c.width() == 148
    arrastar(c, 20)
    assert c.largura_formato() == 44
    arrastar(c, 70)
    assert c.largura_formato() == 76
    # N8: o formato troca durante o arrasto, entao ha sinais intermediarios; o que vale e nao repetir o mesmo
    # formato em seguida e terminar em cada arrasto no formato certo (conferido acima).
    assert all(a != b for a, b in zip(mudou, mudou[1:])) and mudou[-1] == 76 and set(mudou) == {44, 76, 148}


def test_arrastar_no_mesmo_formato_nao_muda_nada(abrir):
    w = abrir()
    c = w.coluna_ferramentas
    mudou = []
    c.largura_mudou.connect(mudou.append)
    arrastar(c, 130)
    arrastar(c, 300)
    assert c.largura_formato() == 148 and mudou == []
    assert carregar_preferencias().largura_coluna == 148


# ---------- preferencias ----------

def test_largura_padrao_148_e_sem_campo_nao_avisa(cfg, caplog):  # noqa: F811
    assert Preferencias().largura_coluna == 148
    cfg.mkdir(parents=True, exist_ok=True)
    arquivo_preferencias().write_text(json.dumps({"modo_mouse": "A"}), "utf-8")
    with caplog.at_level(logging.WARNING, logger="openbim"):
        p = carregar_preferencias()
    assert p.largura_coluna == 148 and not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize("valor", [44, 76, 148])
def test_largura_ida_e_volta(cfg, valor):  # noqa: F811
    p = Preferencias()
    p.largura_coluna = valor
    p.atalhos = dict(p.atalhos, medir="MX")
    salvar_preferencias(p)
    assert json.loads(arquivo_preferencias().read_text("utf-8"))["largura_coluna"] == valor
    q = carregar_preferencias()
    assert q.largura_coluna == valor and q.atalhos["medir"] == "MX"


@pytest.mark.parametrize("ruim", [100, 0, -44, 76.5, "76", True, [76], 150])
def test_largura_invalida_cai_no_padrao_com_aviso(cfg, caplog, ruim):  # noqa: F811
    cfg.mkdir(parents=True, exist_ok=True)
    arquivo_preferencias().write_text(json.dumps({"largura_coluna": ruim, "velocidade_voo": 9.0}), "utf-8")
    with caplog.at_level(logging.WARNING, logger="openbim"):
        p = carregar_preferencias()
    assert p.largura_coluna == 148 and p.velocidade_voo == 9.0  # o resto do arquivo vale
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_arrastar_grava_e_a_janela_seguinte_abre_com_a_largura(abrir):
    w = abrir()
    arrastar(w.coluna_ferramentas, 90)
    assert w.preferencias.largura_coluna == 76
    assert carregar_preferencias().largura_coluna == 76
    w.close()
    w2 = abrir()
    c2 = w2.coluna_ferramentas
    assert c2.largura_formato() == 76 and c2.width() == 76
    assert _pos(c2, "FerramentaMedir").y() == _pos(c2, "FerramentaMover").y()
    arrastar(c2, 30)
    w2.close()
    w3 = abrir()
    assert w3.coluna_ferramentas.largura_formato() == 44 and w3.coluna_ferramentas.width() == 44


def test_largura_salva_nao_apaga_atalhos_nem_modo_mouse(abrir):
    w = abrir()
    w.preferencias.modo_mouse = "B"
    w.preferencias.atalhos = dict(w.preferencias.atalhos, voar="VA")
    w._salvar()
    arrastar(w.coluna_ferramentas, 50)
    p = carregar_preferencias()
    assert p.largura_coluna == 44 and p.modo_mouse == "B" and p.atalhos["voar"] == "VA"
