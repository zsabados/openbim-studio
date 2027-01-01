# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel do rodapé em Ajustes (F2-S07b C3b): o do piso, para uma ou várias peças; medidas vêm do tipo."""
from openbim_app import rodapes, unidades
from openbim_app.dialogo_tipo_rodape import NOMES_PERFIL, DialogoTipoRodape
from openbim_app.painel_piso import PainelPiso


class PainelRodape(PainelPiso):
    """O "guid" do contexto herdado é a tupla de peças selecionadas."""

    def __init__(self, parent=None):
        super().__init__(parent)
        g = self.layout()
        for linha, texto in ((2, self.tr("Altura")), (4, self.tr("Perfil"))):
            g.itemAtPosition(linha, 0).widget().setText(texto)
        self.edt_topo.setReadOnly(True)
        self.edt_topo.setStyleSheet("padding:0 4px; border:none; background:transparent; color:#1A1A1A")  # alinha com os outros valores
        for w in (self._lbl_solo, self.ck_solo, self.btn_add_furo, self.btn_tirar_furos):
            w.hide()
        self.btn_dividir.setText(self.tr("Dividir rodapé"))
        self.btn_dividir.clicked.disconnect()  # o do piso emitiria a tupla inteira
        self.btn_dividir.clicked.connect(lambda: self._ctx and self.dividir_pedido.emit(self._ctx[0][0]))
        self.cmb_tipo.setPlaceholderText(self.tr("vários"))

    def mostrar(self, guids, sessao, historico, unidade=None):
        return super().mostrar(tuple(guids), sessao, historico, unidade)

    def _mostrar(self, guids, sessao, historico, unidade):
        self._ctx, self._edit = (guids, sessao, historico, unidade), False
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        with sessao.ler(espera=0.5) as f:
            if not guids or not all(rodapes._eh(rodapes._por(f, g)) for g in guids):
                return self._nada()
            tipos = [t for t in rodapes.listar_tipos(f) if t.editavel]
            travas = [r.motivo for r in (rodapes.reconhecer_editavel(f, g) for g in guids) if r.estado != "editavel"]
            usados = set() if travas else {rodapes.ler(f, g).tipo for g in guids}
        self._edit = not travas
        self.lbl_aviso.setText("")
        self.lbl_aviso.hide()
        self.lbl_motivo.setText(self.tr("Rodapé travado ({m}): só mover e apagar.").format(m=travas[0]) if travas else "")
        self.lbl_motivo.setVisible(bool(self.lbl_motivo.text()))
        self.cmb_tipo.clear()
        for t in tipos:
            self.cmb_tipo.addItem(t.nome, t.guid)
        t = next((t for t in tipos if usados == {t.guid}), None)
        self.cmb_tipo.setCurrentIndex(tipos.index(t) if t else -1)
        outro = self.tr("vários") if len(usados) > 1 else "—"
        casas = None if casas is None else casas + 1  # 1,5 cm não vira "0,02 m"
        for w, v in ((self.lbl_esp, t and t.espessura), (self.edt_topo, t and t.altura)):
            w.setText(unidades.formatar(v / mpu, simbolo, casas) if t else outro)
        self.lbl_contorno.setText(self.tr(NOMES_PERFIL[t.perfil]) if t else outro)
        for c in self._ctl():
            c.setEnabled(self._edit)
        self.btn_editar_tipo.setEnabled(t is not None)
        self.btn_dividir.setEnabled(self._edit and len(guids) == 1)
        self.show()
        return True

    def _topo_enter(self):
        pass  # a altura é do tipo; o Enter do piso gravaria um deslocamento

    def _mudar(self, guids, sessao, historico, **kw):
        return rodapes.mudar(sessao, historico, guids, **kw)

    def _dialogo(self, sessao, historico, unidade, tipo):
        return DialogoTipoRodape(sessao, historico, unidade, tipo=tipo, parent=self)
