# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7a: estado puro do desenho de parede (spec §4.2/§4.3, decisoes 5 e 15).

Contrato de `openbim_app.viewport.parede_desenho.DesenhoParede` (sem Qt; pontos = (x, y, z) em metros):
- `DesenhoParede(cota=0.0, simbolo="m", encadear=True)`: `cota` = z do plano do nivel; `simbolo` = unidade
  dos textos digitados e mostrados (chaves de `unidades._METROS`).
- Todo ponto de entrada (`clicar`, `mover`) e projetado na vertical no plano: z vira `cota`.
- `clicar(p)`: 1o clique = inicio; 2o = fim e gera 1 pedido em `paredes_pedidas` (lista de (inicio, fim)).
  Com `encadear`, o fim vira o inicio da proxima; sem, volta ao estado inicial. Fim == inicio (< 1e-6 m): ignorado.
- `mover(p)`: posicao do cursor. `ortogonal(bool)` (Shift): fim preso a +-X ou +-Y, o eixo mais proximo do cursor.
- `fantasma()`: None sem inicio; senao (inicio, fim, comprimento_m), fim = cursor (ou preso). Sem cursor: None.
- `comprimento_texto`: str do comprimento do fantasma em `simbolo` (`unidades.formatar`), "" sem fantasma.
- `digitar(texto)`: anexa ao texto digitado ("\\b" apaga o ultimo caractere); so conta com inicio definido.
  `texto_digitado` guarda o bruto; `texto_invalido` e True se `unidades.ler_comprimento` falha ou valor <= 0.
- `enter()`: com texto valido, cria parede de inicio ate inicio + L*direcao (direcao = inicio->cursor, ou
  ortogonal); L na unidade `simbolo`. Texto invalido, direcao indefinida ou sem inicio: nada acontece.
  Apos o Enter vale a regra de encadear e o texto digitado e limpo.
- `esc()`: 1o apaga o texto digitado, senao o ponto inicial (termina a cadeia); sem nada a apagar devolve
  "sair" (volta a Selecionar). Devolve "texto", "ponto" ou "sair". Nunca gera pedido.
