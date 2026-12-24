# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C3, parte 2 (Opus; só o autor do oráculo edita): árvore, resumo do IFC e painel Níveis não tratam desenho 2D como peça
(spec F2-S11 §6 C3; revisao-opus-c1, item 2). Sem API nova.
  `arvore_modelo.construir_arvore` e `ifc_summary.count_by_class`: iguais com e sem os nossos desenhos; anotação de outro programa continua contada.
  `DialogoNiveis`, no OK com nível apagado: `escolher_destino` recebe só as peças; nível que só tem desenhos não chama `escolher_destino`.
     Havendo desenhos a perder, `confirmar` recebe texto com "N desenhos 2D serão apagados" ("1 desenho 2D será apagado"), também quando as peças
     vão para outro nível; False = nada aplicado e o painel segue aberto. Sem desenho a perder, nenhum texto fala em desenho.
     O texto dos elementos continua contando só peças. Pergunta separada ou junto com a dos elementos: livre."""
import pytest
from PySide6.QtWidgets import QDialog

import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover as andar, novo  # noqa: F401  (novo: fixture)
from test_f2_s03_c5a2_oraculo import COBERTURA, TERREO, _isolar, cotas, qapp  # noqa: F401
from test_f2_s03_c5b_oraculo import apagar_linha, painel
from test_f2_s11_c1_oraculo import montar
from test_f2_s11_c3_oraculo import A, desenhar, nossos, obra


def todos(no):
    return [no, *(x for f in no.filhos for x in todos(f))]


@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_arvore_e_resumo_sem_desenho(novo, tmp_path, esquema):  # noqa: F811
    from openbim_app.arvore_modelo import construir_arvore
    from openbim_app.ifc_summary import count_by_class
    m, ter, cob, pt, pc, corte = obra(novo, esquema)
    f, arq = m.f, str(tmp_path / "Casa.ifc")

    def resumo():
        f.write(arq)
        r = count_by_class(arq)
        return r.total, r.by_class
    arvore, (total, classes) = construir_arvore(f), resumo()
    for v in (pt, pc, corte):  # o corte não tem pavimento: cairia em "Sem pavimento"
        desenhar(m, v, 2)
    assert construir_arvore(f) == arvore, "desenho virou peça na árvore"
    assert resumo() == (total, classes), "desenho virou peça no resumo"
    with m.s.escrever() as e, m.h.transacao(e):
        ext = A.annotation(f, "Externa", "LINEWORK")  # de outro programa: continua aparecendo
    achados = [n for n in todos(construir_arvore(f)) if n.tipo == "elemento" and n.classe == "IfcAnnotation"]
    assert [n.guid for n in achados] == [ext.GlobalId]
    assert resumo() == (total + 1, {**classes, "IfcAnnotation": classes.get("IfcAnnotation", 0) + 1})


def test_arvore_e_resumo_so_com_vista_sem_nivel(novo, tmp_path):  # noqa: F811
    from openbim_app.arvore_modelo import construir_arvore
    c = montar(novo)
    antes = construir_arvore(c.f)
    desenhar(c.m, c.corte, 1)
    assert construir_arvore(c.f) == antes, "nem o grupo 'Sem pavimento' nasce"


def aviso(c):
    return " ".join(c.perguntas)


def test_painel_transferir_avisa_dos_desenhos(novo, qapp):  # noqa: F811
    m, _, _, pt, pc, corte = obra(novo)
    meus, ficam = desenhar(m, pt, 3), [*desenhar(m, pc, 1), *desenhar(m, corte, 1)]
    antes = m.foto()
    d, c, ch = painel(m, resposta=False, destino="Cobertura")
    apagar_linha(d, TERREO)
    d.btn_ok.click()
    assert ch == [("Térreo", 1, ["Cobertura"])], "só a parede é peça"
    assert "3 desenhos 2D serão apagados" in aviso(c) and "elemento" not in aviso(c)
    assert d.result() != QDialog.DialogCode.Accepted and R.diferencas(antes, m.foto()) == [], "recusou: nada aplicado"
    c.resposta = True
    d.btn_ok.click()
    assert d.result() == QDialog.DialogCode.Accepted and list(cotas(m)) == ["Cobertura"]
    assert nossos(m.f) == set(ficam) and len(m.f.by_type("IfcWall")) == 1
    andar(m, True)
    assert R.diferencas(antes, m.foto()) == [] and nossos(m.f) == {*meus, *ficam}


def test_painel_apagar_junto(novo, qapp):  # noqa: F811
    from openbim_app.dialogo_niveis import APAGAR_JUNTO
    m, _, _, pt, *_ = obra(novo)
    desenhar(m, pt, 1)
    d, c, ch = painel(m, destino=APAGAR_JUNTO)
    apagar_linha(d, TERREO)
    d.btn_ok.click()
    assert [x[1] for x in ch] == [1]
    assert "1 desenho 2D será apagado" in aviso(c) and "1 elemento será apagado" in aviso(c)
    assert d.result() == QDialog.DialogCode.Accepted and nossos(m.f) == set() and not m.f.by_type("IfcWall")


def test_painel_nivel_so_com_desenhos(novo, qapp):  # noqa: F811
    m, _, _, pt, pc, _ = obra(novo)
    ficam = desenhar(m, pt, 1)
    desenhar(m, pc, 2)
    antes = m.foto()
    d, c, ch = painel(m, resposta=False, destino="Térreo")
    apagar_linha(d, COBERTURA)
    d.btn_ok.click()
    assert ch == [], "sem peças não pergunta destino"
    assert "2 desenhos 2D serão apagados" in aviso(c) and "elemento" not in aviso(c)
    assert d.result() != QDialog.DialogCode.Accepted and R.diferencas(antes, m.foto()) == []
    c.resposta = True
    d.btn_ok.click()
    assert d.result() == QDialog.DialogCode.Accepted and list(cotas(m)) == ["Térreo"] and nossos(m.f) == set(ficam)


def test_painel_sem_desenho_no_nivel_nao_avisa(novo, qapp):  # noqa: F811  passa hoje
    m, _, _, _, pc, corte = obra(novo)
    desenhar(m, pc, 1)  # de outro nível
    desenhar(m, corte, 1)
    d, c, ch = painel(m, destino="Cobertura")
    apagar_linha(d, TERREO)
    d.btn_ok.click()
    assert [x[1] for x in ch] == [1] and "desenho" not in aviso(c).lower() and d.result() == QDialog.DialogCode.Accepted
