# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7c rodada 2 (sonnet): correcoes da revisao REV-C7c-sonnet (itens 1 a 4). Reusa Tela/qapp de c7c2/c7c; nao muda o contrato deles.
1. Altura invalida + Esc + WA nao deixa a ferramenta morta: a barra aparece OU a altura volta a valida; corrigida, a parede inicia.
2. Fechar/trocar projeto (`_fechar_projeto_atual`, `_limpar_interface_projeto`) com a Parede ativa: viewport_3d.parar_parede(), barra oculta, coluna em
   Selecionar. E `PainelViewport3D.limpar()` desliga a parede do controlador.
3. Falha ao entrar em Parede (com Medir ativo): viewport_3d.definir_ferramenta("selecionar") e coluna em Selecionar.
4. A QToolBar da barra so ocupa espaco com a Parede ativa e nao cria entrada sem nome no menu de contexto das barras."""
import pytest
from PySide6.QtWidgets import QApplication, QToolBar

from openbim_app import unidades
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo = fixture)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s04_c7c2_oraculo import Tela, m, tela  # noqa: F401  (fixtures)
from test_f2_s04_c7b_oraculo import ligar, pn  # noqa: F401  (fixture)
from test_f2_s04_c7c_oraculo import _po, _sem_niveis, qapp  # noqa: F401


def _txt(w, m, metros):
    simb = unidades.escolhas(w._prefs_unidades(), m.f)["comprimento"][0]
    return unidades.numero(metros / unidades.metros_por(simb), simb)


def test_altura_invalida_nao_trava_a_ferramenta(tela, m):
    w, b = tela.w, tela.w.barra_parede
    w._acionar_comando("parede")
    b.digitar_altura("x")
    tela.ativa = False
    w.viewport_3d.ferramenta_mudou.emit("selecionar")  # Esc do controlador
    n = len(tela.iniciar)
    w._acionar_comando("parede")
    assert b.altura() is not None or tela.barra_visivel  # ou voltou a valida, ou a barra aparece para corrigir
    if b.altura() is None:
        b.digitar_altura(_txt(w, m, 3.0))  # usuario corrige na barra visivel
    if len(tela.iniciar) == n:
        w._acionar_comando("parede")
    assert len(tela.iniciar) > n and tela.iniciar[-1][2] is not None and tela.iniciar[-1][2].altura > 0
    assert w.coluna_ferramentas.ferramenta() == "parede" and tela.barra_visivel


@pytest.mark.parametrize("como", ["fechar", "limpar_interface"])
def test_fechar_ou_trocar_projeto_desliga_a_parede(tela, monkeypatch, como):
    w, v = tela.w, tela.w.viewport_3d
    parou = []
    monkeypatch.setattr(v, "parar_parede", lambda: (parou.append(1), setattr(tela, "ativa", False)))
    monkeypatch.setattr(w, "_encerrar_projeto", lambda pr: None)
    w._acionar_comando("parede")
    assert tela.ativa and tela.barra_visivel
    w._fechar_projeto_atual() if como == "fechar" else w._limpar_interface_projeto()
    assert parou and not v.parede_ativa() and not tela.barra_visivel and w.coluna_ferramentas.ferramenta() == "selecionar"


def test_painel_limpar_desliga_o_controlador_da_parede(pn):
    ligar(pn)
    assert pn.parede_ativa()
    pn.limpar()
    assert not pn.parede_ativa()


@pytest.mark.parametrize("falha", ["sem_edicao", "iniciar_false", "sem_nivel"])
def test_falha_ao_entrar_com_medir_ativo_dessincroniza_nada(tela, m, falha):
    w = tela.w
    w.coluna_ferramentas.definir_medir_disponivel(True)
    w.coluna_ferramentas.escolher_ferramenta("medir")
    assert tela.defs == ["medir"]
    if falha == "sem_edicao":
        tela.mp.setattr(w, "_edicao_ligada", lambda: False)
    elif falha == "iniciar_false":
        tela.ok = False
    else:
        _sem_niveis(m)
    w._acionar_comando("parede")
    assert w.coluna_ferramentas.ferramenta() == "selecionar" and tela.defs[-1] == "selecionar"  # medicao desarmada no viewport tambem


def test_toolbar_so_ocupa_espaco_com_a_parede_ativa(tela):
    w = tela.w
    w.resize(1200, 800)
    w.show()
    tb = next(t for t in w.findChildren(QToolBar) if t.isAncestorOf(w.barra_parede))
    QApplication.processEvents()
    assert not tb.isVisible() and not w.barra_parede.isVisible()
    nomes = [a.text() for a in w.createPopupMenu().actions() if not a.isSeparator()]
    assert nomes and all(n.strip() for n in nomes)  # sem entrada sem nome
    w._acionar_comando("parede")
    QApplication.processEvents()
    assert tb.isVisible() and w.barra_parede.isVisible() and tb.height() > 0
    w.viewport_3d.ferramenta_mudou.emit("selecionar")
    QApplication.processEvents()
    assert not tb.isVisible() and not w.barra_parede.isVisible()
