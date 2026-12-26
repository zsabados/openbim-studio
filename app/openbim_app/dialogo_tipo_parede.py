# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de parede (F2-S04-C8b; camadas F2-S04b-E; v4 Prancha 15 B): 1 passo. Tela: fora -> dentro."""
import math
import weakref

import ifcopenshell.util.element as E
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QLineEdit, QMessageBox, QVBoxLayout, QWidget

from openbim_app import esquadrias, paredes, unidades
from openbim_app.previa_tipo import (
    CartaoPrevia2D, definir_cabecalho_tipo, fonte_mono, ligar_fraco, montar_base_tipo, montar_editor_camadas,
    nova_linha_camada, pref_row_v4, sincronizar_camadas,
)
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

_ESP_MIN, _ESP_MAX = 0.01, 2.0


class DialogoTipoParede(QDialog):
    """tipo = GlobalId de IfcWallType (editar) ou None (novo). Nunca levanta; `valido` False trava o OK."""

    def __init__(self, sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None):
        super().__init__(parent)
        unidade = unidade or ("m", 1.0, 2)
        self._s, self._h, self._u, self._tipo = sessao, historico, unidade, tipo
        self._avisar_cb, self._conf_cb = avisar, confirmar
        self.resumo = self.guid_tipo = None
        titulo_base = self.tr("Editar tipo de parede") if tipo is not None else self.tr("Novo tipo de parede")
        self.setWindowTitle(titulo_base)
        cab, corpo, bl, self.lbl_resumo, self.btn_cancelar, self.btn_novo, self.btn_ok = montar_base_tipo(
            self, titulo_base, "wa", com_novo=True,
        )
        self.btn_novo.setVisible(tipo is not None)
        self.cartao_previa = CartaoPrevia2D(
            "horizontal",
            [(self.tr("Face externa"), self.tr("Face interna")),
             self.tr("Linha azul tracejada: <b>Eixo da parede</b>"),
             self.tr("Colchete tracejado: <b>Núcleo estrutural</b>")],
            parent=corpo,
        )
        self.previa = self.cartao_previa.previa
        bl.addWidget(self.cartao_previa, 0, Qt.AlignmentFlag.AlignTop)

        self.lbl_alcance = QLabel(corpo)
        self.lbl_alcance.setStyleSheet(
            f"border:1px dashed {TOKENS['border-control']};background:{TOKENS['bg-subtle']};"
            f"color:{TOKENS['text-muted']};border-radius:6px;padding:6px 10px;font-size:11.5px;"
        )
        self.lbl_alcance.setWordWrap(True)
        self.lbl_alcance.hide()

        simbolo = unidade[0]
        self._linhas, self._materiais, self._sel_idx = [], [], 0
        self.edt_espessura, self.cmb_material = QLineEdit(corpo), QComboBox(corpo)
        self.edt_espessura.setFont(fonte_mono(12))
        self.edt_espessura.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.edt_espessura.setFixedSize(92, 28)
        self.cmb_material.setEditable(True)
        self.cmb_material.setFixedSize(180, 28)
        self.simples = QWidget(corpo)
        ls = QVBoxLayout(self.simples)
        ls.setContentsMargins(0, 0, 0, 0)
        ls.setSpacing(0)
        ls.addWidget(pref_row_v4(self.tr("Espessura (%1)").replace("%1", simbolo), self.tr("Espessura total da parede simples"), self.edt_espessura))
        ls.addWidget(pref_row_v4(self.tr("Material"), self.tr("Material da camada única"), self.cmb_material, sem_borda=True))

        bl.addLayout(montar_editor_camadas(self, corpo, simbolo, self.simples, self.lbl_alcance), 1)
        self.camadas.hide()

        ref = weakref.ref(self)
        ligar_fraco(self.btn_ok.clicked, ref, lambda s: s.ok())
        ligar_fraco(self.btn_novo.clicked, ref, lambda s: s.salvar_como_novo())
        ligar_fraco(self.btn_cancelar.clicked, ref, lambda s: s.reject())
        ligar_fraco(self.btn_add.clicked, ref, lambda s: s.adicionar_camada())
        ligar_fraco(self.btn_rem.clicked, ref, lambda s: s.remover_camada(s._sel_idx))
        ligar_fraco(self.btn_subir.clicked, ref, lambda s: s.mover_camada(s._sel_idx, -1))
        ligar_fraco(self.btn_descer.clicked, ref, lambda s: s.mover_camada(s._sel_idx, 1))
        ligar_fraco(self.edt_espessura.textChanged, ref, lambda s: s._atualizar_total())
        QApplication.instance().focusChanged.connect(lambda a, b, r=ref: (s := r()) and s._foco(a, b))

        self._nome_atual = self._orig = self._cs0 = None
        self.valido, self._txt, self._esp, self._nomes = True, None, 0.15, set()
        self.resize(860, 470)
        try:
            badge = None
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
                    n = sum(o.is_a("IfcWall") for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == t for o in r.RelatedObjects)
                    if n:
                        um = self.tr("Mudar aqui altera a única parede deste tipo no projeto.")
                        varias_txt = self.tr("Mudar aqui altera as {n} paredes deste tipo no projeto.").format(n=n)
                        self.lbl_alcance.setText((um if n == 1 else varias_txt) + " " + self.tr("Para não mexer nelas, use Salvar como novo."))
                        self.lbl_alcance.show()
                        badge = self.tr("{n} parede").format(n=n) if n == 1 else self.tr("{n} paredes").format(n=n)
                    self.edt_nome.setText(t.Name or "")
                    self._nome_atual = (t.Name or "").strip()
                    self._nomes.discard(self._nome_atual)
                    if t.Name or badge:
                        definir_cabecalho_tipo(cab, f"{self.tr('Tipo de parede')} · {t.Name}" if t.Name else titulo_base, badge)
                    if len(cs) > 10:
                        raise paredes.ParedeInvalida(self.tr(
                            "Este tipo tem {n} camadas e a janela mostra no máximo 10: ele não pode ser editado aqui."
                        ).format(n=len(cs)))
                    self._cs0 = cs
                    if len(cs) > 1 or not cs[0][0]:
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
        except Exception as e:  # noqa: BLE001
            self.valido = False
            self._erro(None, str(e) or self.tr("Não foi possível abrir este tipo."))
            for b in (self.btn_ok, self.btn_add, self.btn_novo):
                b.setEnabled(False)

    def _marcar(self, i):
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
        esp_txt = unidades.numero(espessura / mpu, simbolo, None if casas is None else casas + 1)
        tupla = nova_linha_camada(self.camadas, self, self._materiais, material, esp_txt, funcao)
        linha, edt = tupla[0], tupla[2]
        linha.setProperty("origem", origem)
        edt.setProperty("original", (edt.text(), float(espessura)))
        self._linhas.append(tupla)
        self._lay_camadas.addWidget(linha)
        self.simples.hide()
        self.camadas.show()
        self._marcar(len(self._linhas) - 1)
        self._atualizar_total()

    def adicionar_camada(self):
        if not self._linhas:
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
        for _, mat, edt, fn, *_ in self._linhas:
            txt, esp = edt.property("original")
            if edt.text() != txt:
                esp = unidades.ler_comprimento(edt.text(), simbolo) * mpu
            saida.append((mat.currentText().strip(), float(esp), fn.currentData()))
        return saida

    def _atualizar_total(self):
        simbolo, mpu, casas = self._u
        if self._linhas:
            sincronizar_camadas(self._linhas)
        try:
            partes = [(e, fn) for _, e, fn in self.camadas_tela()] if self._linhas else [(self._espessura(), "estrutura")]
            v = unidades.formatar(math.fsum(e for e, _ in partes) / mpu, simbolo, None if casas is None else casas + 1)
        except (ValueError, TypeError):
            partes, v = [], "—"
        self.cartao_previa.atualizar(partes, v)
        self.lbl_total.setText(self.tr("Espessura total: {v}").format(v=v))
        n = len(self._linhas) or 1
        self.lbl_resumo.setText((self.tr("{n} camada · {v}") if n == 1 else self.tr("{n} camadas · {v}")).format(n=n, v=v))

    def _espessura(self):
        if self.edt_espessura.text() == self._txt:
            return self._esp
        return unidades.ler_comprimento(self.edt_espessura.text(), self._u[0]) * self._u[1]

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(
            QMessageBox.Icon.Question, self.tr("Tipo de parede"),
            self.tr("Estas paredes não editam a forma e ficam com a espessura antiga "
                    "(passam ao tipo '<nome> (espessura antiga)'):") + "\n\n" + self.tr("Continuar?"),
            parent=self,
        )
        cx.setDetailedText(nomes)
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
            campo.setStyleSheet(f"background:{TOKENS['danger-bg']};border:1px solid {TOKENS['danger']};")
        self.lbl_erro.setText(txt)
        self._err_row.setVisible(bool(txt))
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
            novas = None
            if tela != self._orig:
                if not all(m for m, _, _ in tela):
                    return self._erro(None, self.tr("Escolha ou digite um material em todas as camadas."))
                if not all(0.001 <= e <= _ESP_MAX for _, e, _ in tela):
                    return self._erro(None, self.tr("Cada camada deve ficar entre 1 mm e 2 m."))
                if not _ESP_MIN <= math.fsum(e for _, e, _ in tela) <= _ESP_MAX:
                    return self._erro(None, self.tr("A espessura total deve ficar entre 1 cm e 2 m."))
                novas = tela[::-1]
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
        if novo:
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
                    ok_trav = self._conf_cb(self._lista(e.lista)) if self._conf_cb else self._caixa(self._lista(e.lista))
                    if not ok_trav:
                        return False
                    self.resumo = editar(continuar_travadas=True)
        except (ModeloOcupado, paredes.ParedeInvalida, esquadrias.EsquadriaInvalida) as e:
            self._avisar_cb(str(e)) if self._avisar_cb else QMessageBox.warning(self, self.tr("Tipo de parede"), str(e))
            return False
        self.accept()
        return True

    def _lista(self, guids):
        with self._s.ler(espera=0.5) as f:
            return [(f.by_guid(g).Name or "", getattr(E.get_container(f.by_guid(g)), "Name", None) or "") for g in guids]
