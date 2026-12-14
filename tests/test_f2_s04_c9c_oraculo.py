# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C9c (rodada 3; só o autor do oráculo edita): médio do lote Opus REV3a (C9, item 1).
Hoje falha: o texto curto da caixa sai de re.sub(r": [^.]*\\.", ".", t), que para no primeiro ponto; Name com ponto
("Parede 000 esp. 14", "Alv. ext.") vaza a lista para a caixa, que volta a ~1096 px.
CONTRATO (soma ao c9a e ao c9b, que continuam valendo inteiros):
  Caixa real das paredes, 150 paredes com ponto no Name (abreviação, ponto no fim):
    - altura e sizeHint <= 600 px; botões "Continuar" e "Desistir" visíveis e dentro da janela;
    - o texto à vista (QMessageBox.text) tem as frases de contagem (invertidas e, se houver, soltas) e "Continuar?",
      e nenhum Name; todos os Name, inteiros, no detalhe (ou rolagem), como no c9b.
  `confirmar` passado no construtor: recebe o texto COMPLETO (todos os Name inteiros), como no c9a.
  Fica a critério do implementador como montar o texto curto (sugestão do revisor: junto com o longo em _texto_paredes,
  sem expressão regular sobre o texto traduzido)."""
import pytest
from PySide6.QtWidgets import QMessageBox
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s03_c5a2_oraculo import _isolar, qapp  # noqa: F401
from test_f2_s04_c4a_oraculo import _nv, aplicar, nada, novo, parede, passos, reg  # noqa: F401
from test_f2_s04_c9a_oraculo import COTA, INVN, SOLN, aceito, apagar_linha, digitar, nomear, painel, ultima
from test_f2_s04_c9b_oraculo import Responder, _conferir_caixa, caixa_real, clicar_ok

NOMES = ["Parede {i:03d} esp. 14", "Alv. ext. {i:03d}", "P.{i:03d}."]


class Curto(Responder):  # guarda também o texto à vista da caixa das paredes
    def __init__(self, escolha):
        super().__init__(escolha)
        self.curtos = []

    def _responder(self, w):
        if isinstance(w, QMessageBox) and "parede" in (w.text() + w.detailedText()).lower():
            self.curtos.append(w.text())
        super()._responder(w)


def _paredes(m, k, padrao, nivel_="Térreo", de=0):
    gs = [parede(m, nivel_, preso=True, p1=(0.0, float(i)), p2=(3.0, float(i))) for i in range(de, de + k)]
    nomes = {g: padrao.format(i=i) for i, g in zip(range(de, de + k), gs)}
    nomear(m, **nomes)
    return gs, nomes


def _curto_limpo(r, nomes, frases):
    assert len(r.curtos) == 1, r.curtos
    c = r.curtos[0]
    assert all(f in c for f in frases) and "Continuar?" in c, f"texto à vista sem a contagem: {c[:200]!r}"
    assert not [n for n in nomes.values() if n in c], f"Name vazou para o texto à vista: {c[:200]!r}"


@pytest.mark.parametrize("padrao", NOMES)
@pytest.mark.parametrize("escolha", ["Continuar", "Desistir"])
def test_caixa_real_com_ponto_no_nome(novo, qapp, padrao, escolha):
    m = novo()
    gs, nomes = _paredes(m, 150, padrao)
    antes, n = m.foto(), passos(m)
    d, avisos = caixa_real(m)
    fechou = []
    d.finished.connect(fechou.append)
    digitar(d, 0, COTA, "0,005")
    with Curto(escolha) as r:
        clicar_ok(d)
    _conferir_caixa(r, nomes, 150)
    _curto_limpo(r, nomes, [INVN.replace("%1", "150")])
    assert not avisos
    if escolha == "Continuar":
        assert aceito(d) and all(reg(m, g)["invertida"] is True for g in gs) and passos(m) == n + 1
    else:
        assert not aceito(d) and fechou == [], "Desistir: o painel segue aberto"
        nada(m, antes, n)


def test_caixa_real_invertidas_e_soltas_com_ponto(novo, qapp):  # as duas frases de contagem ficam à vista
    N, m = _nv(), novo()
    aplicar(m, N.Inserir(nivel(m.f, "Cobertura").GlobalId, True, "Ático", 6.0 * m.k))
    _gi, inv = _paredes(m, 75, "Inv. {i:03d} esp. 14")
    _gs, sol = _paredes(m, 75, "Sol. {i:03d} ext.", "Cobertura", de=75)
    d, avisos = caixa_real(m)
    apagar_linha(d, 0)  # Ático sai: as da Cobertura ficam soltas
    digitar(d, 0, COTA, "0,005")  # Cobertura desce: as do Térreo ficam invertidas
    with Curto("Desistir") as r:
        clicar_ok(d)
    _conferir_caixa(r, {**inv, **sol}, 75)
    _curto_limpo(r, {**inv, **sol}, [INVN.replace("%1", "75"), SOLN.replace("%1", "75")])
    assert not avisos and not aceito(d)


@pytest.mark.parametrize("padrao", NOMES)
def test_callback_recebe_texto_completo_com_ponto(novo, qapp, padrao):
    m = novo()
    _gs, nomes = _paredes(m, 150, padrao)
    d, c = painel(m)
    digitar(d, 0, COTA, "0,005")
    clicar_ok(d)
    t = ultima(c)
    assert t.startswith(INVN.replace("%1", "150")) and all(x in t for x in nomes.values()) and aceito(d)
