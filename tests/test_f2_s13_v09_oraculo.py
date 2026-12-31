# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S13-V09 (Opus; só o autor do oráculo edita): faixa da vista na planta aberta e no painel.
Implementação só em `planta2d/leve.py`, `planta2d/ligacao.py` e `painel_vista.py`. Decisões do PO 4, 7 e 12; ADR-003 §18.
A faixa é a de `vistas_ifc.ler_faixa` (V02): corte e fundo em metros do nível da vista; fundo None = sem limite.
zc = nível + corte; zf = nível + fundo. Só na vista PLANTA:
  1. Peça com a base acima de zc não aparece, de qualquer classe (viga, porta e janela também) e de qualquer nível.
  2. Peça que atravessa zc: cortada, como hoje. Peça inteira abaixo de zc: em vista, como hoje.
  3. Peça com o topo abaixo de zf (folga de 1 mm) não aparece. A que passa de zf aparece inteira, sem recorte.
  4. Peça contida num nível ligado na subjacência ignora o fundo (não o item 1). A do próprio nível nunca ignora.
  5. Sem fundo gravado, ou com BottomHeight ilegível (IFC de fora): sem limite.
"Não aparece" = fora de `lig.camada.guids()` (sem clique nem snap) e de `lig.widget.comandos_desenho()`, igual antes de o
desenho completo chegar (leve), com ele na tela, e com os móveis no motor rápido (híbrido).
Aba aberta: `mudar_faixa`, desfazer, refazer e mexer nas peças valem sem reabrir, inclusive o que passa a aparecer. Resposta
do completo pedida antes da mudança não traz a peça de volta. Modelo ocupado: vale quando solta.
FORRO: nada muda, nem com BottomHeight gravado nele.
`LigacaoPlanta._calcular(fake, malhas, remover, params, gl, gp)` segue aceitando `params` de 4 a 6 itens (oráculos antigos).
`esquadria_da_entidade` segue com 10 itens, aceitos assim em `esq_info` (S07 D5): a altura para o fundo vai por fora.
Painel (`PainelVista`), só na PLANTA: `edt_corte` e `edt_fundo` (QLineEdit), também em `campos["corte"]` e `campos["fundo"]`.
  Na unidade do projeto, contados do nível. Fundo sem limite = campo vazio com texto de fundo (placeholder); apagar o texto
  grava "sem limite". 1 passo por campo; valor igual não grava; corte <= 0 ou fundo >= corte: recusa com frase em `lbl_erro`.
  Esc volta o valor do próprio campo. Não existe campo Topo.
