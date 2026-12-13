# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C5a (parte 2 de 3: diálogo; ler_comprimento na parte 1, menu na 3; sonnet, sessão própria): painel Níveis. Cartão F2-S03-C5a critérios 1 a 8; spec F2-S03 §2.4, §2.6, §3.1.
O critério 9 (prints) e o `*` no título (já vem do `_projeto_modificado`) ficam fora do teste. Hoje: ModuleNotFoundError (sem dialogo_niveis).
CONTRATO (nomes fixados aqui; o implementador não muda este arquivo):
  unidades.ler_comprimento(texto, simbolo) -> float, número NA unidade `simbolo` (sem converter). Aceita "3,5", "3.5", "+3,50", "-1,2",
      espaços nas pontas e o próprio símbolo no fim ("3,5 m"). ValueError: vazio, "abc", "1,2,3" e símbolo de outra unidade ("3,5 cm" com m).
  dialogo_niveis.DialogoNiveis(sessao, historico, simbolo, metros_por_unidade, *, selecionado=None, parent=None, avisar=None, confirmar=None)
      QDialog modal. simbolo e metros_por_unidade são a unidade MOSTRADA (de unidades.unidade_mostrada); a cota no arquivo segue a do IFC.
      avisar(texto) e confirmar(texto) -> bool são as caixas (injetadas; sem QMessageBox real nos testes). Atributos (objectName igual):
      tabela_niveis (QTableWidget, linhas do mais alto ao mais baixo; colunas 0 Nº, 1 Nome, 2 Cota, 3 Altura; item.setText na coluna 1, 2
      ou 3 edita e recalcula a tabela toda; a Altura da linha mais alta fica vazia e sem ItemIsEditable), btn_ok, btn_cancelar,
      btn_inserir_acima, btn_inserir_abaixo (inserem junto da linha selecionada), modo_so_este (marcado ao abrir), modo_este_e_cima (QRadioButton),
      rotulo_previa (QLabel ao vivo: "N elementos serão movidos" quando N > 0).
      dialogo.motivo(linha, coluna) -> str: "" se a célula é válida; senão o motivo (célula vermelha), com o intervalo permitido quando o
      erro é de intervalo. Há célula inválida: btn_ok desligado. Cota mostrada com sinal e casas da unidade ("+3,00", "0,00", "-1,20").
      OK: monta o plano, niveis.previa; se N > 0 movidos, confirmar("... N elementos serão movidos ..."); False = nada aplicado e o painel
      segue aberto; senão niveis.aplicar (chamado como `niveis.aplicar(...)`, atributo do módulo) e accept(). ModeloOcupado: avisar("Modelo
      ocupado, tente novamente"), o painel segue aberto com o digitado. Cancelar e Esc: reject(), nada gravado."""
import ifcopenshell.api
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo, plantas  # noqa: F401  (novo: fixture)
from openbim_app import niveis as N
from openbim_app.localidade import criar_aplicacao

COBERTURA, TERREO = 0, 1  # linhas (de cima para baixo)
NOME, COTA, ALTURA = 1, 2, 3


@pytest.fixture(scope="module")
def qapp():
    return criar_aplicacao([])


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))


class Caixas:
    def __init__(self, resposta=True):
        self.avisos, self.perguntas, self.resposta = [], [], resposta

    def avisar(self, t):
        self.avisos.append(t)

    def confirmar(self, t):
        self.perguntas.append(t)
        return self.resposta


def painel(m, qapp, simbolo="m", mpu=1.0, resposta=True, **kw):
    from openbim_app.dialogo_niveis import DialogoNiveis
    c = Caixas(resposta)
    d = DialogoNiveis(m.s, m.h, simbolo, mpu, avisar=c.avisar, confirmar=c.confirmar, **kw)
    return d, c


def aberto(k=1000, pecas=0, **kw):
    f = casa(**kw)
    terreo = next(n for n in f.by_type("IfcBuildingStorey") if n.Name == "Térreo")
    for _ in range(pecas):
        w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name="P")
        ifcopenshell.api.run("spatial.assign_container", f, products=[w], relating_structure=terreo)
    return f


def cotas(m):  # {nome: cota no arquivo}
    with m.s.ler() as f:
        return {n.nome: n.cota for n in N.ler_niveis(f)}


def cel(d, l, c):
    return d.tabela_niveis.item(l, c).text()


def digitar(d, l, c, t):
    d.tabela_niveis.item(l, c).setText(t)


