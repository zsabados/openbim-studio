# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C5b (sonnet, sessão própria): apagar nível no painel Níveis e pergunta das peças. Cartão F2-S03-C5b critérios 1 a 4 (o 5 são prints);
spec F2-S03 §2.5 e §3.1. Hoje: AttributeError (sem btn_apagar_nivel) e ImportError (sem APAGAR_JUNTO).
CONTRATO novo (o C5a segue valendo; o implementador não muda este arquivo):
  DialogoNiveis.btn_apagar_nivel (QPushButton "Apagar nível"): tira a linha selecionada da tabela (nada gravado ainda). Desligado quando só resta 1 nível.
  DialogoNiveis(..., escolher_destino=None): escolher_destino(nome_apagado, n_pecas, nomes_destino) -> str | APAGAR_JUNTO | None.
      Chamada no OK, uma vez por nível apagado que tem peças (n_pecas = dependentes que não são vistas de planta); nomes_destino = nomes dos
      níveis que ficam. Retorna o nome do destino (Apagar(nivel, destino)), `dialogo_niveis.APAGAR_JUNTO` (Apagar(nivel, None)) ou None = Cancelar:
      nada aplicado e o painel segue aberto. Nível sem peças: NÃO chama escolher_destino; apaga direto.
  confirmar(texto)->bool (já existe): com apagados > 0 pergunta "... N elementos serão apagados ..." ("1 elemento será apagado" no singular).
      False = nada aplicado, painel aberto. Mover para outro nível não pede essa confirmação."""
import ifcopenshell.api
import ifcopenshell.util.element as E
import ifcopenshell.util.placement as P
import numpy
import pytest
from PySide6.QtWidgets import QDialog

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, mover, novo, plantas  # noqa: F401  (novo: fixture)
from test_f2_s03_c5a2_oraculo import Caixas, COBERTURA, TERREO, _isolar, cotas, qapp  # noqa: F401


def com_parede():
    f = casa()
    terreo = next(n for n in f.by_type("IfcBuildingStorey") if n.Name == "Térreo")
    w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name="P")
    ifcopenshell.api.run("geometry.edit_object_placement", f, product=w, matrix=numpy.array(
        [[1, 0, 0, 1000.0], [0, 1, 0, 2000.0], [0, 0, 1, 500.0], [0, 0, 0, 1]]))
    ifcopenshell.api.run("spatial.assign_container", f, products=[w], relating_structure=terreo)
    return f


def painel(m, resposta=True, destino=None):
    from openbim_app.dialogo_niveis import DialogoNiveis
    c, chamadas = Caixas(resposta), []

    def escolher(*a):
        chamadas.append(a)
        return destino
    d = DialogoNiveis(m.s, m.h, "mm", 0.001, avisar=c.avisar, confirmar=c.confirmar, escolher_destino=escolher)
    return d, c, chamadas


def apagar_linha(d, linha):
    d.tabela_niveis.selectRow(linha)
    d.btn_apagar_nivel.click()


def parede(m):
    return next(iter(m.f.by_type("IfcWall")), None)


def mundo(w):
    return P.get_local_placement(w.ObjectPlacement)


def nome_do_nivel(w):
    return E.get_container(w).Name


def test_01_mover_para_cobertura(novo, qapp):
    m = novo(com_parede())
    antes = mundo(parede(m))
    d, c, ch = painel(m, destino="Cobertura")
    apagar_linha(d, TERREO)
    assert ch == []  # a pergunta só vem no OK
    d.btn_ok.click()
    assert ch == [("Térreo", 1, ["Cobertura"])] and d.result() == QDialog.DialogCode.Accepted
    assert list(cotas(m)) == ["Cobertura"] and nome_do_nivel(parede(m)) == "Cobertura"
    assert numpy.allclose(mundo(parede(m)), antes) and not any("apagado" in p for p in c.perguntas)
    mover(m, True)  # Ctrl+Z: um passo só
    assert set(cotas(m)) == {"Térreo", "Cobertura"} and nome_do_nivel(parede(m)) == "Térreo" and numpy.allclose(mundo(parede(m)), antes)
    assert not m.h.pode_desfazer


def test_02_apagar_junto_confirma(novo, qapp):
    from openbim_app.dialogo_niveis import APAGAR_JUNTO
    m = novo(com_parede())
    d, c, ch = painel(m, resposta=False, destino=APAGAR_JUNTO)
    apagar_linha(d, TERREO)
    d.btn_ok.click()
    assert len(ch) == 1 and len(c.perguntas) == 1 and "1 elemento será apagado" in c.perguntas[0]
    assert d.result() != QDialog.DialogCode.Accepted and parede(m) is not None and set(cotas(m)) == {"Térreo", "Cobertura"} and not m.h.pode_desfazer
    c.resposta = True
    d.btn_ok.click()
    assert d.result() == QDialog.DialogCode.Accepted and parede(m) is None and set(cotas(m)) == {"Cobertura"}
    mover(m, True)
    assert parede(m) is not None and set(cotas(m)) == {"Térreo", "Cobertura"}


def test_03_cancelar_na_pergunta(novo, qapp):
    m = novo(com_parede())
    d, c, ch = painel(m, destino=None)
    apagar_linha(d, TERREO)
    d.btn_ok.click()
    assert len(ch) == 1 and c.perguntas == [] and c.avisos == []
    assert d.result() != QDialog.DialogCode.Accepted and not m.h.pode_desfazer
    assert set(cotas(m)) == {"Térreo", "Cobertura"} and nome_do_nivel(parede(m)) == "Térreo"


def test_04_nivel_vazio_sem_pergunta_e_sem_planta(novo, qapp):
    m = novo(casa())
    cob = next(n for n in m.f.by_type("IfcBuildingStorey") if n.Name == "Cobertura")
    assert plantas(m.f, cob)
    d, c, ch = painel(m, destino="Térreo")
    apagar_linha(d, COBERTURA)
    d.btn_ok.click()
    assert ch == [] and c.perguntas == [] and d.result() == QDialog.DialogCode.Accepted
    assert list(cotas(m)) == ["Térreo"] and not [n for n in m.f.by_type("IfcBuildingStorey") if n.Name == "Cobertura"]
    assert not [a for a in m.f.by_type("IfcAnnotation") if a.ObjectType == "DRAWING" and "Cobertura" in (a.Name or "")]
    mover(m, True)
    assert set(cotas(m)) == {"Térreo", "Cobertura"} and plantas(m.f, next(n for n in m.f.by_type("IfcBuildingStorey") if n.Name == "Cobertura"))


def test_05_botao_desligado_com_um_nivel(novo, qapp):
    m = novo(casa())
    d, _, _ = painel(m)
    assert d.btn_apagar_nivel.isEnabled()
    apagar_linha(d, COBERTURA)
    assert d.tabela_niveis.rowCount() == 1 and not d.btn_apagar_nivel.isEnabled()


def test_06_apagar_linha_e_cancelar_painel(novo, qapp):
    m = novo(com_parede())
    d, c, ch = painel(m, destino="Cobertura")
    apagar_linha(d, TERREO)
    d.btn_cancelar.click()
    assert d.result() == QDialog.DialogCode.Rejected and ch == [] and c.perguntas == [] and not m.h.pode_desfazer
    assert set(cotas(m)) == {"Térreo", "Cobertura"} and nome_do_nivel(parede(m)) == "Térreo"
