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
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import DelegateArvore, PainelModelo
from openbim_app.visibilidade import Visibilidade

NOME_LONGO = "Basic Wall:Composta - 27 cm:14611920384756-Parede-Externa-Pavimento-Superior"
NOME_CURTO = "Porta 1"
NOME_CURTO_OCULTO = "Peca 1"
MARCADOR = " [Oculto]"
MARCADOR_TROCA = " [OcultX]"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _raiz():
    elem_longo = No("elemento", NOME_LONGO, "w1", "IfcWall", 1)
    elem_curto_oculto = No("elemento", NOME_CURTO_OCULTO, "w2", "IfcWall", 1)
    elem_curto = No("elemento", NOME_CURTO, "d1", "IfcDoor", 1)
    cat_w = No("categoria", "IfcWall", None, "IfcWall", 2, (elem_longo, elem_curto_oculto))
    cat_d = No("categoria", "IfcDoor", None, "IfcDoor", 1, (elem_curto,))
    pav = No("pavimento", "Terreo", None, None, 3, (cat_w, cat_d))
    return No("projeto", "Casa", None, None, 3, (pav,))


@pytest.fixture
def painel_vis(qapp):
    p = PainelModelo()
    p.definir_arvore(_raiz())
    vis = Visibilidade({"w1": "IfcWall", "w2": "IfcWall", "d1": "IfcDoor"}, com_desenho={"w1", "w2", "d1"})
    vis.ocultar_elementos(["w1", "w2"])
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


class _DelegateEspiao(DelegateArvore):
    """Espiao que registra o QStyleOptionViewItem real recebido na pintura sem alterar o comportamento."""

    def __init__(self, parent=None, marcador_substituto: str | None = None):
        super().__init__(parent)
        self.marcador_substituto = marcador_substituto
        self.opcoes_por_guid: dict[str, QStyleOptionViewItem] = {}

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        no = index.internalPointer()
        if no is not None and getattr(no, "guid", None):
            self.opcoes_por_guid[no.guid] = QStyleOptionViewItem(option)
        if self.marcador_substituto and option.text.endswith(MARCADOR):
            option.text = option.text[: -len(MARCADOR)] + self.marcador_substituto


def _renderizar_linha(painel: PainelModelo, guid: str, largura_painel: int, marcador_substituto: str | None = None):
    """Renderiza a arvore offscreen com DelegateArvore real e devolve (opt, largura_util, visual_rect, imagem)."""
    view = painel.arvore_view
    delegate_anterior = view.itemDelegate()
    espiao = _DelegateEspiao(view, marcador_substituto=marcador_substituto)
    view.setItemDelegate(espiao)
    try:
        painel.resize(largura_painel, 400)
        painel.show()
        QApplication.processEvents()
        idx = painel.modelo_arvore().indices_para_guids([guid])[0]
        vrect = view.visualRect(idx)
        assert vrect.isValid() and vrect.width() > 0
        imagem = view.viewport().grab(vrect).toImage()
        opt = espiao.opcoes_por_guid[guid]
        estilo = view.style()
        rect_texto = estilo.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, view)
        margem_h = estilo.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, opt, view) + 1
        largura_util = max(0, rect_texto.width() - 2 * margem_h)
        return opt, largura_util, vrect, imagem
    finally:
        view.setItemDelegate(delegate_anterior)


