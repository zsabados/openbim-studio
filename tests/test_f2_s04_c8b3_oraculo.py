# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C8b rodada 2 (sonnet): defeitos da revisao REV-C8b-sonnet (spec §3.5, decisao 19). Complementa c8b e c8b2.
Travadas NAO mudam de espessura: ficam com a espessura antiga e passam ao tipo '<nome> (espessura antiga)'."""
import sys

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from openbim_app import unidades
from test_f2_s04_c8a_oraculo import CM, P, _parede, m, qapp  # noqa: F401  (m = fixture)
from test_f2_s04_c8b_oraculo import D, _casa_com_travadas, _tipo, _app, _pastas_isoladas, casa, novo, _limpa  # noqa: F401
from test_f2_s04_c8b2_oraculo import Falso  # noqa: F401
from test_f2_s04_c2a_oraculo import _travada


def _caixa(m, monkeypatch, n=None):
    """Roda ok() com a caixa padrao (sem confirmar); devolve (texto+detalhe, altura sugerida, botoes)."""
    from openbim_app.dialogo_tipo_parede import DialogoTipoParede
    vistos = []

    def exec_(self):
        self.show()
        QApplication.processEvents()
        vistos.append((self.text() + self.detailedText(), self.sizeHint().height(), [b.text() for b in self.buttons()]))
        next(b for b in self.buttons() if b.text() == "Desistir").click()
        return 0
    monkeypatch.setattr(QMessageBox, "exec", exec_)
    w = DialogoTipoParede(m.s, m.h, CM, tipo=_tipo(m))
    w.edt_espessura.setText("20")
    w.btn_ok.click()
    (v,) = vistos
    return v


def test_pergunta_diz_que_travadas_ficam_com_espessura_antiga(m, monkeypatch):
    _casa_com_travadas(m)
    txt, _, bots = _caixa(m, monkeypatch)
    assert "espessura antiga" in txt and "mudar de espessura" not in txt and "vão mudar" not in txt and "vao mudar" not in txt
    assert {"Continuar", "Desistir"} <= set(bots) and "Térreo" in txt and "Cobertura" in txt  # poucas: listadas com nome e nivel


def test_lista_longa_cabe_na_tela_com_botoes(m, monkeypatch):
    _parede(m)
    for i in range(60):
        _travada(m, m.f.by_guid(_parede(m, p1=(0.0, 1.0 + i), p2=(3.0, 1.0 + i))))
    txt, altura, bots = _caixa(m, monkeypatch)
    assert txt.count("(Térreo)") == 60 or "mais" in txt  # nada some em silencio
    assert altura < 700 and {"Continuar", "Desistir"} <= set(bots)


def test_travada_sem_nivel_nao_levanta(m):
    a, t1, t2 = _casa_com_travadas(m)
    with m.s.escrever() as e, m.h.transacao(e, rotulo="x"):
        f = e.arquivo
        for r in list(f.get_inverse(f.by_guid(t1))):
            if r.is_a("IfcRelContainedInSpatialStructure"):
                r.RelatedElements = [x for x in r.RelatedElements if x.GlobalId != t1]
    d = D(m, _tipo(m))
    assert d.ok(esp="20")  # nao levanta, grava
    (lista,) = d.perguntas
    assert len(lista) == 2 and any(n.lower() in ('', 'sem nível', 'sem nivel') for _, n in lista)


def test_unidade_none_usa_padrao_do_projeto(m):
    from openbim_app.dialogo_tipo_parede import DialogoTipoParede
    _parede(m)
    w = DialogoTipoParede(m.s, m.h, None, tipo=_tipo(m))
    assert w.valido and w.edt_espessura.text() == unidades.numero(0.15, "m", 2)


def test_limpar_durante_exec_nao_levanta(m, monkeypatch):
    from openbim_app.dialogo_tipo_parede import DialogoTipoParede
    p = P(m, _parede(m))
    erros = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: erros.append(a))
    monkeypatch.setattr(DialogoTipoParede, "exec", lambda self: (p.w.limpar(), 0)[1])
    p.w.btn_editar_tipo.click()
    assert not erros and p.w._ctx is None and not p.w.isVisible()


def test_parede_sem_nome_nao_vira_none(m):
    a, t1, t2 = _casa_com_travadas(m)
    with m.s.escrever() as e, m.h.transacao(e, rotulo="x"):
        e.arquivo.by_guid(t1).Name = None
    d = D(m, _tipo(m))
    assert d.ok(esp="20")
    (lista,) = d.perguntas
    assert all(isinstance(a, str) and a != "None" and isinstance(b, str) for a, b in lista)
