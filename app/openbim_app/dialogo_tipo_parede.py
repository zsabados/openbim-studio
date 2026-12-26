# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de parede (F2-S04-C8b; camadas F2-S04b-E): 1 passo. Camadas na tela: fora -> dentro (IFC ao contrario)."""
import math

import ifcopenshell.util.element as E
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from openbim_app import esquadrias, paredes, unidades
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

_ESP_MIN, _ESP_MAX = 0.01, 2.0


class PreviaCorte(QWidget):
    """Corte proporcional: esquerda = face externa; estrutura escura, acabamento claro."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.partes = []  # [(espessura m, funcao)] de fora para dentro
        self.setMinimumHeight(56)

    def paintEvent(self, ev):
        total = math.fsum(e for e, _ in self.partes if e > 0)
        if not total:
            return
        p, x = QPainter(self), 0.0
        for i, (e, fn) in enumerate(self.partes):
            if e > 0:
                r = QRectF(x, 0, e / total * (self.width() - 1), self.height() - 1)
                p.setBrush(QColor("#9fb3c8" if fn == "estrutura" else "#dde5ec"))
                p.setPen(QColor("#6b7785"))
                p.drawRect(r)
                p.drawText(r, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, str(i + 1))
                x += r.width()


class DialogoTipoParede(QDialog):
    """tipo = GlobalId de IfcWallType (editar) ou None (novo). Nunca levanta; `valido` False trava o OK."""

    def __init__(self, sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None):
        super().__init__(parent)
        unidade = unidade or ("m", 1.0, 2)
        self._s, self._h, self._u, self._tipo = sessao, historico, unidade, tipo
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Tipo de parede"), t))
        self._conf = confirmar or self._caixa
        self.resumo = self.guid_tipo = None
        self.setWindowTitle(self.tr("Editar tipo de parede") if tipo is not None else self.tr("Novo tipo de parede"))
        self.edt_nome, self.edt_espessura, self.cmb_material = QLineEdit(self), QLineEdit(self), QComboBox(self)
        self.cmb_material.setEditable(True)
        self.lbl_erro, self.lbl_alcance = QLabel(self), QLabel(self)
        self.lbl_erro.setStyleSheet(f"color:{TOKENS['danger']}")
        self.lbl_alcance.setStyleSheet(f"border:1px dashed {TOKENS['text-muted']};border-radius:5px;padding:6px")
        self.lbl_alcance.setWordWrap(True)
        self.lbl_alcance.hide()
        self.btn_ok, self.btn_novo = QPushButton(self.tr("Salvar tipo"), self), QPushButton(self.tr("Salvar como novo"), self)
        self.btn_cancelar = QPushButton(self.tr("Cancelar"), self)
        self.btn_ok.setDefault(True)
        self.btn_novo.setVisible(tipo is not None)
        simbolo = unidade[0]
        self._linhas, self._materiais, self._sel_idx = [], [], 0  # _linhas vazio = tipo simples (1 camada)
        self.simples, self.camadas = QWidget(self), QWidget(self)
        ls = QVBoxLayout(self.simples)
        for x in (QLabel(self.tr("Espessura (%1)").replace("%1", simbolo)), self.edt_espessura, QLabel(self.tr("Material")),
                  self.cmb_material):
            ls.addWidget(x)
        self._lay_camadas = QVBoxLayout(self.camadas)
        titulo = QHBoxLayout()
        for txt, peso, larg in (("#", 0, 18), (self.tr("Material"), 1, 0), (self.tr("Função"), 0, 120),
                                (self.tr("Espessura (%1)").replace("%1", simbolo), 0, 110)):
            lb = QLabel(txt)
            if larg:
                lb.setFixedWidth(larg)
            titulo.addWidget(lb, peso)
        self._lay_camadas.addWidget(QLabel(self.tr("Camadas (de fora para dentro)")))
        self._lay_camadas.addLayout(titulo)
        for lay_ in (ls, self._lay_camadas):
            lay_.setContentsMargins(0, 0, 0, 0)
        self.camadas.hide()
        self.btn_add, self.btn_subir = QPushButton(self.tr("+ Camada"), self), QPushButton(self.tr("Subir"), self)
        self.btn_descer, self.btn_rem = QPushButton(self.tr("Descer"), self), QPushButton(self.tr("Tirar"), self)
        self.lbl_total, self.previa = QLabel(self), PreviaCorte(self)
        hb = QHBoxLayout()
        for b in (self.btn_add, self.btn_subir, self.btn_descer, self.btn_rem):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # o foco fica na linha escolhida
            b.setAutoDefault(False)
            hb.addWidget(b)
            b.setVisible(b is self.btn_add)
        hb.addStretch(1)
        hb.addWidget(self.lbl_total)
        faces = QHBoxLayout()
        faces.addWidget(QLabel(self.tr("Face externa"), self))
        faces.addStretch(1)
        faces.addWidget(QLabel(self.tr("Face interna"), self))
        rodape = QHBoxLayout()
        rodape.addStretch(1)
        for b in (self.btn_ok, self.btn_novo, self.btn_cancelar):
            rodape.addWidget(b)
        lay = QVBoxLayout(self)
        for x in (self.lbl_alcance, QLabel(self.tr("Nome do tipo"), self), self.edt_nome, self.simples, self.camadas, hb,
                  faces, self.previa, self.lbl_erro, rodape):
            (lay.addWidget if isinstance(x, QWidget) else lay.addLayout)(x)
        self.setMinimumWidth(520)
        self.btn_ok.clicked.connect(self.ok)
        self.btn_novo.clicked.connect(self.salvar_como_novo)
        self.btn_cancelar.clicked.connect(self.reject)
        self.btn_add.clicked.connect(self.adicionar_camada)
        self.btn_rem.clicked.connect(lambda: self.remover_camada(self._sel_idx))
        self.btn_subir.clicked.connect(lambda: self.mover_camada(self._sel_idx, -1))
        self.btn_descer.clicked.connect(lambda: self.mover_camada(self._sel_idx, 1))
        self.edt_espessura.textChanged.connect(self._atualizar_total)
        QApplication.instance().focusChanged.connect(self._foco)
        self._nome_atual = self._orig = self._cs0 = None
        self.valido, self._txt, self._esp, self._nomes = True, None, 0.15, set()
        try:
            with sessao.ler(espera=0.5) as f:
                self._materiais = sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name})
                self.cmb_material.addItems(self._materiais)
                varias = []
                self._nomes = {(t.Name or "").strip() for t in f.by_type("IfcWallType")}
                if tipo is None:
                    self.cmb_material.setCurrentIndex(-1)
                    self.cmb_material.setEditText("")
                else:
                    t = f.by_guid(tipo)
                    if not t.is_a("IfcWallType"):
                        raise paredes.ParedeInvalida(self.tr("Este não é um tipo de parede."))
                    cs = paredes._camadas(f, t)[1]
                    n = sum(o.is_a("IfcWall") for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == t
                            for o in r.RelatedObjects)
                    if n:
                        um = self.tr("Mudar aqui altera a única parede deste tipo no projeto.")
                        varias_txt = self.tr("Mudar aqui altera as {n} paredes deste tipo no projeto.").format(n=n)
                        self.lbl_alcance.setText((um if n == 1 else varias_txt) + " " +
                                                 self.tr("Para não mexer nelas, use Salvar como novo."))
                        self.lbl_alcance.show()
                    self.edt_nome.setText(t.Name or "")
                    self._nome_atual = (t.Name or "").strip()
                    self._nomes.discard(self._nome_atual)
                    if len(cs) > 10:
                        raise paredes.ParedeInvalida(self.tr(
                            "Este tipo tem {n} camadas e a janela mostra no máximo 10: ele não pode ser editado aqui."
                        ).format(n=len(cs)))
                    self._cs0 = cs
                    if len(cs) > 1 or not cs[0][0]:  # sem material: a lista deixa renomear
                        varias = cs[::-1]
                    else:
                        self._esp = paredes._esp(f, t)
                        self.cmb_material.setCurrentText(paredes._camada(t)[1].Material.Name)
            self._txt = unidades.numero(self._esp / unidade[1], simbolo, unidade[2])
            self.edt_espessura.setText(self._txt)
            for i, (mat, esp, fn) in enumerate(varias):
                self._add_camada(mat or "", esp, fn, len(varias) - 1 - i)
            if varias:
                self._marcar(0)
                self._orig = self.camadas_tela()
        except Exception as e:  # noqa: BLE001  (tipo ruim, modelo ocupado: janela travada, sem levantar)
            self.valido = False
            self.lbl_erro.setText(str(e) or self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)
            self.btn_add.setEnabled(False)
            self.btn_novo.setEnabled(False)

    def _marcar(self, i):  # a linha onde Subir, Descer e Tirar agem fica azul
        if not self._linhas:
            return
        self._sel_idx = max(0, min(i, len(self._linhas) - 1))
        for j, x in enumerate(self._linhas):
            x[0].setStyleSheet(f"QWidget#camada{{background:{TOKENS['accent-tint']}}}" if j == self._sel_idx else "")

    def _foco(self, _antes, agora):
        for i, x in enumerate(self._linhas):
            if agora is not None and x[0].isAncestorOf(agora):
                return self._marcar(i)

    def _add_camada(self, material="", espessura=0.02, funcao="acabamento", origem=None):
        if len(self._linhas) >= 10:
            return
        simbolo, mpu, casas = self._u
        linha, mat, fn = QWidget(), QComboBox(), QComboBox()
        linha.setObjectName("camada")
        linha.setProperty("origem", origem)  # indice da camada no IFC; None = nova
        linha.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        mat.setEditable(True)
        mat.addItems(self._materiais)
        mat.setCurrentText(material)
        for rot, val in ((self.tr("acabamento"), "acabamento"), (self.tr("estrutura"), "estrutura")):
            fn.addItem(rot, val)
        fn.setCurrentIndex(fn.findData(funcao))
        # uma casa a mais (reboco de 1,5 cm em metros); texto intacto = valor exato
        edt = QLineEdit(unidades.numero(espessura / mpu, simbolo, None if casas is None else casas + 1))
        edt.setProperty("original", (edt.text(), float(espessura)))
        num = QLabel()
        num.setFixedWidth(18)
        fn.setFixedWidth(120)
        edt.setFixedWidth(110)
        hb = QHBoxLayout(linha)
        hb.setContentsMargins(0, 2, 0, 2)
        for w, peso in ((num, 0), (mat, 1), (fn, 0), (edt, 0)):
            hb.addWidget(w, peso)
        self._linhas.append((linha, mat, edt, fn, num))
        self._lay_camadas.addWidget(linha)
        for w in (mat.currentTextChanged, edt.textChanged, fn.currentIndexChanged):
            w.connect(self._atualizar_total)
        self.simples.hide()
        for w in (self.camadas, self.btn_subir, self.btn_descer, self.btn_rem):
            w.show()
        self._marcar(len(self._linhas) - 1)
        self._atualizar_total()

    def adicionar_camada(self):
        if not self._linhas:  # o tipo simples vira a primeira linha
            try:
                esp = self._espessura()
            except ValueError:
                return self._erro(self.edt_espessura, self.tr("Espessura inválida."))
            fn, origem = ("estrutura", None) if self._cs0 is None else (self._cs0[0][2], 0)
            self._add_camada(self.cmb_material.currentText().strip(), esp, fn, origem)
        self._add_camada()
        self._linhas[self._sel_idx][1].setFocus()

    def remover_camada(self, i):
        if len(self._linhas) <= 1 or not 0 <= i < len(self._linhas):
            return
        linha = self._linhas.pop(i)[0]
        self._lay_camadas.removeWidget(linha)
        linha.hide()
        linha.deleteLater()
        self._marcar(i)
        self._linhas[self._sel_idx][1].setFocus()
        self._atualizar_total()

    def mover_camada(self, i, delta):
        j = i + delta
        if not (0 <= i < len(self._linhas) and 0 <= j < len(self._linhas)):
            return
        base = self._lay_camadas.indexOf(self._linhas[0][0])
        self._linhas.insert(j, self._linhas.pop(i))
        linha = self._linhas[j][0]
        self._lay_camadas.removeWidget(linha)
        self._lay_camadas.insertWidget(base + j, linha)
        self._marcar(j)
        linha.show()
        self._linhas[j][1].setFocus()
        self._atualizar_total()

    def camadas_tela(self):
        """[(material, espessura_m, funcao)] de fora para dentro."""
        simbolo, mpu, _ = self._u
        saida = []
        for _, mat, edt, fn, _num in self._linhas:
            txt, esp = edt.property("original")
            if edt.text() != txt:
                esp = unidades.ler_comprimento(edt.text(), simbolo) * mpu
            saida.append((mat.currentText().strip(), float(esp), fn.currentData()))
        return saida

    def _atualizar_total(self):
        simbolo, mpu, casas = self._u
        for i, x in enumerate(self._linhas):
            x[4].setText(str(i + 1))
        try:
            if self._linhas:
                partes = [(e, fn) for _, e, fn in self.camadas_tela()]
            else:
                partes = [(self._espessura(), "estrutura")]
            v = unidades.formatar(math.fsum(e for e, _ in partes) / mpu, simbolo, None if casas is None else casas + 1)
        except (ValueError, TypeError):  # texto pela metade
            partes, v = [], "—"
        self.previa.partes = partes
        self.previa.update()
        self.lbl_total.setText(self.tr("Espessura total: {v}").format(v=v))

    def _espessura(self):
        if self.edt_espessura.text() == self._txt:
            return self._esp  # texto igual ao exibido: mantem o valor exato do arquivo
        return unidades.ler_comprimento(self.edt_espessura.text(), self._u[0]) * self._u[1]

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(QMessageBox.Icon.Question, self.tr("Tipo de parede"),
                         self.tr("Estas paredes não editam a forma e ficam com a espessura antiga "
                                 "(passam ao tipo '<nome> (espessura antiga)'):") + "\n\n" + self.tr("Continuar?"), parent=self)
        cx.setDetailedText(nomes)  # lista longa rola no detalhe: os botoes ficam na tela
        sim = cx.addButton(self.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(self.tr("Desistir"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.clickedButton() is sim

    def _erro(self, campo, txt):
        for c in (self.edt_nome, self.edt_espessura):
            c.setProperty("invalido", False)
            c.setStyleSheet("")
        if campo is not None:
            campo.setProperty("invalido", True)
            campo.setStyleSheet(f"background: {TOKENS['danger-bg']}; border: 1px solid {TOKENS['danger']};")
        self.lbl_erro.setText(txt)
        return False

    def salvar_como_novo(self):
        return self.ok(novo=True)

    def ok(self, _=False, novo=False):
        tipo = None if novo else self._tipo
        nome, mat = self.edt_nome.text().strip(), self.cmb_material.currentText().strip()
        if not nome or len(nome) > 255:
            return self._erro(self.edt_nome, self.tr("Dê um nome ao tipo (até 255 letras)."))
        if novo and nome == self._nome_atual:
            return self._erro(self.edt_nome, self.tr("Dê um nome novo para salvar como novo."))
        if nome in self._nomes:
            return self._erro(self.edt_nome, self.tr("Já existe um tipo com este nome."))
        origem = None
        if self._linhas:
            try:
                tela = self.camadas_tela()
            except ValueError:
                return self._erro(None, self.tr("Espessura de camada inválida."))
            novas = None  # camadas intactas: so o nome muda, e o que veio de fora nao e validado
            if tela != self._orig:
                if not all(m for m, _, _ in tela):
                    return self._erro(None, self.tr("Escolha ou digite um material em todas as camadas."))
                if not all(0.001 <= e <= _ESP_MAX for _, e, _ in tela):
                    return self._erro(None, self.tr("Cada camada deve ficar entre 1 mm e 2 m."))
                if not _ESP_MIN <= math.fsum(e for _, e, _ in tela) <= _ESP_MAX:
                    return self._erro(None, self.tr("A espessura total deve ficar entre 1 cm e 2 m."))
                novas = tela[::-1]  # IFC: de dentro para fora
                origem = [x[0].property("origem") for x in self._linhas][::-1]
            criar = lambda: paredes.criar_tipo_camadas(self._s, self._h, nome, novas)  # noqa: E731
            editar = lambda **kw: paredes.editar_tipo_camadas(  # noqa: E731
                self._s, self._h, self._tipo, nome=nome, camadas=novas, origem=origem, **kw)
        else:
            try:
                esp = self._espessura()
            except ValueError:
                return self._erro(self.edt_espessura, self.tr("Espessura inválida."))
            if self.edt_espessura.text() != self._txt and not _ESP_MIN <= esp <= _ESP_MAX:
                return self._erro(self.edt_espessura, self.tr("A espessura deve ficar entre 1 cm e 2 m."))
            if not mat:
                return self._erro(None, self.tr("Escolha ou digite um material."))
            criar = lambda: paredes.criar_tipo(self._s, self._h, nome, esp, mat)  # noqa: E731
            editar = lambda **kw: paredes.editar_tipo(self._s, self._h, self._tipo, nome, esp, mat, **kw)  # noqa: E731
            novas = None
            if self._cs0 and (self.edt_espessura.text() != self._txt or mat != (self._cs0[0][0] or "").strip()):
                novas, origem = [(mat, esp, self._cs0[0][2])], [0]
        if novo:  # copia o original inteiro (psets, classificacao, atributos das camadas)
            criar = lambda: paredes.salvar_tipo_como(self._s, self._h, self._tipo, nome, novas, origem)  # noqa: E731
        self._erro(None, "")
        try:
            if tipo is None:
                self.guid_tipo = criar()
            else:
                self.guid_tipo = self._tipo
                try:
                    self.resumo = editar()
                except paredes.TipoComTravadas as e:
                    if not self._conf(self._lista(e.lista)):
                        return False
                    self.resumo = editar(continuar_travadas=True)
        except (ModeloOcupado, paredes.ParedeInvalida, esquadrias.EsquadriaInvalida) as e:
            self._avisar(str(e))
            return False
        self.accept()
        return True

    def _lista(self, guids):
        with self._s.ler(espera=0.5) as f:
            return [(f.by_guid(g).Name or "", getattr(E.get_container(f.by_guid(g)), "Name", None) or "") for g in guids]
