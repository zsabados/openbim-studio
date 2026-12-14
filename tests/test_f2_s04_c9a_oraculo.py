# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C9a (Opus; só o Opus edita): paredes invertidas e soltas no painel Níveis. Spec F2-S04 §3.3 e §3.4; decisão 9.
Hoje falha: o painel chama niveis.previa sem o lateral, então não pergunta nada sobre paredes (AssertionError, não crash).
CONTRATO (o C4 já dá niveis.previa(..., lateral).invertidas / .soltas; fixtures e motor: docstrings de c4a e c4b):
  DialogoNiveis(sessao, historico, simbolo, metros_por_unidade, ...): assinatura IGUAL à de hoje (main_window.py não muda no C9).
      O lateral é o do `historico` recebido (o mesmo que o Ctrl+Z usa); nunca um Lateral novo.
  OK: depois das perguntas que já existem (movidos, apagados), se a prévia do plano tem invertidas ou soltas, UMA pergunta a mais,
      a última, por `confirmar(texto)` (antes de niveis.aplicar):
        parte das invertidas (se houver), começando por "1 parede fica com o topo abaixo da base" ou
            "N paredes ficam com o topo abaixo da base", seguida do Name de cada uma;
        depois a parte das soltas (se houver), começando por "1 parede deixa de acompanhar o nível" ou
            "N paredes deixam de acompanhar o nível", seguida do Name de cada uma;
        o texto termina com "Continuar?". As frases de contagem saem de self.tr("...") com "%1" trocado (inglês depois).
      True = Continuar: aplica (1 passo "Editar níveis"; invertida fica marcada e com o Depth de antes, solta vira fixa).
      False = Desistir: nada muda, nenhum passo, o painel segue aberto com o que foi digitado (um novo OK pergunta de novo).
      Sem invertidas nem soltas: nenhuma pergunta a mais (as do S03 ficam iguais).
