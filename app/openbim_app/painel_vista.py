# SPDX-License-Identifier: AGPL-3.0-or-later
"""Campos da vista no painel Ajustes, sem peça selecionada (F2-S13-V04): nome, escala e, no corte, profundidade.
Na planta, altura do corte e fundo (V09).
Na vista 3D salva (V11): nome e o botão de regravar o ângulo."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from openbim_app import registro, unidades, vistas_ifc, vistas_painel
from openbim_app.painel_campos import PainelCampos
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import FONTE_MONO, FONTE_TEXTO, TOKENS, faixa_secao


def _ler_faixa(f, gid):
    from openbim_app.planta2d import leve  # tardio: a janela abre sem planta2d
    return leve.ler_faixa(f, gid)


_ESCALAS = ("1:20", "1:25", "1:50", "1:75", "1:100", "1:200", "1:500")
QSS_BTN_SEC = (
    f"QPushButton#btn_sec_v4 {{ background: {TOKENS['bg-canvas']}; border: 1px solid {TOKENS['border-control']};"
    " border-radius: 6px; min-height: 28px; max-height: 28px; padding: 0 10px; font-size: 11.5px; font-weight: 500; color: #1A1A1A; }\n"
    f"QPushButton#btn_sec_v4:hover {{ background: {TOKENS['bg-field']}; }}\n"
    f"QPushButton#btn_sec_v4:disabled {{ color: {TOKENS['text-disabled']}; border-color: {TOKENS['border-divider']}; }}\n"
)
QSS_AJUSTE_LINHAS = (
    f"PainelVista, PainelNivel, QFrame#linha_prop {{ background: {TOKENS['bg-canvas']}; }}\n"
    "QFrame#linha_prop { border: none; }\n"
    f"QLabel#rot_prop {{ color: {TOKENS['text-secondary']}; font-size: 12px; background: transparent; border: none; }}\n"
    f"QLabel#uni_prop {{ color: #8C8C8C; font-family: '{FONTE_MONO}'; font-size: 11px; background: transparent; border: none; }}\n"
    "QLabel#val_ro { color: #1A1A1A; font-size: 12px; padding-right: 4px; background: transparent; border: none; }\n"
    "QLineEdit { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0 5px;"
    " min-height: 22px; max-height: 22px; color: #1A1A1A; font-size: 12px; }\n"
    f"QLineEdit:hover {{ background: {TOKENS['bg-field']}; border: 1px solid {TOKENS['border-control']}; }}\n"
    f"QLineEdit:focus {{ background: {TOKENS['bg-canvas']}; border: 1px solid {TOKENS['accent-solid']}; }}\n"
    "QLineEdit:disabled { color: #8C8C8C; }\n" + QSS_BTN_SEC
)


def _fonte_mono(px: int = 12) -> QFont:
    f = QFont(FONTE_MONO)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.Medium)
    return f


def linha_ajuste(pai, texto: str, campo: QWidget, unidade: QLabel | None = None, dir_larg: int = 130) -> tuple[QFrame, QLabel]:
    """Cria linha v4 de 2 colunas com rótulo fixo de 88 px e coluna direita alinhada."""
    row = QFrame(pai)
    row.setObjectName("linha_prop")
    row.setMinimumHeight(28)
    hl = QHBoxLayout(row)
    hl.setContentsMargins(12, 2, 12, 2)
    hl.setSpacing(6)
    rotulo = QLabel(texto, row)
    rotulo.setObjectName("rot_prop")
    rotulo.setFixedWidth(88)
    rotulo.setBuddy(campo)
    campo.setAccessibleName(texto)
    hl.addWidget(rotulo, 0)
    dir_box = QWidget(row)
    dl = QHBoxLayout(dir_box)
    dl.setContentsMargins(0, 0, 0, 0)
    dl.setSpacing(3)
    dl.addWidget(campo, 1)
    if unidade is not None:
        unidade.setObjectName("uni_prop")
        unidade.setFixedWidth(14)
        unidade.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        dl.addWidget(unidade)
    hl.addWidget(dir_box, 1)
    return row, rotulo


class PainelVista(QWidget):
    editou = Signal(object)  # o Resumo do passo gravado
    atualizar_3d = Signal(str)  # gid: quem sabe o ângulo atual é a janela

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gid, self._ctx, self._base, self._ocupado = None, None, {}, False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(QSS_AJUSTE_LINHAS)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(faixa_secao(self.tr("Vista"), self))
        self.edt_nome, self.lbl_pavimento = QLineEdit(self), QLabel(self)
        self.lbl_pavimento.setObjectName("val_ro")
        self.lbl_pavimento.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.cmb_escala = PainelCampos._combo(self)
        self.cmb_escala.setFixedHeight(24)
        self.edt_profundidade, self.lbl_unidade = QLineEdit(self), QLabel(self)
        self.edt_corte, self.edt_fundo = QLineEdit(self), QLineEdit(self)
        for ed in (self.edt_profundidade, self.edt_corte):
            ed.setFont(_fonte_mono())
        self.edt_fundo.setPlaceholderText(self.tr("sem limite"))
        pal = self.edt_fundo.palette()
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8C8C8C"))
        self.edt_fundo.setPalette(pal)
        self.edt_fundo.textChanged.connect(self._estilo_fundo)
        self._estilo_fundo("")
        self._unidades_faixa = QLabel(self), QLabel(self)
        self._r_nome, _ = linha_ajuste(self, self.tr("Nome"), self.edt_nome)
        self._r_pav, self._l_pav = linha_ajuste(self, self.tr("Pavimento"), self.lbl_pavimento)
        self._r_escala, self._l_escala = linha_ajuste(self, self.tr("Escala"), self.cmb_escala)
        self._r_prof, self._l_prof = linha_ajuste(self, self.tr("Profundidade"), self.edt_profundidade, self.lbl_unidade)
        self._r_corte, self._l_corte = linha_ajuste(self, self.tr("Altura do corte"), self.edt_corte, self._unidades_faixa[0])
        self._r_fundo, self._l_fundo = linha_ajuste(self, self.tr("Fundo"), self.edt_fundo, self._unidades_faixa[1])
        for row in (self._r_nome, self._r_pav, self._r_escala, self._r_prof, self._r_corte, self._r_fundo):
            v.addWidget(row)
        self._wrap_btn_3d = QWidget(self)
        wb = QVBoxLayout(self._wrap_btn_3d)
        wb.setContentsMargins(12, 10, 12, 4)
        self.btn_atualizar_3d = QPushButton(self.tr("Atualizar com o ângulo atual"), self._wrap_btn_3d)
        self.btn_atualizar_3d.setObjectName("btn_sec_v4")
        self.btn_atualizar_3d.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_atualizar_3d.clicked.connect(lambda: self.atualizar_3d.emit(self.gid))
        wb.addWidget(self.btn_atualizar_3d)
        v.addWidget(self._wrap_btn_3d)

        self.lbl_nota, self.lbl_erro = QLabel(self), QLabel(self)
        for rotulo, cor in ((self.lbl_nota, "text-muted"), (self.lbl_erro, "danger")):
            rotulo.setWordWrap(True)
            rotulo.setStyleSheet(f"color: {TOKENS[cor]}; font-size: 11px; padding: 6px 12px 2px 12px;")
            v.addWidget(rotulo)
        self.campos = {"nome": self.edt_nome, "profundidade": self.edt_profundidade,
                       "corte": self.edt_corte, "fundo": self.edt_fundo}
        for nome, ed in self.campos.items():
            al_h = Qt.AlignmentFlag.AlignLeft if nome == "nome" else Qt.AlignmentFlag.AlignRight
            ed.setAlignment(al_h | Qt.AlignmentFlag.AlignVCenter)
            ed.installEventFilter(self)
            ed.editingFinished.connect(lambda n=nome: self._gravar(n))
        self.cmb_escala.activated.connect(self._escolher_escala)
        self.hide()

    def _estilo_fundo(self, txt: str) -> None:
        f = _fonte_mono() if txt else QFont(FONTE_TEXTO)
        if not txt:
            f.setPixelSize(11)
            f.setItalic(True)
        self.edt_fundo.setFont(f)

    def mostrar(self, gid, sessao, historico, editavel, unidade=None, na_3d=False):
        """(nome, tipo) da vista, ou None se ela não existe. ModeloOcupado sobe para quem chamou."""
        if gid != self.gid:  # o que estava digitado é da vista anterior
            self.gravar_pendente()
        pendentes = {n: e.text() for n, e in self.campos.items() if gid == self.gid and e.text() != self._base.get(n, "")}
        with sessao.ler(espera=0) as f:
            try:
                vista = vistas_ifc.ler_vista(f, gid)
            except KeyError:
                return None
            contido = f.by_guid(gid).ContainedInStructure
            pavimento = contido[0].RelatingStructure.Name if contido else None
            try:
                quadro = vistas_ifc.ler_quadro(f, gid) if vista["tipo"] == "CORTE" else None
            except ValueError:  # corte sem volume (IFC de fora)
                quadro = None
            try:
                faixa = _ler_faixa(f, gid) if vista["tipo"] == "PLANTA" else None
            except Exception:  # CutHeight estragado (IFC de fora): sem campos
                faixa = None
        novo = gid != self.gid
        self.gid, self._ctx = gid, (sessao, historico, editavel, unidade)
        antes, self._ocupado = self._ocupado, True  # esconder campo com foco dispara editingFinished
        if novo:
            self.lbl_erro.hide()
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        planta = vista["tipo"] in ("PLANTA", "FORRO")
        textos = {"nome": vistas_painel._nome(vista),
                  "profundidade": unidades.numero(quadro.profundidade / mpu, simbolo, casas) if quadro else ""}
        for nome, valor in zip(("corte", "fundo"), faixa or (None, None)):
            textos[nome] = "" if valor is None else unidades.numero(valor / mpu, simbolo, casas)
        for nome, ed in self.campos.items():
            self._base[nome] = textos[nome]
            ed.setText(pendentes.get(nome, textos[nome]))
            if nome == "nome":
                ed.setCursorPosition(0)
            ed.setEnabled(editavel)
        self.edt_profundidade.setReadOnly(bool(quadro) and not quadro.vertical)
        self._r_prof.setVisible(quadro is not None)
        for w in (self._l_prof, self.edt_profundidade, self.lbl_unidade):
            w.setVisible(quadro is not None)
        self._r_corte.setVisible(faixa is not None)
        self._r_fundo.setVisible(faixa is not None)
        for w in (self._l_corte, self.edt_corte, self._l_fundo, self.edt_fundo, *self._unidades_faixa):
            w.setVisible(faixa is not None)
        for w in self._unidades_faixa:
            w.setText(simbolo)
        self._r_pav.setVisible(planta and pavimento is not None)
        for w in (self._l_pav, self.lbl_pavimento):
            w.setVisible(planta and pavimento is not None)
        self.lbl_pavimento.setText(pavimento or "")
        self.lbl_unidade.setText(simbolo)
        c, escala = self.cmb_escala, vista["escala"]
        c.clear()
        c.addItems(_ESCALAS if escala in (None, *_ESCALAS) else (escala, *_ESCALAS))
        c.setCurrentIndex(c.findText(escala) if escala else -1)
        self._base["escala"] = c.currentText()
        c.setEnabled(editavel)
        tres_d = vista["tipo"] == "3D"
        self._r_escala.setVisible(not tres_d)
        for w in (self._l_escala, c):
            w.setVisible(not tres_d)
        sem_lugar = tres_d and vista["origem"] is None  # só IFC de fora
        self._wrap_btn_3d.setVisible(tres_d)
        self.btn_atualizar_3d.setVisible(tres_d)
        self.btn_atualizar_3d.setEnabled(editavel and na_3d and not sem_lugar)
        nota = "" if quadro is None or quadro.vertical else self.tr("Corte de outro programa: só dá para ver.")
        self.lbl_nota.setText(self.tr("Vista sem posição, de outro programa: não dá para abrir.") if sem_lugar else nota)
        self.lbl_nota.setVisible(bool(self.lbl_nota.text()))
        self.show()
        self._ocupado = antes
        return textos["nome"], vista["tipo"]

    def limpar(self) -> None:
        self.gravar_pendente()
        self.descartar()

    def descartar(self) -> None:
        """Esquece a vista sem gravar."""
        antes, self._ocupado = self._ocupado, True
        self.gid, self._ctx = None, None
        self.lbl_erro.hide()
        self.hide()
        self._ocupado = antes

    def gravar_pendente(self, reverter=True) -> bool:
        """False se o motor recusou. Sem `reverter`, o texto recusado fica no campo, com a frase do erro."""
        ok = all([self._gravar(n) for n in self.campos])
        if reverter:
            self.reverter()
        return ok

    def reverter(self) -> None:
        for nome, ed in self.campos.items():
            if ed.text() != self._base.get(nome, ""):
                ed.setText(self._base.get(nome, ""))
                if nome == "nome":
                    ed.setCursorPosition(0)

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and ev.key() == Qt.Key.Key_Escape:
            base = self._base.get(next(n for n, e in self.campos.items() if e is obj), "")
            if obj.text() != base or not self.lbl_erro.isHidden():
                if ev.type() == QEvent.Type.KeyPress:
                    obj.setText(base)
                    if obj is self.edt_nome:
                        obj.setCursorPosition(0)
                    self.lbl_erro.hide()
                ev.accept()  # o Esc é do campo, não do atalho da janela
                return True
        return super().eventFilter(obj, ev)

    def _erro(self, texto) -> bool:
        self.lbl_erro.setText(texto)
        self.lbl_erro.show()
        return False

    def _gravar(self, nome) -> bool:
        ed = self.campos[nome]
        if self._ocupado or self._ctx is None or ed.isReadOnly() or not ed.isEnabledTo(self) or ed.text() == self._base.get(nome, ""):
            return True
        if nome == "nome":
            return self._gravar_nome(ed.text().strip())
        simbolo, mpu, casas = self._ctx[3] or ("m", 1.0, 2)
        if nome == "fundo" and not ed.text().strip():
            if not self._base[nome]:
                ed.clear()
                self.lbl_erro.hide()
                return True
            return self._gravar_faixa(nome, None)
        try:
            valor = unidades.ler_comprimento(ed.text(), simbolo)
        except ValueError:
            return self._erro(self.tr("Digite um número, por exemplo {0}.").format(unidades.numero(4 / mpu, simbolo, casas)))
        if unidades.numero(valor, simbolo, casas) == self._base[nome]:  # "4" é o "4,00" que já está
            ed.setText(self._base[nome])
            self.lbl_erro.hide()
            return True
        if nome != "profundidade":
            return self._gravar_faixa(nome, valor * mpu)
        if not 0 < valor * mpu < float("inf"):
            return self._erro(self.tr("A profundidade precisa ser maior que zero."))
        gid = self.gid
        return self._passo("profundidade", "Mudar profundidade do corte",
                           lambda f: vistas_ifc.mudar_profundidade(f, gid, valor * mpu))

    def _gravar_faixa(self, nome, valor) -> bool:
        gid = self.gid

        def passo(f):
            corte, fundo = _ler_faixa(f, gid)
            corte, fundo = (valor, fundo) if nome == "corte" else (corte, valor)
            if not 0 < corte < float("inf") or (fundo is not None and not float("-inf") < fundo < corte):
                raise _Faixa
            if nome == "corte" and fundo is None:  # nao apaga BottomHeight ilegivel, de fora
                vistas_ifc._gravar_props(f, f.by_guid(gid), "OBIM_View", {"CutHeight": ("IfcReal", corte)})
            else:
                vistas_ifc.mudar_faixa(f, gid, corte, fundo)
        return self._passo(nome, "Mudar faixa da vista", passo)

    def _gravar_nome(self, novo) -> bool:
        if novo == self._base["nome"]:
            self.edt_nome.setText(novo)
            return True
        if not novo:
            return self._erro(self.tr("Dê um nome à vista."))

        gid = self.gid

        def passo(f):
            if any(v["gid"] != gid and vistas_painel._nome(v).strip().casefold() == novo.casefold()
                   for v in vistas_ifc.listar_vistas(f)):
                raise _Repetido
            vistas_ifc.renomear_vista(f, gid, novo)
        return self._passo("nome", "Renomear vista", passo)

    def _escolher_escala(self, indice) -> None:
        escala = self.cmb_escala.itemText(indice)  # antes de gravar o pendente, que recarrega a lista
        if self._ocupado or self._ctx is None or escala == self._base["escala"]:
            return
        gid = self.gid
        if not (self.gravar_pendente(reverter=False)
                and self._passo("escala", "Mudar escala da vista", lambda f: vistas_ifc.mudar_escala(f, gid, escala))):
            self.cmb_escala.setCurrentIndex(self.cmb_escala.findText(self._base["escala"]))

    def _passo(self, campo, rotulo, mudar) -> bool:
        """Um passo de desfazer. O campo recusado fica como está, com a frase do erro."""
        sessao, historico, *_ = self._ctx
        try:
            with sessao.escrever(espera=0.2) as esc, historico.transacao(esc, rotulo=rotulo) as t:
                mudar(t.ifc)
        except ModeloOcupado:
            return self._erro(self.tr("Modelo ocupado, tente de novo."))
        except _Faixa:
            return self._erro(self.tr("O corte precisa ser maior que zero e ficar acima do fundo."))
        except _Repetido:
            return self._erro(self.tr("Já existe uma vista com este nome."))
        except Exception as exc:
            registro.log.warning("Falha ao mudar a vista: %s", exc)
            return self._erro(self.tr("Não foi possível alterar esta vista."))
        self.lbl_erro.hide()
        # o gravado vira a base antes do aviso, que relê o painel
        self._base[campo] = self.cmb_escala.currentText() if campo == "escala" else self.campos[campo].text()
        self.editou.emit(t.resumo)
        return True


class _Repetido(ValueError):
    pass


class _Faixa(ValueError):
    pass
