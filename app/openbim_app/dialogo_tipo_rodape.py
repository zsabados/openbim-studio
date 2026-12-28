# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de tipo de rodapé (F2-S07b C3b, v4 Prancha 15 B): perfil, medidas, material e seção 2D."""
import weakref

from PySide6.QtWidgets import QComboBox, QDialog

from openbim_app import previa_tipo as PT, rodapes, unidades
from openbim_app.sessao_modelo import ModeloOcupado

NOMES_PERFIL = {"reto": "Reto", "boleado": "Boleado", "chanfrado": "Chanfrado", "friso": "Com friso"}


class DialogoTipoRodape(QDialog):
    """tipo = GlobalId (editar) ou None (novo)."""

    def __init__(self, sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None):
        super().__init__(parent)
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        casas = None if casas is None else casas + 1  # 1,5 cm não vira "0,02 m"
        self._s, self._h, self._tipo, self._simbolo, self._mpu, self._casas = sessao, historico, tipo, simbolo, mpu, casas
        self.resumo = self.guid_tipo = None
        self.valido = True
        self.setWindowTitle(self.tr("Editar tipo de rodapé") if tipo else self.tr("Novo tipo de rodapé"))
        prev = PT.PreviaPerfilRodape()
        prev._ico = "rd"
        cab, corpo, _bl, ed_col, ref = PT.montar_painel_tipo(self, "vertical", [self.tr("Perfil reto")], self.tr("Seção do perfil"), prev, 176, (PT.LARGURA_EDICAO, 420))

        self.cmb_perfil = QComboBox(corpo)
        self.cmb_perfil.setFixedSize(176, 28)
        for chave, nome in NOMES_PERFIL.items():
            self.cmb_perfil.addItem(self.tr(nome), chave)
        self.edt_altura, self.edt_espessura, self.edt_raio = (PT.edt_mono_v4(corpo, unidades.numero(v / mpu, simbolo, casas), 96) for v in (0.07, 0.015, 0.01))

        for rotulo, w in (
            (self.tr("Nome"), self.edt_nome), (self.tr("Perfil"), self.cmb_perfil),
            (self.tr("Altura ({u})").format(u=simbolo), self.edt_altura),
            (self.tr("Espessura ({u})").format(u=simbolo), self.edt_espessura),
            (self.tr("Raio ({u})").format(u=simbolo), self.edt_raio),
            (self.tr("Material"), self.cmb_material),
        ):
            ed_col.addWidget(PT.pref_row_v4(rotulo, "", w, sem_borda=w is self.cmb_material))
        ed_col.addWidget(self._err_row)
        ed_col.addStretch(1)

        try:
            with sessao.ler(espera=0.5) as f:
                self.cmb_material.addItems(sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name}))
                self.cmb_material.setCurrentText("Madeira")
                if tipo is not None:
                    t = next(t for t in rodapes.listar_tipos(f) if t.guid == tipo and t.editavel)
                    self.edt_nome.setText(t.nome)
                    if t.nome:
                        PT.definir_cabecalho_tipo(cab, f"{self.tr('Tipo de rodapé')} · {t.nome}")
                    self.cmb_perfil.setCurrentIndex(self.cmb_perfil.findData(t.perfil))
                    self.cmb_material.setCurrentText(t.material)
                    medidas = [(self.edt_altura, t.altura), (self.edt_espessura, t.espessura)]
                    for w, v in medidas + ([(self.edt_raio, t.raio)] if t.raio else []):
                        w.setText(unidades.numero(v / mpu, simbolo, casas))
        except (ModeloOcupado, StopIteration):
            self.valido = False
            self._erro(self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)

        self._inicial = self._valores()  # só o que mudar é gravado: abrir e dar OK não arredonda
        PT.ligar_fraco(self.cmb_perfil.currentIndexChanged, ref, lambda s: s._sync())
        for w in (self.edt_altura, self.edt_espessura, self.edt_raio):
            PT.ligar_fraco(w.textChanged, ref, lambda s: s._sync())
        self._sync()

    def _valores(self):
        return [self.edt_nome.text().strip(), self.cmb_perfil.currentData(), self.edt_altura.text(),
                self.edt_espessura.text(), self.edt_raio.text(), self.cmb_material.currentText().strip()]

    def _metros(self, texto):
        return unidades.ler_comprimento(texto, self._simbolo) * self._mpu

    _erro = PT.erro_v4

    def _sync(self):
        self.edt_raio.setEnabled(self.cmb_perfil.currentData() != "reto")
        alt = esp = 0.0
        try:
            alt, esp, raio = (self._metros(w.text()) for w in (self.edt_altura, self.edt_espessura, self.edt_raio))
            self.previa.pontos = rodapes.perfil_pontos(self.cmb_perfil.currentData(), alt, esp, raio)
        except (ValueError, rodapes.RodapeInvalido):
            self.previa.pontos = []
        t_alt, t_esp = (unidades.formatar(v / self._mpu, self._simbolo, self._casas) if v > 0 else "—" for v in (alt, esp))
        self.previa.definir_cotas(t_alt, t_esp)
        ok_d = alt > 0 and esp > 0
        self.cartao_previa.lbl_total.setText("—" if not ok_d else (
            f"{unidades.numero(alt / 0.01, 'cm', 1)} × {unidades.numero(esp / 0.01, 'cm', 1)} cm" if self._simbolo == "m"
            else f"{unidades.numero(alt / self._mpu, self._simbolo, self._casas)} × {t_esp}"
        ))
        rot_p = self.cmb_perfil.currentText()
        self.cartao_previa.definir_legenda(self.tr("Perfil {p}").format(p=rot_p.lower()))
        self.lbl_resumo.setText(f"{rot_p} · {unidades.numero(alt / self._mpu, self._simbolo, self._casas)} × {t_esp}" if ok_d else rot_p)

    def ok(self):
        v = self._valores()
        nome, perfil, material = v[0], v[1], v[5]
        try:
            medidas = [self._metros(t) for t in v[2:5]]
        except ValueError:
            return self._erro(self.tr("Medida inválida."))
        self._erro("")
        try:
            if self._tipo is None:
                self.guid_tipo = rodapes.criar_tipo(self._s, self._h, nome, perfil, *medidas, material)
            else:
                novos = [a if a != b else None for a, b in zip(v, self._inicial)]
                chaves = ("nome", "perfil", "altura", "espessura", "raio", "material")
                kw = dict(zip(chaves, (novos[0], novos[1], *(m if t is not None else None for m, t in zip(medidas, novos[2:5])), novos[5])))
                if novos[1] is not None:  # trocou o perfil: vale o raio que está na tela
                    kw["raio"] = medidas[2]
                self.resumo = rodapes.editar_tipo(self._s, self._h, self._tipo, **kw)
                self.guid_tipo = self._tipo
        except (ModeloOcupado, rodapes.RodapeInvalido) as e:
            return self._erro(str(e))
        self.accept()
        return True
