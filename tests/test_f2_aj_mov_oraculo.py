# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-AJ-MOV (Opus; só o autor do oráculo edita): peça registrada em OUTRO pavimento, na planta deste.
Decisão do PO (29 e 30/12): tudo o que é visível na faixa de vista é desenhado inteiro, seja qual for o pavimento em que a peça está
registrada (contida), de qualquer classe, também parede e viga. Só vista PLANTA; as alturas valem para qualquer classe, também porta e janela.
zc = nível da vista + corte; piso = cota do nível da vista; zf = nível + fundo gravado. Peça de outro pavimento:
  0. O nível seguinte não limita nada: se ele fica abaixo do corte (mezanino), vale do mesmo jeito até zc.
  1. Base acima de zc: não aparece (F2-S13-V09, item 1).
  2. Limite de baixo = zf quando há fundo gravado (acima OU abaixo do piso); sem fundo, o piso. Topo abaixo dele: não aparece.
  3. Sem fundo gravado, o topo que só encosta no piso também não aparece: senão toda parede do andar de baixo sujaria a planta
     de cima. (Com fundo gravado, a folga é a do V09; o encosto exato não é cobrado aqui.)
  4. O resto aparece igual à mesma peça registrada neste pavimento: mesmo tipo de linha (corte ou vista), traço, cor, largura e
     camada (leve ou completo). O móvel cortado mostra também o que tem abaixo do corte. Quem cruza zf ou o piso sai inteiro.
  5. Cada peça é pintada por UMA camada só, sem linha repetida. `camada.guids()` (clique) = o que é pintado.
  6. Trocar só o pavimento registrado, sem mover a peça, não muda o desenho.
