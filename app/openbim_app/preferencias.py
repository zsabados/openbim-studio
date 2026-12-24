# SPDX-License-Identifier: AGPL-3.0-or-later
"""Preferencias do usuario (`preferencias.json`, gravacao atomica) e dialogo de escolha do modo do mouse na 1a abertura."""
import json
from string import ascii_uppercase
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from openbim_app import caminhos
from openbim_app.atalhos import validar_codigo_duas_letras
from openbim_app.gravacao_atomica import gravar_atomico
from openbim_app.registro import log

ATALHOS_FABRICA = {"enquadrar_tudo": "ZE", "enquadrar_selecao": "ZS", "voar": "VO", "parede": "WA", "mover": "MM",
                   "espelhar": "MI", "girar": "RR", "copiar": "CC", "alinhar": "AL", "aparar_estender": "TR",
                   "tag": "TG", "piso": "PI", "forro": "FO", "rodape": "RD", "medir": "ME",
                   "pilar": "PL", "viga": "VG", "porta": "PO", "janela": "JA",
                   "linha": "LI", "area": "HA"}


MAX_RECENTES = 10


@dataclass
class Preferencias:
    modo_mouse: Literal["A", "B"] | None = None
    atalhos: dict = field(default_factory=lambda: dict(ATALHOS_FABRICA))
    velocidade_voo: float = 5.0
    vista_inicial: tuple[float, float] = (-45.0, 30.0)
    largura_coluna: int = 148
    tampa_corte: bool = True
    recentes: list[str] = field(default_factory=list)
    integracao_menu_linux: bool | None = None


def arquivo_preferencias() -> Path:
    return caminhos.pasta_configuracao() / "preferencias.json"


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return False
    try:
        return math.isfinite(x)
    except OverflowError:
        return False


def _rejeitar_constante(token):
    raise ValueError(f"constante JSON invalida: {token}")


def _ler_json_estrito(texto: str):
    return json.loads(texto, parse_constant=_rejeitar_constante)


def _validar(campo, valor):
    """Devolve o valor normalizado ou levanta ValueError."""
    if campo == "modo_mouse" and (valor is None or valor in ("A", "B")):
        return valor
    if campo == "velocidade_voo" and _num(valor) and float(valor) > 0.0:
        return float(valor)
    if (campo == "vista_inicial" and isinstance(valor, (list, tuple)) and len(valor) == 2
            and all(map(_num, valor)) and -89.0 <= float(valor[1]) <= 89.0):
        return (float(valor[0]), float(valor[1]))
    if campo == "largura_coluna" and type(valor) is int and valor in (44, 76, 148):
        return valor
    if campo == "tampa_corte" and type(valor) is bool:
        return valor
    if campo == "atalhos" and isinstance(valor, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in valor.items()):
        for v in valor.values():
            validar_codigo_duas_letras(v)
        mesclado = {**ATALHOS_FABRICA, **valor}
        for c in ("linha", "area"):  # comandos novos: não pisar (nem apagar) o atalho que o usuário já trocou
            if c not in valor and mesclado[c] in valor.values():
                mesclado[c] = next(a + b for a in ascii_uppercase for b in ascii_uppercase if a + b not in mesclado.values())
        if len(set(mesclado.values())) != len(mesclado):
            raise ValueError("atalhos duplicados")
        return mesclado
    if campo == "recentes" and isinstance(valor, list) and all(isinstance(x, str) for x in valor):
        return list(valor)
    if campo == "integracao_menu_linux" and (valor is None or type(valor) is bool):
        return valor
    raise ValueError(f"valor invalido para {campo}")


def carregar_preferencias() -> Preferencias:
    """Nunca levanta: ausente, corrompido ou campo invalido caem no padrao (com aviso no registro, exceto ausente)."""
    pref, arq = Preferencias(), None
    try:
        arq = arquivo_preferencias()
        dados = json.loads(arq.read_text("utf-8"))
    except FileNotFoundError:
        return pref
    except (OSError, ValueError) as e:
        log.warning("Preferencias ilegiveis em %s, usando o padrao: %s", arq or "sem pasta", e)
        return pref
    if not isinstance(dados, dict):
        log.warning("Preferencias em %s nao sao um objeto JSON, usando o padrao", arq)
        return pref
    for campo in ("modo_mouse", "atalhos", "velocidade_voo", "vista_inicial", "largura_coluna", "tampa_corte", "recentes", "integracao_menu_linux"):
        if campo in dados:
            try:
                setattr(pref, campo, _validar(campo, dados[campo]))
            except ValueError as e:
                log.warning("Preferencias: %s (usando o padrao)", e)
    return pref


def salvar_preferencias(pref: Preferencias) -> Path:
    """Grava atomicamente (levanta ErroCaminho ou FalhaGravacao); so toca `preferencias.json` e seu `.bak`."""
    texto = json.dumps({"modo_mouse": pref.modo_mouse, "atalhos": pref.atalhos, "velocidade_voo": pref.velocidade_voo,
                        "vista_inicial": list(pref.vista_inicial), "largura_coluna": pref.largura_coluna,
                        "tampa_corte": pref.tampa_corte, "recentes": list(pref.recentes),
                        "integracao_menu_linux": pref.integracao_menu_linux},
                       indent=2, ensure_ascii=False, allow_nan=False)
    destino = arquivo_preferencias()
    caminhos.garantir(destino.parent)
    gravar_atomico(destino, lambda tmp: Path(tmp).write_text(texto, "utf-8"),
                   lambda tmp: _ler_json_estrito(Path(tmp).read_text("utf-8")))
    return destino


def _normalizar_caminho(caminho) -> str:
    return os.path.normpath(os.path.abspath(os.fspath(caminho)))


def _chave_caminho(caminho: str) -> str:
    return os.path.normcase(_normalizar_caminho(caminho))


def registrar_recente(caminho) -> list[str]:
    """Recarrega preferencias, move caminho normalizado para o topo (max 10, sem duplicatas) e grava atomicamente."""
    norm = _normalizar_caminho(caminho)
    chave = os.path.normcase(norm)
    pref = carregar_preferencias()
    pref.recentes = [norm, *[item for item in pref.recentes if _chave_caminho(item) != chave]][:MAX_RECENTES]
    salvar_preferencias(pref)
    return list(pref.recentes)


def limpar_recentes() -> None:
    """Recarrega preferencias, esvazia a lista de recentes e grava atomicamente."""
    pref = carregar_preferencias()
    pref.recentes = []
    salvar_preferencias(pref)


class DialogoEscolhaMouseInicial(QDialog):
    """Pergunta Modo A ou B na 1a abertura; sem botao padrao (Enter nao escolhe)."""

    modo_escolhido = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Como você quer usar o mouse?"))
        self.setWindowModality(Qt.WindowModal)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr(
            "Modo A: botão do meio move a vista; Shift + botão do meio gira a vista (padrão da maioria dos programas BIM).\n"
            "Modo B: botão direito move a vista; Shift + botão esquerdo gira a vista.\n"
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
