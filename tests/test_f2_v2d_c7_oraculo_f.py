# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C7, parte f (emenda OR-C7; so o autor do oraculo edita): casos que matam os mutantes vivos do LOTE_OPUS_V2D2
que eram lacuna do oraculo: M04 (pendentes nunca limpos), M05 (fechar nao mata a thread), M06 (Alt/Meta), M07 (letra engolida em
campo de texto), M09 (peca sem nivel derruba o lote), M13 (escondidos nao lidos ao abrir).
Contrato: docs/state/reports/F2-V2D/C7-api-oraculo.md, secao "Emenda OR-C7". Hoje passam (o codigo do C7 esta certo nesses pontos);
cada um falha com o mutante correspondente."""
import threading

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from test_f2_v2d_c7_oraculo_e import (  # noqa: F401  (fixtures)
    TOL, _aguardar, _pastas_isoladas, abrir, caixa_em, cena_ab, com_cena, desenhados, erros, janela7, lote, mover, parede)


class Ferramenta:
    def __init__(self):
        self.letras = []

    def espera_ponto(self):
        return True

    def tecla_snap(self, letra):
        self.letras.append(letra)


def test_01_pendentes_do_parcial_limpos_depois_de_aplicar(janela7, monkeypatch, erros):
    """M04: o passo 2 so leva o Resumo dele (o do passo 1 ja foi aplicado); sem limpar, o trabalho cresce a cada passo."""
    import openbim_app.viewport.atualizacao_3d as A3
    t = janela7
    monkeypatch.setattr(t.v, "_cena", None)
    lig = abrir(t)
    vistos, af0 = [], A3.afetados
    monkeypatch.setattr(A3, "afetados", lambda a, r, *x, **k: (vistos.append(r), af0(a, r, *x, **k))[1])
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert lig.aguardar(15.0) and g in lig.camada.guids()
    fase1, vistos[:] = list(vistos), []
    assert fase1, "o parcial proprio usa atualizacao_3d.afetados (como modulo)"
    r2 = mover(t, [g], 0.5)
    assert lig.aguardar(15.0)
    assert any(r is r2 for r in vistos), "o passo 2 leva o Resumo dele"
    assert not any(r is r1 for r in vistos for r1 in fase1), "Resumo ja aplicado voltou no passo seguinte (pendentes nunca limpos)"
    assert erros == []


def test_02_fechar_mata_a_thread_de_fundo(cena_ab, erros):
    """M05: lig.fechar() (e o fechar da aba) mata a thread de fundo da ligacao."""
    t = cena_ab
    base = set(threading.enumerate())
    lig = abrir(t)
    novas = [x for x in threading.enumerate() if x not in base]
    assert novas, "a ligacao trabalha numa thread propria"
    lig.fechar()
    lig.fechar()  # idempotente
    assert _aguardar(lambda: not any(x.is_alive() for x in novas), 3.0), "fechar() nao mata a thread de fundo"
    assert erros == []


def test_03_alt_meta_e_campo_de_texto_nao_vao_a_ferramenta(com_cena, erros):
    """M06: Alt/Meta + letra nao e snap. M07: com um QLineEdit em foco a letra vai ao campo, nao a ferramenta."""
    t, lig = com_cena, com_cena.lig
    f = Ferramenta()
    lig.definir_ferramenta(f)
    K, M = Qt.Key, Qt.KeyboardModifier
    for mods in (M.AltModifier, M.MetaModifier, M.AltModifier | M.ShiftModifier, M.MetaModifier | M.ShiftModifier):
        assert lig.tecla_para_ferramenta(K.Key_M, mods) is False, f"{mods}: so sem Ctrl/Alt/Meta"
    assert f.letras == []
    assert lig.tecla_para_ferramenta(K.Key_E, M.ShiftModifier) is True and f.letras == ["E"], "Shift continua valendo"
    lig.widget.setFocus()
    QTest.keyClick(lig.widget, K.Key_I)
    QApplication.processEvents()
    assert f.letras == ["E", "I"], "com a planta em foco a letra vai a ferramenta"
    campo = QLineEdit(t.w)
    campo.show()
    t.w.activateWindow()
    campo.setFocus()
    QApplication.processEvents()
    assert QApplication.focusWidget() is campo
    QTest.keyClick(campo, K.Key_M)
    QTest.keyClick(campo, K.Key_P)
    QApplication.processEvents()
    assert f.letras == ["E", "I"] and campo.text().lower() == "mp", "letra engolida: o campo de texto em foco recebe a tecla"
    assert erros == []


def test_04_peca_sem_nivel_no_lote_nao_derruba_o_lote(com_cena, erros):
    """M09: lote com uma peca sem nivel (movel sem contencao) e uma parede: a parede entra, o movel fica fora."""
    t, lig, pr = com_cena, com_cena.lig, com_cena.w.projeto
    import ifcopenshell.api
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        movel = ifcopenshell.api.run("root.create_entity", tx.ifc, ifc_class="IfcFurniture", name="Movel").GlobalId
    t.v.atualizar_pecas(lote({movel: caixa_em(9.0), t.A: caixa_em(5.0)}), [t.A])
    assert lig.aguardar(15.0)
    assert np.allclose(lig.camada.peca(t.A).caixa, (5.0, 20.0, 6.0, 20.5), atol=TOL), "a peca sem nivel derrubou o lote inteiro"
    assert movel not in lig.camada.guids(), "sem nivel: fora da planta"
    assert erros == []


def test_05_peca_oculta_antes_de_abrir_nao_aparece(cena_ab, erros):
    """M13: os escondidos do 3D sao lidos ao abrir a planta (nao so quando mudam depois)."""
    t = cena_ab
    cv = t.w.controle_visibilidade

    def ocultar():
        try:
            cv.vis.ocultar_elementos([t.B])
        except (KeyError, AttributeError):
            return False
        return True
    assert _aguardar(ocultar, 10.0)
    cv.aplicar()
    QApplication.processEvents()
    assert t.B in t.v.escondidos()
    lig = abrir(t)
    assert t.B in lig.widget.escondidos(), "oculta no 3D antes de abrir: a planta nao leu os escondidos"
    assert t.B not in desenhados(lig) and t.A in desenhados(lig, "corte")
    assert erros == []
