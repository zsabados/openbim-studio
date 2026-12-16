# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04-C12 (spec §6): a planta do Terreo gerada da SESSAO (ifc em memoria, sem cache de disco) mostra as 4 paredes criadas e some com elas no Desfazer."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, novo, plantas  # noqa: F401  (novo: fixture)

from openbim_app import paredes
from openbim_app.desenho import planta as P


def _svg(m, vista):
    with m.s.ler() as f:
        svg = P.gerar_planta(f, vista, caminho_ifc=None).svg
    return svg


def test_planta_da_sessao_tem_4_paredes_e_desfazer_tira(novo):
    f = casa()
    m = novo(f)
    ter = nivel(f, "Térreo")
    vista = plantas(f, ter)[0].GlobalId
    pts = [(0.0, 0.0), (5.0, 0.0), (5.0, 4.0), (0.0, 4.0), (0.0, 0.0)]
    guids = [paredes.criar(m.s, m.h, paredes.Geo(ter.GlobalId, a, b, 0.0, 2.8, 0.15, "eixo", None), fabrica=("Parede 15 cm", "Reboco"))
             for a, b in zip(pts, pts[1:])]
    assert len(set(guids)) == 4
    svg = _svg(m, vista)
    assert all(g in svg for g in guids), "toda parede criada aparece na planta da sessao"
    with m.s.escrever() as esc:
        m.h.desfazer(esc)
    svg = _svg(m, vista)
    assert guids[3] not in svg and all(g in svg for g in guids[:3]), "Desfazer tira so a ultima"