Não muda: a peça do próprio pavimento (abaixo do piso aparece, sem fundo gravado), as categorias ocultas, as peças escondidas, a
subjacência e a planta de FORRO.
Livre: como selecionar (nenhuma assinatura é fixada) e a opacidade das linhas da camada leve (`Peca.outro_nivel` segue True).
Régua: GÊMEAS. Cada peça existe duas vezes, uma registrada aqui e outra ("nome@") no outro pavimento, `DY` m ao lado; uma tem de ser
pintada como a outra. Valores absolutos conferem a régua. Tudo roda com o desenho leve, o completo e os móveis no motor rápido
(híbrido), com o cache 3D ligado (o conftest desliga os dois). Os testes "guarda" já passam hoje."""
import numpy as np
import pytest
import shapely

import openbim_app.vistas_ifc as V
import s06_t07_aux as S7
import test_f2_s13_v09_oraculo as V9
from openbim_app import edicao as ED, niveis as N, paredes as PA
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v09_oraculo import altura, assentar, bruto, desfazer, faixa
from test_f2_v2d_c7_oraculo import _pastas_isoladas, abrir, erros, janela7  # noqa: F401

DY = 20.0
OUTRO = {"Térreo": "Cobertura", "Cobertura": "Térreo"}
# nome: (classe, base, topo) em metros do nível da vista
VISTA = {
    "movel": ("IfcFurniture", 0.0, 0.7),
    "suspenso": ("IfcFurniture", 0.4, 1.0),
    "cruza_piso": ("IfcFurniture", -0.5, 0.5),
    "vaso": ("IfcSanitaryTerminal", 0.0, 0.4),
    "generico": ("IfcBuildingElementProxy", 0.0, 0.9),
    "mureta": ("IfcWall", 0.0, 1.0),
    "bancada": ("IfcSlab", 0.8, 0.9),
    "viga_baixa": ("IfcBeam", 0.5, 0.9),
    "guarda_corpo": ("IfcRailing", 0.0, 1.1),
    "janela_baixa": ("IfcWindow", 0.3, 0.8),
}
CORTE = {
    "armario": ("IfcFurniture", 0.0, 2.0),
    "atravessa": ("IfcFurniture", -1.0, 2.0),
    "rente_abaixo": ("IfcFurniture", 1.195, 2.0),
    "parede": ("IfcWall", 0.0, 2.8),
    "pilar": ("IfcColumn", -1.0, 2.8),
    "laje_no_corte": ("IfcSlab", 1.1, 1.3),
}
ESQUADRIA = {"porta": ("IfcDoor", 0.0, 2.1), "janela": ("IfcWindow", 1.0, 2.0)}  # símbolo próprio: só a gêmea confere
ACIMA = {
    "aereo": ("IfcFurniture", 1.5, 2.2),
    "rente_acima": ("IfcFurniture", 1.205, 2.0),
    "parede_alta": ("IfcWall", 1.5, 2.8),
    "janela_alta": ("IfcWindow", 1.5, 2.1),
}
OCULTAS = {"montante": ("IfcMember", 0.0, 2.0), "chapa": ("IfcPlate", 0.0, 0.5)}  # categorias que o completo não desenha
ABAIXO = {"enterrado": ("IfcFurniture", -1.0, -0.3), "mureta_enterrada": ("IfcWall", -1.0, -0.3)}  # a daqui aparece; a de fora, não
ENCOSTA = {"encosta": ("IfcFurniture", -0.8, 0.0), "parede_de_baixo": ("IfcWall", -2.8, 0.0)}
DEGRAUS = {"torre": "IfcFurniture", "parede_com_degrau": "IfcWall"}  # torre de 0 a 2,00 com degrau de 0,70 encostado
CAIXAS = {**VISTA, **CORTE, **ESQUADRIA, **ACIMA, **OCULTAS, **ABAIXO, **ENCOSTA}


@pytest.fixture(autouse=True)
def _ligado(monkeypatch):
    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)  # o híbrido é de cada modo (V9.montar)


# ---------- cena ----------

def _peca(f, k, cls, nome, x, y, z, partes, nivel):
    """Caixas (dx, dy, x0, y0, z0, altura) num elemento só, canto em (x, y, z) do mundo, registrado em `nivel`."""
    es = [S7.caixa(f, cls, nome, *(v * k for v in (x + x0, y + y0, z + z0, dx, dy, h)),
                   **({"OverallWidth": dx * k, "OverallHeight": h * k} if cls in ("IfcDoor", "IfcWindow") else {}))
          for dx, dy, x0, y0, z0, h in partes]
    e = es[0]
    rep = e.Representation.Representations[0]
    for outra, (_dx, _dy, x0, y0, z0, _h) in zip(es[1:], partes[1:]):
        (s,) = outra.Representation.Representations[0].Items
        b = partes[0]
        s.Position.Location.Coordinates = tuple(k * (p - q) for p, q in zip((x0, y0, z0), b[2:5]))
        rep.Items = (*rep.Items, s)
        outra.Representation = None
        f.remove(outra)
    S7.conter(f, nivel, e)
    return e.GlobalId


def cota(t, nivel):
    with t.pr.sessao.ler() as f:
        return float(f.by_guid(t.niveis[nivel]).Elevation) / PA._k(f)


def criar(t, planta, nomes, sufixos=("", "@"), outro=None):
    """Cria as gêmeas de `nomes` (em CAIXAS ou DEGRAUS) para a planta do nível `planta`, a "@" em `outro`; guarda em t.g."""
    z0, ordem = cota(t, planta), [*CAIXAS, *DEGRAUS]

    def fn(f):
        k, saida = PA._k(f), {}
        for nome in nomes:
            x = 2.5 * ordem.index(nome)
            if nome in DEGRAUS:
                cls, partes = DEGRAUS[nome], [(0.6, 0.6, 0.0, 0.0, 0.0, 2.0), (0.6, 0.4, 0.6, 0.1, 0.0, 0.7)]
            else:
                cls, a, b = CAIXAS[nome]
                partes = [(0.8, 0.6, 0.0, 0.0, a, b - a)]
            for s in sufixos:
                nivel = f.by_guid(t.niveis[(outro or OUTRO[planta]) if s else planta])
                saida[nome + s] = _peca(f, k, cls, nome + s, x, DY if s else 0.0, z0, partes, nivel)
        return saida
    t.g = {**getattr(t, "g", {}), **bruto(t, fn)}
    assert t.w.aguardar_3d(15.0)


@pytest.fixture(params=V9.MODOS)
def casa(request, janela7, monkeypatch, erros):  # noqa: F811
    """Abre com `montar_cena(planta, nomes)`; no fim confere que nada estourou por baixo."""
    t = V9.montar(janela7, monkeypatch, request.param)

    def montar_cena(planta, nomes, **k):
        criar(t, planta, dict.fromkeys(("parede", *nomes)), **k)
        t.lig = abrir(t, f"Planta {planta}")
        assentar(t)
        if t.modo == "hibrido" and "movel" in t.g:
            assert t.g["movel"] in t.lig._hibrido, "pré-condição: o motor rápido está ligado"
    t.montar_cena = montar_cena
    yield t
    assert erros == []


# ---------- régua ----------

def linhas(t, nome):
    """{(tipo, cor, largura, tracejado, camada): (desenho como conjunto de pontos, comprimento pintado)} na posição da gêmea daqui."""
    por, g, dy, w = {}, t.g[nome], DY if nome.endswith("@") else 0.0, t.lig.widget
    for c in w.comandos_desenho():  # em pixels; aqui volta a metros da cena
        if c.guid == g and c.tipo in ("corte", "vista"):
            por.setdefault((c.tipo, c.cor, c.largura, c.tracejado, c.camada), []).append(
                shapely.LineString([np.subtract(w.tela_para_mundo(*p), (0.0, dy)) for p in c.pontos]))
    return {k: (shapely.unary_union(v), sum(x.length for x in v)) for k, v in por.items()}


def tem_hachura(t, nome):
    return any(c.guid == t.g[nome] and c.tipo == "hachura" for c in t.lig.widget.comandos_desenho())


def mesmo_traco(a, b, tol=2e-3):
    return not a.is_empty and not b.is_empty and shapely.hausdorff_distance(a, b, densify=0.05) <= tol


def igual_a_gemea(t, nome):
    aqui, fora = linhas(t, nome), linhas(t, nome + "@")
    assert set(aqui) == set(fora), f"{nome}: linhas {sorted(map(str, fora))}, a daqui tem {sorted(map(str, aqui))}"
    assert len({k[-1] for k in fora}) <= 1, f"{nome}: pintada pela leve e pelo completo"
    for k, (desenho, comprimento) in aqui.items():
        assert mesmo_traco(fora[k][0], desenho), f"{nome}: {k[0]} diferente da gêmea"
        assert fora[k][1] == pytest.approx(comprimento, abs=0.02), f"{nome}: {k[0]} com linha repetida"
    assert tem_hachura(t, nome) == tem_hachura(t, nome + "@"), f"{nome}: hachura"


def confere(t, vista=(), corte=(), fora=(), livres=()):
    """`vista`/`corte`: gêmeas iguais, com esse tipo. `livres`: gêmeas iguais, tipo não fixado. `fora`: a de outro pavimento não sai."""
    v = V9.visto(t)
    pintadas = {n for n in v if n.endswith("@")}
    assert pintadas == {n + "@" for n in (*vista, *corte, *livres)}, "peças de outro pavimento na planta"
    assert not pintadas & {n + "@" for n in fora}
    for tipo, nomes in (("vista", vista), ("corte", corte)):
        for n in nomes:
            assert v.get(n) == tipo, f"régua: a daqui ({n}) é {tipo}"
            assert v[n + "@"] == tipo, n
    for n in (*vista, *corte, *livres):
        igual_a_gemea(t, n)


def caixa_2d(t, nome, x0=0.0, y0=0.0, x1=0.8, y1=0.6):
    """Contorno na cena, na posição da gêmea daqui, só com os números de `criar` (conta independente do motor)."""
    x, (dx, dy) = 2.5 * [*CAIXAS, *DEGRAUS].index(nome), t.v._adaptador.deslocamento[:2]
    return shapely.box(x + x0 - dx, y0 - dy, x + x1 - dx, y1 - dy).exterior


# ---------- faixa padrão ----------

@pytest.mark.parametrize("planta", OUTRO)
def test_01_na_faixa_aparece_igual_a_do_proprio_pavimento(casa, planta):
    """Planta Térreo com peças da Cobertura e planta Cobertura com peças do Térreo; fora da faixa continua fora."""
    t = casa
    t.montar_cena(planta, [*CAIXAS, *DEGRAUS])
    confere(t, VISTA, CORTE, (*ACIMA, *ABAIXO, *ENCOSTA), (*ESQUADRIA, *OCULTAS, *DEGRAUS))
    v = V9.visto(t)
    assert {*ABAIXO, *ENCOSTA} <= set(v) and not set(ACIMA) & set(v), "a do próprio pavimento segue como era"
    for n in (*VISTA, *CORTE):
        if n == "janela_baixa":
            continue
        tudo = shapely.unary_union([d for d, _ in linhas(t, n + "@").values()])
        assert mesmo_traco(tudo, caixa_2d(t, n)), f"{n}: contorno inteiro e no lugar"
    assert all(t.lig.camada.peca(t.g[n + "@"]).outro_nivel for n in ("movel", "armario", "mureta"))


def test_02_cortada_mostra_tambem_o_que_esta_abaixo_do_corte(casa):
    """Torre cortada com um degrau baixo: o móvel sai inteiro, não só a seção. A leve e o motor do completo não mostram a vista de
    peça cortada nem do próprio pavimento: lá vale só a gêmea."""
    t = casa
    t.montar_cena("Térreo", DEGRAUS)
    for n in DEGRAUS:
        igual_a_gemea(t, n)
        por_tipo = {k[0]: d for k, (d, _) in linhas(t, n + "@").items()}
        assert mesmo_traco(por_tipo["corte"], caixa_2d(t, n, 0, 0, 0.6, 0.6))
        if t.modo == "hibrido" and n == "torre":
            degrau = shapely.LineString([(0.6, 0.1), (1.2, 0.1), (1.2, 0.5), (0.6, 0.5)])
            x, (dx, dy) = 2.5 * [*CAIXAS, *DEGRAUS].index(n), t.v._adaptador.deslocamento[:2]
            assert mesmo_traco(por_tipo["vista"], shapely.transform(degrau, lambda p, o=(x - dx, -dy): p + o)), n


# ---------- a faixa muda com a aba aberta ----------

def test_03_mudar_a_altura_do_corte(casa):
    t = casa
    t.montar_cena("Térreo", ["movel", "armario", "aereo", "mureta", "parede_alta", "suspenso", "enterrado"])
    padrao = dict(vista=("movel", "mureta", "suspenso"), corte=("armario", "parede"), fora=("aereo", "parede_alta", "enterrado"))
    confere(t, **padrao)
    faixa(t, 1.6, None)
    alto = dict(vista=("movel", "mureta", "suspenso"), corte=("armario", "parede", "aereo", "parede_alta"), fora=("enterrado",))
    confere(t, **alto)
    faixa(t, 0.5, None)
    confere(t, corte=("movel", "mureta", "suspenso", "armario", "parede"), fora=("aereo", "parede_alta", "enterrado"))
    faixa(t, 0.3, None)
    confere(t, corte=("movel", "mureta", "armario", "parede"), fora=("suspenso", "aereo", "parede_alta", "enterrado"))
    desfazer(t)
    desfazer(t)
    confere(t, **alto)
    desfazer(t)
    confere(t, **padrao)
    desfazer(t, refazer=True)
    confere(t, **alto)


@pytest.mark.parametrize("planta", OUTRO)
def test_04_fundo_gravado_e_o_limite_de_baixo(casa, planta):
    t = casa
    t.montar_cena(planta, ["movel", "suspenso", "mureta", "armario", "cruza_piso", "enterrado", "mureta_enterrada"])
    corte, baixas = ("armario", "parede"), ("enterrado", "mureta_enterrada")
    padrao = dict(vista=("movel", "suspenso", "mureta", "cruza_piso"), corte=corte, fora=baixas)
    confere(t, **padrao)
    faixa(t, 1.2, -0.5)  # abaixo do piso: o que chega a -0,30 entra, e inteiro (começa em -1,00)
    confere(t, (*padrao["vista"], *baixas), corte)
    faixa(t, 1.2, -0.2)
    confere(t, padrao["vista"], corte, baixas)
    faixa(t, 1.2, 0.6)  # acima do piso
    confere(t, ("movel", "suspenso", "mureta"), corte, ("cruza_piso", *baixas))
    faixa(t, 1.2, 0.9)
    confere(t, ("suspenso", "mureta"), corte, ("movel", "cruza_piso", *baixas))
    faixa(t, 1.2, None)
    confere(t, **padrao)
    for _ in range(4):
        desfazer(t)
    confere(t, (*padrao["vista"], *baixas), corte)


# ---------- as peças mudam com a aba aberta ----------

def test_05_subir_descer_andar_apagar_e_criar(casa):
    t = casa
    t.montar_cena("Térreo", ["movel", "mureta", "bancada"])
    vista, corte = ("movel", "mureta", "bancada"), ("parede",)
    confere(t, vista, corte)

    def as_duas(nome, dz):
        altura(t, nome, dz)
        altura(t, nome + "@", dz)
    for nome in ("movel", "mureta"):
        resto = tuple(n for n in vista if n != nome)
        as_duas(nome, 0.8)  # atravessa o corte
        confere(t, resto, (*corte, nome))
        as_duas(nome, 1.0)  # passou do corte
        confere(t, resto, corte, (nome,))
        as_duas(nome, -1.8)
        confere(t, vista, corte)
        altura(t, nome + "@", -2.0)  # saiu por baixo do piso
        confere(t, resto, corte, (nome,))
        desfazer(t)
        confere(t, vista, corte)

    def andar(f):
        for n in ("movel", "movel@", "mureta", "mureta@"):
            loc, k = f.by_guid(t.g[n]).ObjectPlacement.RelativePlacement.Location, PA._k(f)
            x, y, z = loc.Coordinates
            loc.Coordinates = (x + 0.3 * k, y + 1.0 * k, z)
    bruto(t, andar)
    assentar(t)
    confere(t, vista, corte)
    assert mesmo_traco(next(iter(linhas(t, "movel@").values()))[0], caixa_2d(t, "movel", 0.3, 1.0, 1.1, 1.6))

    ED.apagar(t.pr.sessao, t.pr.historico, [t.g["movel@"], t.g["mureta@"]])
    t.w._aplicar_resumo(t.pr.historico.ultimo_resumo)
    assentar(t)
    confere(t, ("bancada",), corte, ("movel", "mureta"))
    desfazer(t)
    confere(t, vista, corte)

    criar(t, "Térreo", ["armario", "generico", "viga_baixa", "aereo"])
    assentar(t)
    confere(t, (*vista, "generico", "viga_baixa"), (*corte, "armario"), ("aereo",))


def test_06_trocar_so_o_pavimento_registrado_nao_muda_o_desenho(casa):
    t = casa
    nomes = ("movel", "armario", "mureta", "bancada", "parede", "porta")
    t.montar_cena("Térreo", nomes, sufixos=("",))

    def foto():
        assert set(V9.visto(t)) == set(nomes)
        return {n: linhas(t, n) for n in nomes}

    def igual(a, b):
        for n in nomes:
            assert set(a[n]) == set(b[n]), n
            for k in a[n]:
                assert mesmo_traco(a[n][k][0], b[n][k][0]) and a[n][k][1] == pytest.approx(b[n][k][1], abs=0.02), (n, k[0])
    antes = foto()

    def trocar(f):
        for n in nomes:
            f.by_guid(t.g[n]).ContainedInStructure[0].RelatingStructure = f.by_guid(t.niveis["Cobertura"])
    bruto(t, trocar)
    assentar(t)
    igual(antes, foto())
    faixa(t, 1.3, None)  # recalcula tudo do zero, já com o registro novo; nenhuma peça muda de lado
    igual(antes, foto())
    desfazer(t)
    desfazer(t)
    igual(antes, foto())


def test_07_fechar_e_reabrir_a_aba(casa):
    t = casa
    t.montar_cena("Térreo", ["movel", "armario", "mureta", "porta", "aereo", "torre"])
    esperado = dict(vista=("movel", "mureta"), corte=("armario", "parede"), fora=("aereo",), livres=("porta", "torre"))
    confere(t, **esperado)
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(t.lig.gid))
    t.lig = abrir(t)
    assentar(t)
    confere(t, **esperado)


def test_11_nivel_seguinte_abaixo_do_corte(casa):
    """Mezanino a 0,60 com corte a 1,20: as peças dele entre 0,60 e o corte, ou que atravessam o corte, aparecem na planta do Térreo."""
    t = casa
    with t.pr.sessao.ler() as f:
        k = PA._k(f)
    assert N.aplicar(t.pr.sessao, t.pr.historico, [N.Inserir(t.niveis["Térreo"], True, "Mezanino", 0.6 * k)]) is not None
    t.w._aplicar_resumo()
    with t.pr.sessao.ler() as f:
        t.niveis = {n.Name: n.GlobalId for n in f.by_type("IfcBuildingStorey")}
    assert cota(t, "Mezanino") == pytest.approx(0.6)
    vista = ("movel", "suspenso", "mureta", "bancada", "viga_baixa")
    t.montar_cena("Térreo", [*vista, "armario", "laje_no_corte", "rente_abaixo", "janela", "parede_alta", "enterrado"],
                  outro="Mezanino")
    corte, fora = ("armario", "laje_no_corte", "rente_abaixo", "parede"), ("parede_alta", "enterrado")
    confere(t, vista, corte, fora, ("janela",))
    faixa(t, 1.6, None)  # a laje, até 1,30, passa a ficar toda abaixo
    confere(t, (*vista, "laje_no_corte"), ("armario", "rente_abaixo", "parede", "parede_alta"), ("enterrado",), ("janela",))
    desfazer(t)
    confere(t, vista, corte, fora, ("janela",))


# ---------- o que não muda ----------

def test_08_subjacencia_continua_somando_o_que_esta_abaixo_do_piso(casa):
    t = casa
    t.montar_cena("Cobertura", ["movel", "armario", "mureta", "parede_de_baixo", "enterrado", "aereo"])
    na_faixa, baixas = {"movel@", "armario@", "mureta@", "parede@"}, {"parede_de_baixo@", "enterrado@"}

    def de_fora():
        v = V9.visto(t)
        for n in (x for x in v if x.endswith("@")):
            assert len({k[-1] for k in linhas(t, n)}) == 1, f"{n}: pintada por duas camadas"
        return {n for n in v if n.endswith("@")}
    assert de_fora() == na_faixa
    t.lig.definir_subjacencia(t.niveis["Térreo"])
    assentar(t)
    assert de_fora() == na_faixa | baixas
    t.lig.definir_subjacencia(None)
    assentar(t)
    assert de_fora() == na_faixa
    confere(t, ("movel", "mureta"), ("armario", "parede"), ("parede_de_baixo", "enterrado", "aereo"))


def test_09_peca_escondida_continua_escondida(casa):
    t = casa
    t.montar_cena("Térreo", ["movel", "armario", "mureta"])
    w = t.lig.widget
    w.definir_escondidos({t.g[n] for n in ("movel@", "armario@")})
    pintadas = {c.guid for c in w.comandos_desenho()}
    assert not pintadas & {t.g["movel@"], t.g["armario@"]} and t.g["mureta@"] in pintadas
    w.definir_escondidos(set())
    confere(t, ("movel", "mureta"), ("armario", "parede"))


def test_10_guarda_planta_de_forro_nao_muda(casa):
    """O forro olha para cima: do outro pavimento só entra o que o corte atravessa, como hoje."""
    t = casa
    if t.modo != "leve":
        pytest.skip("o forro só tem o desenho leve")
    criar(t, "Térreo", ["parede", "movel", "armario", "aereo", "parede_alta"])
    gid = bruto(t, lambda f: V.criar_planta_do_pavimento(f, f.by_guid(t.niveis["Térreo"]), "Forro", tipo="FORRO"))
    with t.pr.sessao.ler() as a:
        t.vistas["Forro"] = next(v for v in V.listar_vistas(a) if v["gid"] == gid)
    t.lig = abrir(t, "Forro", "Térreo")
    assentar(t)
    assert set(V9.visto(t)) == {"parede", "armario", "aereo", "parede_alta", "parede@", "armario@"}
