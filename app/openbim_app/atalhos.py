# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atalhos de duas letras (ZE, ZS, VO): validacao, atribuicao com conflito e despachante de teclas."""
import re
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, Signal

_CODIGO = re.compile(r"[A-Z]{2}")


def validar_codigo_duas_letras(codigo: str) -> str:
    """Devolve o codigo se forem exatamente duas letras A-Z maiusculas; senao ValueError (nao normaliza)."""
    if not isinstance(codigo, str) or not _CODIGO.fullmatch(codigo):  # fullmatch: "ZE\n" nao passa
        raise ValueError(f"codigo de atalho invalido: {codigo!r}")
    return codigo


@dataclass(frozen=True)
class ConflitoAtalho:
    comando_existente: str
    codigo: str


def atribuir_atalho(mapa, comando, novo_codigo, *, trocar_em_conflito=False):
    """Devolve (novo_mapa, conflito). Sem `trocar_em_conflito` o conflito nao altera nada; com ele os dois trocam."""
    validar_codigo_duas_letras(novo_codigo)
    novo = dict(mapa)
    dono = next((c for c, v in mapa.items() if v == novo_codigo and c != comando), None)
    if dono is None:
        novo[comando] = novo_codigo
        return novo, None
    if not trocar_em_conflito:
        return novo, ConflitoAtalho(dono, novo_codigo)
    novo[dono], novo[comando] = mapa[comando], novo_codigo
    return novo, None


class DespachanteAtalhos(QObject):
    eco_mudou = Signal(str)
    comando_acionado = Signal(str)

    def __init__(self, mapa=None, parent=None):
        super().__init__(parent)
        if mapa is None:
            from openbim_app.preferencias import ATALHOS_FABRICA
            mapa = ATALHOS_FABRICA
        self._mapa = dict(mapa)
        self._pendente = ""

    def definir_mapa(self, mapa):
        self._mapa = dict(mapa)
        self._limpar()

    def mapa(self):
        return dict(self._mapa)

    def pendente(self):
        return self._pendente

    def restaurar_fabrica(self):
        from openbim_app.preferencias import ATALHOS_FABRICA
        self.definir_mapa(ATALHOS_FABRICA)
        return self.mapa()

    def limpar(self):
        """Limpa eventual primeira letra pendente e apaga o eco no rodape."""
        self._limpar()

    def _limpar(self):
        if self._pendente:
            self._pendente = ""
            self.eco_mudou.emit("")

    def alimentar_tecla(self, tecla, texto, mods, *, foco_editavel, bloqueado=False):
        """True so se a tecla foi consumida."""
        if (
            foco_editavel
            or bloqueado
            or mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        ):
            self._limpar()
            return False
        if tecla == Qt.Key_Escape:
            self._limpar()
            return False  # Esc continua valendo para quem sai do voo
        if tecla in (Qt.Key_Shift, Qt.Key_CapsLock):
            return False
        letra = chr(tecla) if ord("A") <= tecla <= ord("Z") else ""
        if not self._pendente:
            if letra and any(v[0] == letra for v in self._mapa.values()):
                self._pendente = letra
                self.eco_mudou.emit(letra)
                return True
            return False
        codigo, self._pendente = self._pendente + letra, ""
        self.eco_mudou.emit("")
        for comando, v in self._mapa.items():
            if v == codigo and letra:
                self.comando_acionado.emit(comando)
                break
        return bool(letra)