Fora do C9: o aviso no painel da parede (§5.1, C8a). c9b não existe (cabe aqui)."""
import inspect

import pytest
from PySide6.QtWidgets import QDialog

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s03_c5a2_oraculo import _isolar, qapp  # noqa: F401
from test_f2_s04_c4a_oraculo import ESQ, _nv, alt, aplicar, nada, novo, parede, passos, reg, um_passo  # noqa: F401

COTA = 2
INV1, INVN = "1 parede fica com o topo abaixo da base", "%1 paredes ficam com o topo abaixo da base"
SOL1, SOLN = "1 parede deixa de acompanhar o nível", "%1 paredes deixam de acompanhar o nível"


class Caixas:  # confirmar responde False só para a pergunta das paredes quando `desistir`
    def __init__(self, desistir=False):
        self.perguntas, self.avisos, self.desistir = [], [], desistir

    def avisar(self, t):
        self.avisos.append(t)

    def confirmar(self, t):
        self.perguntas.append(t)
        return not (self.desistir and parede_na(t))


def parede_na(t):
    return "parede" in t.lower()


def painel(m, desistir=False):  # como o main_window abre: sessão e histórico, sem lateral à parte
    from openbim_app.dialogo_niveis import DialogoNiveis
    c = Caixas(desistir)
    return DialogoNiveis(m.s, m.h, "m", 1.0, avisar=c.avisar, confirmar=c.confirmar, escolher_destino=lambda *a: None), c


def digitar(d, l, c, t):
    d.tabela_niveis.item(l, c).setText(t)


def apagar_linha(d, l):
    d.tabela_niveis.selectRow(l)
    d.btn_apagar_nivel.click()


def nomear(m, **por_guid):  # Name diferente por parede (todas nascem com o nome do tipo)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="nomes"):
        for g, n in por_guid.items():
            m.f.by_guid(g).Name = n


def ultima(c):
    assert c.perguntas and parede_na(c.perguntas[-1]), "sem pergunta das paredes no OK"
    assert not any(parede_na(p) for p in c.perguntas[:-1]), "a pergunta das paredes é uma só, a última"
    t = c.perguntas[-1]
    assert t.rstrip().endswith("Continuar?")
    return t


def aceito(d):
    return d.result() == QDialog.DialogCode.Accepted


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_uma_invertida_continuar_e_desfazer(novo, qapp, esquema, unidade):
    m = novo(esquema, unidade)
    g, h = parede(m, preso=True), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    nomear(m, **{g: "Parede A", h: "Parede B"})
    alt0, antes, n = alt(m, g), m.foto(), passos(m)
    d, c = painel(m)
    digitar(d, 0, COTA, "0,005")  # Cobertura a 5 mm do Térreo: a parede presa fica com menos de 1 cm
    assert not c.perguntas and passos(m) == n, "nada antes do OK"
    d.btn_ok.click()
    t = ultima(c)
    assert t.startswith(INV1) and "Parede A" in t and "Parede B" not in t and "deixa" not in t
    assert aceito(d) and reg(m, g)["invertida"] is True and alt(m, g) == alt0, "Continuar: marcada, Depth de antes"
    um_passo(m, antes, "Editar níveis")  # Ctrl+Z volta IFC e registro num passo só; a pergunta não cria passo
    assert not c.avisos


def test_varias_invertidas(novo, qapp):
    m = novo()
    gs = [parede(m, preso=True, p1=(0.0, float(i)), p2=(3.0, float(i))) for i in range(3)]
    h = parede(m, p1=(0.0, 9.0), p2=(3.0, 9.0))
    nomear(m, **dict(zip(gs + [h], ["Norte", "Sul", "Leste", "Fixa"])))
    d, c = painel(m)
    digitar(d, 0, COTA, "0,005")
    d.btn_ok.click()
    t = ultima(c)
    assert t.startswith(INVN.replace("%1", "3")) and all(x in t for x in ("Norte", "Sul", "Leste")) and "Fixa" not in t
    assert aceito(d) and all(reg(m, g)["invertida"] is True for g in gs) and reg(m, h) is None


def test_desistir_nao_muda_nada(novo, qapp):
    m = novo()
    g = parede(m, preso=True)
    antes, n = m.foto(), passos(m)
    d, c = painel(m, desistir=True)
    fechou = []
    d.finished.connect(fechou.append)
    digitar(d, 0, COTA, "0,005")
    d.btn_ok.click()
    assert ultima(c).startswith(INV1) and not aceito(d) and fechou == [], "Desistir: o painel segue aberto"
    nada(m, antes, n)  # Desistir: nada muda, nenhum passo
    c.desistir, c.perguntas[:] = False, []
    d.btn_ok.click()  # o digitado ficou: o OK seguinte pergunta de novo e aplica
    assert ultima(c).startswith(INV1) and aceito(d) and reg(m, g)["invertida"] is True and passos(m) == n + 1


def test_so_soltas_sem_mover_nada(novo, qapp):  # apagar o nível do topo, sem peças nele: só a pergunta das paredes
    N, m = _nv(), novo()
    aplicar(m, N.Inserir(nivel(m.f, "Cobertura").GlobalId, True, "Ático", 6.0 * m.k))
    b = parede(m, preso=True)
    nomear(m, **{b: "Parede B"})
    alt0, antes, n = alt(m, b), m.foto(), passos(m)
    for desistir in (True, False):
        d, c = painel(m, desistir)
        fechou = []
        d.finished.connect(fechou.append)
        apagar_linha(d, 1)  # linhas: Ático 0, Cobertura 1, Térreo 2
        d.btn_ok.click()
        t = ultima(c)
        assert len(c.perguntas) == 1 and t.startswith(SOL1) and "Parede B" in t and "topo abaixo" not in t
        if desistir:
            assert not aceito(d) and fechou == [], "Desistir: o painel segue aberto"
            nada(m, antes, n)
    assert aceito(d) and reg(m, b) is None and alt(m, b) == alt0, "Continuar: vira fixa com o Depth"
    um_passo(m, antes, "Editar níveis")


def test_solta_e_invertida_no_mesmo_plano(novo, qapp):
    N, m = _nv(), novo()
    aplicar(m, N.Inserir(nivel(m.f, "Cobertura").GlobalId, True, "Ático", 6.0 * m.k))
    a, b = parede(m, preso=True), parede(m, "Cobertura", preso=True)
    nomear(m, **{a: "Parede A", b: "Parede B"})
    antes = m.foto()
    d, c = painel(m)
    apagar_linha(d, 0)  # Ático sai: b fica solta
    digitar(d, 0, COTA, "0,005")  # Cobertura desce: a fica invertida
    d.btn_ok.click()
    t = ultima(c)
    i, s = t.find(INV1), t.find(SOL1)
    assert i == 0 and s > 0, "invertidas primeiro, depois soltas"
    assert i < t.find("Parede A") < s < t.find("Parede B"), "cada parede na sua parte"
    assert aceito(d) and reg(m, a)["invertida"] is True and reg(m, b) is None
    um_passo(m, antes, "Editar níveis")


def test_nenhuma_invertida_nem_solta(novo, qapp):  # plano que estica a parede presa: perguntas do S03 iguais
    m = novo()
    g, h = parede(m, preso=True), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    d, c = painel(m)
    digitar(d, 0, COTA, "3,5")
    d.btn_ok.click()
    assert aceito(d) and len(c.perguntas) == 1 and not parede_na(c.perguntas[0])
    assert reg(m, g)["invertida"] is False and alt(m, g) == pytest.approx(3.5 * m.k, abs=1e-6 * m.k) and reg(m, h) is None


def test_textos_traduziveis():
    from openbim_app import dialogo_niveis
    src = inspect.getsource(dialogo_niveis)
    for s in (INV1, INVN, SOL1, SOLN):
        assert f'self.tr("{s}' in src, s
