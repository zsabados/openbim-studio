# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N3c-3: oraculo do painel 3D ao repassar transparencias ao motor.

O motor nativo recusa (ValueError) GUID que nao esta na cena. O painel guarda o mapa DESEJADO inteiro
(`self._transparencias`), repassa via `_aplicar_transparencias()` apenas os GUIDs que tem desenho
(`self._caixas`), reaplica quando chega lote novo, captura ValueError com log warning e limpa em `limpar()`.
Usa uma cena falsa (sem obimcore, sem tela).
"""
import logging

import shiboken6
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication


class CenaFalsa:
    def __init__(self):
        self.guids = set()
        self.transparencias = {}
        self.chamadas = 0

    def adicionar_lote(self, lote):
        for o in lote.objetos:
            self.guids.add(bytes(o["guid"]).rstrip(b"\0").decode("ascii"))

    def limpar(self):
        self.guids.clear()
        self.transparencias = {}

    def definir_transparencias(self, itens):
        self.chamadas += 1
        faltam = [g for g in itens if g not in self.guids]
        if faltam:
            raise ValueError(f"GUID fora da cena: {faltam[0]}")
        self.transparencias = dict(itens)

    def definir_selecao(self, guids):
        pass


class LoteFalso:
    def __init__(self, *guids):
        self.objetos = [{"guid": g.encode().ljust(22, b"\0"), "caixa_min": (0, 0, 0), "caixa_max": (1, 1, 1)} for g in guids]


@pytest.fixture
def painel(tmp_path, monkeypatch):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod

    qapp = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n3c3"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    p._cena = CenaFalsa()
    yield p
    p._cena = None
    p.fechar()
    p.close()
    shiboken6.delete(p)
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


def test_guid_desconhecido_nao_levanta_e_so_conhecidos_vao(painel):
    painel.adicionar_lote(LoteFalso("A" * 22, "B" * 22))
    painel.definir_transparencias({"A" * 22: 0.4, "Z" * 22: 0.7})
    assert painel._cena.transparencias == {"A" * 22: 0.4}


def test_transparencia_antes_de_adicionar_lote_e_aplicada_quando_lote_chega(painel):
    painel.definir_transparencias({"A" * 22: 0.3, "B" * 22: 0.8})
    assert painel._cena.transparencias == {}
    painel.adicionar_lote(LoteFalso("A" * 22))
    assert painel._cena.transparencias == {"A" * 22: 0.3}
    painel.adicionar_lote(LoteFalso("B" * 22))
    assert painel._cena.transparencias == {"A" * 22: 0.3, "B" * 22: 0.8}


def test_sem_transparencias_adicionar_lote_nao_chama_motor(painel):
    painel.adicionar_lote(LoteFalso("A" * 22))
    n = painel._cena.chamadas
    painel.adicionar_lote(LoteFalso("B" * 22))
    assert painel._cena.chamadas == n


def test_recusa_do_motor_captura_valueerror_com_warning_sem_subir(painel, caplog):
    class Recusa(CenaFalsa):
        def definir_transparencias(self, itens):
            raise ValueError("recusado")

    painel._cena = Recusa()
    painel.adicionar_lote(LoteFalso("A" * 22))
    with caplog.at_level(logging.WARNING):
        painel.definir_transparencias({"A" * 22: 0.5})
    assert painel._transparencias == {"A" * 22: 0.5}
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_limpar_esvazia_transparencias_desejadas(painel):
    painel.adicionar_lote(LoteFalso("A" * 22))
    painel.definir_transparencias({"A" * 22: 0.6})
    painel.limpar()
    assert painel._transparencias == {}
    n = painel._cena.chamadas
    painel.adicionar_lote(LoteFalso("A" * 22))
    assert painel._cena.transparencias == {}
    assert painel._cena.chamadas == n
