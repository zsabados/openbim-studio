# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-FIX-S03B: pavimento vazio na arvore, botao Renumerar dos eixos e aviso generico de mover."""
import re
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c7a_oraculo import _isolar, cel, com_grade, desfazer, digitar, grade, painel, qapp  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from n1_apoio import ESQUEMAS, modelo_completo
from openbim_app.arvore_modelo import construir_arvore, filtrar_classes


def _pavs(r):
    return [r] if r.tipo == "pavimento" else [p for f in r.filhos for p in _pavs(f)]


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_pavimento_vazio_fica_com_filtro_do_painel(esquema):
    raiz = construir_arvore(modelo_completo(esquema))
    r = filtrar_classes(raiz, {"IfcWall"}, manter_vazios=True)
    vazio = [p for p in _pavs(r) if p.nome == "Vazio"]
    assert len(vazio) == 1 and vazio[0].contagem == 0 and vazio[0].filhos == ()
    nomes = {p.nome for p in _pavs(r)}
    assert "Cobertura" not in nomes  # esvaziado pelo filtro some, so o ja vazio fica
    assert not any(p.nome == "Vazio" for p in _pavs(filtrar_classes(raiz, {"IfcWall"})))  # padrao inalterado


def test_renumerar_sequencia_sem_repetir_e_um_passo(novo, qapp):
    m = com_grade(novo)
    antes = m.foto()
    d, _ = painel(m)
    d.tabela_eixos.selectRow(0)
    d.btn_apagar_eixo.click()  # apagar nao renomeia os outros
    assert [cel(d, i, 1) for i in range(6)] == ["B", "C", "1", "2", "3", "4"]
    digitar(d, 3, 1, "9")  # numeros fora de ordem
    d.btn_renumerar.click()
    assert [cel(d, i, 1) for i in range(6)] == ["A", "B", "1", "2", "3", "4"]
    assert d.btn_ok.isEnabled() and d.rotulo_motivo.text() == ""
    d.btn_ok.click()
    assert d.result() == QDialog.DialogCode.Accepted
    assert [n for n, _ in grade(m)[0]] == ["A", "B"] and [n for n, _ in grade(m)[1]] == ["1", "2", "3", "4"]
    desfazer(m)
    assert m.foto() == antes and [n for n, _ in grade(m)[0]] == ["A", "B", "C"]  # um passo so


def test_aviso_de_mover_generico():
    src = (Path(__file__).parents[1] / "app/openbim_app/main_window.py").read_text(encoding="utf-8")
    assert "Selecione um ou mais elementos para mover." in src and not re.search(r"ou mais paredes", src)
