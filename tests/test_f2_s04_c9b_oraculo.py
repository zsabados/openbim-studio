# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C9b (rodada 2; só o autor do oráculo edita): defeitos médios do lote Opus REV2 (C9, itens 1 e 2).
Hoje falha: parede sem Name derruba o OK (TypeError no join) e, com 150 paredes, a caixa real passa de 1300 px de altura.
CONTRATO (soma ao c9a, que continua valendo inteiro):
  1. Parede sem Name (None ou ""; parede importada presa): no texto da pergunta ela sai como self.tr("(sem nome)").
     O OK não levanta erro; a pergunta das paredes aparece UMA vez por clique; Desistir não muda nada; Continuar aplica.
  2. Caixa real das paredes (sem `confirmar` no construtor): o texto COMPLETO (todos os Name) continua indo a `confirmar`
     quando ele é passado (c9a). Na caixa real, com 150 paredes:
       - altura da janela <= 600 px; botões "Continuar" e "Desistir" visíveis e dentro da janela;
       - a frase de contagem e "Continuar?" à vista; a lista com todos os Name dentro da caixa, em detalhe
         (setDetailedText) ou numa área com rolagem (QLabel, QTextEdit ou QPlainTextEdit filhos da caixa).
     Continuar aplica (1 passo); Desistir não muda nada e o painel segue aberto.
  Guardas (verdes hoje): 1 parede na caixa real; 150 paredes pelo callback recebem o texto completo."""
import inspect
import sys

import pytest
from PySide6.QtCore import QPoint, QRect, QTimer
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QMessageBox, QPlainTextEdit, QTextEdit

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c5a2_oraculo import _isolar, qapp  # noqa: F401
from test_f2_s04_c4a_oraculo import nada, novo, parede, passos, reg  # noqa: F401
from test_f2_s04_c9a_oraculo import COTA, INV1, INVN, aceito, digitar, nomear, painel, ultima

SEM = "(sem nome)"
ALTURA_MAX = 600


def clicar_ok(d):  # erro num slot do Qt não sobe ao pytest: captura pelo excepthook
    erros, velho = [], sys.excepthook
    sys.excepthook = lambda *a: erros.append(a[1])
    try:
        d.btn_ok.click()
    finally:
        sys.excepthook = velho
    assert not erros, f"OK do painel levanta {erros[0]!r}"


@pytest.mark.parametrize("vazio", [None, ""])
def test_parede_sem_nome(novo, qapp, vazio):
    m = novo()
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 2.0), p2=(3.0, 2.0))
    nomear(m, **{g: vazio, h: "Parede B"})
    antes, n = m.foto(), passos(m)
    d, c = painel(m, desistir=True)
    digitar(d, 0, COTA, "0,005")
    for desistir in (True, False):
        c.desistir, c.perguntas[:] = desistir, []
        clicar_ok(d)
        t = ultima(c)
        assert sum(SEM in p for p in c.perguntas) == 1, "a pergunta das paredes sai uma vez por clique"
        assert t.startswith(INVN.replace("%1", "2")) and SEM in t and "Parede B" in t and "None" not in t
        if desistir:
            assert not aceito(d)
            nada(m, antes, n)
    assert aceito(d) and reg(m, g)["invertida"] is True and passos(m) == n + 1


def test_rotulo_sem_nome_traduzivel():
    from openbim_app import dialogo_niveis
    assert f'self.tr("{SEM}")' in inspect.getsource(dialogo_niveis)


def _texto_da_caixa(w):  # tudo o que a caixa mostra ou guarda para mostrar (detalhe, rolagem)
    t = [x.text() for x in w.findChildren(QLabel)]
    t += [x.toPlainText() for x in w.findChildren(QTextEdit) + w.findChildren(QPlainTextEdit)]
    if isinstance(w, QMessageBox):
        t += [w.text(), w.detailedText()]
    return "\n".join(t)


def _botoes(w):
    return {b.text().replace("&", ""): b for b in w.findChildren(QAbstractButton)}


class Responder:  # responde às caixas reais de dentro do exec(): mede a das paredes e clica `escolha`
    def __init__(self, escolha):
        self.escolha, self.vistas, self.feitas, self.erros = escolha, [], [], []
        self.timer = QTimer()
        self.timer.timeout.connect(self._passo)

    def _passo(self):
        w = QApplication.activeModalWidget()
        if w is None or any(x is w for x in self.feitas):  # guarda a referência: id() de caixa velha pode se repetir
            return
        self.feitas.append(w)
        try:
            self._responder(w)
        except Exception as e:  # nunca deixar o exec() preso
            self.erros.append(e)
            w.reject()

    def _responder(self, w):
        texto, bs = _texto_da_caixa(w), _botoes(w)
        if "parede" not in texto.lower():  # perguntas do S03 (movidos/apagados): aceitar
            ok = next((b for t, b in bs.items() if t in ("Apagar", "OK")), None)  # aceitar do _caixa_confirmar do S03
            return ok.click() if ok else w.accept()
        dentro = {t: b.isVisible() and w.rect().contains(QRect(b.mapTo(w, QPoint(0, 0)), b.size())) for t, b in bs.items()}
        self.vistas.append((texto, w.height(), w.sizeHint().height(), dentro))
        bs[self.escolha].click() if self.escolha in bs else w.reject()

    def __enter__(self):
        self.timer.start(5)
        return self

    def __exit__(self, *a):
        self.timer.stop()


def caixa_real(m):
    from openbim_app.dialogo_niveis import DialogoNiveis
    avisos = []
    d = DialogoNiveis(m.s, m.h, "m", 1.0, avisar=avisos.append, escolher_destino=lambda *a: None)
    return d, avisos


def _paredes(m, k):
    gs = [parede(m, preso=True, p1=(0.0, float(i)), p2=(3.0, float(i))) for i in range(k)]
    nomes = {g: f"Parede {i:03d} do pavimento" for i, g in enumerate(gs)}
    nomear(m, **nomes)
    return gs, nomes


def _conferir_caixa(r, nomes, k):
    assert not r.erros, r.erros
    assert len(r.vistas) == 1, f"uma caixa das paredes por OK, vieram {len(r.vistas)}"
    texto, h, dica, dentro = r.vistas[0]
    assert h <= ALTURA_MAX and dica <= ALTURA_MAX, f"caixa com {h} px (dica {dica}) para {k} paredes"
    assert dentro.get("Continuar") and dentro.get("Desistir"), f"botões fora da caixa ou escondidos: {dentro}"
    assert (INV1 if k == 1 else INVN.replace("%1", str(k))) in texto and "Continuar?" in texto
    falta = [n for n in nomes.values() if n not in texto]
    assert not falta, f"{len(falta)} Name fora da caixa (detalhe ou rolagem), ex.: {falta[:2]}"


@pytest.mark.parametrize("k", [1, 150])  # 1 = guarda (verde hoje)
@pytest.mark.parametrize("escolha", ["Continuar", "Desistir"])
def test_caixa_real_cabe_e_mostra_tudo(novo, qapp, k, escolha):
    m = novo()
    gs, nomes = _paredes(m, k)
    antes, n = m.foto(), passos(m)
    d, avisos = caixa_real(m)
    fechou = []
    d.finished.connect(fechou.append)
    digitar(d, 0, COTA, "0,005")
    with Responder(escolha) as r:
        clicar_ok(d)
    _conferir_caixa(r, nomes, k)
    assert not avisos
    if escolha == "Continuar":
        assert aceito(d) and all(reg(m, g)["invertida"] is True for g in gs) and passos(m) == n + 1
    else:
        assert not aceito(d) and fechou == [], "Desistir: o painel segue aberto"
        nada(m, antes, n)


def test_callback_recebe_texto_completo_com_150(novo, qapp):  # guarda: o c9a fixa o texto inteiro em `confirmar`
    m = novo()
    _gs, nomes = _paredes(m, 150)
    d, c = painel(m)
    digitar(d, 0, COTA, "0,005")
    clicar_ok(d)
    t = ultima(c)
    assert t.startswith(INVN.replace("%1", "150")) and all(x in t for x in nomes.values()) and aceito(d)
