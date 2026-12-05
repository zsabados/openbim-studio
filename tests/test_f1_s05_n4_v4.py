# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N4 (refeita pelo desenho v4, 05/12): oraculo das pecas de tela da visibilidade (escrito pelo lider).

Desenho: docs/design/s09/v4/janelas/08-camadas-e-por-que-nao-vejo.md. Tres pecas, sem painel lateral:
1. PopoverCamadas: lista de categorias com caixa de marcar (marcada = aparece), contagem, busca, "Mostrar tudo".
2. InspetorPorQueNaoVejo: janela flutuante com um cartao por motivo e o botao de acao de cada um.
3. menu_contexto: Ocultar, Isolar, Transparencia, "Por que nao vejo isto?", Mostrar tudo.
Nada muda no projeto sem clique explicito. Nada aqui liga ao 3D (outra tarefa).
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_ui import InspetorPorQueNaoVejo, PopoverCamadas, menu_contexto

# guid -> (nome, classe)
ELEM = {"a": ("Parede 1", "IfcWall"), "b": ("Parede 2", "IfcWall"), "c": ("Porta 1", "IfcDoor"),
        "d": ("Laje 1", "IfcSlab"), "e": ("Sofa", "IfcFurniture")}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _vis(com_desenho=tuple(ELEM)):
    return Visibilidade({g: c for g, (_, c) in ELEM.items()}, com_desenho=com_desenho)


def _avisos(w):
    lista = []
    w.mudou.connect(lambda: lista.append(1))
    return lista


# ---------- motor: mostrar_tudo ----------
def test_mostrar_tudo_limpa_ocultar_categoria_e_isolamento_mas_nao_a_transparencia():
    v = _vis()
    v.ocultar_elementos(["a"]); v.ocultar_categoria("IfcDoor"); v.isolar(["b", "d"])
    v.definir_transparencia(["d"], 0.5)
    n = v.versao
    v.mostrar_tudo()
    assert v.ocultos() == frozenset() and v.transparentes() == {"d": 0.5} and v.versao == n + 1
    v.mostrar_tudo()  # nada a limpar: nada muda
    assert v.versao == n + 1


def test_limpar_isolamento_no_motor():
    v = _vis()
    v.isolar(["a"])
    n = v.versao
    v.limpar_isolamento()
    assert v.ocultos() == frozenset() and v.versao == n + 1
    v.limpar_isolamento()
    assert v.versao == n + 1


# ---------- popover Camadas ----------
def _linhas(p):
    return [(p.lista.item(i).text(), p.lista.item(i).data(Qt.ItemDataRole.UserRole), p.lista.item(i).checkState())
            for i in range(p.lista.count()) if not p.lista.item(i).isHidden()]


def test_popover_lista_categorias_por_contagem_e_marcadas(qapp):
    v = _vis()
    p = PopoverCamadas(v, ELEM); p.show()
    linhas = _linhas(p)
    assert linhas[0][1] == "IfcWall"  # 2 elementos: primeiro
    assert {c for _, c, _ in linhas} == {"IfcWall", "IfcDoor", "IfcSlab", "IfcFurniture"}
    assert all(est == Qt.CheckState.Checked for _, _, est in linhas)
    assert p.rotulo_contagem("IfcWall") == "2" and p.rotulo_contagem("IfcDoor") == "1"
    assert "Paredes" in linhas[0][0]


def test_desmarcar_categoria_oculta_e_avisa_uma_vez(qapp):
    v = _vis()
    p = PopoverCamadas(v, ELEM); p.show()
    avisos = _avisos(p)
    item = next(p.lista.item(i) for i in range(p.lista.count()) if p.lista.item(i).data(Qt.ItemDataRole.UserRole) == "IfcWall")
    item.setCheckState(Qt.CheckState.Unchecked)
    assert v.ocultos() == {"a", "b"} and len(avisos) == 1
    assert p.rotulo_contagem("IfcWall") == "2 ocultos"
    item.setCheckState(Qt.CheckState.Checked)
    assert v.ocultos() == frozenset() and len(avisos) == 2
    assert p.rotulo_contagem("IfcWall") == "2"


def test_busca_filtra_categorias_ignorando_acento_e_caixa(qapp):
    v = _vis()
    p = PopoverCamadas(v, ELEM); p.show()
    p.campo_busca.setText("PAREDE")
    assert [c for _, c, _ in _linhas(p)] == ["IfcWall"]
    p.campo_busca.setText("")
    assert len(_linhas(p)) == 4


def test_mostrar_tudo_do_popover(qapp):
    v = _vis()
    v.ocultar_categoria("IfcDoor"); v.ocultar_elementos(["a"])
    p = PopoverCamadas(v, ELEM); p.show()
    avisos = _avisos(p)
    assert p.btn_mostrar_tudo.isEnabled()
    p.btn_mostrar_tudo.click()
    assert v.ocultos() == frozenset() and len(avisos) == 1
    assert not p.btn_mostrar_tudo.isEnabled()
    assert all(est == Qt.CheckState.Checked for _, _, est in _linhas(p))


def test_popover_acompanha_mudanca_externa_com_atualizar(qapp):
    v = _vis()
    p = PopoverCamadas(v, ELEM); p.show()
    v.ocultar_categoria("IfcSlab")
    p.atualizar()
    est = {c: e for _, c, e in _linhas(p)}
    assert est["IfcSlab"] == Qt.CheckState.Unchecked and est["IfcWall"] == Qt.CheckState.Checked


