# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de tipo de pilar/viga (F2-S06b-UI2, v4 Prancha 15 B): seção transversal, forma e travadas."""
import weakref

import ifcopenshell.util.element as E
from PySide6.QtWidgets import QButtonGroup, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton

from openbim_app import estrutura as ES, previa_tipo as PT, unidades
from openbim_app.sessao_modelo import ModeloOcupado


class DialogoTipoEstrutura(QDialog):
    """classe = 'pilar' | 'viga'; tipo = GlobalId (editar) ou None (novo)."""

    def __init__(self, sessao, historico, classe="pilar", unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None):
        super().__init__(parent)
        self._s, self._h, self._classe, self._tipo = sessao, historico, classe, tipo
        self._u = unidade or ("m", 1.0, 2)
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Tipo estrutural"), t))
        self._conf = confirmar or self._caixa
        self.resumo = self.guid_tipo = None
        eh_pilar = classe == "pilar"
        self.setWindowTitle((self.tr("Editar tipo de pilar") if tipo else self.tr("Novo tipo de pilar")) if eh_pilar
                            else (self.tr("Editar tipo de viga") if tipo else self.tr("Novo tipo de viga")))
        prev = PT.PreviaSecaoEstrutura()
        prev._ico = "pl" if eh_pilar else "vg"
        cab, corpo, bl, ed_col, ref = PT.montar_painel_tipo(self, "horizontal", [self.tr("Perfil retangular")], self.tr("Seção transversal"), prev)
        bl.setContentsMargins(18, 14, 18, 14)

        simbolo, mpu, casas = self._u
        self.cmb_forma = QComboBox(corpo)
        self.cmb_forma.addItem(self.tr("Retangular"), "retangular")
        self.cmb_forma.addItem(self.tr("Circular"), "circular")
        self.cmb_forma.hide()
        ed_col.addWidget(PT.pref_row_v4(self.tr("Nome"), self.tr("Identificação do tipo no projeto"), self.edt_nome))
        self._botoes_forma: list[QPushButton] = []
        if eh_pilar:
            (seg := QFrame(corpo)).setObjectName("seg_group")
            sl, grp = QHBoxLayout(seg), QButtonGroup(seg)
            sl.setContentsMargins(2, 2, 2, 2)
            sl.setSpacing(2)
            for idx, rot in enumerate((self.tr("Retangular"), self.tr("Circular"))):
                (b := QPushButton(rot, seg)).setCheckable(True)
                b.setAutoDefault(False)
                grp.addButton(b, idx)
                sl.addWidget(b)
                self._botoes_forma.append(b)
            self._botoes_forma[0].setChecked(True)
            grp.idClicked.connect(lambda i: (s := ref()) and s.cmb_forma.setCurrentIndex(i))
            ed_col.addWidget(PT.pref_row_v4(self.tr("Forma"), self.tr("Perfil da seção transversal"), seg))
        for k, tit, desc, val in (
            ("larg", self.tr("Largura (%1)"), self.tr("Dimensão no eixo local X") if eh_pilar else self.tr("Largura da seção transversal"), 0.20 if eh_pilar else 0.15),
            ("prof", self.tr("Profundidade (%1)") if eh_pilar else self.tr("Altura (%1)"), self.tr("Dimensão no eixo local Y") if eh_pilar else self.tr("Altura total da viga"), 0.20 if eh_pilar else 0.40),
            ("diam", self.tr("Diâmetro (%1)"), self.tr("Diâmetro da seção circular"), 0.20),
        ):
            row = PT.pref_row_v4(tit.replace("%1", simbolo), desc, edt := PT.edt_mono_v4(corpo, unidades.numero(val / mpu, simbolo, casas)))
            setattr(self, f"edt_{k}", edt)
            setattr(self, f"_row_{k}", row)
            setattr(self, f"lbl_{k}", row.findChild(QLabel, "pref_titulo"))
            ed_col.addWidget(row)
        ed_col.addWidget(PT.pref_row_v4(self.tr("Material"), self.tr("Material estrutural do pilar") if eh_pilar else self.tr("Material estrutural da viga"), self.cmb_material, sem_borda=True))
        ed_col.addWidget(self._err_row)
        ed_col.addStretch(1)

        PT.ligar_fraco(self.cmb_forma.currentIndexChanged, ref, lambda s: s._sync_forma())
        for edt in (self.edt_larg, self.edt_prof, self.edt_diam):
            PT.ligar_fraco(edt.textChanged, ref, lambda s: s._atualizar_previa())

        self.valido, self._nomes = True, set()
        cls_tipo = "IfcColumnType" if eh_pilar else "IfcBeamType"
        try:
            with sessao.ler(espera=0.5) as f:
                self.cmb_material.addItems(sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name}))
                self._nomes = {(t.Name or "").strip() for t in f.by_type(cls_tipo)}
                if tipo is None:
                    self.cmb_material.setCurrentText("Concreto")
                else:
                    t = f.by_guid(tipo)
                    if not t.is_a(cls_tipo):
                        raise ES.EstruturaInvalida(self.tr("Tipo incompatível."))
                    forma, l, p, d, mat = ES._ler_secao_tipo(f, t)
                    self.edt_nome.setText(t.Name or "")
                    self._nomes.discard((t.Name or "").strip())
                    if t.Name:
                        PT.definir_cabecalho_tipo(cab, f"{self.tr('Tipo de pilar') if eh_pilar else self.tr('Tipo de viga')} · {t.Name}")
                    self.cmb_material.setCurrentText(mat)
                    if eh_pilar:
                        self.cmb_forma.setCurrentIndex(0 if forma == "retangular" else 1)
                    if forma == "retangular":
                        self.edt_larg.setText(unidades.numero(l / mpu, simbolo, casas))
                        self.edt_prof.setText(unidades.numero(p / mpu, simbolo, casas))
                    else:
                        self.edt_diam.setText(unidades.numero(d / mpu, simbolo, casas))
        except Exception as e:  # noqa: BLE001
            self.valido = False
            self._erro(str(e) or self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)
        self._sync_forma()

    def _sync_forma(self):
        idx = max(0, self.cmb_forma.currentIndex())
        if idx < len(self._botoes_forma) and not self._botoes_forma[idx].isChecked():
            self._botoes_forma[idx].setChecked(True)
        circ = self._classe == "pilar" and self.cmb_forma.currentData() == "circular"
        for w in (self._row_larg, self.lbl_larg, self.edt_larg, self._row_prof, self.lbl_prof, self.edt_prof):
            w.setVisible(not circ)
        for w in (self._row_diam, self.lbl_diam, self.edt_diam):
            w.setVisible(circ)
        self._atualizar_previa()

    def _atualizar_previa(self):
        simbolo, mpu, casas = self._u
        circ = self._classe == "pilar" and self.cmb_forma.currentData() == "circular"
        l, p, d = (PT.ler_m_pos(w, self._u) for w in (self.edt_larg, self.edt_prof, self.edt_diam))
        tl, tp, td = (unidades.formatar(v / mpu, simbolo, casas) if v > 0 else "—" for v in (l, p, d))
        self.previa.definir("circular" if circ else "retangular", l, p, d, tl, tp, td)
        ok_dim = d > 0 if circ else (l > 0 and p > 0)
        par = f"{unidades.numero(l / mpu, simbolo, casas)} × {tp}"
        badge = "—" if not ok_dim else (
            (f"Ø {unidades.numero(d / 0.01, 'cm', 1)} cm" if simbolo == "m" else f"Ø {td}") if circ else
            (f"{unidades.numero(l / 0.01, 'cm', 0)} × {unidades.numero(p / 0.01, 'cm', 0)} cm" if simbolo == "m" else par)
        )
        self.cartao_previa.lbl_total.setText(badge)
        self.cartao_previa.definir_legenda(self.tr("Perfil circular") if circ else self.tr("Perfil retangular"))
        self.lbl_resumo.setText((self.tr("Circular") if circ else self.tr("Retangular")) + ("" if not ok_dim else (f" · Ø {td}" if circ else f" · {par}")))

    _erro = PT.erro_v4

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(
            QMessageBox.Icon.Question,
            self.tr("Tipo estrutural"),
            self.tr("Algumas peças travadas ficam com a seção antiga:\n\nContinuar?"),
            parent=self,
        )
        cx.setDetailedText(nomes)
        sim = cx.addButton(self.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(self.tr("Desistir"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.clickedButton() is sim

    def ok(self):
        simbolo, mpu, _ = self._u
        nome = self.edt_nome.text().strip()
        mat = self.cmb_material.currentText().strip()
        if not nome or len(nome) > 255:
            return self._erro(self.tr("Dê um nome ao tipo (até 255 letras)."))
        if nome in self._nomes:
            return self._erro(self.tr("Já existe um tipo com este nome."))
        if not mat:
            return self._erro(self.tr("Escolha ou digite um material."))
        try:
            if self._classe == "pilar":
                forma = self.cmb_forma.currentData()
                if forma == "circular":
                    diam = unidades.ler_comprimento(self.edt_diam.text(), simbolo) * mpu
                    larg = prof = None
                else:
                    larg = unidades.ler_comprimento(self.edt_larg.text(), simbolo) * mpu
                    prof = unidades.ler_comprimento(self.edt_prof.text(), simbolo) * mpu
                    diam = None
            else:
                forma = "retangular"
                larg = unidades.ler_comprimento(self.edt_larg.text(), simbolo) * mpu
                prof = unidades.ler_comprimento(self.edt_prof.text(), simbolo) * mpu
                diam = None
        except ValueError:
            return self._erro(self.tr("Medida de seção inválida."))
        self._erro("")
        try:
            if self._tipo is None:
                if self._classe == "pilar":
                    self.guid_tipo = ES.criar_tipo_pilar(self._s, self._h, nome, forma, mat, largura=larg, profundidade=prof, diametro=diam)
                else:
                    self.guid_tipo = ES.criar_tipo_viga(self._s, self._h, nome, larg, prof, mat)
            else:
                self.guid_tipo = self._tipo
                try:
                    if self._classe == "pilar":
                        self.resumo = ES.editar_tipo_pilar(self._s, self._h, self._tipo, nome=nome, forma=forma,
                                                           largura=larg, profundidade=prof, diametro=diam, material=mat)
                    else:
                        self.resumo = ES.editar_tipo_viga(self._s, self._h, self._tipo, nome=nome,
                                                          largura=larg, altura=prof, material=mat)
                except ES.TipoComTravadas as e:
                    if not self._conf(self._lista(e.travadas)):
                        return False
                    if self._classe == "pilar":
                        self.resumo = ES.editar_tipo_pilar(self._s, self._h, self._tipo, nome=nome, forma=forma,
                                                           largura=larg, profundidade=prof, diametro=diam, material=mat,
                                                           continuar_travadas=True)
                    else:
                        self.resumo = ES.editar_tipo_viga(self._s, self._h, self._tipo, nome=nome,
                                                          largura=larg, altura=prof, material=mat, continuar_travadas=True)
        except (ModeloOcupado, ES.EstruturaInvalida) as e:
            self._avisar(str(e))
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
