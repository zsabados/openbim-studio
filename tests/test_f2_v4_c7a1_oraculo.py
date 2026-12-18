# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C7a-1: tabela de padroes de hachura e categoria_de (planta2d/hachura.py).
Divisao do oraculo original (C7a) sem mudar assercoes; a geometria (linhas_hachura) esta em test_f2_v4_c7a2_oraculo.py.

CONTRATO:
- `Padrao(familia, angulos, espacamento_mm, passo_mm)`: dataclass; aceita argumentos por nome.
  familia em {"linhas", "cruzado", "pontos", "cheio", "vazio"}; angulos = tupla em GRAUS, anti-horario a
  partir de +x do MUNDO; espacamento_mm e passo_mm em milimetros NO PAPEL.
- `PADROES: dict[str, Padrao]`, chaves minimas (ficha 2026-12-17 secao e, mais "generica" da spec):
  alvenaria, concreto, madeira, aco, isolante, vidro, cheio, generica.
- `categoria_de(nome, categoria_ifc) -> str` (sempre uma chave de PADROES): categoria IFC reconhecida ganha;
  senao palavra-chave no nome (sem caixa, sem acento, pt-BR e ingles); senao "generica".
  "Reconhecida" = a MESMA lista de palavras-chave aplicada primeiro ao texto da categoria IFC (ex.: "Concrete",
  "CONCRETO", "Aço"); texto sem palavra conhecida ("LoadBearing") cai para o nome.
  Decisao do oraculo: no nome, palavra de alvenaria (bloco, tijolo, block, brick) ganha de concreto
  ("Bloco de concreto" e alvenaria).
"""
import importlib

import pytest

FAMILIAS = {"linhas", "cruzado", "pontos", "cheio", "vazio"}


@pytest.fixture
def real():
    # sem skip: se o modulo nao existe, os testes do modulo real FALHAM (ImportError)
    return importlib.import_module("openbim_app.planta2d.hachura")


# ---------------- tabela e categoria_de ----------------
def test_padroes_tabela(real):
    T = real.PADROES
    assert {"alvenaria", "concreto", "madeira", "aco", "isolante", "vidro", "cheio", "generica"} <= set(T)
    for p in T.values():
        assert isinstance(p, real.Padrao) and p.familia in FAMILIAS
        if p.familia in ("linhas", "cruzado", "pontos"):
            assert p.angulos and p.espacamento_mm > 0
    mod180 = lambda p: {round(a % 180, 6) for a in p.angulos}
    assert T["alvenaria"].familia == "linhas" and mod180(T["alvenaria"]) == {45}
    assert T["concreto"].familia == "pontos" and T["concreto"].passo_mm > 0
    assert T["madeira"].familia == "linhas" and mod180(T["madeira"]) == {0}
    assert T["aco"].familia == "cruzado" and mod180(T["aco"]) == {45, 135}
    assert T["vidro"].familia == "linhas" and mod180(T["vidro"]) == {90}
    assert T["cheio"].familia == "cheio"
    # spec vence a ficha: "generica" = linhas a 45 com espacamento largo (maior que o da alvenaria)
    assert T["generica"].familia == "linhas" and mod180(T["generica"]) == {45}
    assert T["generica"].espacamento_mm > T["alvenaria"].espacamento_mm
    # decisao do oraculo: isolante "ondulado" nao e familia da spec; so exige familia valida (PO decide no C7d)


@pytest.mark.parametrize("nome, cat, esperado", [
    ("Concreto armado C25", None, "concreto"), ("CONCRETE SLAB", "", "concreto"),
    ("Bloco cerâmico 14x19", None, "alvenaria"), ("Tijolo maciço", None, "alvenaria"),
    ("Brick", None, "alvenaria"), ("Alvenaria de vedação", None, "alvenaria"),
    ("Madeira de lei", None, "madeira"), ("Wood", None, "madeira"),
    ("AÇO CA-50", None, "aco"), ("Steel S275", None, "aco"),
    ("Vidro temperado", None, "vidro"), ("Glass", None, "vidro"),
    ("Lã de rocha (isolante)", None, "isolante"), ("Insulation", None, "isolante"),
    ("Tijolo", "Concrete", "concreto"), ("Tijolo", "CONCRETO", "concreto"), ("Madeira", "Aço", "aco"),
    ("Tijolo", "LoadBearing", "alvenaria"),
    ("Bloco de concreto", None, "alvenaria"), ("Concrete block", None, "alvenaria"),  # decisao do oraculo
    ("Bloco de concreto", "Concrete", "concreto"), ("xyz-123", None, "generica"), (None, None, "generica"),
    ("", "", "generica"), ("Material 1", "Finish", "generica"),
])
def test_categoria_de(real, nome, cat, esperado):
    assert real.categoria_de(nome, cat) == esperado


def test_categoria_sempre_chave_da_tabela(real):
    # decisao do oraculo: gesso e reboco sao palavras da spec sem categoria na ficha; so exige chave valida
    for nome in ("Gesso acartonado", "Drywall", "Gypsum", "Reboco", "Argamassa", "Plaster", "???"):
        assert real.categoria_de(nome, None) in real.PADROES

