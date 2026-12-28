# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de parede (F2-S04-C8b; camadas F2-S04b-E; v4 Prancha 15 B): 1 passo. Tela: fora -> dentro."""
import math
import weakref

import ifcopenshell.util.element as E
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QLineEdit, QMessageBox

from openbim_app import esquadrias, paredes, unidades
from openbim_app.previa_tipo import (
    CartaoPrevia2D, LARGURA_EDICAO, definir_cabecalho_tipo, ligar_fraco, ligar_previa_retratil, montar_base_tipo,
    montar_editor_camadas, nova_linha_camada, sincronizar_camadas,
)
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

_ESP_MIN, _ESP_MAX = 0.01, 2.0
_PADRAO = object()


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
        ligar_previa_retratil(self, self.cartao_previa)

        self.lbl_alcance = QLabel(corpo)
        self.lbl_alcance.setStyleSheet(
            f"border:1px dashed {TOKENS['border-control']};background:{TOKENS['bg-subtle']};"
            f"color:{TOKENS['text-muted']};border-radius:6px;padding:6px 10px;font-size:11.5px;"
        )
        self.lbl_alcance.setWordWrap(True)
        self.lbl_alcance.hide()

        simbolo = unidade[0]
        self._linhas, self._materiais, self._sel_idx = [], [], 0
        self._edt_fallback, self._cmb_fallback = QLineEdit(corpo), QComboBox(corpo)
        self._cmb_fallback.setEditable(True)
        self._edt_fallback.hide()
        self._cmb_fallback.hide()

        bl.addLayout(montar_editor_camadas(self, corpo, simbolo, None, self.lbl_alcance), 1)

        ref = weakref.ref(self)
        ligar_fraco(self.btn_ok.clicked, ref, lambda s: s.ok())
        ligar_fraco(self.btn_novo.clicked, ref, lambda s: s.salvar_como_novo())
        ligar_fraco(self.btn_cancelar.clicked, ref, lambda s: s.reject())
        ligar_fraco(self.btn_add.clicked, ref, lambda s: s.adicionar_camada())
        ligar_fraco(self.btn_rem.clicked, ref, lambda s: s.remover_camada(s._sel_idx))
        ligar_fraco(self.btn_subir.clicked, ref, lambda s: s.mover_camada(s._sel_idx, -1))
        ligar_fraco(self.btn_descer.clicked, ref, lambda s: s.mover_camada(s._sel_idx, 1))
        QApplication.instance().focusChanged.connect(lambda a, b, r=ref: (s := r()) and s._foco(a, b))

        self._nome_atual = self._orig = self._cs0 = None
        self.valido, self._nomes = True, set()
        self.resize(LARGURA_EDICAO, 440)
        try:
            badge, camadas_init, casas_init = None, [], unidade[2]
            with sessao.ler(espera=0.5) as f:
                self._materiais = sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name})
                self._nomes = {(t.Name or "").strip() for t in f.by_type("IfcWallType")}
                if tipo is None:
                    camadas_init = [("", 0.15, "estrutura", None)]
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
                        camadas_init = [(mat or "", esp, fn, len(cs) - 1 - i) for i, (mat, esp, fn) in enumerate(cs[::-1])]
                        casas_init = None if unidade[2] is None else unidade[2] + 1
                    else:
                        camadas_init = [(cs[0][0], paredes._esp(f, t), cs[0][2], 0)]
            for mat, esp, fn, origem in camadas_init:
                self._add_camada(mat, esp, fn, origem, casas=casas_init)
            if tipo is None:
                self.cmb_material.setCurrentIndex(-1)
                self.cmb_material.setEditText("")
            else:
                self._orig = self.camadas_tela()
            self._marcar(0)
        except Exception as e:  # noqa: BLE001
            self.valido = False
            self._erro(None, str(e) or self.tr("Não foi possível abrir este tipo."))
            for b in (self.btn_ok, self.btn_add, self.btn_novo):
                b.setEnabled(False)

    @property
    def edt_espessura(self):
        return self._linhas[0][2] if self._linhas else self._edt_fallback

    @property
    def cmb_material(self):
        return self._linhas[0][1] if self._linhas else self._cmb_fallback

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

    def _add_camada(self, material="", espessura=0.02, funcao="acabamento", origem=None, casas=_PADRAO):
        if len(self._linhas) >= 10:
            return
        simbolo, mpu, casas_u = self._u
        if casas is _PADRAO:
            casas = None if casas_u is None else casas_u + 1
        esp_txt = unidades.numero(espessura / mpu, simbolo, casas)
        tupla = nova_linha_camada(self.camadas, self, self._materiais, material, esp_txt, funcao)
        linha, edt = tupla[0], tupla[2]
        linha.setProperty("origem", origem)
        edt.setProperty("original", (edt.text(), float(espessura)))
        self._linhas.append(tupla)
        self._lay_camadas.addWidget(linha)
        self._marcar(len(self._linhas) - 1)
        self._atualizar_total()

    def adicionar_camada(self):
        self._add_camada()
        if self._linhas:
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
            partes = [(e, fn) for _, e, fn in self.camadas_tela()]
            v = f"{unidades.numero(math.fsum(e for e, _ in partes) / mpu, simbolo, None if casas is None else casas + 1)} {simbolo}"
        except (ValueError, TypeError, OverflowError):
            partes, v = [], "—"
        self.cartao_previa.atualizar(partes, v)
        self.lbl_total.setText(self.tr("Espessura total: {v}").format(v=v))
        n = len(self._linhas) or 1
        self.lbl_resumo.setText((self.tr("{n} camada · {v}") if n == 1 else self.tr("{n} camadas · {v}")).format(n=n, v=v))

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
        for c in (self.edt_nome, self._edt_fallback, *(x[2] for x in self._linhas)):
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
        nome = self.edt_nome.text().strip()
        if not nome or len(nome) > 255:
            return self._erro(self.edt_nome, self.tr("Dê um nome ao tipo (até 255 letras)."))
        if novo and nome == self._nome_atual:
            return self._erro(self.edt_nome, self.tr("Dê um nome novo para salvar como novo."))
        if nome in self._nomes:
            return self._erro(self.edt_nome, self.tr("Já existe um tipo com este nome."))
        if not self._linhas:
            return self._erro(None, self.tr("Tipo inválido."))
        simbolo, mpu, _ = self._u
        tela, mudadas = [], []
        for _, mat_cmb, edt, fn, *_ in self._linhas:
            orig_txt, orig_esp = edt.property("original")
            mudou_txt = edt.text() != orig_txt
            try:
                esp = unidades.ler_comprimento(edt.text(), simbolo) * mpu if mudou_txt else float(orig_esp)
                if not math.isfinite(esp):
                    raise ValueError
            except (ValueError, OverflowError):
                return self._erro(edt, self.tr("Espessura inválida.") if len(self._linhas) == 1 else self.tr("Espessura de camada inválida."))
            tela.append((mat_cmb.currentText().strip(), float(esp), fn.currentData()))
            mudadas.append((edt, mudou_txt, esp))
        if len(tela) == 1:
            edt, mudou_txt, esp = mudadas[0]
            if (mudou_txt or self._tipo is None or len(self._cs0 or ()) != 1) and not _ESP_MIN <= esp <= _ESP_MAX:
                return self._erro(edt, self.tr("A espessura deve ficar entre 1 cm e 2 m."))
            if not tela[0][0]:
                return self._erro(None, self.tr("Escolha ou digite um material."))
        elif tela != self._orig:
            if not all(m for m, _, _ in tela):
                return self._erro(None, self.tr("Escolha ou digite um material em todas as camadas."))
            for (edt, _, _), (_, e, _) in zip(mudadas, tela):
                if not 0.001 <= e <= _ESP_MAX:
                    return self._erro(edt, self.tr("Cada camada deve ficar entre 1 mm e 2 m."))
            if not _ESP_MIN <= math.fsum(e for _, e, _ in tela) <= _ESP_MAX:
                return self._erro(None, self.tr("A espessura total deve ficar entre 1 cm e 2 m."))
        novas = None if tela == self._orig else tela[::-1]
        origem = None if novas is None else [x[0].property("origem") for x in self._linhas][::-1]
        simples_1 = len(tela) == 1 and (
            (self._cs0 is None and tela[0][2] == "estrutura")
            or (self._cs0 is not None and len(self._cs0) == 1 and self._cs0[0][0] and tela[0][2] == self._cs0[0][2])
        )
        if not novo and simples_1:
            mat, esp, _ = tela[0]
            criar = lambda: paredes.criar_tipo(self._s, self._h, nome, esp, mat)  # noqa: E731
            editar = lambda **kw: paredes.editar_tipo(self._s, self._h, self._tipo, nome, esp, mat, **kw)  # noqa: E731
        else:
            criar = lambda: paredes.criar_tipo_camadas(self._s, self._h, nome, novas)  # noqa: E731
            editar = lambda **kw: paredes.editar_tipo_camadas(  # noqa: E731
                self._s, self._h, self._tipo, nome=nome, camadas=novas, origem=origem, **kw)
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
