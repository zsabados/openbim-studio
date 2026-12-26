# SPDX-License-Identifier: AGPL-3.0-or-later
"""Componentes v4 (Prancha 15 B) para prévia 2D e diálogos da família Tipos."""
from __future__ import annotations

import math
import weakref

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from openbim_app.tema import FONTE_MONO, FONTE_TEXTO, TOKENS, cabecalho_dialogo, icone_cor, qss_dialogo_v4


def fonte_mono(px: int = 12) -> QFont:
    f = QFont(FONTE_MONO)
    f.setPixelSize(px)
    return f


def _lay(cls, parent=None, m=(0, 0, 0, 0), sp=0):
    l = cls(parent)
    l.setContentsMargins(*m)
    l.setSpacing(sp)
    return l


def _frame(obj: str, parent=None, cls=None, m=(0, 0, 0, 0), sp=0):
    fr = QFrame(parent)
    fr.setObjectName(obj)
    return (fr, _lay(cls, fr, m, sp)) if cls else fr


def _lbl(txt: str, obj: str | None = None, parent=None, align=None) -> QLabel:
    lb = QLabel(txt, parent)
    if obj:
        lb.setObjectName(obj)
    if align is not None:
        lb.setAlignment(align)
    return lb


def _btn(txt: str, obj: str | None, parent=None, no_focus: bool = False) -> QPushButton:
    b = QPushButton(txt, parent)
    if obj:
        b.setObjectName(obj)
    if no_focus:
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setAutoDefault(False)
    return b


def _pen_dash(cor: str, larg: float, pat: list[float]) -> QPen:
    pen = QPen(QColor(cor), larg, Qt.PenStyle.CustomDashLine)
    pen.setDashPattern(pat)
    return pen


def _add(lay, *itens) -> None:
    for x in itens:
        lay.addWidget(x[0], x[1]) if isinstance(x, tuple) else lay.addLayout(x) if hasattr(x, "addWidget") else lay.addWidget(x)


def desenhar_hachura_diagonal(p: QPainter, rect_ou_path: QRectF | QPainterPath, passo: float = 6.0, fundo: str = "#EFEFEF", traco: str = "#595959") -> None:
    """Hachura diagonal a 45° recortada por IntersectClip ao retângulo ou path."""
    p.save()
    if isinstance(rect_ou_path, QPainterPath):
        p.setClipPath(rect_ou_path, Qt.ClipOperation.IntersectClip)
        rect = rect_ou_path.boundingRect()
    else:
        rect = QRectF(rect_ou_path)
        p.setClipRect(rect, Qt.ClipOperation.IntersectClip)
    p.fillRect(rect, QColor(fundo))
    p.setPen(QPen(QColor(traco), 1.0))
    h, x = rect.height(), rect.left() - rect.height()
    while x < rect.right() + h:
        p.drawLine(QPointF(x, rect.bottom()), QPointF(x + h, rect.top()))
        x += passo
    p.restore()


