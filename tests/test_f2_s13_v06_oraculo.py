# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S13-V06 (Opus; só o autor do oráculo edita): a aba aberta obedece à escala da vista e não refaz à toa.
Implementação só em `planta2d/ligacao.py` e `planta2d/corte_ligacao.py`. Nenhum nome público novo. Contrato:
  Entrada: a de hoje, `janela._aplicar_resumo(resumo)` -> `lig.passo(resumo)`, para todo passo, desfazer e refazer.
  1. Escala da PRÓPRIA vista mudou no IFC (planta, forro, corte): sem reabrir, `lig.camada` e `lig.widget` são os mesmos
     objetos, `lig.camada.escala_denominador` tem o valor novo e as hachuras da leve (`camada.peca(g).hachura`) e do
     completo (`widget.comandos_desenho()`) saem nela: distância entre retas = espacamento_mm * denominador / 1000 (m).
     Contornos, centro e zoom não mudam; peça mostrada pelo completo continua no completo; "Planta simplificada" não fica.
     Vale com completo em voo, leitura do SVG em andamento, conta do corte em andamento, aba escondida e modelo ocupado.
  2. ZERO `gerente.pedir` do completo quando o passo só mexe em vistas: escala (própria ou de outra), renomear, criar,
     duplicar (com ou sem subjacência), apagar, e o desfazer/refazer disso.
     Na aba de corte, o que é de outra vista e o renomear da própria não chamam o motor (`corte_ligacao.calcular`).
  3. Continua pedindo o completo: altura do corte da PRÓPRIA vista (`mudar_faixa`), nível que mudou de cota, e passo que
     mistura vista e peça. O que aparece com a faixa nova é do V09, não daqui.