def test_01_valores_e_unidade(novo, qapp):
    m = novo(aberto(), 1000)
    d, _ = painel(m, qapp)
    assert [cel(d, COBERTURA, c) for c in (NOME, COTA, ALTURA)] == ["Cobertura", "+3,00", ""]
    assert [cel(d, TERREO, c) for c in (NOME, COTA, ALTURA)] == ["Térreo", "0,00", "3,00"]
    assert not d.tabela_niveis.item(COBERTURA, ALTURA).flags() & Qt.ItemFlag.ItemIsEditable
    assert d.modo_so_este.isChecked() and not d.modo_este_e_cima.isChecked() and d.btn_ok.isEnabled()
    d2, _ = painel(m, qapp, "cm", 0.01)
    assert (cel(d2, COBERTURA, COTA), cel(d2, TERREO, COTA), cel(d2, TERREO, ALTURA)) == ("+300,0", "0,0", "300,0")


def test_02_digitar_cota_ok_e_desfazer(novo, qapp):
    m = novo(aberto(), 1000)
    d, c = painel(m, qapp)
    digitar(d, COBERTURA, COTA, "3,5")
    assert cel(d, COBERTURA, COTA) == "+3,50" and cotas(m)["Cobertura"] == 3000 and not m.h.pode_desfazer  # nada grava antes do OK
    d.btn_ok.click()
    assert d.result() == QDialog.DialogCode.Accepted and cotas(m)["Cobertura"] == pytest.approx(3500) and len(c.perguntas) == 1 and "1 elemento" in c.perguntas[0]
    with m.s.escrever() as esc:
        m.h.desfazer(esc)
    assert cotas(m)["Cobertura"] == pytest.approx(3000) and not m.h.pode_desfazer


def test_03_modo_so_este_e_este_e_cima(novo, qapp):
    m = novo(aberto(), 1000)
    d, _ = painel(m, qapp)
    digitar(d, TERREO, COTA, "3")
    assert "3,00" in d.motivo(TERREO, COTA) and not d.btn_ok.isEnabled()
    digitar(d, TERREO, COTA, "1")
    assert d.motivo(TERREO, COTA) == "" and d.btn_ok.isEnabled() and cel(d, COBERTURA, COTA) == "+3,00"
    d2, _ = painel(m, qapp)
    d2.modo_este_e_cima.setChecked(True)
    digitar(d2, TERREO, COTA, "1")
    assert cel(d2, COBERTURA, COTA) == "+4,00" and d2.btn_ok.isEnabled()
    d2.btn_ok.click()
    assert cotas(m) == {"Térreo": pytest.approx(1000), "Cobertura": pytest.approx(4000)}


def test_04_altura(novo, qapp):
    m = novo(aberto(), 1000)
    d, _ = painel(m, qapp)
    digitar(d, TERREO, ALTURA, "2,80")
    assert cel(d, COBERTURA, COTA) == "+2,80" and d.btn_ok.isEnabled()
    d.btn_ok.click()
    assert cotas(m)["Cobertura"] == pytest.approx(2800)
    for ruim in ("0", "-1"):
        d2, _ = painel(m, qapp)
        digitar(d2, TERREO, ALTURA, ruim)
        assert d2.motivo(TERREO, ALTURA) != "" and not d2.btn_ok.isEnabled()


def test_05_inserir_nivel_acima(novo, qapp):
    m = novo(aberto(), 1000)
    with m.s.ler() as f:
        t = next(n for n in f.by_type("IfcBuildingStorey") if n.Name == "Térreo")
        assert len(plantas(f, t)) >= 1
    antes = m.foto()
    d, _ = painel(m, qapp)
    d.tabela_niveis.selectRow(TERREO)
    d.btn_inserir_acima.click()
    assert d.tabela_niveis.rowCount() == 3 and [cel(d, 1, NOME), cel(d, 1, COTA)] == ["Novo nível", "+1,50"]
    d.btn_ok.click()
    with m.s.ler() as f:
        novo_n = next(n for n in f.by_type("IfcBuildingStorey") if n.Name == "Novo nível")
        assert len(plantas(f, novo_n)) == 1
    assert cotas(m)["Novo nível"] == pytest.approx(1500)
    with m.s.escrever() as esc:  # um só passo
        m.h.desfazer(esc)
    assert not m.h.pode_desfazer and m.foto() == antes


def test_06_celula_invalida_na_tela(novo, qapp):
    d, _ = painel(novo(aberto(), 1000), qapp)
    digitar(d, COBERTURA, COTA, "abc")
    assert d.motivo(COBERTURA, COTA) != "" and not d.btn_ok.isEnabled()
