# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-PORTAO-C1 (T3), parte da barra de estado (contrato em test_f1_portao_c1_oraculo.py)."""
from openbim_app.barra_estado import texto_etapa

FASE = "dificeis"
TEXTO = "Insistindo em peças difíceis: %1 de %2 peças"


def test_texto_etapa_dificeis():
    assert texto_etapa(FASE, 5250, 14810, projeto_pronto=False, desenho_pronto=False) == \
        "Insistindo em peças difíceis: 5250 de 14810 peças"
    assert texto_etapa(FASE, 1, 2, projeto_pronto=True, desenho_pronto=True) == "Montando a árvore"
    assert texto_etapa("convertendo", 3, 9, projeto_pronto=False, desenho_pronto=False) == "Gerando o desenho: 3 de 9 peças"


def test_texto_etapa_dificeis_passa_pela_traducao(monkeypatch):
    from openbim_app import barra_estado as be
    pedidos = []
    monkeypatch.setattr(be.QCoreApplication, "translate", staticmethod(lambda ctx, s, *a: pedidos.append((ctx, s)) or "T %1/%2"))
    assert texto_etapa(FASE, 4, 8, projeto_pronto=False, desenho_pronto=False) == "T 4/8"
    assert ("BarraEstadoStudio", TEXTO) in pedidos