# ---------- inspetor Por que nao vejo isto? ----------
def test_inspetor_um_cartao_por_motivo_na_ordem(qapp):
    v = _vis()
    v.ocultar_categoria("IfcFurniture"); v.ocultar_elementos(["e"]); v.isolar(["a"])
    w = InspetorPorQueNaoVejo(v, ELEM)
    w.mostrar("e")
    assert w.isVisible()
    assert "Sofa" in w.lbl_titulo.text()
    t = w.textos_motivos()
    assert len(t) == 3 and "categoria" in t[0].lower() and "isol" in t[2].lower()
    assert len(w.botoes_acao()) == 3 and w.resolvidos() == [False, False, False]
    assert "1 de 3" in w.titulos_cartoes()[0]


def test_inspetor_botao_resolve_so_o_seu_motivo_e_marca_resolvido(qapp):
    v = _vis()
    v.ocultar_categoria("IfcFurniture"); v.ocultar_elementos(["e"])
    w = InspetorPorQueNaoVejo(v, ELEM)
    avisos = _avisos(w)
    w.mostrar("e")
    w.botoes_acao()[0].click()  # categoria
    assert v.ocultos() == {"e"} and len(avisos) == 1
    assert w.resolvidos() == [True, False]
    w.botoes_acao()[1].click()  # elemento
    assert v.ocultos() == frozenset() and len(avisos) == 2
    assert w.resolvidos() == [True, True]


def test_inspetor_isolamento_e_nenhum_bloqueio_e_sem_geometria(qapp):
    v = _vis(com_desenho=("a", "b", "c", "d"))
    w = InspetorPorQueNaoVejo(v, ELEM)
    v.isolar(["a"])
    w.mostrar("c")
    w.botoes_acao()[0].click()
    assert v.ocultos() == frozenset()
    w.mostrar("a")  # visivel e com desenho
    assert len(w.textos_motivos()) == 1 and "nada" in w.textos_motivos()[0].lower()
    w.mostrar("e")  # sem geometria
    assert len(w.textos_motivos()) == 1 and w.botoes_acao() == []


def test_inspetor_esc_fecha_e_nao_muda_nada(qapp):
    v = _vis()
    v.ocultar_elementos(["a"])
    w = InspetorPorQueNaoVejo(v, ELEM)
    w.mostrar("a")
    n = v.versao
    QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert not w.isVisible() and v.versao == n


# ---------- menu de contexto ----------
def _acoes(menu):
    out = {}
    for a in menu.actions():
        if a.menu():
            for b in a.menu().actions():
                out[f"{a.text()}>{b.text()}"] = b
        elif a.text():
            out[a.text()] = a
    return out


def test_menu_um_elemento_tem_as_entradas_esperadas(qapp):
    v = _vis()
    m = menu_contexto(v, ELEM, ["a"], ao_mudar=lambda: None, ao_por_que=lambda g: None)
    t = _acoes(m)
    assert {"Ocultar elemento", "Ocultar categoria Paredes", "Isolar elemento", "Isolar categoria Paredes",
            "Por que não vejo isto?", "Mostrar tudo"} <= set(t)
    assert {"Transparência>100% (opaco)", "Transparência>75%", "Transparência>50%", "Transparência>25%"} <= set(t)
    assert not t["Mostrar tudo"].isEnabled()


def test_menu_acoes_chamam_o_motor_e_o_callback(qapp):
    v = _vis()
    chamadas = []
    pq = []
    m = menu_contexto(v, ELEM, ["a", "b"], ao_mudar=lambda: chamadas.append(1), ao_por_que=pq.append)
    t = _acoes(m)
    assert "Por que não vejo isto?" not in t  # so com um elemento
    assert "Ocultar elementos" in t and "Isolar elementos" in t
    t["Ocultar elementos"].trigger()
    assert v.ocultos() == {"a", "b"} and len(chamadas) == 1
    t2 = _acoes(menu_contexto(v, ELEM, ["a", "b"], ao_mudar=lambda: chamadas.append(1), ao_por_que=pq.append))
    assert "Mostrar elementos" in t2 and "Ocultar elementos" not in t2
    t2["Mostrar elementos"].trigger()
    assert v.ocultos() == frozenset()
    _acoes(menu_contexto(v, ELEM, ["a", "b"], ao_mudar=lambda: chamadas.append(1), ao_por_que=pq.append))["Transparência>50%"].trigger()
    assert v.transparentes() == {"a": 0.5, "b": 0.5}
    _acoes(menu_contexto(v, ELEM, ["a"], ao_mudar=lambda: chamadas.append(1), ao_por_que=pq.append))["Transparência>100% (opaco)"].trigger()
    assert v.transparentes() == {"b": 0.5}


def test_menu_categoria_isolar_e_por_que(qapp):
    v = _vis()
    pq = []
    m = menu_contexto(v, ELEM, ["c"], ao_mudar=lambda: None, ao_por_que=pq.append)
    t = _acoes(m)
    t["Isolar categoria Portas"].trigger()
    assert v.ocultos() == {"a", "b", "d", "e"}
    t["Por que não vejo isto?"].trigger()
    assert pq == ["c"]
    m2 = menu_contexto(v, ELEM, ["c"], ao_mudar=lambda: None, ao_por_que=pq.append)
    t2 = _acoes(m2)
    assert t2["Mostrar tudo"].isEnabled()
    t2["Mostrar tudo"].trigger()
    assert v.ocultos() == frozenset()


def test_menu_mistura_de_categorias_sem_entradas_de_categoria(qapp):
    v = _vis()
    t = _acoes(menu_contexto(v, ELEM, ["a", "c"], ao_mudar=lambda: None, ao_por_que=lambda g: None))
    assert not any(k.startswith("Ocultar categoria") or k.startswith("Isolar categoria") for k in t)
