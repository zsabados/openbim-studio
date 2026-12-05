# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N7 (ORACULO T2): marcador ` [Oculto]` sempre visivel em nomes longos na arvore do painel Modelo.

Decisao do PO:
- Na arvore do painel Modelo, peca oculta mostra o marcador ` [Oculto]` (em vez de ` (oculto)`).
- `ModeloArvore.data(index, Qt.ItemDataRole.DisplayRole)` devolve o texto completo terminando em ` [Oculto]`.
- O corte por largura da coluna e feito no delegate da `arvore_view` (`QStyledItemDelegate`, em
  `initStyleOption(option, index)`): quando o nome for longo demais para `option.rect.width()`,
  corta-se apenas o nome base com reticencias (`...`) e o marcador ` [Oculto]` permanece sempre
  inteiro no final (ex.: `Basic Wall:Composta - 27 cm:14611... [Oculto]`).
- Com largura grande, nada e cortado; peca visivel nao recebe marcador nem reticencias indevidas.

Mutantes:
- marcador cortado junto com o nome;
- reticencias ausentes ao cortar nome longo;
- marcador presente em peca visivel.
"""
import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import PainelModelo
from openbim_app.visibilidade import Visibilidade

NOME_LONGO = "Basic Wall:Composta - 27 cm:14611920384756-Parede-Externa-Pavimento-Superior"
NOME_CURTO = "Porta 1"
MARCADOR = " [Oculto]"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _raiz():
    elem_longo = No("elemento", NOME_LONGO, "w1", "IfcWall", 1)
    elem_curto = No("elemento", NOME_CURTO, "d1", "IfcDoor", 1)
    cat_w = No("categoria", "IfcWall", None, "IfcWall", 1, (elem_longo,))
    cat_d = No("categoria", "IfcDoor", None, "IfcDoor", 1, (elem_curto,))
    pav = No("pavimento", "Terreo", None, None, 2, (cat_w, cat_d))
    return No("projeto", "Casa", None, None, 2, (pav,))


@pytest.fixture
def painel_vis(qapp):
    p = PainelModelo()
    p.definir_arvore(_raiz())
    vis = Visibilidade({"w1": "IfcWall", "d1": "IfcDoor"}, com_desenho={"w1", "d1"})
    vis.ocultar_elementos(["w1"])
    m = p.modelo_arvore()
    m.definir_visibilidade(vis)
    p.arvore_view.expandAll()
    yield p, m, vis
    p.close()


def _texto_pintado(painel: PainelModelo, guid: str, largura: int) -> str:
    m = painel.modelo_arvore()
    idx = m.indices_para_guids([guid])[0]
    opt = QStyleOptionViewItem()
    opt.initFrom(painel.arvore_view)
    opt.rect = QRect(0, 0, largura, 24)
    opt.font = painel.arvore_view.font()
    opt.fontMetrics = QFontMetrics(opt.font)
    delegate = painel.arvore_view.itemDelegateForIndex(idx)
    delegate.initStyleOption(opt, idx)
    return opt.text


def test_peca_oculta_termina_com_marcador_no_modelo_e_delegate(painel_vis):
    painel, modelo, _ = painel_vis
    idx = modelo.indices_para_guids(["w1"])[0]
    texto_modelo = modelo.data(idx, Qt.ItemDataRole.DisplayRole)
    assert texto_modelo == f"{NOME_LONGO}{MARCADOR}"
    texto_del = _texto_pintado(painel, "w1", 2000)
    assert texto_del.endswith(MARCADOR)


def test_largura_estreita_corta_nome_com_reticencias_e_preserva_marcador(painel_vis):
    painel, _, _ = painel_vis
    texto = _texto_pintado(painel, "w1", 150)
    assert texto.endswith(MARCADOR)
    parte_nome = texto[: -len(MARCADOR)]
    assert "..." in parte_nome or "\u2026" in parte_nome
    assert len(parte_nome) < len(NOME_LONGO)


def test_largura_grande_nao_corta_nome_nem_marcador(painel_vis):
    painel, _, _ = painel_vis
    texto = _texto_pintado(painel, "w1", 2000)
    assert texto == f"{NOME_LONGO}{MARCADOR}"
    assert "..." not in texto and "\u2026" not in texto


def test_peca_visivel_nao_tem_marcador_nem_reticencias_indevidas(painel_vis):
    painel, modelo, _ = painel_vis
    idx = modelo.indices_para_guids(["d1"])[0]
    assert modelo.data(idx, Qt.ItemDataRole.DisplayRole) == NOME_CURTO
    texto_largo = _texto_pintado(painel, "d1", 2000)
    assert texto_largo == NOME_CURTO
    assert "[Oculto]" not in texto_largo and "..." not in texto_largo and "\u2026" not in texto_largo