def desenhar_pontilhado(p: QPainter, rect: QRectF) -> None:
    """Pontilhado de acabamento recortado por IntersectClip ao retângulo."""
    r = QRectF(rect)
    p.save()
    p.setClipRect(r, Qt.ClipOperation.IntersectClip)
    p.fillRect(r, QColor("#FAFAFA"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#8C8C8C"))
    y, linha = r.top() + 3.0, 0
    while y < r.bottom() - 1.5:
        x = r.left() + (3.0 if linha % 2 == 0 else 6.0)
        while x < r.right() - 1.5:
            p.drawEllipse(QPointF(x, y), 0.75, 0.75)
            x += 6.0
        y, linha = y + 5.0, linha + 1
    p.restore()


def _cota(p: QPainter, x1: float, y1: float, x2: float, y2: float, texto: str, vertical: bool = False) -> None:
    p.setPen(QPen(QColor(TOKENS["cad-navy"]), 1.1))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.setFont(fonte_mono(10))
    if vertical:
        for y in (y1, y2):
            p.drawLine(QPointF(x1 - 4, y), QPointF(x1 + 4, y))
        p.save()
        p.translate(x1 + 13, (y1 + y2) / 2)
        p.rotate(-90)
        p.drawText(QRectF(-40, -8, 80, 16), Qt.AlignmentFlag.AlignCenter, texto)
        p.restore()
    else:
        for x in (x1, x2):
            p.drawLine(QPointF(x, y1 - 4), QPointF(x, y1 + 4))
        p.drawText(QRectF(min(x1, x2) - 10, y1 - 17, abs(x2 - x1) + 20, 14), Qt.AlignmentFlag.AlignCenter, texto)


class PreviaCorte2D(QWidget):
    """Corte 2D proporcional: orientacao='horizontal' (parede) ou 'vertical' (piso/forro)."""

    def __init__(self, orientacao: str = "horizontal", parent=None):
        super().__init__(parent)
        self.orientacao, self.partes, self._total_txt = orientacao, [], ""
        self.setFixedSize(236, 178)

    def definir(self, camadas) -> None:
        self.partes = [(float(c[1] if len(c) == 3 else c[0]), str(c[-1] or "")) for c in camadas]
        self.update()

    def definir_total(self, txt: str) -> None:
        self._total_txt = txt
        self.update()

    def paintEvent(self, _ev) -> None:
        validas = [(float(e), fn) for e, fn in self.partes if e > 0]
        total = math.fsum(e for e, _ in validas)
        if not validas or total <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        horiz = self.orientacao == "horizontal"
        x0, w_tot, y0, h_tot = (24.0, 188.0, 38.0, 108.0) if horiz else (22.0, 158.0, 22.0, 134.0)
        pesos = [max(e, total * (0.08 if horiz else 0.12)) for e, _ in validas]
        tot_p, pos, mono_sm, cx1, cx2 = math.fsum(pesos), x0 if horiz else y0, fonte_mono(10), None, None
        for idx, ((_e, fn), wp) in enumerate(zip(validas, pesos)):
            span = wp / tot_p * (w_tot if horiz else h_tot)
            r = QRectF(pos, y0, span, h_tot) if horiz else QRectF(x0, pos, w_tot, span)
            eh_est = (fn or "").lower() == "estrutura"
            if eh_est:
                desenhar_hachura_diagonal(p, r)
                cx1, cx2 = (pos if cx1 is None else cx1), pos + span
            else:
                desenhar_pontilhado(p, r)
            p.setPen(QPen(QColor(TOKENS["text-primary"]), 1.1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setFont(mono_sm)
            if eh_est:
                p.fillRect(QRectF(r.center().x() - 7, r.center().y() - 7, 14, 14), QColor(255, 255, 255, 215))
            p.setPen(QColor(TOKENS["text-primary"]))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(idx + 1))
            pos += span
        if horiz:
            if self._total_txt:
                _cota(p, x0, 19.0, x0 + w_tot, 19.0, self._total_txt)
            if cx1 is not None:
                p.setPen(_pen_dash(TOKENS["text-primary"], 1.1, [3, 2.5]))
                for x in (cx1, cx2):
                    p.drawLine(QPointF(x, y0 - 7), QPointF(x, y0 + h_tot + 14))
                p.setPen(QPen(QColor(TOKENS["text-primary"]), 1.0))
                p.drawLine(QPointF(cx1, y0 + h_tot + 11), QPointF(cx2, y0 + h_tot + 11))
                f_n = QFont(FONTE_TEXTO)
                f_n.setPixelSize(9)
                f_n.setWeight(QFont.Weight.DemiBold)
                p.setFont(f_n)
                p.drawText(QRectF(cx1, y0 + h_tot + 13, cx2 - cx1, 14), Qt.AlignmentFlag.AlignCenter, "Núcleo")
            ax = x0 + w_tot / 2.0
            p.setPen(_pen_dash(TOKENS["accent-solid"], 1.6, [4, 2.5]))
            p.drawLine(QPointF(ax, y0 - 11), QPointF(ax, y0 + h_tot + 9))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TOKENS["accent-solid"]))
            p.drawEllipse(QPointF(ax, y0 - 11), 2.5, 2.5)
        elif self._total_txt:
            _cota(p, x0 + w_tot + 18.0, y0, x0 + w_tot + 18.0, y0 + h_tot, self._total_txt, vertical=True)
        p.end()


class CartaoPrevia2D(QFrame):
    """Cartão 260 px com título, cota, corte 2D e legenda."""

    def __init__(self, orientacao: str, legenda: list, titulo: str = "Corte 2D proporcional", previa: QWidget | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("cut_card")
        self.setFixedWidth(260)
        vl, hd = _lay(QVBoxLayout, self, (12, 12, 12, 12), 8), QHBoxLayout()
        self.lbl_total = _lbl("", "cut_badge", self)
        hd.addWidget(_lbl(titulo, "cut_title", self))
        hd.addStretch(1)
        hd.addWidget(self.lbl_total)
        self.previa = previa or PreviaCorte2D(orientacao, self)
        leg, ll = _frame("cut_legend", self, QVBoxLayout, (0, 8, 0, 0), 3)
        for item in legenda:
            if isinstance(item, tuple):
                hb = QHBoxLayout()
                hb.addWidget(_lbl(item[0], parent=leg))
                hb.addStretch(1)
                hb.addWidget(_lbl(item[1], parent=leg, align=Qt.AlignmentFlag.AlignRight))
                ll.addLayout(hb)
            else:
                (lb := _lbl(item, parent=leg)).setTextFormat(Qt.TextFormat.RichText)
                ll.addWidget(lb)
        _add(vl, hd)
        vl.addWidget(self.previa, 0, Qt.AlignmentFlag.AlignCenter)
        vl.addWidget(leg)

    def atualizar(self, camadas, total_txt: str) -> None:
        self.previa.definir(camadas)
        self.previa.definir_total(total_txt)
        self.lbl_total.setText(total_txt)


def qss_tipos_v4(t: dict[str, str] = TOKENS) -> str:
    return qss_dialogo_v4(t) + (
        f"#badge_n {{ background: {t['bg-field']}; border: 1px solid {t['border-divider']}; border-radius: 4px; padding: 1px 6px; font-family: '{FONTE_MONO}'; font-size: 10.5px; font-weight: 500; color: {t['text-secondary']}; }}\n"
        f"#btn_cancelar, #btn_novo {{ height: 30px; min-height: 30px; max-height: 30px; padding: 0 12px; border-radius: 6px; background: {t['bg-canvas']}; border: 1px solid {t['border-control']}; color: {t['text-primary']}; font-size: 12.5px; font-weight: 500; }}\n"
        f"#btn_cancelar:hover, #btn_novo:hover {{ background: {t['bg-hover']}; border-color: {t['border-hover']}; }}\n"
        f"#btn_novo:disabled {{ background: {t['bg-field']}; border-color: {t['border-frame']}; color: {t['text-disabled']}; }}\n"
        f"#modal_foot QLabel#lbl_resumo {{ font-family: '{FONTE_MONO}'; font-size: 11.5px; color: {t['text-secondary']}; background: transparent; border: none; }}\n"
        f"#cut_card, #layers_box {{ background: {t['bg-canvas']}; border: 1px solid {t['border-frame']}; border-radius: 6px; }}\n"
        f"#cut_card QLabel, #cut_title, #layers_hd QLabel, #lbl_form, #lbl_total_mono, #camada QLabel {{ background: transparent; border: none; }}\n"
        f"#cut_title, #layers_hd QLabel {{ font-size: 11px; font-weight: 600; color: {t['text-secondary']}; }}\n"
        f"#cut_badge, #lbl_total_mono {{ font-family: '{FONTE_MONO}'; font-weight: 600; }}\n"
        f"#cut_badge {{ font-size: 11px; color: {t['text-secondary']}; }}\n"
        f"#cut_legend {{ border-top: 1px solid {t['border-divider']}; padding-top: 8px; }}\n"
        f"#cut_legend QLabel {{ font-size: 11px; color: {t['text-secondary']}; }}\n"
        f"#layers_hd {{ background: {t['bg-subtle']}; border-bottom: 1px solid {t['border-frame']}; border-top-left-radius: 5px; border-top-right-radius: 5px; }}\n"
        f"#camada {{ background: {t['bg-canvas']}; border-bottom: 1px solid {t['border-divider']}; }}\n"
        f"#camada[core='true'] {{ background: {t['bg-subtle']}; }}\n"
        f"#camada[last='true'] {{ border-bottom: none; border-bottom-left-radius: 5px; border-bottom-right-radius: 5px; }}\n"
        f"#camada QLabel {{ font-family: '{FONTE_MONO}'; font-size: 11.5px; color: {t['text-muted']}; }}\n"
        f"#modal_body #layers_box QLineEdit {{ height: 25px; min-height: 25px; max-height: 25px; border-radius: 4px; padding: 0 6px; font-size: 12px; }}\n"
        f"#modal_body #layers_box QPushButton#btn_ordem, #modal_body #layers_box QPushButton#btn_ordem_del {{ width: 22px; min-width: 22px; max-width: 22px; height: 22px; min-height: 22px; max-height: 22px; padding: 0; border-radius: 4px; background: {t['bg-canvas']}; border: 1px solid {t['border-control']}; color: {t['text-primary']}; font-size: 11px; font-weight: 600; }}\n"
        f"#modal_body #layers_box QPushButton#btn_ordem:hover {{ background: {t['bg-hover']}; border-color: {t['border-hover']}; }}\n"
        f"#modal_body #layers_box QPushButton#btn_ordem_del:hover {{ background: {t['danger-bg']}; border-color: {t['danger']}; color: {t['danger']}; }}\n"
        f"#modal_body #layers_box QPushButton#btn_ordem:disabled, #modal_body #layers_box QPushButton#btn_ordem_del:disabled {{ background: {t['bg-canvas']}; border-color: {t['border-divider']}; color: {t['text-disabled']}; }}\n"
        f"#modal_body QComboBox QLineEdit, #modal_body QComboBox QLineEdit:focus {{ border: none; background: transparent; padding: 0; border-radius: 0; }}\n"
        f"#lbl_form {{ color: {t['text-secondary']}; font-size: 12px; font-weight: 500; }}\n"
        f"#lbl_total_mono {{ font-size: 12px; color: {t['text-primary']}; }}\n"
        f"#lbl_erro {{ color: {t['danger']}; font-size: 12px; font-weight: 500; }}\n"
    )


def ligar_fraco(sig, ref, fn) -> None:
    sig.connect(lambda *_: (o := ref()) and fn(o))


def montar_base_tipo(dlg, titulo: str, cod_icone: str, *, com_novo: bool = False):
    dlg.setStyleSheet(qss_tipos_v4())
    raiz, ref = _lay(QVBoxLayout, dlg), weakref.ref(dlg)
    cab = cabecalho_dialogo(dlg, titulo, cod_icone, lambda: (d := ref()) and d.reject())
    (corpo := QWidget(dlg)).setObjectName("modal_body")
    bl = _lay(QHBoxLayout, corpo, (18, 16, 18, 16), 18)
    foot, fl = _frame("modal_foot", dlg, QHBoxLayout, (18, 10, 18, 10), 8)
    lbl_resumo, btn_cancelar = _lbl("", "lbl_resumo", foot), _btn(dlg.tr("Cancelar"), "btn_cancelar", foot)
    btn_novo = _btn(dlg.tr("Salvar como novo"), "btn_novo", foot) if com_novo else None
    (btn_ok := _btn(dlg.tr("Salvar tipo"), "btn_ok", foot)).setDefault(True)
    fl.addWidget(lbl_resumo, 0, Qt.AlignmentFlag.AlignVCenter)
    fl.addStretch(1)
    _add(fl, *(w for w in (btn_cancelar, btn_novo, btn_ok) if w is not None))
    _add(raiz, cab, (corpo, 1), foot)
    return cab, corpo, bl, lbl_resumo, btn_cancelar, btn_novo, btn_ok


def definir_cabecalho_tipo(cab: QWidget, titulo: str, badge: str | None = None) -> None:
    if lbl := cab.findChild(QLabel, "titulo_janela"):
        lbl.setText(titulo)
    if badge and (pil := cab.findChild(QFrame, "pilula_titulo")) and pil.layout():
        pil.layout().addWidget(_lbl(badge, "badge_n", pil))


def pref_row_v4(titulo: str, desc: str, ctrl: QWidget, sem_borda: bool = False) -> QFrame:
    fr, hl = _frame("pref_row", cls=QHBoxLayout, m=(0, 8, 0, 8), sp=12)
    if sem_borda:
        fr.setStyleSheet("#pref_row { border-bottom: none; }")
    vl = _lay(QVBoxLayout, sp=2)
    for txt, obj in ((titulo, "pref_titulo"), (desc, "pref_desc")):
        vl.addWidget(_lbl(txt, obj, fr))
    hl.addLayout(vl, 1)
    hl.addWidget(ctrl, 0, Qt.AlignmentFlag.AlignVCenter)
    return fr


def montar_editor_camadas(dlg, corpo: QWidget, simbolo: str, simples: QWidget | None = None, alcance: QLabel | None = None) -> QVBoxLayout:
    """Coluna direita compartilhada: alcance opcional, nome, simples opcional, tabela de camadas, barra e erro."""
    ed_col, r_nome = _lay(QVBoxLayout, sp=10), _lay(QHBoxLayout, sp=10)
    if alcance is not None:
        ed_col.addWidget(alcance)
    (edt_nome := QLineEdit(corpo)).setFixedHeight(28)
    dlg.edt_nome = edt_nome
    _add(r_nome, _lbl(dlg.tr("Nome do tipo"), "lbl_form", corpo), (edt_nome, 1))
    box, vl = _frame("layers_box", corpo, QVBoxLayout)
    hd, hl = _frame("layers_hd", box, QHBoxLayout, (10, 0, 10, 0), 8)
    hd.setFixedHeight(30)
    for txt, w, al in (("#", 22, Qt.AlignmentFlag.AlignLeft), (box.tr("Função"), 112, Qt.AlignmentFlag.AlignLeft),
                       (box.tr("Material"), 0, Qt.AlignmentFlag.AlignLeft), (box.tr("Esp. (%1)").replace("%1", simbolo), 74, Qt.AlignmentFlag.AlignRight),
                       (box.tr("Ordem"), 78, Qt.AlignmentFlag.AlignRight)):
        lb = _lbl(txt, parent=hd, align=al | Qt.AlignmentFlag.AlignVCenter)
        (lb.setFixedWidth(w), hl.addWidget(lb)) if w else hl.addWidget(lb, 1)
    dlg._lay_camadas = _lay(QVBoxLayout)
    _add(vl, hd, dlg._lay_camadas)
    dlg.camadas = box
    dlg.btn_add, dlg.lbl_total = _btn(dlg.tr("+ Adicionar camada"), None, corpo, no_focus=True), _lbl("", "lbl_total_mono", corpo)
    (bar := QHBoxLayout()).addWidget(dlg.btn_add)
    bar.addStretch(1)
    bar.addWidget(dlg.lbl_total)
    (err := QWidget(corpo)).setObjectName("err_row")
    el, ico = _lay(QHBoxLayout, err, sp=6), QLabel(err)
    ico.setPixmap(icone_cor("warn", 14, TOKENS["danger"]).pixmap(QSize(14, 14), 2.0))
    (lbl_erro := _lbl("", "lbl_erro", err)).setWordWrap(True)
    dlg.lbl_erro = lbl_erro
    _add(el, ico, (lbl_erro, 1))
    err.hide()
    dlg._err_row = err
    _add(ed_col, r_nome, *(w for w in (simples, box, bar, err) if w is not None))
    ed_col.addStretch(1)
    for attr, rot in (("btn_subir", "Subir"), ("btn_descer", "Descer"), ("btn_rem", "Tirar")):
        (b := _btn(dlg.tr(rot), None, dlg, no_focus=True)).hide()
        setattr(dlg, attr, b)
    return ed_col


def nova_linha_camada(box: QFrame, dlg, materiais: list[str], material: str, esp_txt: str, funcao: str) -> tuple:
    row, rl = _frame("camada", box, QHBoxLayout, (10, 0, 10, 0), 8)
    row.setFixedHeight(38)
    num, fn, mat, edt, acts_w = QLabel(row), QComboBox(row), QComboBox(row), QLineEdit(esp_txt, row), QWidget(row)
    num.setFixedWidth(22)
    fn.setFixedSize(112, 25)
    for rot, val in ((box.tr("Acabamento"), "acabamento"), (box.tr("Estrutura"), "estrutura")):
        fn.addItem(rot, val)
    fn.setCurrentIndex(max(0, fn.findData(funcao)))
    mat.setEditable(True)
    mat.setFixedHeight(25)
    mat.addItems(materiais)
    mat.setCurrentText(material)
    edt.setFont(fonte_mono(12))
    edt.setAlignment(Qt.AlignmentFlag.AlignRight)
    edt.setFixedSize(74, 25)
    acts_w.setFixedWidth(78)
    (al := _lay(QHBoxLayout, acts_w, sp=3)).addStretch(1)
    r_dlg, r_row, botoes = weakref.ref(dlg), weakref.ref(row), []
    for simb, obj, d in (("↑", "btn_ordem", -1), ("↓", "btn_ordem", 1), ("×", "btn_ordem_del", None)):
        (b := _btn(simb, obj, acts_w, no_focus=True)).clicked.connect(lambda _=False, wd=r_dlg, wr=r_row, dt=d: acao_camada(wd(), wr(), dt))
        al.addWidget(b)
        botoes.append(b)
    _add(rl, num, fn, (mat, 1), edt, acts_w)
    for sig in (mat.currentTextChanged, edt.textChanged, fn.currentIndexChanged):
        ligar_fraco(sig, r_dlg, lambda s: s._atualizar_total())
    return (row, mat, edt, fn, num, *botoes)


def acao_camada(dlg, row, delta) -> None:
    if dlg is not None and row is not None:
        idx = next((k for k, x in enumerate(dlg._linhas) if x[0] is row), -1)
        if idx >= 0:
            dlg.remover_camada(idx) if delta is None else dlg.mover_camada(idx, delta)


def sincronizar_camadas(linhas: list[tuple]) -> None:
    n = len(linhas)
    for i, (row, _mat, _edt, fn, num, b_up, b_dn, b_del) in enumerate(linhas):
        num.setText(str(i + 1))
        b_up.setEnabled(i > 0)
        b_dn.setEnabled(i < n - 1)
        b_del.setEnabled(n > 1)
        core, last = ("true" if fn.currentData() == "estrutura" else "false"), ("true" if i == n - 1 else "false")
        if row.property("core") != core or row.property("last") != last:
            row.setProperty("core", core)
            row.setProperty("last", last)
            row.style().unpolish(row)
            row.style().polish(row)
