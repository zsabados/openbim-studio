# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de piso/forro com camadas (F2-S05-C13; v4 Prancha 15 B): exibe de cima para baixo, 1 passo."""
import math
import weakref

import ifcopenshell.util.element as E
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from openbim_app import forros, paredes, pisos, unidades
from openbim_app.previa_tipo import (
    CartaoPrevia2D, LARGURA_EDICAO, definir_cabecalho_tipo, ligar_fraco, ligar_previa_retratil, montar_base_tipo,
    montar_editor_camadas, nova_linha_camada, sincronizar_camadas,
)
from openbim_app.sessao_modelo import ModeloOcupado


class DialogoTipoPiso(QDialog):
    """tipo = GlobalId de IfcSlabType (editar) ou None (novo). Camadas na tela: cima -> baixo (IFC: baixo -> cima)."""

    def __init__(self, sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None, modulo=pisos):
        super().__init__(parent)
        unidade = unidade or ("m", 1.0, 2)
        self._m, forro = modulo, modulo is not pisos
        classe = "IfcCoveringType" if forro else "IfcSlabType"
        if forro:
            unidade = (*unidade[:2], None if unidade[2] is None else unidade[2] + 2)
        self._forro = forro
        self._s, self._h, self._u, self._tipo = sessao, historico, unidade, tipo
        self._titulo = self.tr("Tipo de forro") if forro else self.tr("Tipo de piso")
        self._avisar_cb, self._conf_cb = avisar, confirmar
        self.resumo = self.guid_tipo = None
        titulo_jan = (self.tr("Editar tipo de forro") if tipo is not None else self.tr("Novo tipo de forro")) if forro else (
            self.tr("Editar tipo de piso") if tipo is not None else self.tr("Novo tipo de piso"))
        self.setWindowTitle(titulo_jan)
        cab, corpo, bl, self.lbl_resumo, self.btn_cancelar, _, self.btn_ok = montar_base_tipo(
            self, titulo_jan, "fo" if forro else "pi", com_novo=False,
        )
        legenda = [
            (self.tr("Face visível (baixo)"), self.tr("Face superior")) if forro else (self.tr("Face superior"), self.tr("Face inferior")),
            self.tr("Hachura: <b>Estrutura</b>"),
        ]
        self.cartao_previa = CartaoPrevia2D("vertical", legenda, parent=corpo)
        self.previa = self.cartao_previa.previa
        bl.addWidget(self.cartao_previa, 0, Qt.AlignmentFlag.AlignTop)
        ligar_previa_retratil(self, self.cartao_previa)

        self._materiais, self._nomes, self._linhas, self._sel_idx = [], set(), [], 0
        bl.addLayout(montar_editor_camadas(self, corpo, unidade[0]), 1)

        ref = weakref.ref(self)
        ligar_fraco(self.btn_add.clicked, ref, lambda s: s._add_camada("", 0.02, "acabamento"))
        ligar_fraco(self.btn_rem.clicked, ref, lambda s: s.remover_camada(s._sel_idx))
        ligar_fraco(self.btn_subir.clicked, ref, lambda s: s.mover_camada(s._sel_idx, -1))
        ligar_fraco(self.btn_descer.clicked, ref, lambda s: s.mover_camada(s._sel_idx, 1))
        ligar_fraco(self.btn_ok.clicked, ref, lambda s: s.ok())
        ligar_fraco(self.btn_cancelar.clicked, ref, lambda s: s.reject())

        self.valido = True
        self.resize(LARGURA_EDICAO, 440)
        try:
            with sessao.ler(espera=0.5) as f:
                k = paredes._k(f)
                self._materiais = sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name})
                self._nomes = {(t.Name or "").strip() for t in f.by_type(classe)}
                if tipo is None:
                    camadas_tela = (list(forros.TIPOS_FABRICA[0][1]) if forro else
                                    [("Cerâmica", 0.01, "acabamento"), ("Argamassa", 0.03, "acabamento"), ("Concreto", 0.10, "estrutura")])
                else:
                    t = f.by_guid(tipo)
                    if not t.is_a(classe):
                        raise pisos.PisoInvalido(self.tr("Este não é um tipo de forro.") if forro else self.tr("Este não é um tipo de piso."))
                    cs = pisos._camadas_tp(f, t, k)
                    self.edt_nome.setText(t.Name or "")
                    self._nomes.discard((t.Name or "").strip())
                    if t.Name:
                        definir_cabecalho_tipo(cab, f"{self._titulo} · {t.Name}")
                    camadas_tela = [(c.material, c.espessura, c.funcao) for c in (cs if forro else reversed(cs))]
            for mat, esp, fn in camadas_tela:
                self._add_camada(mat, esp, fn)
            self._atualizar_total()
        except Exception as e:  # noqa: BLE001
            self.valido = False
            self._erro(str(e) or self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)
            self.btn_add.setEnabled(False)

    def _add_camada(self, material="", espessura=0.02, funcao="acabamento"):
        if len(self._linhas) >= 10:
            return
        simbolo, mpu, casas = self._u
        tupla = nova_linha_camada(
            self.camadas, self, self._materiais, material, unidades.numero(espessura / mpu, simbolo, casas), funcao,
        )
        self._linhas.append(tupla)
        self._lay_camadas.addWidget(tupla[0])
        self._sel_idx = len(self._linhas) - 1
        self._atualizar_total()

    def adicionar_camada(self, material="", espessura_m=0.02, funcao="acabamento"):
        self._add_camada(material, espessura_m, funcao)

    def remover_camada(self, indice):
        if len(self._linhas) <= 1 or not 0 <= indice < len(self._linhas):
            return
        linha = self._linhas.pop(indice)[0]
        self._lay_camadas.removeWidget(linha)
        linha.hide()
        linha.deleteLater()
        self._sel_idx = max(0, min(self._sel_idx, len(self._linhas) - 1))
        self._atualizar_total()

    def mover_camada(self, indice, delta):
        novo = indice + delta
        if not (0 <= indice < len(self._linhas) and 0 <= novo < len(self._linhas)):
            return
        item = self._linhas.pop(indice)
        self._linhas.insert(novo, item)
        linha = item[0]
        self._lay_camadas.removeWidget(linha)
        self._lay_camadas.insertWidget(novo, linha)
        self._sel_idx = novo
        self._atualizar_total()

    def camadas_tela(self):
        """Lista exibida de cima para baixo: [(material, espessura_m, funcao)]."""
        simbolo, mpu, _ = self._u
        return [(cmb_mat.currentText().strip(), float(unidades.ler_comprimento(edt_esp.text(), simbolo) * mpu), cmb_fn.currentData())
                for _, cmb_mat, edt_esp, cmb_fn, *_ in self._linhas]

    def _atualizar_total(self):
        simbolo, mpu, casas = self._u
        sincronizar_camadas(self._linhas)
        try:
            camadas = self.camadas_tela()
            v = unidades.formatar(math.fsum(e for _, e, _ in camadas) / mpu, simbolo, casas)
        except ValueError:
            camadas, v = [], "—"
        self.cartao_previa.atualizar(camadas, v)
        self.lbl_total.setText(self.tr("Espessura total: {v}").format(v=v))
        n = len(self._linhas)
        self.lbl_resumo.setText((self.tr("{n} camada · {v}") if n == 1 else self.tr("{n} camadas · {v}")).format(n=n, v=v))

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(
            QMessageBox.Icon.Question, self._titulo,
            self.tr("Estes forros não editam a forma e ficam com a espessura antiga:\n\nContinuar?") if self._forro
            else self.tr("Estes pisos não editam a forma e ficam com a espessura antiga:\n\nContinuar?"),
            parent=self,
        )
        cx.setDetailedText(nomes)
        sim = cx.addButton(self.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(self.tr("Desistir"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.clickedButton() is sim

    def _erro(self, txt):
        self.lbl_erro.setText(txt)
        self._err_row.setVisible(bool(txt))
        return False

    def ok(self):
        nome = self.edt_nome.text().strip()
        if not nome or len(nome) > 255:
            return self._erro(self.tr("Dê um nome ao tipo (até 255 letras)."))
        if nome in self._nomes:
            return self._erro(self.tr("Já existe um tipo com este nome."))
        try:
            tela = self.camadas_tela()
        except ValueError:
            return self._erro(self.tr("Espessura de camada inválida."))
        if not 1 <= len(tela) <= 10:
            return self._erro(self.tr("Use entre 1 e 10 camadas."))
        for mat, esp, _ in tela:
            if not mat:
                return self._erro(self.tr("Escolha ou digite um material em todas as camadas."))
            if not 0.001 <= esp <= 2.0:
                return self._erro(self.tr("Cada camada deve ficar entre 1 mm e 2 m."))
        tot = math.fsum(e for _, e, _ in tela)
        if not 0.01 <= tot <= 3.0:
            return self._erro(self.tr("A espessura total deve ficar entre 1 cm e 3 m."))
        camadas_ifc = tela if self._forro else list(reversed(tela))  # IFC: de baixo para cima
        self._erro("")
        try:
            if self._tipo is None:
                self.guid_tipo = self._m.criar_tipo(self._s, self._h, nome, camadas_ifc)
            else:
                self.guid_tipo = self._tipo
                try:
                    self.resumo = self._m.editar_tipo(self._s, self._h, self._tipo, nome=nome, camadas=camadas_ifc)
                except pisos.TipoComTravadas as e:
                    ok_trav = self._conf_cb(self._lista(e.travadas)) if self._conf_cb else self._caixa(self._lista(e.travadas))
                    if not ok_trav:
                        return False
                    self.resumo = self._m.editar_tipo(
                        self._s, self._h, self._tipo, nome=nome, camadas=camadas_ifc, continuar_travadas=True
                    )
        except (ModeloOcupado, pisos.PisoInvalido) as e:
            self._avisar_cb(str(e)) if self._avisar_cb else QMessageBox.warning(self, self._titulo, str(e))
            return False
        self.accept()
        return True

    def _lista(self, itens):
        with self._s.ler(espera=0.5) as f:
            saida = []
            for item in itens:
                g = item[0] if isinstance(item, tuple) else item
                el = f.by_guid(g)
                saida.append((el.Name or "", getattr(E.get_container(el), "Name", None) or ""))
            return saida
