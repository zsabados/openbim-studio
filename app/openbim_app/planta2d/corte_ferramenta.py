# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B5: criar corte pela planta. 2 cliques fazem a linha, o 3º o lado, e o campo pede a profundidade.
Trabalha em metros locais da planta; quem grava (`gravar(p1, p2, lado, profundidade) -> bool`) converte para o mundo."""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QLineEdit

from openbim_app import unidades
from openbim_app.planta2d.cotas_temp import estilo_editor
from openbim_app.planta2d.ferramentas import FerramentaPontos2D
from openbim_app.planta2d.vista import COR_CARTAO_INVALIDO, COR_COTA_TEMP, COR_REALCE
from openbim_app.viewport.parede_desenho import DesenhoParede

PROFUNDIDADE_SEM_PREDIO = 10.0
_TRACO_PX = 8.0


def ate_o_fim(linha, lado, caixa) -> float:
    """Distância da linha até o canto mais longe do prédio, do lado para onde o corte olha (metros).
    `caixa` = (min, max) no espaço local do 3D, o mesmo da planta."""
    a, n = linha[0], _normal(linha, lado)
    if caixa is None:
        return PROFUNDIDADE_SEM_PREDIO
    d = max((x - a[0]) * n[0] + (y - a[1]) * n[1]
            for x in (caixa[0][0], caixa[1][0]) for y in (caixa[0][1], caixa[1][1]))
    return float(d) if d > 0.001 else PROFUNDIDADE_SEM_PREDIO


def _normal(linha, lado):
    """Unitário perpendicular à linha, para o lado do ponto."""
    a, b = linha
    ux, uy = b[0] - a[0], b[1] - a[1]
    k = math.copysign(1.0 / math.hypot(ux, uy), ux * (lado[1] - a[1]) - uy * (lado[0] - a[0]))
    return (-uy * k, ux * k)


def _distancia_da_reta(linha, p) -> float:
    a, b = linha
    ux, uy = b[0] - a[0], b[1] - a[1]
    return abs(ux * (p[1] - a[1]) - uy * (p[0] - a[0])) / math.hypot(ux, uy)


class FerramentaCorte(FerramentaPontos2D):
    def __init__(self, ligacao, gravar, simbolo, ultima, caixa, parent=None):
        super().__init__(ligacao, DesenhoParede(0.0, simbolo, encadear=False), self._pegar_linha, parent=parent)
        self._gravar, self._ultima, self._caixa = gravar, ultima, caixa
        self.linha = self.lado = self._campo = None
        self._so_profundidade = False  # B7: a linha já existe, só o campo

    def editar(self, linha, lado) -> None:
        """Muda a profundidade de um corte pronto (B7): abre direto no campo e Esc sai."""
        self.linha, self.lado, self._so_profundidade = linha, lado, True
        self._abrir_campo()

    def _pegar_linha(self) -> None:
        if self.desenho.paredes_pedidas:
            a, b = self.desenho.paredes_pedidas.pop()
            if math.dist(a[:2], b[:2]) >= 0.001:
                self.linha = ((a[0], a[1]), (b[0], b[1]))
                self.dica()

    def espera_ponto(self) -> bool:
        return self._ativa and self.linha is None

    def profundidade(self) -> float | None:
        """O que está no campo, em metros; None se vazio, texto, zero ou negativo."""
        try:
            v = unidades.ler_comprimento(self._campo.text(), self.desenho.simbolo)
        except ValueError:
            return None
        m = v * unidades.metros_por(self.desenho.simbolo)
        return m if math.isfinite(m) and m > 0 else None

    # --- mouse ---
    def mouse_mover(self, x, y, shift=False) -> None:
        if self.linha is None:
            super().mouse_mover(x, y, shift)
        elif self._ativa and self.lado is None:
            self._mundo = (float(x), float(y))
            self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        if self.linha is None:
            super().mouse_clicar(x, y, shift)
        elif self.lado is not None:
            self._campo.setFocus()
        elif _distancia_da_reta(self.linha, (x, y)) < 0.001:  # sem snap: em cima da linha não há lado
            self._aviso(self.tr("Clique de um lado da linha, para onde o corte vai olhar."), 4000)
        else:
            self.lado = (float(x), float(y))
            self._abrir_campo()
        self._lig.widget.update()

    def mouse_duplo(self, x, y, shift=False) -> None:
        if self.linha is None:
            super().mouse_duplo(x, y, shift)

    # --- campo da profundidade ---
    def _abrir_campo(self) -> None:
        wg, simb = self._lig.widget, self.desenho.simbolo
        valor = self._ultima or ate_o_fim(self.linha, self.lado, self._caixa)
        ed = self._campo = QLineEdit(wg)
        ed.setObjectName("campo_profundidade")
        ed.setAccessibleName(self.tr("Profundidade do corte"))
        ed.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ed.setText(unidades.numero(valor / unidades.metros_por(simb), simb))
        self._pintar_campo()
        self._posicionar_campo()
        wg.vista_mudou.connect(self._posicionar_campo)  # zoom e pan: o campo acompanha a planta
        ed.installEventFilter(self)
        ed.textChanged.connect(self._pintar_campo)
        ed.returnPressed.connect(self._confirmar)
        ed.show()
        ed.selectAll()
        ed.setFocus()
        self.dica()

    def _posicionar_campo(self) -> None:
        wg = self._lig.widget
        px, py = wg.mundo_para_tela(*self.lado)
        self._campo.setGeometry(int(min(max(px + 14, 0), wg.width() - 96)), int(min(max(py + 38, 0), wg.height() - 26)), 96, 26)

    def _pintar_campo(self, *_) -> None:
        cores = (COR_COTA_TEMP, COR_REALCE) if self.profundidade() is not None else (COR_CARTAO_INVALIDO,) * 2
        self._campo.setStyleSheet(estilo_editor(*cores))
        self._lig.widget.update()

    def _fechar_campo(self) -> None:
        ed, self._campo = self._campo, None
        if ed is not None:
            self._lig.widget.vista_mudou.disconnect(self._posicionar_campo)
            ed.hide()
            ed.deleteLater()

    def _confirmar(self) -> None:
        if self._so_profundidade and not self._campo.isModified():  # o texto é arredondado: não regravar por ele
            return self.parar()
        if (p := self.profundidade()) is not None and self._gravar(*self.linha, self.lado, p):
            self.parar()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self._campo and ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and ev.key() == Qt.Key_Escape:
            if ev.type() == QEvent.Type.KeyPress:
                self._esc()
            ev.accept()
            return True
        return False

    # --- teclado e saída ---
    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if self.linha is None:
            return super().tecla(tecla, texto, mods)
        if tecla == Qt.Key_Escape and self._ativa:
            self._esc()
            return True
        return False

    def _esc(self) -> None:
        """Uma etapa por vez: campo, lado, 2º ponto, 1º ponto, sair."""
        if self._so_profundidade:
            self.parar()
            self._lig.widget.setFocus()
            return
        if self.lado is not None:
            self.lado = None
            self._fechar_campo()
            self._lig.widget.setFocus()
        elif self.linha is not None:
            self.desenho._inicio = (*self.linha[0], 0.0)
            self.linha = None
        else:
            return super()._esc()
        self.dica()
        self._lig.widget.update()

    def parar(self) -> None:
        if self._ativa:
            self._fechar_campo()
            super().parar()

    # --- desenho ---
    def indicador(self):
        return super().indicador() if self.linha is None else None

    def ponto_cursor(self):
        return self.lado or self._mundo

    def cartao_info(self):
        if self.linha is None:
            return super().cartao_info()
        if self.lado is None:
            return ("", False)
        return (self.tr("Profundidade ({u})").format(u=self.desenho.simbolo), self.profundidade() is None)

    def comandos(self):
        if self.linha is None:
            f = self.desenho.fantasma()
            return [] if f is None else [("fantasma", [(*f[0][:2], *f[1][:2])])]
        a, b = self.linha
        linhas = [(*a, *b)]
        if (p := self.ponto_cursor()) is not None and _distancia_da_reta(self.linha, p) >= 0.001:
            n, k = _normal(self.linha, p), 12.0 * self._lig.widget.metros_por_px()  # setas nas pontas, para onde olha
            for q in (a, b):
                ponta = (q[0] + n[0] * 2 * k, q[1] + n[1] * 2 * k)
                linhas.append((*q, *ponta))
                for s in (-1, 1):
                    linhas.append((*ponta, ponta[0] - n[0] * k + s * n[1] * k / 2, ponta[1] - n[1] * k - s * n[0] * k / 2))
        return [("fantasma", linhas)]

    def guias(self):
        """Antes da linha, as guias de sempre; depois, a faixa tracejada até onde o corte enxerga."""
        if self.linha is None:
            return super().guias()
        p = self.profundidade() if self.lado is not None else None
        if p is None:
            return ()
        (a, b), n = self.linha, _normal(self.linha, self.lado)
        c, d = (a[0] + n[0] * p, a[1] + n[1] * p), (b[0] + n[0] * p, b[1] + n[1] * p)
        return tuple(("corte", (*i, *f)) for i, f in ((a, c), (c, d), (d, b)))

    def dica(self) -> None:
        if self.lado is not None:
            self._aviso(self.tr("Digite a profundidade e tecle Enter"))
        elif self.linha is not None:
            self._aviso(self.tr("Clique o lado para onde o corte olha"))
        else:
            self._aviso(self.tr("Clique o início da linha de corte") if self.desenho._inicio is None
                        else self.tr("Clique o fim da linha de corte"))