Os testes "guarda" já passam hoje: impedem a solução que esconde ou muda demais."""
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

import openbim_app.vistas_ifc as V
import s06_t07_aux as S7
import test_f2_s13_v04_painel_vista as V4
import test_f2_v2d_b3_oraculo as B3
import test_f2_v2d_c8c_oraculo as C8
from openbim_app import esquadrias as ES, paredes as PA
from openbim_app.planta2d import leve, ligacao
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v01_navegador import cortes_e_forro, ocupado
from test_f2_v2d_c7_oraculo import _aguardar, _pastas_isoladas, abrir, erros, janela7, ligar_cena  # noqa: F401

# nome: (classe, base, topo) em metros do Térreo; caixas de 0,8 x 0,6 separadas 2 m, para nenhuma tampar a outra
CAIXAS = {
    "movel": ("IfcFurniture", 0.0, 0.7),
    "armario": ("IfcFurniture", 0.0, 2.0),
    "aereo": ("IfcFurniture", 1.5, 2.2),
    "mureta": ("IfcWall", 0.0, 1.0),
    "parede": ("IfcWall", 0.0, 2.8),
    "parede_alta": ("IfcWall", 1.5, 2.8),
    "rente_abaixo": ("IfcWall", 1.195, 2.0),
    "rente_acima": ("IfcWall", 1.205, 2.0),
    "piso": ("IfcSlab", -0.12, 0.0),
    "rebaixo": ("IfcSlab", -0.12, -0.02),
    "laje_teto": ("IfcSlab", 2.6, 2.75),
    "viga_baixa": ("IfcBeam", 0.9, 1.4),
    "viga": ("IfcBeam", 2.3, 2.7),
    "viga_de_cima": ("IfcBeam", 2.4, 2.75),  # contida na Cobertura
    "porta": ("IfcDoor", 0.0, 2.1),
    "porta_alta": ("IfcDoor", 1.5, 2.6),
    "janela_baixa": ("IfcWindow", 0.3, 0.8),
    "janela": ("IfcWindow", 1.0, 2.0),
    "janela_alta": ("IfcWindow", 1.5, 2.1),
}
ACIMA = {"aereo", "parede_alta", "rente_acima", "laje_teto", "viga", "viga_de_cima", "porta_alta", "janela_alta"}
NA_PAREDE = {"hospedeira", "janela_na_parede"}  # janela feita pelo programa, 0,30 a 0,70, na parede de 0 a 2,8
TODAS = set(CAIXAS) | NA_PAREDE
MODOS = ("leve", "completo", "hibrido")


def montar(t, monkeypatch, modo):
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    monkeypatch.setenv("OBIM_HIBRIDO_MOVEIS", "1" if modo == "hibrido" else "0")
    ligar_cena(t, monkeypatch)
    t.modo, t.pr, t.falhas = modo, t.w.projeto, []
    if modo == "leve":  # o motor não responde: a tela fica só com o desenho leve
        t.ger = C8.GerenteFalso()
        monkeypatch.setattr(t.w, "gerente_planta", lambda: t.ger)
    else:
        t.w.gerente_planta().falhou.connect(lambda _c, m: t.falhas.append(m))
    return t


def bruto(t, fn):
    r, resumo = B3.gravar(t, fn)
    t.w._aplicar_resumo(resumo)
    return r


def assentar(t):
    lig = t.lig
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    B3.esperar(0.2)
    assert lig.aguardar(15.0)
    if t.modo != "leve":
        assert _aguardar(lambda: not lig._timer.isActive() and lig._chave is None and not lig.ocupada()
                         and lig._completo is not None, 40.0), f"o completo não assentou: {t.falhas}"
        assert lig.aguardar(15.0) and not lig.simplificada() and t.falhas == []


def por_caixas(t, caixas, nivel="Térreo", x=0.0, y=0.0):
    def fn(f):
        k, n = PA._k(f), f.by_guid(t.niveis[nivel])
        z0, saida = float(n.Elevation or 0.0), {}
        for i, (nome, (cls, a, b)) in enumerate(caixas.items()):
            larg = {"OverallWidth": 0.8 * k, "OverallHeight": (b - a) * k} if cls in ("IfcDoor", "IfcWindow") else {}
            e = S7.caixa(f, cls, nome, (x + 2.0 * i) * k, y * k, z0 + a * k, 0.8 * k, 0.6 * k, (b - a) * k, **larg)
            S7.conter(f, n, e)
            saida[nome] = e.GlobalId
        return saida
    return bruto(t, fn)


@pytest.fixture(params=MODOS)
def casa(request, janela7, monkeypatch, erros):  # noqa: F811
    t = montar(janela7, monkeypatch, request.param)
    t.g = por_caixas(t, {n: c for n, c in CAIXAS.items() if n != "viga_de_cima"})

    def de_cima(f):
        k, (cls, a, b) = PA._k(f), CAIXAS["viga_de_cima"]
        e = S7.caixa(f, cls, "viga_de_cima", 0.0, 8.0 * k, a * k, 0.8 * k, 0.6 * k, (b - a) * k)
        S7.conter(f, f.by_guid(t.niveis["Cobertura"]), e)
        return e.GlobalId
    t.g["viga_de_cima"] = bruto(t, de_cima)
    pr = t.pr
    h = t.g["hospedeira"] = PA.criar(pr.sessao, pr.historico, PA.Geo(
        t.niveis["Térreo"], (0.0, 12.0), (4.0, 12.0), 0.0, 2.8, 0.15, "eixo", None), fabrica=("Parede 15 cm", "Bloco cerâmico"))
    t.w._parede_criada(h)
    t.g["janela_na_parede"] = ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria(
        "janela", h, 2.0, 1.0, 0.4, 0.3, None, None, None), fabrica=("Janela 100x40", "Madeira"))
    t.w._aplicar_resumo(pr.historico.ultimo_resumo)
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t)
    assentar(t)
    yield t
    assert erros == []


def visto(t):
    """{nome: "corte" | "vista"} do que a tela desenha; o que não é desenhado também não pode ficar na camada (clique e snap)."""
    nome, saida = {g: n for n, g in t.g.items()}, {}
    for c in t.lig.widget.comandos_desenho():
        if c.guid in nome and c.tipo in ("corte", "vista") and saida.get(nome[c.guid]) != "corte":
            saida[nome[c.guid]] = c.tipo
    na_camada = {nome[g] for g in t.lig.camada.guids() if g in nome}
    assert na_camada == set(saida), "camada (clique) diferente do desenho"
    if t.modo != "leve":
        do_completo = {nome[g] for g in t.lig.widget._completo if g in nome}
        assert do_completo <= set(saida) and "parede" in do_completo
    return saida


def faixa(t, corte, fundo, gid=None):
    bruto(t, lambda f: V.mudar_faixa(f, gid or t.lig.gid, corte, fundo))
    assentar(t)


def desfazer(t, refazer=False):
    t.w.desfazer_global(refazer=refazer)
    assentar(t)


def confere(t, fora):
    v = visto(t)
    assert set(v) == TODAS - set(fora)
    return v


# ---------- acima do corte ----------

def test_01_sem_faixa_gravada_nada_acima_do_corte_aparece(casa):
    v = confere(casa, ACIMA)
    assert {n for n, tipo in v.items() if tipo == "corte" and CAIXAS.get(n, ("",))[0] not in ("", "IfcDoor", "IfcWindow")} == {
        "armario", "parede", "rente_abaixo", "viga_baixa"}, "quem atravessa 1,20 é cortado; o resto fica em vista"


def test_02_mudar_a_altura_do_corte_com_a_aba_aberta(casa):
    t, lig = casa, casa.lig
    camada, widget = lig.camada, lig.widget
    faixa(t, 1.6, None)  # o que começa em 1,50 passa a ser cortado
    v = confere(t, {"laje_teto", "viga", "viga_de_cima"})
    assert {v[n] for n in ("aereo", "parede_alta", "rente_acima", "armario")} == {"corte"}
    assert {v[n] for n in ("viga_baixa", "mureta", "movel")} == {"vista"}
    faixa(t, 0.5, None)
    v = confere(t, ACIMA | {"rente_abaixo", "viga_baixa", "janela"})
    assert {v[n] for n in ("movel", "mureta", "armario", "parede")} == {"corte"} and v["piso"] == "vista"
    desfazer(t)
    confere(t, {"laje_teto", "viga", "viga_de_cima"})
    desfazer(t)
    v = confere(t, ACIMA)
    assert v["movel"] == v["mureta"] == "vista"
    desfazer(t, refazer=True)
    confere(t, {"laje_teto", "viga", "viga_de_cima"})
    assert t.w.ligacao_planta(lig.gid) is lig and lig.camada is camada and lig.widget is widget


def test_03_viga_e_laje_cortadas_quando_o_corte_chega_nelas(casa):
    faixa(casa, 2.65, None)
    v = confere(casa, ())
    assert {v[n] for n in ("viga", "viga_de_cima", "laje_teto", "parede")} == {"corte"} and v["armario"] == "vista"


# ---------- fundo ----------

@pytest.mark.parametrize("corte, fundo, somem", [
    (1.2, 0.0, {"rebaixo"}),  # topo do piso em 0,00 = no limite: fica
    (1.2, -0.05, set()),
    (1.2, 0.7005, {"rebaixo", "piso"}),  # móvel e janela da parede com topo 0,70: 0,5 mm está na folga
    (1.2, 0.702, {"rebaixo", "piso", "movel", "janela_na_parede"}),  # 2 mm não está
    (1.2, 0.9, {"rebaixo", "piso", "movel", "janela_na_parede", "janela_baixa"}),
    (1.2, 1.1, {"rebaixo", "piso", "movel", "janela_na_parede", "janela_baixa", "mureta"}),
])
def test_04_fundo_esconde_so_o_que_termina_abaixo_dele(casa, corte, fundo, somem):
    antes = visto(casa)
    faixa(casa, corte, fundo)
    v = confere(casa, ACIMA | somem)
    assert all(v[n] == antes[n] for n in v), "quem fica não muda de desenho"


def test_05_corte_alto_e_fundo_alto(casa):
    """Corte 2,50 e fundo 2,20: porta de 2,10 e armário de 2,00 terminam antes do fundo; o que chega a 2,20 fica."""
    faixa(casa, 2.5, 2.2)
    v = confere(casa, TODAS - {"aereo", "parede", "parede_alta", "viga", "viga_de_cima", "porta_alta", "hospedeira"})
    assert v["aereo"] == "vista" and {v[n] for n in ("parede", "viga", "viga_de_cima")} == {"corte"}


def test_06_so_o_fundo_muda_desfaz_refaz_e_reabre(casa):
    t = casa
    faixa(t, 1.2, 0.0)
    confere(t, ACIMA | {"rebaixo"})
    faixa(t, 1.2, 0.9)
    alto = ACIMA | {"rebaixo", "piso", "movel", "janela_na_parede", "janela_baixa"}
    confere(t, alto)
    desfazer(t)
    confere(t, ACIMA | {"rebaixo"})
    desfazer(t)
    confere(t, ACIMA)
    desfazer(t, refazer=True)
    desfazer(t, refazer=True)
    confere(t, alto)
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(t.lig.gid))
    t.lig = abrir(t)
    assentar(t)
    confere(t, alto)
    faixa(t, 1.2, None)
    confere(t, ACIMA)


def test_07_peca_que_atravessa_o_fundo_aparece_inteira(casa):
    """Contorno da mureta (0 a 1,00) igual com o fundo em 0,50: o fundo não recorta."""
    t = casa
    antes = np.array(t.lig.camada.peca(t.g["mureta"]).arestas)
    faixa(t, 1.2, 0.5)
    v = confere(t, ACIMA | {"rebaixo", "piso"})
    assert v["mureta"] == "vista" and np.array_equal(t.lig.camada.peca(t.g["mureta"]).arestas, antes)


def altura(t, nome, dz):
    def fn(f):
        loc, k = f.by_guid(t.g[nome]).ObjectPlacement.RelativePlacement.Location, PA._k(f)
        x, y, z = loc.Coordinates
        loc.Coordinates = (x, y, z + dz * k)
    bruto(t, fn)
    assentar(t)


def test_08_mexer_nas_pecas_com_a_faixa_ligada(casa):
    t = casa
    faixa(t, 1.2, 0.0)
    fora = ACIMA | {"rebaixo"}
    altura(t, "mureta", -1.5)  # topo em -0,50
    confere(t, fora | {"mureta"})
    altura(t, "movel", -1.0)  # topo em -0,30
    confere(t, fora | {"mureta", "movel"})
    altura(t, "rebaixo", 0.1)  # topo em 0,08
    confere(t, ACIMA | {"mureta", "movel"})
    altura(t, "movel", 2.0)  # 1,00 a 1,70: atravessa o corte
    assert confere(t, ACIMA | {"mureta"})["movel"] == "corte"
    altura(t, "movel", 0.5)  # 1,50 a 2,20: passou do corte
    confere(t, ACIMA | {"mureta", "movel"})
    altura(t, "viga", -2.0)  # 0,30 a 0,70
    assert confere(t, (ACIMA - {"viga"}) | {"mureta", "movel"})["viga"] == "vista"
    desfazer(t)
    confere(t, ACIMA | {"mureta", "movel"})


def test_09_bottom_height_ilegivel_e_sem_limite(casa):
    t = casa
    faixa(t, 1.2, 0.9)

    def estragar(f):
        for p in f.by_type("IfcPropertySingleValue"):
            if p.Name == "BottomHeight":
                p.NominalValue = f.create_entity("IfcLabel", "baixo")
    bruto(t, estragar)
    assentar(t)
    confere(t, ACIMA)


# ---------- subjacência ----------

@pytest.mark.parametrize("modo", MODOS)
def test_10_nivel_ligado_na_subjacencia_ignora_o_fundo(janela7, monkeypatch, erros, modo):  # noqa: F811
    t = montar(janela7, monkeypatch, modo)
    with t.pr.sessao.ler() as f:
        k = PA._k(f)
        cob = float(f.by_guid(t.niveis["Cobertura"]).Elevation) / k
    assert cob > 2.0
    t.g = por_caixas(t, {"de_baixo": ("IfcWall", 0.0, cob - 0.5), "chamine": ("IfcWall", cob + 1.5, cob + 2.0)})
    t.g |= por_caixas(t, {"parede": ("IfcWall", 0.0, 2.8), "enterrada": ("IfcSlab", -0.6, -0.3),
                          "alta": ("IfcWall", 1.5, 2.0)}, "Cobertura", y=5.0)
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t, "Planta Cobertura")
    assentar(t)
    assert visto(t) == {"parede": "corte", "enterrada": "vista"}
    t.lig.definir_subjacencia(t.niveis["Térreo"])
    assentar(t)
    com = {"parede": "corte", "enterrada": "vista", "de_baixo": "vista"}
    assert visto(t) == com, "a chaminé do nível de baixo começa acima do corte"
    faixa(t, 1.2, 0.0)
    del com["enterrada"]
    assert visto(t) == com, "a do próprio nível obedece ao fundo mesmo na altura do nível ligado"
    t.lig.definir_subjacencia(None)
    assentar(t)
    assert visto(t) == {"parede": "corte"}
    t.lig.definir_subjacencia(t.niveis["Térreo"])
    assentar(t)
    assert visto(t) == com
    desfazer(t)
    assert visto(t) == {**com, "enterrada": "vista"}
    assert erros == []


# ---------- corridas ----------

@pytest.fixture
def leve_so(janela7, monkeypatch, erros):  # noqa: F811
    t = montar(janela7, monkeypatch, "leve")
    t.g = por_caixas(t, {"parede": ("IfcWall", 0.0, 2.8), "mureta": ("IfcWall", 0.0, 0.6), "alta": ("IfcWall", 1.5, 2.8)})
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t)
    assentar(t)
    yield t
    assert erros == []


def test_11_resposta_pedida_antes_da_faixa_nao_traz_a_peca_de_volta(leve_so):
    t = leve_so
    (p,) = t.ger.da_vista(t.lig.gid)
    x0, y0, x1, y1 = t.lig.camada.peca(t.g["mureta"]).caixa
    svg = C8.svg_de(t.lig, [t.g["parede"]], extra=C8.retangulo_svg(t.g["mureta"], x0, y0, x1, y1).replace("IfcSpace", "IfcWall"))
    faixa(t, 1.2, 0.9)
    t.ger.responder(p, svg)
    assentar(t)
    assert set(visto(t)) == {"parede"}


def test_12_modelo_ocupado_a_faixa_vale_quando_solta(leve_so):
    t = leve_so
    _, resumo = B3.gravar(t, lambda f: V.mudar_faixa(f, t.lig.gid, 1.6, 0.9))
    with ocupado(t):
        t.lig.passo(resumo)
        B3.esperar(0.5)
    assert _aguardar(lambda: t.g["mureta"] not in t.lig.camada.guids(), 5.0), "a faixa nova se perdeu"
    assentar(t)
    assert visto(t) == {"parede": "corte", "alta": "corte"}


def test_13_guarda_uma_mudanca_um_pedido(leve_so):
    t = leve_so
    for corte, fundo in ((1.6, None), (1.6, 0.0)):
        n = len(t.ger.pedidos)
        faixa(t, corte, fundo)
        assert len(t.ger.pedidos) == n + 1


def test_14_peca_pesada_so_com_caixa(leve_so):
    """Peça sem malha (pesada demais) vira retângulo; o do que está acima do corte ou abaixo do fundo também sai."""
    t, n = leve_so, leve_so.lig.camada.nivel
    faixa(t, 1.2, 0.0)

    def caixa(a, b):  # espaço da cena: o deslocamento sai da cota
        z = t.v._adaptador.deslocamento[2]
        return leve.Malha(None, None, n, (0.0, 0.0, a - z, 1.0, 1.0, b - z))
    c = t.lig.calcular({"acima": caixa(1.5, 2.0), "corta": caixa(0.0, 2.0), "abaixo": caixa(0.0, 0.7), "fundo": caixa(-0.5, -0.1)})
    assert {g for g, d in c.preparado.items() if d is not None} == {"corta", "abaixo"}


# ---------- forro ----------

@pytest.mark.parametrize("com_fundo", [False, True])
def test_15_guarda_planta_de_forro_nao_muda(casa, com_fundo):
    """O forro olha para cima: tudo o que passa do corte, em qualquer altura; a faixa da planta não chega nele."""
    t = casa
    gid = bruto(t, lambda f: V.criar_planta_do_pavimento(f, f.by_guid(t.niveis["Térreo"]), "Forro", tipo="FORRO"))
    if com_fundo:  # só um IFC de fora teria isto; aplicado ao forro, 2,50 esconderia armário, aéreo e portas
        bruto(t, lambda f: V._gravar_props(f, f.by_guid(gid), "OBIM_View", {"BottomHeight": ("IfcReal", 2.5)}))
        faixa(t, 0.5, 0.2)
    with t.pr.sessao.ler() as a:
        t.vistas["Forro"] = next(v for v in V.listar_vistas(a) if v["gid"] == gid)
    t.lig, t.modo = abrir(t, "Forro", "Térreo"), "leve"  # o forro só tem o desenho leve
    assentar(t)
    v = visto(t)
    assert set(v) == TODAS - {"movel", "mureta", "piso", "rebaixo", "janela_alta"}, "igual a antes da faixa"
    assert {v[n] for n in ("viga", "viga_de_cima", "laje_teto", "aereo")} == {"vista"}


# ---------- painel ----------

def campos(t):
    p = V4.pv(t)
    assert hasattr(p, "edt_corte") and hasattr(p, "edt_fundo"), "faltam os campos da faixa"
    assert p.campos["corte"] is p.edt_corte and p.campos["fundo"] is p.edt_fundo
    return p


def gravada(t, nome=V4.TERREO):
    gid = V4.vista(t, nome)["gid"]
    with t.w.projeto.sessao.ler() as a:
        return tuple(V.ler_faixa(a, gid))


def test_20_painel_mostra_e_grava_um_passo_por_campo(janela7):  # noqa: F811
    t = janela7
    V4.abrir(t, V4.TERREO)
    p, antes = campos(t), V4.passo(t)
    assert p.edt_corte.isVisible() and p.edt_fundo.isVisible() and p.edt_corte.isEnabled() and p.edt_fundo.isEnabled()
    assert (p.edt_corte.text(), p.edt_fundo.text()) == ("1,20", "") and p.edt_fundo.placeholderText()
    for ed, texto in ((p.edt_corte, "1,2"), (p.edt_fundo, "")):
        V4.escrever(ed, texto)
        assert V4.passo(t) is antes, "valor igual não grava"
    V4.escrever(p.edt_corte, "1,5")
    assert gravada(t) == (1.5, None) and p.edt_corte.text() == "1,50"
    V4.escrever(p.edt_fundo, "-0,4")
    assert gravada(t) == (1.5, -0.4) and p.edt_fundo.text() == "-0,40"
    assert gravada(t, V4.COBERTURA) == (1.2, None)
    t.w.desfazer_global()
    V4.ev()
    assert gravada(t) == (1.5, None) and (p.edt_corte.text(), p.edt_fundo.text()) == ("1,50", "")
    t.w.desfazer_global()
    V4.ev()
    assert gravada(t) == (1.2, None) and p.edt_corte.text() == "1,20"


def test_21_fundo_zero_e_valor_e_apagar_o_texto_tira_o_limite(janela7):  # noqa: F811
    t = janela7
    V4.abrir(t, V4.TERREO)
    p = campos(t)
    V4.escrever(p.edt_fundo, "0")
    assert gravada(t) == (1.2, 0.0) and p.edt_fundo.text() == "0,00"
    V4.escrever(p.edt_fundo, "  ")
    assert gravada(t) == (1.2, None) and p.edt_fundo.text() == "" and not p.lbl_erro.isVisible()


@pytest.mark.parametrize("campo, texto", [("corte", "0"), ("corte", "-1"), ("corte", "0,3"), ("corte", "0,2"), ("corte", ""),
                                          ("corte", "abc"), ("fundo", "1,2"), ("fundo", "2"), ("fundo", "abc")])
def test_22_recusa_explica_e_esc_volta_o_valor_do_campo(janela7, campo, texto):  # noqa: F811
    t = janela7
    V4.abrir(t, V4.TERREO)
    bruto(t, lambda f: V.mudar_faixa(f, t.vistas[V4.TERREO]["gid"], 1.2, 0.3))
    V4.ev()
    p = campos(t)
    ed, valor, antes = p.campos[campo], {"corte": "1,20", "fundo": "0,30"}[campo], V4.passo(t)
    assert ed.text() == valor
    V4.escrever(ed, texto)
    assert V4.passo(t) is antes and gravada(t) == (1.2, 0.3) and p.lbl_erro.isVisible() and p.lbl_erro.text()
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    assert ed.text() == valor and not p.lbl_erro.isVisible()


def test_23_so_a_planta_tem_faixa_e_nao_ha_topo(janela7):  # noqa: F811
    t = janela7
    bruto(t, cortes_e_forro)
    V4.abrir(t, V4.TERREO)
    p = campos(t)
    rotulos = [r for r in p.findChildren(QLabel) if r.buddy() in (p.edt_corte, p.edt_fundo)]
    assert len(rotulos) == 2 and all(r.isVisible() for r in rotulos)
    assert not any("topo" in r.text().casefold() for r in p.findChildren(QLabel)) and "topo" not in p.campos
    for nome in ("Corte A", "Forro Térreo"):
        V4.abrir(t, nome)
        assert p.isVisible() and not p.edt_corte.isVisible() and not p.edt_fundo.isVisible(), nome
        assert not any(r.isVisible() for r in rotulos), nome
    V4.abrir(t, V4.COBERTURA)
    assert p.edt_corte.isVisible() and p.edt_fundo.isVisible()


def test_24_unidade_do_projeto(janela7):  # noqa: F811
    t = janela7
    V4.abrir(t, V4.TERREO)
    p = campos(t)
    t.w._ctrl_propriedades.definir_unidades({"comprimento": ("cm", 0.01, 0)})
    assert (p.edt_corte.text(), p.edt_fundo.text()) == ("120", "")
    V4.escrever(p.edt_corte, "150")
    V4.escrever(p.edt_fundo, "-40")
    assert gravada(t) == pytest.approx((1.5, -0.4))


def test_25_somente_leitura_mostra_cinza(janela7):  # noqa: F811
    t = janela7
    t.w.projeto.somente_leitura = True
    V4.abrir(t, V4.TERREO)
    p = campos(t)
    assert p.edt_corte.text() == "1,20" and not p.edt_corte.isEnabled() and not p.edt_fundo.isEnabled()
    t.w.projeto.somente_leitura = False


def test_26_campo_pendente_grava_na_planta_certa_antes_de_trocar(janela7):  # noqa: F811
    t = janela7
    V4.abrir(t, V4.COBERTURA)
    V4.abrir(t, V4.TERREO)
    p = campos(t)
    p.edt_fundo.setText("0,1")
    t.w.abas.barra.setCurrentIndex(1)
    V4.ev()
    assert gravada(t) == (1.2, 0.1) and gravada(t, V4.COBERTURA) == (1.2, None) and p.edt_fundo.text() == ""


def test_27_do_painel_ate_a_tela(leve_so):
    t = leve_so
    V4.escrever(campos(t).edt_fundo, "0,9")
    assentar(t)
    assert set(visto(t)) == {"parede"}
    V4.escrever(campos(t).edt_corte, "1,6")
    assentar(t)
    assert set(visto(t)) == {"parede", "alta"}