Os testes marcados "guarda" já passam hoje: impedem a solução que ignora demais, ou provam que a medida é possível."""
import threading
import time

import numpy as np
import pytest

import openbim_app.vistas_ifc as V
import test_f2_v2d_b3_oraculo as B3
import test_f2_v2d_c8c_oraculo as C8
from openbim_app import desenho2d, vistas_edicao
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v01_navegador import ocupado
from test_f2_v2d_b3_oraculo import base, corte, gravar  # noqa: F401  (fixtures)
from test_f2_v2d_c7_oraculo import _aguardar, janela7  # noqa: F401  (fixture)
from test_f2_v2d_c7_oraculo_b import lote
from test_f2_v2d_c8c_oraculo import _pastas_isoladas, com_cena, erros, janela8  # noqa: F401  (fixtures)

BLOCO_MM, GENERICA_MM = 2.5, 4.0  # espaçamento no papel, retas a 45 graus: bloco cerâmico (planta) e sem material (corte)
TERREO, COBERTURA = "Planta Térreo", "Planta Cobertura"


@pytest.fixture(autouse=True)
def responde_apagar(monkeypatch):  # apagar vista sempre pergunta: responde sim
    from openbim_app.main_window import MainWindow
    monkeypatch.setattr(MainWindow, "_confirmar_apagar_vista", lambda *a: True)


@pytest.fixture
def atraso_curto(monkeypatch):  # antes de com_cena: o intervalo é lido ao abrir a aba
    from openbim_app.planta2d import ligacao
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)


@pytest.fixture
def planta(atraso_curto, com_cena):  # noqa: F811
    """Planta do Térreo aberta em 1:50, paredes A e B já mostradas pelo desenho completo."""
    t = com_cena
    (p,) = t.ger.da_vista(t.lig.gid)
    t.ger.responder(p, C8.svg_de(t.lig))
    sossegar(t, t.lig)
    hachuras(t, 50)
    return t


def aplicar(t, fn):
    r, resumo = gravar(t, fn)
    t.w._aplicar_resumo(resumo)
    return r


def escala(t, gid, texto):
    aplicar(t, lambda f: V.mudar_escala(f, gid, texto))


def sossegar(t, lig):
    """Fundo vazio, com folga para o pedido atrasado (50 ms) sair se for sair."""
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    B3.esperar(0.3)
    assert lig.aguardar(15.0)


def espaco(linhas):
    """Menor distância entre retas a 45 graus, em metros; confere que todas são múltiplas dela (origem no zero da cena)."""
    a = np.asarray(linhas, float).reshape(-1, 4)
    assert len(a), "sem hachura"
    d = a[:, 2:] - a[:, :2]
    assert np.allclose(d[:, 0], d[:, 1], atol=1e-6), "retas a 45 graus"
    c = np.unique(np.round((a[:, 1] - a[:, 0]) / np.sqrt(2), 5))
    assert len(c) > 1
    s = float(np.diff(c).min())
    assert np.allclose(c / s, np.round(c / s), atol=1e-2)
    return s


def do_completo(lig, g):
    m = lig.widget.tela_para_mundo
    return [(*m(*c.pontos[0]), *m(*c.pontos[1])) for c in C8.completo_de(lig, g) if c.tipo == "hachura"]


def esperado(den, mm=BLOCO_MM):
    return pytest.approx(mm * den / 1000, abs=1e-4)


def hachuras(t, den, guids=None):
    """A e B: hachura da leve e do completo na escala, com o completo na tela."""
    lig = t.lig
    assert lig.camada.escala_denominador == den
    for g in guids or (t.A, t.B):
        assert espaco(lig.camada.peca(g).hachura) == esperado(den), "leve"
        assert C8.leve_de(lig, g) == [], "a peça não mudou: continua no completo"
        assert espaco(do_completo(lig, g)) == esperado(den), "completo"
    assert not lig.simplificada() and not C8.aviso_visivel(t.w)


def contorno(lig, g):
    p = lig.camada.peca(g)
    return [np.array(x) for x in (*p.aneis, p.segmentos, p.arestas, p.caixa)]


def iguais(a, b):
    return len(a) == len(b) and all(np.array_equal(x, y) for x, y in zip(a, b))


def renomear(t, gid, nome):
    t.w._renomear_vista(gid, nome)


# ---------- escala na planta ----------

def test_01_guarda_aba_aberta_ja_na_escala(janela8, monkeypatch):  # noqa: F811
    t = janela8
    C8.ligar_cena(t, monkeypatch)
    t.A = C8.parede(t, (0.0, 0.0), (4.0, 0.0))
    escala(t, t.vistas[TERREO]["gid"], "1:20")
    with t.w.projeto.sessao.ler() as a:
        t.vistas = {v["nome"]: v for v in V.listar_vistas(a)}
    assert t.w.aguardar_3d(15.0)
    t.lig = C8.abrir(t)
    t.ger.responder(t.ger.da_vista(t.lig.gid)[0], C8.svg_de(t.lig))
    sossegar(t, t.lig)
    hachuras(t, 20, (t.A,))


@pytest.mark.parametrize("texto, den", [("1:100", 100), ("1:20", 20), ("1:12.5", 12.5)])
def test_02_escala_troca_as_duas_hachuras_sem_reabrir_nem_pedir(planta, erros, texto, den):  # noqa: F811
    t, lig = planta, planta.lig
    lig.widget.definir_vista((1.25, 2.5), 0.0123)
    camada, widget, n = lig.camada, lig.widget, len(t.ger.pedidos)
    antes = {g: contorno(lig, g) for g in (t.A, t.B)}
    escala(t, lig.gid, texto)
    sossegar(t, lig)
    hachuras(t, den)
    assert t.w.ligacao_planta(lig.gid) is lig and lig.camada is camada and lig.widget is widget and widget.camada is camada
    assert all(iguais(contorno(lig, g), x) for g, x in antes.items()), "só a hachura muda"
    assert widget.centro() == (1.25, 2.5) and widget.metros_por_px() == 0.0123
    assert len(t.ger.pedidos) == n, "a hachura é conta nossa: nada a pedir ao motor"
    assert erros == []


def test_03_desfazer_e_refazer_a_escala(planta, erros):  # noqa: F811
    t, n = planta, len(planta.ger.pedidos)
    escala(t, t.lig.gid, "1:100")
    sossegar(t, t.lig)
    hachuras(t, 100)
    t.w.desfazer_global()
    sossegar(t, t.lig)
    hachuras(t, 50)
    t.w.desfazer_global(refazer=True)
    sossegar(t, t.lig)
    hachuras(t, 100)
    assert len(t.ger.pedidos) == n and erros == []


def test_04_trocas_seguidas_vale_a_ultima(planta, erros):  # noqa: F811
    t = planta
    for texto in ("1:100", "1:20", "1:200", "1:25"):
        escala(t, t.lig.gid, texto)
    sossegar(t, t.lig)
    hachuras(t, 25)
    assert erros == []


def test_05_escala_com_o_completo_em_voo(atraso_curto, com_cena, erros):  # noqa: F811
    t, lig = com_cena, com_cena.lig
    (p,) = t.ger.da_vista(lig.gid)
    svg = C8.svg_de(lig)
    escala(t, lig.gid, "1:100")
    sossegar(t, lig)
    assert t.ger.cancelados == [] and len(t.ger.pedidos) == 1, "o pedido em voo continua valendo"
    t.ger.responder(p, svg)
    sossegar(t, lig)
    hachuras(t, 100)
    assert len(t.ger.pedidos) == 1 and erros == []


def test_06_escala_durante_a_leitura_do_svg(atraso_curto, com_cena, monkeypatch, erros):  # noqa: F811
    """O fundo já copiou a escala velha quando a nova chega: a hachura dele não pode ficar."""
    from openbim_app.planta2d import completo
    t, lig = com_cena, com_cena.lig
    (p,) = t.ger.da_vista(lig.gid)
    svg, ler, presa, soltar = C8.svg_de(lig), completo.ler, threading.Event(), threading.Event()

    def preso(*a, **k):
        presa.set()
        soltar.wait(15)
        return ler(*a, **k)
    monkeypatch.setattr(completo, "ler", preso)
    try:
        t.ger.responder(p, svg)
        assert presa.wait(5)
        escala(t, lig.gid, "1:100")
    finally:
        soltar.set()
    sossegar(t, lig)
    hachuras(t, 100)
    assert erros == []


def test_07_escala_junto_com_peca_mexida_e_peca_nova(planta, erros):  # noqa: F811
    t, lig = planta, planta.lig
    n, x0 = len(t.ger.pedidos), lig.camada.peca(t.A).caixa[0]
    C8.mover(t, [t.A], 0.5)
    escala(t, lig.gid, "1:100")
    c = C8.parede(t, (0.0, 6.0), (4.0, 6.0))
    sossegar(t, lig)
    assert lig.camada.escala_denominador == 100
    assert all(espaco(lig.camada.peca(g).hachura) == esperado(100) for g in (t.A, t.B, c))
    assert np.isclose(lig.camada.peca(t.A).caixa[0], x0 + 0.5, atol=1e-4)
    assert espaco(do_completo(lig, t.B)) == esperado(100) and C8.completo_de(lig, t.A) == []
    novos = t.ger.pedidos[n:]
    assert novos and novos[-1].revisao == t.w.projeto.historico.revisao, "as paredes pedem o completo"
    t.ger.responder(novos[-1], C8.svg_de(lig))
    sossegar(t, lig)
    hachuras(t, 100, (t.A, t.B, c))
    assert erros == []


def test_08_forro_segue_a_escala(atraso_curto, com_cena, erros):  # noqa: F811
    t = com_cena
    gid = aplicar(t, lambda f: V.criar_planta_do_pavimento(f, f.by_guid(t.niveis["Térreo"]), "Forro", tipo="FORRO"))
    with t.w.projeto.sessao.ler() as a:
        t.vistas["Forro"] = next(v for v in V.listar_vistas(a) if v["gid"] == gid)
    lig = C8.abrir(t, "Forro")
    sossegar(t, lig)
    assert espaco(lig.camada.peca(t.A).hachura) == esperado(50)
    escala(t, gid, "1:100")
    sossegar(t, lig)
    assert lig.camada.escala_denominador == 100 and espaco(lig.camada.peca(t.A).hachura) == esperado(100)
    assert t.ger.da_vista(gid) == [] and erros == []


def test_09_modelo_ocupado_a_escala_entra_quando_solta(planta, erros):  # noqa: F811
    t, lig, n = planta, planta.lig, len(planta.ger.pedidos)
    _, resumo = gravar(t, lambda f: V.mudar_escala(f, lig.gid, "1:100"))
    with ocupado(t):
        lig.passo(resumo)
        B3.esperar(0.5)
        assert lig.camada.escala_denominador == 50
    assert _aguardar(lambda: lig.camada.escala_denominador == 100, 5.0), "a escala nova se perdeu"
    sossegar(t, lig)
    hachuras(t, 100)
    assert len(t.ger.pedidos) == n and erros == []


def test_09b_malha_calculada_antes_de_a_tela_saber_da_escala(planta, erros):  # noqa: F811
    """A tela fica parada enquanto o fundo lê a escala nova e depois calcula uma peça: ela não pode ficar na velha."""
    t, lig = planta, planta.lig
    malha = t.cena.malhas[t.A]
    _, resumo = gravar(t, lambda f: V.mudar_escala(f, lig.gid, "1:100"))
    lig.passo(resumo)
    t.v.pecas_mudaram.emit(lote({t.A: malha}, C8.DESL), ())
    time.sleep(1.0)  # sem processar eventos
    sossegar(t, lig)
    assert lig.camada.escala_denominador == 100
    assert all(espaco(lig.camada.peca(g).hachura) == esperado(100) for g in (t.A, t.B))
    assert erros == []


# ---------- não refazer à toa ----------

def nova_planta(t):
    aplicar(t, lambda f: V.criar_planta_do_pavimento(f, f.by_guid(t.niveis["Térreo"]), "Outra"))


def novo_corte(t):
    aplicar(t, lambda f: V.criar_corte(f, "Corte A", (-2.0, 0.0), (8.0, 0.0), (0.0, 5.0), 4.0, (-5.0, 8.0)))


def com_subjacencia(t):
    with t.w.projeto.sessao.escrever() as esc, t.w.projeto.historico.transacao(esc, desfazivel=False) as tx:
        tx.lado.criar("subjacencia", "atual", {t.vistas[COBERTURA]["gid"]: t.niveis["Térreo"]})


def duplicar_com_subjacencia(t):
    com_subjacencia(t)
    t.w._duplicar_vista(t.vistas[COBERTURA]["gid"])


ACOES = {
    "renomear_a_propria": lambda t: renomear(t, t.lig.gid, "Baixa"),
    "renomear_outra": lambda t: renomear(t, t.vistas[COBERTURA]["gid"], "Cobre"),
    "escala_de_outra": lambda t: escala(t, t.vistas[COBERTURA]["gid"], "1:200"),
    "faixa_de_outra": lambda t: aplicar(t, lambda f: V.mudar_faixa(f, t.vistas[COBERTURA]["gid"], 1.5, None)),
    "criar_planta": nova_planta,
    "criar_corte": novo_corte,
    "duplicar_a_propria": lambda t: t.w._duplicar_vista(t.lig.gid),
    "duplicar_com_subjacencia": duplicar_com_subjacencia,
    "apagar_outra": lambda t: t.w._apagar_vista(t.vistas[COBERTURA]["gid"]),
}


@pytest.mark.parametrize("acao", ACOES)
def test_10_passo_so_de_vista_nao_pede_o_completo(planta, erros, acao):  # noqa: F811
    t, lig, h = planta, planta.lig, planta.w.projeto.historico
    n, rev = len(t.ger.pedidos), h.revisao
    ACOES[acao](t)
    assert h.revisao > rev, "a ação gravou"
    for depois in (lambda: None, t.w.desfazer_global, lambda: t.w.desfazer_global(refazer=True)):
        depois()
        sossegar(t, lig)
        assert t.w.ligacao_planta(lig.gid) is lig and lig.aberta()
        assert len(t.ger.pedidos) == n, "nenhuma peça mudou"
        hachuras(t, 50)
    assert erros == []


def test_11_criar_e_apagar_a_mesma_vista(planta, erros):  # noqa: F811
    t, n = planta, len(planta.ger.pedidos)
    t.w._duplicar_vista(t.lig.gid)
    sossegar(t, t.lig)
    with t.w.projeto.sessao.ler() as a:
        (novo,) = [v["gid"] for v in V.listar_vistas(a) if v["gid"] not in {x["gid"] for x in t.vistas.values()}]
    t.w._apagar_vista(novo)
    sossegar(t, t.lig)
    assert len(t.ger.pedidos) == n and erros == []


def test_11b_apagar_vista_com_desenho_2d(planta, erros):  # noqa: F811
    """O passo traz a vista e os desenhos dela juntos (revisão Opus, item 1)."""
    t, lig, cob = planta, planta.lig, planta.vistas[COBERTURA]["gid"]
    desenho2d.criar_linha(t.w.projeto.sessao, t.w.projeto.historico, cob, [(0.0, 0.0), (2.0, 0.0)], "media")
    t.w._aplicar_resumo(t.w.projeto.historico.ultimo_resumo)
    sossegar(t, lig)
    n = len(t.ger.pedidos)
    vistas_edicao.apagar_completo(t.w.projeto.sessao, t.w.projeto.historico, cob)
    resumo = t.w.projeto.historico.ultimo_resumo
    assert len(resumo.apagados) >= 3, "vista, grupo e desenho"
    t.w._aplicar_resumo(resumo)
    for depois in (lambda: None, t.w.desfazer_global, lambda: t.w.desfazer_global(refazer=True)):
        depois()
        sossegar(t, lig)
        assert len(t.ger.pedidos) == n, "nenhuma peça mudou"
        hachuras(t, 50)
    assert erros == []


def responder_com_base(t, p):
    """Resposta que serve de base: a próxima edição pede só o trecho. No pedido de trecho, só as peças pedidas."""
    so = p.opcoes.get("so_guids")
    vivas = [g for g in t.lig.camada.guids() if so is None or g in so]
    dados = {"svg": C8.svg_de(t.lig, vivas), "revisao": p.revisao, "incompleta": False, "faltantes": [], "tempos": {},
             "motor_pecas": []}
    t.ger.pronto.emit(p.chave, dados if so is None else {**dados, "so_guids": so})
    sossegar(t, t.lig)


@pytest.fixture
def com_base(atraso_curto, com_cena):  # noqa: F811
    t = com_cena
    responder_com_base(t, t.ger.da_vista(t.lig.gid)[0])
    hachuras(t, 50)
    return t


def renomear_e_apagar_antes_de_ler(t):
    """Dois passos gravados antes de o fundo ler o primeiro: a vista renomeada já não está no arquivo."""
    cob = t.vistas[COBERTURA]["gid"]
    _, r1 = gravar(t, lambda f: V.renomear_vista(f, cob, "Cobre"))
    vistas_edicao.apagar_completo(t.w.projeto.sessao, t.w.projeto.historico, cob)
    r2 = t.w.projeto.historico.ultimo_resumo
    assert cob in r1.alterados and cob in r2.apagados
    t.lig.passo(r1)
    t.lig.passo(r2)
    sossegar(t, t.lig)


def test_11c_vista_renomeada_e_apagada_nao_joga_fora_a_base(com_base, erros):
    """Revisão Opus, item 2a: a próxima edição de peça continua pedindo só o trecho."""
    t, n = com_base, len(com_base.ger.pedidos)
    renomear_e_apagar_antes_de_ler(t)
    assert len(t.ger.pedidos) == n
    C8.mover(t, [t.A], 0.5)
    sossegar(t, t.lig)
    (p,) = t.ger.pedidos[n:]
    assert t.A in p.opcoes.get("so_guids", ()), "pediu a planta inteira"
    responder_com_base(t, p)
    hachuras(t, 50)
    assert len(t.ger.pedidos) == n + 1 and erros == []


def test_11d_vista_renomeada_e_apagada_com_o_trecho_em_voo(com_base, erros):
    """Revisão Opus, item 2b: a resposta do trecho continua valendo."""
    t, n = com_base, len(com_base.ger.pedidos)
    C8.mover(t, [t.A], 0.5)
    sossegar(t, t.lig)
    (p,) = t.ger.pedidos[n:]
    assert t.A in p.opcoes["so_guids"]
    renomear_e_apagar_antes_de_ler(t)
    responder_com_base(t, p)
    assert len(t.ger.pedidos) == n + 1, "descartou o trecho e pediu a planta inteira"
    hachuras(t, 50)
    assert erros == []


# ---------- guardas: o que continua pedindo ----------

def subir_nivel(f, gid):
    n = f.by_guid(gid)
    p = n.ObjectPlacement.RelativePlacement.Location
    x, y, z = p.Coordinates
    p.Coordinates = (x, y, z + 0.1)
    n.Elevation = (n.Elevation or 0.0) + 0.1


def renomear_vista_e_parede(t, f):
    V.renomear_vista(f, t.lig.gid, "Baixa")
    f.by_guid(t.A).Name = "Parede do teste"


def faixa_e_escala(t, f):
    V.mudar_faixa(f, t.lig.gid, 1.5, None)
    V.mudar_escala(f, t.lig.gid, "1:100")


@pytest.mark.parametrize("fn", [
    lambda t, f: V.mudar_faixa(f, t.lig.gid, 1.5, None), faixa_e_escala,
    lambda t, f: subir_nivel(f, t.niveis["Térreo"]), renomear_vista_e_parede,
], ids=["altura_do_corte", "altura_do_corte_e_escala", "cota_do_nivel", "vista_e_parede"])
def test_12_guarda_passo_que_muda_o_desenho_pede_um_completo(planta, erros, fn):  # noqa: F811
    t, n = planta, len(planta.ger.pedidos)
    _, resumo = gravar(t, lambda f: fn(t, f))
    t.lig.passo(resumo)  # direto: pela janela, o nível que muda de cota também recarrega o 3D
    sossegar(t, t.lig)
    novos = t.ger.pedidos[n:]
    assert len(novos) == 1 and novos[0].vista == t.lig.gid and novos[0].revisao == t.w.projeto.historico.revisao
    assert erros == []


def test_13_guarda_vista_e_peca_em_passos_seguidos(planta, erros):  # noqa: F811
    t, n = planta, len(planta.ger.pedidos)
    C8.mover(t, [t.A], 0.5)
    renomear(t, t.lig.gid, "Baixa")  # o passo de vista não cancela o pedido da parede
    sossegar(t, t.lig)
    novos = t.ger.pedidos[n:]
    assert novos and novos[-1].revisao == t.w.projeto.historico.revisao
    assert erros == []


# ---------- corte ----------

def corte_na_escala(t, den):
    # a aba que volta a aparecer refaz a conta 300 ms depois, sem aviso: espera a hachura, e só então confere
    _aguardar(lambda: espaco(t.lig.camada.peca(t.K).hachura) == esperado(den, GENERICA_MM), 5.0)
    assert t.lig.camada.escala_denominador == den
    assert espaco(t.lig.camada.peca(t.K).hachura) == esperado(den, GENERICA_MM)
    assert espaco(B3.linhas(t.lig, "hachura", t.K)) == esperado(den, GENERICA_MM), "o que a tela desenha"


def corte_certo(t, den):
    B3.completa(t.lig)
    corte_na_escala(t, den)
    B3.vista(t.lig, t.A, B3.ret(2, 5, 6, 7.8))
    B3.vista(t.lig, t.B, B3.B_ATRAS_DE_A)
    B3.cortada(t.lig, t.K, B3.K_CORTE)


def test_20_corte_troca_a_hachura_sem_reabrir_e_desfaz(corte, erros):  # noqa: F811
    t, lig = corte, corte.lig
    escala(t, t.gid, "1:50")  # a aba do teste abre sem escala (1:100)
    sossegar(t, lig)
    corte_certo(t, 50)
    lig.widget.definir_vista((3.0, 6.0), 0.02)
    camada, widget = lig.camada, lig.widget
    escala(t, t.gid, "1:20")
    sossegar(t, lig)
    corte_certo(t, 20)
    t.w.desfazer_global()
    sossegar(t, lig)
    corte_certo(t, 50)
    assert lig.camada is camada and lig.widget is widget
    assert widget.centro() == (3.0, 6.0) and widget.metros_por_px() == 0.02
    assert erros == []


def test_21_corte_com_a_conta_em_andamento(corte, erros):  # noqa: F811
    t, lig = corte, corte.lig
    t.s.prender = lambda g: t.K in g
    B3.trocar(t, {t.A: B3.A2_})
    assert _aguardar(t.s.presa.is_set, 10.0)
    escala(t, t.gid, "1:20")
    B3.esperar(0.3)
    t.s.soltar.set()
    sossegar(t, lig)
    B3.completa(lig)
    corte_na_escala(t, 20)
    B3.vista(lig, t.B, B3.B_ATRAS_DE_A2)
    assert erros == []


def test_21b_corte_vazio_nao_fica_simplificado(base, monkeypatch, erros):  # noqa: F811
    """Revisão Opus, item 3: sem nenhuma peça, a escala troca com a primeira conta em andamento."""
    t, sessao = base, base.w.projeto.sessao
    ler, presa, soltar = sessao.ler, threading.Event(), threading.Event()
    lig = t.lig = B3.nova_ligacao(t, t.gid)
    assert _aguardar(lig.pronta, 15.0) and lig.simplificada()

    def preso(*a, **k):  # a próxima leitura do fundo é a da primeira conta; para antes de entrar, e o passo consegue gravar
        if threading.current_thread() is not threading.main_thread() and not presa.is_set():
            presa.set()
            soltar.wait(15)
        return ler(*a, **k)
    monkeypatch.setattr(sessao, "ler", preso)
    try:
        assert _aguardar(presa.is_set, 5.0)
        escala(t, t.gid, "1:20")
        assert _aguardar(lambda: lig.camada.escala_denominador == 20, 5.0)
        assert lig.simplificada(), "a conta ainda está presa"
    finally:
        soltar.set()
    assert _aguardar(lambda: not lig.simplificada(), 5.0), "o aviso ficou preso"
    assert lig.camada.guids() == [] and erros == []


def test_22_corte_com_a_aba_escondida(corte, erros):  # noqa: F811
    t, lig = corte, corte.lig
    i = t.w.abas.barra.currentIndex()
    t.w.abas.barra.setCurrentIndex(0)
    assert not lig.widget.isVisible()
    escala(t, t.gid, "1:20")
    sossegar(t, lig)
    t.w.abas.barra.setCurrentIndex(i)
    sossegar(t, lig)
    corte_certo(t, 20)
    assert erros == []


def test_23_corte_com_o_modelo_ocupado(corte, erros):  # noqa: F811
    t, lig = corte, corte.lig
    _, resumo = gravar(t, lambda f: V.mudar_escala(f, t.gid, "1:20"))
    with ocupado(t):
        lig.passo(resumo)
        B3.esperar(0.5)
    assert _aguardar(lambda: lig.camada.escala_denominador == 20, 5.0), "a escala nova se perdeu"
    sossegar(t, lig)
    corte_certo(t, 20)
    assert erros == []


def test_24_guarda_corte_nao_refaz_por_outra_vista(corte, erros):  # noqa: F811
    t, lig = corte, corte.lig
    escala(t, t.gid, "1:100")  # escala gravada = a da aba
    sossegar(t, lig)
    t.s.chamadas.clear()
    renomear(t, t.gid, "Corte B")
    escala(t, t.vistas[COBERTURA]["gid"], "1:20")
    t.w._duplicar_vista(t.gid)
    t.w._apagar_vista(t.vistas[COBERTURA]["gid"])
    sossegar(t, lig)
    assert t.s.chamadas == [] and not lig.simplificada()
    corte_certo(t, 100)
    assert erros == []