- `encadear(bool)`: liga/desliga a opcao; desligar no meio nao apaga o inicio.
"""
import pytest


def _novo(**kw):
    from openbim_app.viewport.parede_desenho import DesenhoParede  # hoje: ModuleNotFoundError

    return DesenhoParede(**kw)


def _pronto(**kw):
    d = _novo(**kw)
    d.clicar((0.0, 0.0, 0.0))
    return d


def test_dois_cliques_um_pedido_e_projeta_no_plano():
    d = _novo(cota=3.0)
    d.clicar((1.0, 2.0, 9.0))
    assert d.paredes_pedidas == []
    d.clicar((4.0, 2.0, -5.0))
    assert d.paredes_pedidas == [((1.0, 2.0, 3.0), (4.0, 2.0, 3.0))]


def test_encadear_fim_vira_inicio():
    d = _pronto()
    d.clicar((2.0, 0.0, 0.0))
    d.clicar((2.0, 3.0, 0.0))
    assert d.paredes_pedidas == [((0, 0, 0), (2, 0, 0)), ((2, 0, 0), (2, 3, 0))]
    d.mover((5.0, 3.0, 0.0))
    assert d.fantasma()[0] == (2.0, 3.0, 0.0)


def test_sem_encadear_volta_ao_inicio():
    d = _pronto(encadear=False)
    d.clicar((2.0, 0.0, 0.0))
    assert len(d.paredes_pedidas) == 1
    d.mover((3.0, 0.0, 0.0))
    assert d.fantasma() is None
    d.clicar((7.0, 7.0, 0.0))
    assert len(d.paredes_pedidas) == 1  # novo inicio, sem pedido


def test_clique_no_mesmo_ponto_ignorado():
    d = _pronto()
    d.clicar((0.0, 0.0, 4.0))  # mesmo ponto apos projecao
    assert d.paredes_pedidas == []
    assert d.fantasma() is None  # sem cursor ainda


def test_fantasma_segue_cursor_e_comprimento():
    d = _pronto()
    assert d.fantasma() is None
    d.mover((3.0, 4.0, 7.0))
    ini, fim, comp = d.fantasma()
    assert ini == (0, 0, 0) and fim == (3.0, 4.0, 0.0) and comp == pytest.approx(5.0)
    assert d.comprimento_texto == "5,00 m"
    d.mover((6.0, 8.0, 0.0))
    assert d.fantasma()[2] == pytest.approx(10.0)


def test_ortogonal_trava_no_eixo_mais_proximo():
    d = _pronto()
    d.ortogonal(True)
    d.mover((5.0, 1.0, 0.0))
    assert d.fantasma()[1] == (5.0, 0.0, 0.0)
    d.mover((-1.0, -6.0, 0.0))
    assert d.fantasma()[1] == (0.0, -6.0, 0.0)
    d.ortogonal(False)
    d.mover((5.0, 1.0, 0.0))
    assert d.fantasma()[1] == (5.0, 1.0, 0.0)


def test_ortogonal_vale_no_clique():
    d = _pronto()
    d.ortogonal(True)
    d.clicar((5.0, 1.0, 0.0))
    assert d.paredes_pedidas == [((0, 0, 0), (5.0, 0.0, 0.0))]


@pytest.mark.parametrize("texto", ["3,5", "3.5", "3,5 m"])
def test_enter_comprimento_na_direcao_do_cursor(texto):
    d = _pronto()
    d.mover((0.0, 10.0, 0.0))
    d.digitar(texto)
    assert d.texto_invalido is False
    d.enter()
    (ini, fim), = d.paredes_pedidas
    assert ini == (0, 0, 0) and fim == pytest.approx((0.0, 3.5, 0.0))
    assert d.texto_digitado == ""


def test_enter_respeita_unidade_do_projeto_e_ortogonal():
    d = _pronto(simbolo="cm")
    d.ortogonal(True)
    d.mover((9.0, 2.0, 0.0))
    d.digitar("35")
    d.digitar("0")
    d.enter()
    assert d.paredes_pedidas[0][1] == pytest.approx((3.5, 0.0, 0.0))


@pytest.mark.parametrize("texto", ["0", "-2", "abc", "3,5,1", ""])
def test_enter_recusa_zero_negativo_invalido(texto):
    d = _pronto()
    d.mover((1.0, 0.0, 0.0))
    d.digitar(texto)
    assert d.texto_invalido is bool(texto)
    d.enter()
    assert d.paredes_pedidas == []
    assert d.fantasma() is not None  # estado intacto


def test_enter_sem_direcao_ou_sem_inicio_nada():
    d = _novo()
    d.digitar("3")
    d.enter()
    assert d.paredes_pedidas == [] and d.texto_digitado == ""  # sem inicio: digitar nao conta
    d.clicar((0, 0, 0))
    d.digitar("3")
    d.enter()  # cursor ausente: sem direcao
    assert d.paredes_pedidas == []


def test_backspace():
    d = _pronto()
    d.mover((1.0, 0.0, 0.0))
    d.digitar("3x")
    assert d.texto_invalido
    d.digitar("\b")
    assert d.texto_digitado == "3" and not d.texto_invalido


def test_esc_texto_depois_ponto_depois_sair():
    d = _pronto()
    d.mover((1.0, 0.0, 0.0))
    d.digitar("2")
    assert d.esc() == "texto" and d.texto_digitado == "" and d.fantasma() is not None
    assert d.esc() == "ponto" and d.fantasma() is None
    assert d.esc() == "sair"
    assert d.paredes_pedidas == []


def test_esc_termina_cadeia_sem_pedido_pendente():
    d = _pronto()
    d.clicar((2.0, 0.0, 0.0))
    d.esc()
    d.clicar((9.0, 9.0, 0.0))  # novo inicio, nao liga ao fim anterior
    assert len(d.paredes_pedidas) == 1


def test_desligar_encadear_no_meio_mantem_inicio():
    d = _pronto()
    d.encadear(False)
    d.clicar((2.0, 0.0, 0.0))
    d.mover((3.0, 0.0, 0.0))
    assert d.fantasma() is None
