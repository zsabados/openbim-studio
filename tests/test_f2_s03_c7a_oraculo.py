# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C7a (sonnet, sessão própria): janela Eixos. Cartão F2-S03-C7a critérios 1 a 5; spec F2-S03 §2.7, §3.2.
O critério 6 (prints) fica fora do teste. Hoje: ModuleNotFoundError (sem dialogo_eixos).
CONTRATO (nomes fixados aqui; o implementador não muda este arquivo):
  dialogo_eixos.DialogoEixos(sessao, historico, simbolo, metros_por_unidade, *, parent=None, avisar=None)
      QDialog modal. simbolo e metros_por_unidade: unidade MOSTRADA (de unidades.unidade_mostrada). avisar(texto) é a caixa (injetada).
      d.modo: "criar" (sem IfcGrid), "editar" (grade nossa, eixos.ler_grade(...).editavel) ou "fora" (grade não editável).
      windowTitle "Criar grade" / "Editar grade". Aplica por `eixos.aplicar_grade(...)` (atributo do módulo; posições em metros: valor
      mostrado x metros_por_unidade) e accept(). Cancelar e Esc: reject(), nada gravado.
      Modo criar: qtd_letras, esp_letras, qtd_numeros, esp_numeros (QLineEdit; quantidade inteira de 0 a 50, espaçamento > 0 na unidade
      mostrada, aceita vírgula/ponto e símbolo no fim). btn_criar é o mesmo objeto que btn_ok. Letras A, B, C... e números 1, 2, ...
      começam em posição 0.
      Modo editar: tabela_eixos (QTableWidget; colunas 0 Direção "Letras"/"Números", 1 Nome, 2 Posição; linhas: letras na ordem do arquivo,
      depois números; Posição = distância desde o primeiro eixo da direção, na unidade mostrada ("0,00", "3,50"); setText em 1 ou 2 edita).
      btn_acrescentar: eixo no fim da direção da linha selecionada (sem seleção: Números), nome = eixos.nome_seguinte, posição = último
      + o último espaçamento. btn_apagar_eixo: tira a linha selecionada.
      motivo(campo) para os campos do modo criar (str: "qtd_numeros", "esp_letras"...), motivo(linha, coluna) para a tabela: "" se válido,
      senão o motivo (célula vermelha). Qualquer motivo != "": btn_ok desligado. Nome repetido (nas duas direções) marca todas as células repetidas.
      Modo fora: avisar(texto com "outro programa") ao abrir; tabela_eixos, btn_acrescentar, btn_apagar_eixo e btn_ok desligados.
  MainWindow: acao_eixos (QAction "Eixos…" no menu "Modelo"; ligada só com _edicao_ligada, atualizada por _atualizar_menu_editar);
      abrir_eixos(): main_window.DialogoEixos(pr.sessao, pr.historico, simbolo, metros_por_unidade, parent=self).exec()."""
import ifcopenshell.guid
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog
from types import SimpleNamespace

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo: fixture)
from openbim_app import eixos as E
from openbim_app.localidade import criar_aplicacao
from openbim_app.lateral import Lateral

LETRA_A, LETRA_C, NUM_1, NUM_2, NUM_4 = 0, 2, 3, 4, 6  # linhas da tabela com a grade 3 x 4
DIR, NOME, POS = 0, 1, 2


@pytest.fixture(scope="module")
def qapp():
    return criar_aplicacao([])


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))


def painel(m, simbolo="m", mpu=1.0):
    from openbim_app.dialogo_eixos import DialogoEixos
    avisos = []
    return DialogoEixos(m.s, m.h, simbolo, mpu, avisar=avisos.append), avisos


def grade(m):
    with m.s.ler() as f:
        g = E.ler_grade(f)
        return None if g is None else ([(e.nome, round(e.posicao, 6)) for e in g.eixos_u], [(e.nome, round(e.posicao, 6)) for e in g.eixos_v])


def criar(m, qn="4", en="3,50", ql="3", el="4,00", **kw):
    d, av = painel(m, **kw)
    for campo, t in (("qtd_numeros", qn), ("esp_numeros", en), ("qtd_letras", ql), ("esp_letras", el)):
        getattr(d, campo).setText(t)
    return d, av


def desfazer(m):
    with m.s.escrever() as esc:
        m.h.desfazer(esc)


def com_grade(novo):
    m = novo(casa(), 1000)
    d, _ = criar(m)
    d.btn_criar.click()
    return m


def cel(d, l, c):
    return d.tabela_eixos.item(l, c).text()


def digitar(d, l, c, t):
    d.tabela_eixos.item(l, c).setText(t)


def test_01_criar_grade_e_desfazer(novo, qapp):
    m = novo(casa(), 1000)
    d, av = criar(m)
    assert d.modo == "criar" and d.windowTitle() == "Criar grade" and d.btn_criar is d.btn_ok and d.btn_ok.isEnabled()
    assert grade(m) is None and not m.h.pode_desfazer  # nada grava antes do OK
    d.btn_criar.click()
    assert d.result() == QDialog.DialogCode.Accepted and av == []
    assert grade(m) == ([("A", 0.0), ("B", 4.0), ("C", 8.0)], [("1", 0.0), ("2", 3.5), ("3", 7.0), ("4", 10.5)])
    assert m.h.rotulo_desfazer == "Criar grade"
    desfazer(m)
    assert grade(m) is None and not m.h.pode_desfazer
    d2, _ = criar(m, "2", "350", "2", "400 cm", simbolo="cm", mpu=0.01)  # unidade mostrada vale na digitação
    d2.btn_criar.click()
    assert grade(m) == ([("A", 0.0), ("B", 4.0)], [("1", 0.0), ("2", 3.5)])


def test_02_editar_grade_num_passo(novo, qapp):
    m = com_grade(novo)
    antes = m.foto()
    d, _ = painel(m)
    assert d.modo == "editar" and d.windowTitle() == "Editar grade" and d.tabela_eixos.rowCount() == 7
    assert [cel(d, i, NOME) for i in range(7)] == ["A", "B", "C", "1", "2", "3", "4"]
    assert [cel(d, i, POS) for i in range(7)] == ["0,00", "4,00", "8,00", "0,00", "3,50", "7,00", "10,50"]
    assert [cel(d, LETRA_A, DIR), cel(d, NUM_1, DIR)] == ["Letras", "Números"]
    d2, _ = painel(m, "cm", 0.01)
    assert cel(d2, NUM_2, POS) == "350,0"
    digitar(d, NUM_2, POS, "4")
    d.tabela_eixos.selectRow(NUM_4)
    d.btn_acrescentar.click()
    assert d.tabela_eixos.rowCount() == 8 and [cel(d, 7, c) for c in (DIR, NOME, POS)] == ["Números", "5", "14,00"]
    assert grade(m)[1][1] == ("2", 3.5)  # nada grava antes do OK
    d.btn_ok.click()
    assert d.result() == QDialog.DialogCode.Accepted and m.h.rotulo_desfazer == "Editar grade"
    assert grade(m)[0] == [("A", 0.0), ("B", 4.0), ("C", 8.0)]
    assert grade(m)[1] == [("1", 0.0), ("2", 4.0), ("3", 7.0), ("4", 10.5), ("5", 14.0)]
    desfazer(m)  # um passo só
    assert m.foto() == antes
    d3, _ = painel(m)
    d3.tabela_eixos.selectRow(LETRA_C)
    d3.btn_apagar_eixo.click()
    assert d3.tabela_eixos.rowCount() == 6 and [cel(d3, i, NOME) for i in range(2)] == ["A", "B"]
    d3.btn_cancelar.click()
    assert d3.result() == QDialog.DialogCode.Rejected and m.foto() == antes


def test_03_campos_invalidos(novo, qapp):
    m = com_grade(novo)
    d, _ = painel(m)
    digitar(d, NUM_1, NOME, "A")  # repete o nome de uma letra: as duas células ficam vermelhas
    assert d.motivo(NUM_1, NOME) != "" and d.motivo(LETRA_A, NOME) != "" and d.motivo(NUM_2, NOME) == "" and not d.btn_ok.isEnabled()
    digitar(d, NUM_1, NOME, "9")
    assert d.motivo(NUM_1, NOME) == "" and d.motivo(LETRA_A, NOME) == "" and d.btn_ok.isEnabled()
    digitar(d, NUM_2, POS, "abc")
    assert d.motivo(NUM_2, POS) != "" and not d.btn_ok.isEnabled()
    digitar(d, NUM_2, POS, "3,5 m")
    assert d.motivo(NUM_2, POS) == "" and d.btn_ok.isEnabled()
    desfazer(m)  # a grade criada por com_grade
    for campo, ruim in (("qtd_numeros", "51"), ("qtd_numeros", "-1"), ("qtd_letras", "abc"), ("esp_letras", "0"), ("esp_numeros", "-2")):
        d2, _ = criar(m)
        assert d2.motivo(campo) == "" and d2.btn_ok.isEnabled()
        getattr(d2, campo).setText(ruim)
        assert d2.motivo(campo) != "" and not d2.btn_ok.isEnabled()
    d3, _ = criar(m, qn="50", ql="50")
    assert d3.motivo("qtd_numeros") == "" and d3.btn_ok.isEnabled()
    d3.show()
    d3.qtd_letras.setText("99")
    QTest.keyClick(d3, Qt.Key.Key_Escape)
    assert d3.result() == QDialog.DialogCode.Rejected and grade(m) is None


def test_04_grade_de_fora(novo, qapp):
    f = casa()
    eixo = lambda n: f.createIfcGridAxis(n, None, True)  # noqa: E731  (sem polilinha: não editável)
    f.create_entity("IfcGrid", GlobalId=ifcopenshell.guid.new(), UAxes=[eixo("A")], VAxes=[eixo("1")])
    m = novo(f, 1000)
    antes = m.foto()
    d, av = painel(m)
    assert d.modo == "fora" and len(av) == 1 and "outro programa" in av[0]
    assert not any(w.isEnabled() for w in (d.tabela_eixos, d.btn_acrescentar, d.btn_apagar_eixo, d.btn_ok))
    d.btn_ok.click()
    assert d.result() != QDialog.DialogCode.Accepted and m.foto() == antes and not m.h.pode_desfazer


@pytest.fixture
def janela(qapp, novo, monkeypatch):
    import openbim_app.main_window as MW
    chamadas = []

    class Falso:
        def __init__(self, *a, **k):
            chamadas.append((a, k))

        def exec(self):
            return 1
    monkeypatch.setattr(MW, "DialogoEixos", Falso, raising=False)
    f = casa()
    m = novo(f, 1)
    w = MW.MainWindow()
    w.projeto = SimpleNamespace(sessao=m.s, historico=m.h, lateral=Lateral(), arquivo=f, somente_leitura=False, autosave=object())
    w._atualizar_menu_editar()
    yield w, m, chamadas
    w.projeto = None
    w.close()


def test_05_menu_modelo_estados_e_abertura(janela, monkeypatch):
    w, m, chamadas = janela
    menu = next(a.menu() for a in w.menuBar().actions() if "Modelo" in a.text())
    assert w.acao_eixos in menu.actions() and w.acao_eixos.text() == "Eixos…" and w.acao_eixos.isEnabled()
    w.acao_eixos.trigger()
    (a, k), = chamadas
    assert a[:4] == (m.s, m.h, "m", 1.0) and k.get("parent") is w
    w.projeto.somente_leitura = True
    w._atualizar_menu_editar()
    assert not w.acao_eixos.isEnabled()
    w.projeto.somente_leitura = False
    monkeypatch.setattr(w, "abertura_em_curso", lambda: True)
    w._atualizar_menu_editar()
    assert not w.acao_eixos.isEnabled()
    monkeypatch.undo()
    w.projeto = None
    w._atualizar_menu_editar()
    assert not w.acao_eixos.isEnabled()
