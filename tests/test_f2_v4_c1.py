# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4 C1: cores locais so da tabela de tokens do tema."""
import re
from pathlib import Path

from openbim_app.tema import TOKENS

RAIZ = Path(__file__).resolve().parent.parent / "app" / "openbim_app"
ARQUIVOS = [
    "coluna_ferramentas.py", "visibilidade_ui.py", "viewport/painel_3d.py", "viewport/medicao_controle.py",
    "viewport/parede_controle.py", "dialogo_niveis.py", "dialogo_eixos.py", "dialogo_preferencias.py", "barra_estado.py",
]
_HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
_PERMITIDOS = {v.lower() for v in TOKENS.values()}


def test_so_cores_dos_tokens():
    fora = []
    for a in ARQUIVOS:
        for n, linha in enumerate((RAIZ / a).read_text(encoding="utf-8").splitlines(), 1):
            fora += [f"{a}:{n} {h}" for h in _HEX.findall(linha) if h.lower() not in _PERMITIDOS]
    assert not fora, fora


def test_erro_em_vermelho_do_v4():
    assert TOKENS["danger"] == "#C92A2A"
    for a in ("dialogo_eixos.py", "dialogo_niveis.py", "viewport/parede_controle.py"):
        t = (RAIZ / a).read_text(encoding="utf-8").lower()
        assert "#c92a2a" in t and "#c00000" not in t and "#b03030" not in t


def test_configuracoes_sem_bege_nem_verde(qtbot=None):
    t = (RAIZ / "dialogo_preferencias.py").read_text(encoding="utf-8").lower()
    for velho in ("#f7f7f5", "#efeeea", "#dcdad2", "#e3efe3", "#245c2a"):
        assert velho not in t
    assert (RAIZ / "recursos" / "ascii-art-01.svg").is_file()