@pytest.mark.parametrize(
    ("largura_painel", "faixa"),
    [
        (190, "estreita_minima"),
        (220, "estreita"),
        (260, "estreita_media"),
        (340, "media"),
        (700, "larga"),
    ],
)
def test_renderizacao_real_larguras_estreita_media_larga_preserva_marcador(painel_vis, largura_painel, faixa):
    painel, _, _ = painel_vis
    opt, largura_util, vrect, img_oculto = _renderizar_linha(painel, "w1", largura_painel)

    assert vrect.x() > 0, f"esperava indentacao > 0 para no filho ({faixa})"
    assert opt.features & QStyleOptionViewItem.ViewItemFeature.HasDecoration, "esperava icone na linha"
    assert opt.text.endswith(MARCADOR), f"marcador ausente no texto do delegate ({faixa}): {opt.text!r}"

    largura_texto = opt.fontMetrics.horizontalAdvance(opt.text)
    assert largura_texto <= largura_util, (
        f"texto do delegate ({largura_texto}px) excede area util do texto ({largura_util}px) "
        f"em {faixa} ({largura_painel}px): {opt.text!r}"
    )

    _, _, _, img_trocado = _renderizar_linha(painel, "w1", largura_painel, marcador_substituto=MARCADOR_TROCA)
    assert img_oculto != img_trocado, (
        f"imagem da linha nao mudou ao trocar {MARCADOR!r} por {MARCADOR_TROCA!r} em {faixa} "
        f"({largura_painel}px): Qt cortou o marcador na pintura real ({opt.text!r})"
    )

    if faixa == "larga":
        assert opt.text == f"{NOME_LONGO}{MARCADOR}"
    else:
        parte_nome = opt.text[: -len(MARCADOR)]
        assert "..." in parte_nome or "\u2026" in parte_nome


def test_renderizacao_real_nome_curto_nao_e_cortado(painel_vis):
    painel, _, _ = painel_vis
    for largura in (260, 700):
        opt_vis, largura_util_vis, _, _ = _renderizar_linha(painel, "d1", largura)
        assert opt_vis.text == NOME_CURTO
        assert opt_vis.fontMetrics.horizontalAdvance(opt_vis.text) <= largura_util_vis

        opt_oc, largura_util_oc, _, img_oc = _renderizar_linha(painel, "w2", largura)
        assert opt_oc.text == f"{NOME_CURTO_OCULTO}{MARCADOR}"
        assert opt_oc.fontMetrics.horizontalAdvance(opt_oc.text) <= largura_util_oc
        _, _, _, img_tr = _renderizar_linha(painel, "w2", largura, marcador_substituto=MARCADOR_TROCA)
        assert img_oc != img_tr


def test_redimensionar_coluna_recalcula_texto_e_preserva_marcador(painel_vis):
    painel, _, _ = painel_vis
    opt_largo, _, _, _ = _renderizar_linha(painel, "w1", 700)
    assert opt_largo.text == f"{NOME_LONGO}{MARCADOR}"

    opt_estreito, largura_util, _, img_oc = _renderizar_linha(painel, "w1", 260)
    assert opt_estreito.text.endswith(MARCADOR)
    assert len(opt_estreito.text) < len(opt_largo.text)
    assert opt_estreito.fontMetrics.horizontalAdvance(opt_estreito.text) <= largura_util
    _, _, _, img_tr = _renderizar_linha(painel, "w1", 260, marcador_substituto=MARCADOR_TROCA)
    assert img_oc != img_tr

    opt_restaurado, _, _, _ = _renderizar_linha(painel, "w1", 700)
    assert opt_restaurado.text == f"{NOME_LONGO}{MARCADOR}"


def test_largura_minima_documenta_limite_e_nao_corta_marcador(painel_vis):
    """Documenta o limite minimo (~185px de painel, onde '... [Oculto]' + icone + margens cabe)."""
    painel, _, _ = painel_vis
    opt, largura_util, _, img_oc = _renderizar_linha(painel, "w1", 185)
    assert opt.text.endswith(MARCADOR)
    parte_nome = opt.text[: -len(MARCADOR)]
    assert "..." in parte_nome or "\u2026" in parte_nome
    assert opt.fontMetrics.horizontalAdvance(opt.text) <= largura_util
    _, _, _, img_tr = _renderizar_linha(painel, "w1", 185, marcador_substituto=MARCADOR_TROCA)
    assert img_oc != img_tr
