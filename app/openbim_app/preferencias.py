# SPDX-License-Identifier: AGPL-3.0-or-later
"""Preferencias do usuario (`preferencias.json`, gravacao atomica) e dialogo de escolha do modo do mouse na 1a abertura."""
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from openbim_app import caminhos
from openbim_app.gravacao_atomica import gravar_atomico
from openbim_app.registro import log

ATALHOS_FABRICA = {"enquadrar_tudo": "ZE", "enquadrar_selecao": "ZS", "voar": "VO", "parede": "WA", "mover": "MM",
                   "espelhar": "MI", "girar": "RR", "copiar": "CC", "alinhar": "AL", "aparar_estender": "TR",
                   "tag": "TG", "piso": "PI", "forro": "FO", "rodape": "RD"}


@dataclass
class Preferencias:
    modo_mouse: Literal["A", "B"] | None = None
    atalhos: dict = field(default_factory=lambda: dict(ATALHOS_FABRICA))
    velocidade_voo: float = 5.0
    vista_inicial: tuple[float, float] = (-45.0, 30.0)


def arquivo_preferencias() -> Path:
    return caminhos.pasta_configuracao() / "preferencias.json"


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _validar(campo, valor):
    """Devolve o valor normalizado ou levanta ValueError."""
    if campo == "modo_mouse" and (valor is None or valor in ("A", "B")):
        return valor
    if campo == "velocidade_voo" and _num(valor):
        return float(valor)
    if campo == "vista_inicial" and isinstance(valor, (list, tuple)) and len(valor) == 2 and all(map(_num, valor)):
        return (float(valor[0]), float(valor[1]))
    if campo == "atalhos" and isinstance(valor, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in valor.items()):
        return {**ATALHOS_FABRICA, **valor}
    raise ValueError(f"valor invalido para {campo}")


def carregar_preferencias() -> Preferencias:
    """Nunca levanta: ausente, corrompido ou campo invalido caem no padrao (com aviso no registro, exceto ausente)."""
    pref, arq = Preferencias(), arquivo_preferencias()
    try:
        dados = json.loads(arq.read_text("utf-8"))
    except FileNotFoundError:
        return pref
    except (OSError, ValueError) as e:
        log.warning("Preferencias ilegiveis em %s, usando o padrao: %s", arq, e)
        return pref
    if not isinstance(dados, dict):
        log.warning("Preferencias em %s nao sao um objeto JSON, usando o padrao", arq)
        return pref
    for campo in ("modo_mouse", "atalhos", "velocidade_voo", "vista_inicial"):
        if campo in dados:
            try:
                setattr(pref, campo, _validar(campo, dados[campo]))
            except ValueError as e:
                log.warning("Preferencias: %s (usando o padrao)", e)
    return pref


def salvar_preferencias(pref: Preferencias) -> Path:
    """Grava atomicamente (levanta ErroCaminho ou FalhaGravacao); so toca `preferencias.json` e seu `.bak`."""
    destino = arquivo_preferencias()
    caminhos.garantir(destino.parent)
    texto = json.dumps({"modo_mouse": pref.modo_mouse, "atalhos": pref.atalhos, "velocidade_voo": pref.velocidade_voo,
                        "vista_inicial": list(pref.vista_inicial)}, indent=2, ensure_ascii=False)
    gravar_atomico(destino, lambda tmp: Path(tmp).write_text(texto, "utf-8"), lambda tmp: json.loads(Path(tmp).read_text("utf-8")))
    return destino


class DialogoEscolhaMouseInicial(QDialog):
    """Pergunta Modo A ou B na 1a abertura; sem botao padrao (Enter nao escolhe)."""

    modo_escolhido = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Como você quer usar o mouse?"))
        self.setWindowModality(Qt.WindowModal)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr(
            "Modo A: botão do meio gira a vista; Shift + botão do meio move a vista (padrão da maioria dos programas BIM).\n"
            "Modo B: botão direito gira a vista; botão do meio move a vista.\n"
            "Você poderá mudar isso depois nas preferências.")))
        linha = QHBoxLayout()
        lay.addLayout(linha)
        for modo in ("A", "B"):
            b = QPushButton(self.tr("Usar Modo %1").replace("%1", modo))
            b.setAutoDefault(False)
            b.setDefault(False)
            b.clicked.connect(self._escolher_a if modo == "A" else self._escolher_b)
            linha.addWidget(b)

    def _escolher(self, modo):
        self.modo_escolhido.emit(modo)
        self.accept()

    def _escolher_a(self):
        self._escolher("A")

    def _escolher_b(self):
        self._escolher("B")
