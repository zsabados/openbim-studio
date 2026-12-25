# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP mover, parte a (so o autor do oraculo edita): o que a ligacao pede depois de um passo e como junta a volta.
Gerente falso: o teste responde quando quer. Contrato: docs/state/reports/F2-DESEMP/spec-mover.md. Resumo:
  pedir(..., so_guids=<guids>) = so essas pecas; None ou ausente = inteiro.
  volta: dados["so_guids"] = tudo que foi refeito (None = inteiro); dados["motor_pecas"] ausente = desconhecido = proximo inteiro.
Hoje: falham porque todo pedido e inteiro (`so_guids` nunca vai) ou porque a volta parcial apaga o resto do completo."""
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import edicao as ED
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_c8c_oraculo import (_pastas_isoladas, abrir, atraso_longo, caixa_mundo, com_cena, completo_de,  # noqa: F401
                                     erros, janela8, leve_de, ligar_cena, mover, parede, retangulo_svg, svg_de)
from test_f2_v4_c14_oraculo_a import _subsolo

TOL = 1e-6
VAZIO = object()


def so(p):
    """None = pedido inteiro."""
    s = p.opcoes.get("so_guids")
    return None if s is None else set(s)


def responder(t, lig, p, svg, *, refeitas=VAZIO, tirar=(), **extra):
    refeitas = so(p) if refeitas is VAZIO else refeitas
    d = {"svg": svg, "revisao": p.revisao, "incompleta": False, "faltantes": [], "tempos": {}, "motor_pecas": [],
         "so_guids": None if refeitas is None else sorted(refeitas), **extra}
    t.ger.pronto.emit(p.chave, {k: v for k, v in d.items() if k not in tirar})
    assert lig.aguardar(15.0)


def assentar(t, lig):
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)


def pedir(t, lig):
    """O pedido que sairia depois da espera (a espera do teste e enorme)."""
    n = len(t.ger.da_vista(lig.gid))
    lig.pedir_completo()
    ps = t.ger.da_vista(lig.gid)
    assert len(ps) == n + 1
    return ps[-1]


def andar(t, lig, g, dx=0.5):
    mover(t, [g], dx)
    assentar(t, lig)


def certo(lig, *guids):
    """Cada peca aparece pelo completo, no lugar em que a leve esta agora."""
    for g in guids:
        c = completo_de(lig, g)
        assert c and leve_de(lig, g) == [], "peca pelo completo"
        assert np.allclose(caixa_mundo(lig, c), lig.camada.peca(g).caixa, atol=TOL), "no lugar de agora"


@pytest.fixture
def mundo(atraso_longo, com_cena, erros):
    """Paredes A e B com o completo inteiro na tela; nenhum pedido sai sozinho pela espera."""
    t = com_cena
    (p0,) = t.ger.da_vista(t.lig.gid)
    assert so(p0) is None, "ao abrir: inteiro"
    responder(t, t.lig, p0, svg_de(t.lig))
    certo(t.lig, t.A, t.B)
    yield t
    assert erros == []


def test_01_passo_pede_so_a_peca_e_junta_ao_anterior(mundo):
    t, lig = mundo, mundo.lig
    hach_b = lig.widget._hach_comp.get(t.B)
    andar(t, lig, t.A)
    p = pedir(t, lig)
    assert so(p) is not None and t.A in so(p) and t.B not in so(p)
    assert p.revisao == t.w.projeto.historico.revisao
    responder(t, lig, p, svg_de(lig, [t.A]))
    certo(lig, t.A, t.B)
    assert not lig.simplificada()
    assert hach_b is not None and lig.widget._hach_comp.get(t.B) is hach_b, "a hachura de quem nao mudou nao e refeita"
    assert lig.widget._hach_comp.get(t.A) is not None, "a de quem mudou existe"
    andar(t, lig, t.B)
    p = pedir(t, lig)
    assert so(p) is not None and t.B in so(p) and t.A not in so(p), "o que ja chegou sai do acumulado"


def test_02_pedido_cancelado_por_outro_nao_perde_a_primeira_peca(mundo):
    t, lig = mundo, mundo.lig
    andar(t, lig, t.A)
    p1, svg1 = pedir(t, lig), svg_de(lig, [t.A])
    andar(t, lig, t.B)
    p2 = pedir(t, lig)
    assert so(p2) is not None and {t.A, t.B} <= so(p2), "p1 nao chegou: a peca dele vai no p2"
    responder(t, lig, p1, svg1)  # atrasado: ninguem escuta
    assert completo_de(lig, t.A) == [] and leve_de(lig, t.A)
    responder(t, lig, p2, svg_de(lig, [t.A, t.B]))
    certo(lig, t.A, t.B)


@pytest.mark.parametrize("quem", ["outra peca", "a mesma peca"])
def test_03_passo_com_o_parcial_em_voo_continua_pendente(mundo, quem):
    t, lig = mundo, mundo.lig
    andar(t, lig, t.A)
    p1, svg1 = pedir(t, lig), svg_de(lig, [t.A])
    g = t.B if quem == "outra peca" else t.A
    andar(t, lig, g)
    responder(t, lig, p1, svg1)
    assert completo_de(lig, g) == [] and leve_de(lig, g), "mudou depois do p1: nunca o desenho velho"
    if g == t.B:
        certo(lig, t.A)
    p2 = pedir(t, lig)
    assert so(p2) is not None and g in so(p2)
    responder(t, lig, p2, svg_de(lig, [x for x in (t.A, t.B) if x in so(p2)]))
    certo(lig, t.A, t.B)


def test_04_inteiro_que_chega_depois_de_um_passo_deixa_o_passo_pendente(atraso_longo, com_cena, erros):
    t, lig = com_cena, com_cena.lig
    (p0,) = t.ger.da_vista(lig.gid)
    svg0 = svg_de(lig)
    andar(t, lig, t.A)
    responder(t, lig, p0, svg0)
    p = pedir(t, lig)
    assert so(p) is not None and t.A in so(p) and t.B not in so(p)
    responder(t, lig, p, svg_de(lig, [t.A]))
    certo(lig, t.A, t.B)
    assert erros == []


def test_05_apagar_desfazer_refazer_e_criar(mundo):
    t, lig, pr = mundo, mundo.lig, mundo.w.projeto
    caixa_b = lig.camada.peca(t.B).caixa
    t.w._aplicar_resumo(ED.apagar(pr.sessao, pr.historico, [t.B]).resumo)
    assentar(t, lig)
    p = pedir(t, lig)
    assert so(p) is not None and t.B in so(p) and t.A not in so(p)
    responder(t, lig, p, svg_de(lig, []))
    assert completo_de(lig, t.B) == [] == leve_de(lig, t.B)
    certo(lig, t.A)
    t.w.desfazer_global()
    assentar(t, lig)
    p = pedir(t, lig)
    assert so(p) is not None and t.B in so(p) and t.A not in so(p)
    responder(t, lig, p, svg_de(lig, [t.B]))
    certo(lig, t.A, t.B)
    assert np.allclose(lig.camada.peca(t.B).caixa, caixa_b, atol=1e-4)
    t.w.desfazer_global(True)
    assentar(t, lig)
    p = pedir(t, lig)
    assert so(p) is not None and t.B in so(p)
    responder(t, lig, p, svg_de(lig, []))
    assert completo_de(lig, t.B) == []
    c = parede(t, (0.0, 6.0), (4.0, 6.0))
    assentar(t, lig)
    p = pedir(t, lig)
    assert so(p) is not None and c in so(p) and t.A not in so(p)
    responder(t, lig, p, svg_de(lig, [c]))
    certo(lig, t.A, c)


def test_06_vale_a_lista_da_volta_nao_a_do_pedido(mundo):
    """O gerador expande (vizinha de juncao): peca refeita que nao trouxe desenho sai do completo; o fundo alheio fica."""
    t, lig = mundo, mundo.lig
    andar(t, lig, t.A)
    p = pedir(t, lig)
    assert so(p) is not None
    responder(t, lig, p, svg_de(lig, [t.A]), refeitas={t.A, t.B})
    certo(lig, t.A)
    assert completo_de(lig, t.B) == [] and leve_de(lig, t.B), "B refeita e sem desenho: a leve mostra, nada some"


def test_07_gerador_que_fez_o_inteiro_troca_tudo(mundo):
    t, lig = mundo, mundo.lig
    andar(t, lig, t.A)
    p = pedir(t, lig)
    assert so(p) is not None
    extra = "0" * 21 + "Z"
    responder(t, lig, p, svg_de(lig, [t.A], extra=retangulo_svg(extra, 10.0, 10.0, 11.0, 11.0)), refeitas=None, motor_pecas=[7])
    certo(lig, t.A)
    assert completo_de(lig, extra) and completo_de(lig, t.B) == [] and leve_de(lig, t.B)
    andar(t, lig, t.A)
    assert so(pedir(t, lig)) is None, "ha peca do motor no completo: o proximo e inteiro"


@pytest.mark.parametrize("volta", [dict(motor_pecas=[7]), dict(tirar=("motor_pecas",)), dict(incompleta=True), "falha", "limpeza", "limpo"])
def test_08_quando_o_pedido_e_inteiro(atraso_longo, com_cena, volta, erros):
    t, lig = com_cena, com_cena.lig
    (p0,) = t.ger.da_vista(lig.gid)
    if volta == "falha":
        t.ger.falhar(p0)
        assert lig.aguardar(15.0)
    else:
        responder(t, lig, p0, svg_de(lig), **(volta if isinstance(volta, dict) else {}))
    if volta == "limpeza":
        t.v.limpar()
        assert lig.aguardar(15.0)
    assert len(t.ger.da_vista(lig.gid)) == 1, "inteiro que falha ou vem incompleto nao se repete sozinho"
    mover(t, [t.A], 0.5)
    assentar(t, lig)
    p = pedir(t, lig)
    assert (so(p) is None) == (volta != "limpo"), "so com um completo limpo por baixo o pedido e parcial"
    assert erros == []


@pytest.mark.parametrize("fim", ["falha", "incompleta", "svg invalido"])
def test_09_parcial_que_falha_pede_um_inteiro_e_para(mundo, fim):
    t, lig, ger = mundo, mundo.lig, mundo.ger
    andar(t, lig, t.A)
    p = pedir(t, lig)
    assert so(p) is not None
    n = len(ger.da_vista(lig.gid))
    if fim == "falha":
        ger.falhar(p)
        assert lig.aguardar(15.0)
    elif fim == "incompleta":
        responder(t, lig, p, svg_de(lig, []), incompleta=True)
    else:
        responder(t, lig, p, "<svg")
    for g in (t.A, t.B):
        assert leve_de(lig, g) or completo_de(lig, g), "nada some"
    assert lig.simplificada()
    ps = ger.da_vista(lig.gid)
    assert len(ps) == n + 1 and so(ps[-1]) is None, "um inteiro, na hora"
    ger.falhar(ps[-1])
    assert lig.aguardar(15.0)
    assert len(ger.da_vista(lig.gid)) == n + 1, "o inteiro que falha nao se repete"
    andar(t, lig, t.B)
    p = pedir(t, lig)
    assert so(p) is None
    responder(t, lig, p, svg_de(lig))
    certo(lig, t.A, t.B)


def test_10_trocar_a_subjacencia_nao_pede_nem_perde_o_completo(atraso_longo, janela8, monkeypatch, erros):
    t = janela8
    ligar_cena(t, monkeypatch)
    _subsolo(t)  # antes de abrir: a ligacao le os niveis ao nascer
    t.A, t.B = parede(t, (0.0, 0.0), (4.0, 0.0)), parede(t, (0.0, 3.0), (4.0, 3.0))
    parede(t, (0.0, 20.0), (4.0, 20.0), nivel="Subsolo")
    assert t.w.aguardar_3d(15.0)
    lig = t.lig = abrir(t)
    (p0,) = t.ger.da_vista(lig.gid)
    responder(t, lig, p0, svg_de(lig, [t.A, t.B]))
    n = len(t.ger.da_vista(lig.gid))
    for nivel in (t.niveis["Subsolo"], None, t.niveis["Subsolo"]):
        lig.definir_subjacencia(nivel)
        assert lig.aguardar(15.0) and lig.subjacencia() == nivel
        certo(lig, t.A, t.B)
    assert len(t.ger.da_vista(lig.gid)) == n and not lig._timer.isActive(), "a subjacencia nao pede desenho"
    andar(t, lig, t.A)
    p = pedir(t, lig)
    assert so(p) is not None and t.A in so(p) and t.B not in so(p)
    responder(t, lig, p, svg_de(lig, [t.A]))
    certo(lig, t.A, t.B)
    assert erros == []


def test_11_cada_aba_tem_o_seu_acumulado(mundo):
    t, ter = mundo, mundo.lig
    cob = abrir(t, "Planta Cobertura")
    (c0,) = t.ger.da_vista(cob.gid)
    andar(t, ter, t.A)
    p = pedir(t, ter)
    assert so(p) is not None and t.A in so(p)
    responder(t, ter, p, svg_de(ter, [t.A]))
    assert cob.aguardar(15.0)
    responder(t, cob, c0, svg_de(cob, []))  # inteiro de antes do passo
    andar(t, ter, t.B)
    assert cob.aguardar(15.0)
    p_ter, p_cob = pedir(t, ter), pedir(t, cob)
    assert so(p_ter) is not None and t.B in so(p_ter) and t.A not in so(p_ter)
    assert so(p_cob) is not None and {t.A, t.B} <= so(p_cob), "a Cobertura ainda deve os dois passos"
    QApplication.processEvents()
