# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C7a: padroes de hachura por material e gerador de linhas (sem Qt, so numpy).
Contrato: tests/test_f2_v4_c7a1_oraculo.py (tabela e categoria_de) e tests/test_f2_v4_c7a2_oraculo.py (linhas_hachura).
Valores proprios (ficha docs/research/2026-12-17-hachura-e-material-em-planta.md, secao e), em mm no papel."""
import re
import unicodedata
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Padrao:
    familia: str  # "linhas", "cruzado", "pontos", "cheio" ou "vazio"
    angulos: tuple  # graus, anti-horario a partir de +x do mundo
    espacamento_mm: float  # entre retas, no papel
    passo_mm: float  # entre pontos ao longo da reta (so "pontos")


PADROES = {
    "alvenaria": Padrao("linhas", (45.0,), 2.5, 0.0),
    "concreto": Padrao("pontos", (45.0,), 3.0, 3.0),
    "madeira": Padrao("linhas", (0.0,), 4.0, 0.0),
    "aco": Padrao("cruzado", (45.0, 135.0), 2.5, 0.0),
    "isolante": Padrao("linhas", (135.0,), 3.0, 0.0),  # ondulado fica para o C7d (decisao do PO)
    "vidro": Padrao("linhas", (90.0,), 3.0, 0.0),
    "cheio": Padrao("cheio", (), 0.0, 0.0),
    "generica": Padrao("linhas", (45.0,), 4.0, 0.0),
}

# Ordem importa: alvenaria antes de concreto ("Bloco de concreto" e alvenaria).
# Radicais casam no comeco da palavra; "aco" so a palavra inteira (evita "acordo", "acabamento").
_RADICAIS = (
    ("alvenaria", ("alvenaria", "bloco", "tijolo", "block", "brick")),
    ("concreto", ("concret",)),
    ("madeira", ("madeira", "wood")),
    ("aco", ("steel",)),
    ("isolante", ("isolan", "insulation")),
    ("vidro", ("vidro", "glass")),
)


def _achar(texto):
    if not texto:
        return None
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    palavras = re.findall(r"[a-z0-9]+", t)
    for chave, radicais in _RADICAIS:
        if chave == "aco" and "aco" in palavras:
            return chave
        if any(p.startswith(r) for p in palavras for r in radicais):
            return chave
    return None


def categoria_de(nome, categoria_ifc):
    """Chave de PADROES: categoria IFC reconhecida ganha; senao palavra-chave no nome; senao "generica"."""
    return _achar(categoria_ifc) or _achar(nome) or "generica"


def linhas_hachura(aneis, padrao, escala_denominador):
    """Parte 2 (C7a-2)."""
    raise NotImplementedError
