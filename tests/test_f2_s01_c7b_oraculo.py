# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C7b (sonnet; o implementador não edita): refletir Apagar/Renomear/Desfazer na árvore, pastas, propriedades e camadas.
Contrato fixado (tudo a partir de MainWindow._aplicar_resumo; a fonte é a sessão e a árvore já montada, não w._produtos_3d):
  Árvore (painel_modelo.modelo_arvore(), .indices_para_guids): peça apagada sai; desfazer devolve; renomear troca o texto do nó.
    Sem remontar: nenhuma chamada a arvore_painel.construir_arvore / montar_arvore_sessao nem a PainelModelo.carregar_sessao / carregar_arquivo.
  Pastas (painel_pastas.modelo): item apagado = texto com "(sem modelo)"; renomeado = nome novo; desfazer volta (definir_nomes / pastas_projeto.sem_modelo).
  Propriedades (w.painel_propriedades._ficha): None se a peça selecionada foi apagada; ficha refeita (ficha.nome novo) se renomeada.
  Camadas: o popover (w.controle_visibilidade.popover()) conta só peças vivas (pop._contagem, Counter classe -> n)."""
import pytest
from PySide6.QtCore import Qt

from openbim_app import arvore_painel
from test_f2_s01_c6_oraculo import _pastas_isoladas, _renomear_texto, tela  # noqa: F401  (fixtures)


@pytest.fixture
def c7b(tela, monkeypatch):  # noqa: F811
    chamadas = []
    for obj, nome in ((arvore_painel, "construir_arvore"), (arvore_painel, "montar_arvore_sessao"),
                      (arvore_painel.PainelModelo, "carregar_sessao"), (arvore_painel.PainelModelo, "carregar_arquivo")):
        orig = getattr(obj, nome)
        monkeypatch.setattr(obj, nome, lambda *a, _o=orig, _n=nome, **k: (chamadas.append(_n), _o(*a, **k))[1])
    tela.montagens = chamadas
    assert tela.w.painel_modelo._raiz_original is not None, "controle: árvore pronta na abertura"
    return tela


def _no(w, guid):  # texto do nó na árvore (None se ausente)
    m = w.painel_modelo.modelo_arvore()
    idx = m.indices_para_guids([guid])
    return m.data(idx[0], Qt.ItemDataRole.DisplayRole) if idx else None


def _pasta(w, guids):  # textos dos itens da pasta "P" (criada com guids)
    sp = w.painel_modelo.sessao_pastas
    sp.adicionar_itens(sp.criar("P"), guids)
    mod = w.painel_modelo.painel_pastas.modelo
    return lambda: [mod.item(0).child(i).text() for i in range(mod.item(0).rowCount())]


def test_01_apagar_tira_nos_sem_remontar_e_desfazer_devolve(c7b):
    w, g = c7b.w, c7b.g
    mortos = ("A", "Porta1", "Porta2")
    assert all(_no(w, g[n]) for n in (*mortos, "B"))
    c7b.sel("A"); w.apagar_selecao()  # noqa: E702
    assert all(_no(w, g[n]) is None for n in mortos) and _no(w, g["B"]), "só os apagados saem"
    w.action_desfazer.trigger()
    assert all(_no(w, g[n]) for n in mortos), "desfazer devolve"
    w.action_refazer.trigger()
    assert all(_no(w, g[n]) is None for n in mortos)
    assert c7b.montagens == [], "a árvore não é remontada a cada edição (Ctrl+S ficaria sem prazo)"


def test_02_renomear_troca_o_texto_do_no_e_desfazer_volta(c7b, monkeypatch):
    w, g = c7b.w, c7b.g
    _renomear_texto(monkeypatch, ("Parede Nova", True))
    w.renomear_guid(g["B"])
    assert _no(w, g["B"]).startswith("Parede Nova") and _no(w, g["C"]).startswith("C")
    w.action_desfazer.trigger()
    assert _no(w, g["B"]).startswith("B")
    assert c7b.montagens == []


def test_03_pasta_mostra_sem_modelo_e_novo_nome(c7b, monkeypatch):
    w, g = c7b.w, c7b.g
    itens = _pasta(w, [g["A"], g["B"]])
    assert itens() == ["A", "B"]
    c7b.sel("A"); w.apagar_selecao()  # noqa: E702
    a, b = itens()
    assert "(sem modelo)" in a and b == "B"
    w.action_desfazer.trigger()
    assert itens() == ["A", "B"], "desfazer tira o sem modelo"
    _renomear_texto(monkeypatch, ("Parede Nova", True))
    w.renomear_guid(g["B"])
    assert itens() == ["A", "Parede Nova"]
    w.action_desfazer.trigger()
    assert itens() == ["A", "B"]


def test_04_ficha_limpa_ao_apagar_a_selecionada_e_refeita_ao_renomear(c7b, monkeypatch):
    w, g = c7b.w, c7b.g
    c7b.sel("B")
    assert w.painel_propriedades._ficha is not None and w.painel_propriedades._ficha.nome == "B", "controle"
    _renomear_texto(monkeypatch, ("Parede Nova", True))
    w.renomear_guid(g["B"])
    assert w.painel_propriedades._ficha.nome == "Parede Nova"
    w.action_desfazer.trigger()
    assert w.painel_propriedades._ficha.nome == "B"
    w.apagar_selecao()
    assert w.painel_propriedades._ficha is None, "peça selecionada apagada: ficha limpa"


def test_05_camadas_nao_contam_apagados(c7b):
    w, g = c7b.w, c7b.g
    antes = dict(w.controle_visibilidade.popover()._contagem)
    assert antes["IfcWall"] == 3 and antes["IfcDoor"] == 2, "controle"
    c7b.sel("A"); w.apagar_selecao()  # noqa: E702
    pop = w.controle_visibilidade.popover()
    assert pop._contagem["IfcWall"] == 2 and pop._contagem.get("IfcDoor", 0) == 0
    w.action_desfazer.trigger()
    assert dict(w.controle_visibilidade.popover()._contagem) == antes
