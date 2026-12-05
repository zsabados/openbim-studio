# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N3c-1: oraculo do painel 3D ao repassar ocultos ao motor (escrito pelo lider; correcao do lote Opus 87, item 1).

O motor nativo recusa (ValueError) GUID que nao esta na cena. O painel guarda o conjunto DESEJADO inteiro, repassa so
os GUIDs que tem desenho (`self._caixas`), reaplica quando chega lote novo, e nunca deixa o ValueError subir.
Usa uma cena falsa (sem obimcore, sem tela).
"""
import shiboken6
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication


class CenaFalsa:
    def __init__(self):
        self.guids = set()
        self.ocultos = []
        self.chamadas = 0

    def adicionar_lote(self, lote):
        for o in lote.objetos:
            self.guids.add(bytes(o["guid"]).rstrip(b"\0").decode("ascii"))

    def limpar(self):
        self.guids.clear()
        self.ocultos = []

    def definir_ocultos(self, guids):
        self.chamadas += 1
        faltam = [g for g in guids if g not in self.guids]
        if faltam:
            raise ValueError(f"GUID fora da cena: {faltam[0]}")
        self.ocultos = list(guids)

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
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n3c1"))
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


def test_guid_sem_desenho_nao_levanta_e_so_o_que_tem_desenho_vai(painel):
    painel.adicionar_lote(LoteFalso("A" * 22, "B" * 22))
    painel.definir_ocultos(["A" * 22, "Z" * 22])  # Z nao tem desenho
    assert painel._cena.ocultos == ["A" * 22]


def test_isolar_com_tudo_menos_um_nao_aborta(painel):
    painel.adicionar_lote(LoteFalso("A" * 22, "B" * 22))
    painel.definir_ocultos(["B" * 22, "SEM" + "X" * 19])
    assert painel._cena.ocultos == ["B" * 22]


def test_lote_que_chega_depois_ja_entra_oculto(painel):
    painel.adicionar_lote(LoteFalso("A" * 22))
    painel.definir_ocultos(["A" * 22, "B" * 22])  # B ainda nao carregou
    assert painel._cena.ocultos == ["A" * 22]
    painel.adicionar_lote(LoteFalso("B" * 22))
    assert sorted(painel._cena.ocultos) == ["A" * 22, "B" * 22]


def test_nao_reaplica_sem_ocultos(painel):
    painel.adicionar_lote(LoteFalso("A" * 22))
    n = painel._cena.chamadas
    painel.adicionar_lote(LoteFalso("B" * 22))
    assert painel._cena.chamadas == n  # nada oculto: nenhuma chamada nova


def test_recusa_do_motor_nao_sobe_e_o_conjunto_desejado_fica(painel):
    class Recusa(CenaFalsa):
        def definir_ocultos(self, guids):
            raise ValueError("recusado")

    painel._cena = Recusa()
    painel.adicionar_lote(LoteFalso("A" * 22))
    painel.definir_ocultos(["A" * 22])  # nao pode levantar
    assert painel._guids_ocultos == ("A" * 22,)


def test_limpar_esvazia_o_desejado(painel):
    painel.adicionar_lote(LoteFalso("A" * 22))
    painel.definir_ocultos(["A" * 22])
    painel.limpar()
    assert painel._guids_ocultos == ()
    painel.adicionar_lote(LoteFalso("A" * 22))
    assert painel._cena.ocultos == []
