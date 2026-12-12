# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C7a (sonnet; o implementador não edita): refletir Apagar/Desfazer no 3D. Cartão F2-S01-C7a, spec §4.7.
Contrato fixado:
  PainelViewport3D.definir_apagados(guids) e .guids_apagados() (tuple). Escondido na cena = ocultos U apagados (definir_ocultos da cena).
  Apagado fora de: selecionar_em / definir_selecao, _caixa_total (enquadrar_tudo, pivô), captura da medição (mesmo se a cena ainda devolve o GUID).
  MainWindow._aplicar_resumo(resumo): chamada depois de apagar, desfazer, refazer e a cada lote de produtos (carga_produtos).
  apagados = produtos do 3D (w._produtos_3d) cujo GUID não existe mais na sessão; nunca relê o IFC (abrir_ifc).
  Depois de apagar: seleção vazia e medição (viewport_3d._medicao_ctrl._med) sem pontos.
A 3D offscreen é falsa: a cena é um falso que grava o que recebe; _caixas e _produtos_3d são semeados."""
import numpy as np
import pytest

from openbim_app.viewport import medicao
from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  (fixtures)


class _Cena:
    def __init__(self):
        self.ocultos, self.chamadas = [], 0

    def definir_ocultos(self, guids):
        self.ocultos, self.chamadas = list(guids), self.chamadas + 1

    def acertos(self, _pixels):
        return [(self.guid_acertado, (1.0, 2.0, 3.0))]  # a cena "não respeita" o escondido: o programa filtra

    def visiveis(self, pts):
        return [True] * len(pts)

    def geometria(self, *_a):
        return None

    def projetar(self, pts):
        return np.full((len(pts), 2), 10.0)  # sempre sob o cursor

    def raio(self, *_a):
        return (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)

    def __getattr__(self, nome):  # o resto da cena é inerte
        return lambda *a, **k: None


@pytest.fixture
def c7(tela, monkeypatch):  # noqa: F811
    w, v, g = tela.w, tela.w.viewport_3d, tela.g
    cena, lotes = _Cena(), []
    monkeypatch.setattr(v, "_cena", cena)
    monkeypatch.setattr(v, "abrir_ifc", lambda *a, **k: lotes.append(a))
    monkeypatch.setattr(v._adaptador, "abrir", lambda *a, **k: lotes.append(a))
    nomes_3d = ("A", "B", "C", "Porta1", "Porta2")
    for i, n in enumerate(nomes_3d):
        v._caixas[g[n]] = (np.array([10.0 * i] * 3), np.array([10.0 * i + 1] * 3))
    w._produtos_3d = {g[n]: ("IfcWall", n) for n in nomes_3d}
    tela.cena, tela.lotes, tela.apagados = cena, lotes, {g["A"], g["Porta1"], g["Porta2"]}
    return tela


def test_01_apagar_some_na_hora_sem_reler_e_desfazer_devolve(c7):
    w, v, g = c7.w, c7.w.viewport_3d, c7.g
    v._medicao_ctrl._med.clicar((0.0, 0.0, 0.0))  # medição em curso
    c7.sel("A"); w.apagar_selecao()  # noqa: E702
    assert set(c7.cena.ocultos) == c7.apagados and set(v.guids_apagados()) == c7.apagados
    assert c7.lotes == [], "apagar não relê o arquivo"
    assert v.guids_selecionados() == () and v._medicao_ctrl._med.pontos == []
    w.action_desfazer.trigger()
    assert c7.cena.ocultos == [] and v.guids_apagados() == () and c7.lotes == []
    w.action_refazer.trigger()
    assert set(c7.cena.ocultos) == c7.apagados and c7.lotes == []


def test_02_escondido_e_a_uniao_e_mostrar_tudo_nao_traz_de_volta(c7):
    w, v, g = c7.w, c7.w.viewport_3d, c7.g
    c7.sel("A"); w.apagar_selecao()  # noqa: E702
    v.definir_ocultos([g["B"]])
    assert set(c7.cena.ocultos) == c7.apagados | {g["B"]}
    vis = w.controle_visibilidade
    vis.vis.mostrar_tudo(); vis.aplicar()  # noqa: E702  ("Mostrar tudo")
    assert set(c7.cena.ocultos) == c7.apagados, "só os ocultos voltam; os apagados não"
    v.definir_apagados(())
    assert c7.cena.ocultos == []


def test_03_clique_enquadrar_e_selecao_ignoram_apagado(c7, monkeypatch):
    w, v, g = c7.w, c7.w.viewport_3d, c7.g
    c7.sel("A"); w.apagar_selecao()  # noqa: E702
    monkeypatch.setattr(v, "_pick_em", lambda x, y: g["A"])  # a cena ainda devolveria a peça apagada
    v.selecionar_em(5, 5)
    assert v.guids_selecionados() == ()
    v.definir_selecao((g["A"], g["Porta1"]))
    assert v.guids_selecionados() == ()
    caixas = []
    v._aberto = True
    monkeypatch.setattr(v, "_enquadrar_caixa", lambda caixa, ms: caixas.append(caixa))
    v.enquadrar_tudo(decidir_distantes=lambda: False)
    assert len(caixas) == 1 and caixas[0][0].min() >= 10.0, "a caixa de A (origem) não conta"


def test_04_medicao_nao_captura_apagado(c7):
    w, v, g = c7.w, c7.w.viewport_3d, c7.g
    ctrl = v._medicao_ctrl
    ctrl.definir_ferramenta("medir")
    ctrl._cap.ultima_pos_px = (10.0, 10.0)
    c7.cena.guid_acertado = g["B"]
    ctrl._reprocessar_ultimo()
    assert ctrl._cap.captura_atual() is not None, "controle: peça viva é capturada"
    c7.sel("A"); w.apagar_selecao()  # noqa: E702
    assert ctrl._med.estado == medicao.OCIOSO and ctrl._med.pontos == []
    c7.cena.guid_acertado = g["A"]
    ctrl._cap.limpar_cache(); ctrl._cap._pilha = []; ctrl._cap.ultima_pos_px = (11.0, 11.0)  # noqa: E702
    ctrl._reprocessar_ultimo()
    assert ctrl._cap.captura_atual() is None


def test_05_recuperacao_com_peca_apagada_nao_a_mostra(c7):
    w, v, g, pr = c7.w, c7.w.viewport_3d, c7.g, c7.w.projeto
    from openbim_app import edicao
    edicao.apagar(pr.sessao, pr.historico, [g["A"]])  # a sessão recuperada já nasce com A apagada; a 3D lê o arquivo antigo
    assert c7.cena.ocultos == [] and v.guids_apagados() == ()
    produtos = dict(w._produtos_3d)
    v.carga_produtos.emit(produtos)  # chega o lote de produtos da 3D (também é o gatilho em abertura e recuperação)
    assert set(c7.cena.ocultos) == c7.apagados and c7.lotes == []
    produtos[g["C"]] = ("IfcWall", "C")  # outro lote: recalcula, nada vira "apagado" por engano
    v.carga_produtos.emit(produtos)
    assert set(c7.cena.ocultos) == c7.apagados
