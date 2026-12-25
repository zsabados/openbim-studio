# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C9, extras do implementador: copiar no corte (spec §1), ímã ligado e troca de aba com Linha armada."""
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolButton

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s11_c9_oraculo import (  # noqa: F401  (fixtures)
    FOLGA, LINHA, MPP, TERREO, _pastas_isoladas, aba, abrir, armar, arrasto, base, clicar, desenhar, erros, janela7,
    lidos, mostra, uv)


def test_copiar_desenho_no_corte(aba, erros):  # noqa: F811
    t = aba
    g = desenhar(t, "linha", LINHA)
    clicar(t.lig, 2.5, 6.0)
    t.w._atualizar_barra_selecao()
    assert [b.text() for b in t.w._tb_selecao.findChildren(QToolButton) if not b.isHidden()] == ["Mover", "Copiar"]
    t.w._acionar_comando("copiar")
    assert t.lig.ferramenta is not None, t.avisos[-2:]
    clicar(t.lig, 4.0, 9.0)
    clicar(t.lig, 5.0, 9.5)
    [novo] = [d.guid for d in lidos(t) if d.guid != g]
    assert np.allclose(uv(t, novo) - uv(t, g), (1.0, 0.5), atol=FOLGA) and np.allclose(uv(t, g), LINHA, atol=FOLGA)
    assert erros == []


def test_ima_ligado_no_corte(aba, erros):  # noqa: F811
    t = aba
    t.lig.widget.definir_snaps_ativos({"final"})
    canto = (1.0, 5.0)  # canto de baixo da peça cortada K
    perto = (1.0 - 3 * MPP, 5.0 - 3 * MPP)
    armar(t, "linha")
    for p in ((2.0, 6.0), perto):
        clicar(t.lig, *p)
    QTest.keyClick(t.lig.widget, Qt.Key_Return)
    [g] = [d.guid for d in lidos(t)]
    assert uv(t, g)[1] == pytest.approx(canto, abs=1e-6)
    t.w.coluna_ferramentas.escolher_ferramenta("selecionar")
    mostra(t.lig, g)
    clicar(t.lig, 1.5, 5.5)  # meio do trecho: marca e mostra as alças
    assert t.lig.widget.desenhos_selecionados() == (g,)
    arrasto(t, tuple(uv(t, g)[0]), (1.0 - 3 * MPP, 7.8 + 3 * MPP))  # vértice solto junto do canto de cima de K
    assert uv(t, g)[0] == pytest.approx((1.0, 7.8), abs=1e-6)
    assert erros == []


def test_linha_armada_na_planta_nao_grava_no_corte(aba, erros):  # noqa: F811
    t = aba
    planta_gid = t.vistas[TERREO]["gid"]
    t.w.abrir_planta(t.vistas[TERREO])
    planta = t.w.ligacao_ativa()
    assert planta.aguardar(15.0) and planta.pronta()
    t.w.coluna_ferramentas.escolher_ferramenta("linha")
    assert planta.ferramenta is not None
    clicar(planta, 0.0, 0.0)
    abrir(t, t.gid)
    assert planta.ferramenta is None and t.lig.ferramenta is None
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar"
    for p in LINHA:
        clicar(t.lig, *p)
    QTest.keyClick(t.lig.widget, Qt.Key_Return)
    QApplication.processEvents()
    assert not list(lidos(t)) and not list(lidos(t, planta_gid))
    assert erros == []


def test_linha_armada_no_corte_nao_grava_errado_na_planta(aba, erros):  # noqa: F811
    t = aba
    planta_gid = t.vistas[TERREO]["gid"]
    armar(t, "linha")
    clicar(t.lig, 2.0, 6.0)
    t.w.abrir_planta(t.vistas[TERREO])
    planta = t.w.ligacao_ativa()
    assert planta.aguardar(15.0) and planta.pronta()
    QApplication.processEvents()
    assert planta.ferramenta is not None and planta.ferramenta._pontos == [] and t.lig.ferramenta is None  # rearma limpa
    planta.widget.definir_snaps_ativos(set())
    planta.widget.definir_vista((0.0, 0.0), MPP)
    for p in ((0.0, 0.0), (1.0, 0.0)):
        clicar(planta, *p)
    QTest.keyClick(planta.widget, Qt.Key_Return)
    [d] = lidos(t, planta_gid)
    assert np.linalg.norm(np.subtract(*d.pontos)) == pytest.approx(1.0, abs=FOLGA) and not list(lidos(t))
    assert erros == []
