# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP mover, parte b (so o autor do oraculo edita): gerador real, janela real. Depois de cada passo o desenho
completo na tela e IGUAL ao inteiro do zero, e a parede longe (Z) nao foi recalculada.
Contrato: docs/state/reports/F2-DESEMP/spec-mover.md. Hoje: test_1 falha porque Z e recalculada em todo passo (a igualdade ja
vale) e test_5 porque `so_guids` e `motor_pecas` nao existem; test_2, test_3 e test_4 sao guardas e passam.
test_6 e test_7: buracos achados na revisao Opus (corrente que se abre longe do movel; passo so do tipo seguido de outro).
test_8: quarta revisao (parcial esperando a fila do processo de desenho com o modelo preso).
test_9: quinta revisao (leitura presa enquanto o processo prova ou desenha). Contrato: spec-prova.md."""
import threading

import numpy as np
import pytest

import s06_t07_aux as S7
from openbim_app import edicao as ED, esquadrias as ES, juncoes as J, paredes as PA
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, abrir, erros, janela7, ligar_cena  # noqa: F401

CAMADAS = (("Gesso", 0.02, "acabamento"), ("Bloco", 0.14, "estrutura"), ("Reboco", 0.03, "acabamento"))
ESQUADRIAS = ("IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase")  # a tela mostra o simbolo leve


# --- comparacao ---
def _segs(polis):
    """Segmentos sem ordem nem sentido, em 0,1 mm."""
    saida = []
    for p in () if polis is None else polis:
        p = np.round(np.asarray(p, float), 4) + 0.0
        saida += [tuple(sorted((tuple(a), tuple(b)))) for a, b in zip(p.tolist(), p.tolist()[1:])]
    return sorted(saida)


def _hachura(h):
    linhas = None if h is None else h[3]
    return _segs([] if linhas is None else np.asarray(linhas, float).reshape(-1, 2, 2))


def _resumir(grupos, hachs):
    return {g: (x.classe, _segs(x.corte), _segs(x.vista), _segs(x.hachura), x.tracos is not None, _segs(x.tracos),
                _hachura(hachs.get(g))) for g, x in grupos.items() if x.classe not in ESQUADRIAS}


def na_tela(t):
    return _resumir(t.lig.widget._completo, t.lig.widget._hach_comp)


def do_zero(t):
    """Inteiro, sem cache nem nada do anterior, pelo mesmo motor do programa."""
    from openbim_app.desenho.gerente import _motor_padrao
    from openbim_app.planta2d import completo
    from openbim_app.planta2d.vista import calcular_hachuras
    marca = len(t.calculadas)
    d = _motor_padrao("planta", t.pr.sessao._arquivo, t.lig.gid, {"sem_projecao": True}, cancelar=threading.Event(),
                      progresso=lambda *_: None, cache=None)
    del t.calculadas[marca:]
    assert not d["incompleta"]
    p = completo.ler(d["svg"], DESL[:2])
    return _resumir(p.grupos, calcular_hachuras(p.grupos, dict(t.lig.materiais), t.lig.camada.escala_denominador))


def conferir(t):
    tela, zero = na_tela(t), do_zero(t)
    assert set(tela) == set(zero), "mesmas pecas"
    difere = [t.nome(g) for g in zero if tela[g] != zero[g]]
    assert not difere, f"pecas diferentes do completo do zero: {difere}"
    return tela


def assentar(t):
    """Leve aplicada e completo da revisao atual na tela, sem nada em voo."""
    lig = t.lig
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert _aguardar(lambda: not lig._timer.isActive() and lig._chave is None and not lig.ocupada()
                     and lig._completo is not None and lig._completo[0] == t.pr.historico.revisao, 30.0), f"o completo nao assentou; falhas: {t.falhas}"
    assert lig.aguardar(15.0) and not lig.simplificada()


@pytest.fixture(autouse=True)
def _hibrido_desligado(monkeypatch):
    """Ambiente deste oraculo: moveis no motor completo. O programa com o hibrido ligado: test_f2_desemp_ligado_oraculo.py."""
    monkeypatch.setenv("OBIM_HIBRIDO_MOVEIS", "0")


# --- casa ---
@pytest.fixture
def casa(janela7, monkeypatch, erros):
    """A-B-C junta em cadeia; D com porta P; M movel baixo encostado na parede diagonal X: o completo nao o
    desenha (quem mostra e a leve); solto, o motor rapido desenha. K armario alto (cortado); E1-E2 juntas com camadas; N solta;
    Z longe de tudo."""
    from openbim_app.desenho import auxiliar
    from openbim_app.planta2d import ligacao
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 50)
    t = janela7
    ligar_cena(t, monkeypatch)
    t.pr = pr = t.w.projeto
    t.falhas = []
    t.w.gerente_planta().falhou.connect(lambda _c, m: t.falhas.append(m))
    t.calculadas = []  # guids mandados ao processo que desenha
    original = auxiliar.executar

    def executar(prep, **k):
        ped = prep.pedido
        if ped.get("op") != "desenho":
            return original(prep, **k)
        guid = dict(ped.get("elementos") or ())
        if "so_ids" not in ped:  # pedido inteiro: conta mesmo se for cancelado
            t.calculadas += guid.values()
            return original(prep, **k)
        # parcial leva o pavimento todo so para a prova: contam as pecas que o processo desenhou de fato
        r = original(prep, **k)
        t.calculadas += [g for i, g in guid.items() if i in set(r["enviados"]) or g in r["svg"]]
        return r
    monkeypatch.setattr(auxiliar, "executar", executar)

    t.fazer = lambda r: t.w._aplicar_resumo(pr.historico.ultimo_resumo)  # resumo do passo que acabou de fechar

    def parede(p1, p2, tipo=None, esp=0.15):
        g = PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], p1, p2, 0.0, 2.8, esp, "eixo", tipo),
                     fabrica=None if tipo else ("Parede 15 cm", "Bloco cerâmico"), juntar=True)
        t.w._parede_criada(g)
        return g

    def bruto(fn):
        """Passo com edicao direta do IFC (o que a API nao cobre)."""
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="bruto"):
            r = fn(esc.arquivo)
        t.fazer(None)
        return r
    t.parede, t.bruto = parede, bruto
    t.A, t.B, t.C = parede((0.0, 0.0), (4.0, 0.0)), parede((4.0, 0.0), (4.0, 3.0)), parede((4.0, 3.0), (0.0, 3.0))
    t.D = parede((0.0, 10.0), (5.0, 10.0))
    t.P = ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", t.D, 2.0, 0.80, 2.10, None, True, True, None),
                   fabrica=("Porta 80", "Madeira"))
    t.fazer(None)
    t.X = parede((10.0, 0.0), (14.0, 4.0))
    tipo = PA.criar_tipo_camadas(pr.sessao, pr.historico, "Externa 19", CAMADAS)
    t.E1, t.E2 = parede((0.0, 30.0), (4.0, 30.0), tipo, 0.19), parede((4.0, 30.0), (4.0, 33.0), tipo, 0.19)
    t.N, t.Z = parede((30.0, 0.0), (33.0, 0.0)), parede((40.0, 40.0), (44.0, 40.0))

    def movel(f):
        k = PA._k(f)
        m = S7.caixa(f, "IfcFurniture", "Mesa", 12.0 * k, 1.4 * k, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        a = S7.caixa(f, "IfcFurniture", "Armario", 8.0 * k, 20.0 * k, 0.0, 0.8 * k, 0.6 * k, 2.0 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), m, a)
        return m.GlobalId, a.GlobalId
    t.M, t.K = bruto(movel)
    t.nome = lambda g: next((n for n in ("A", "B", "C", "D", "P", "X", "E1", "E2", "N", "Z", "M", "K") if getattr(t, n) == g), g)
    with pr.sessao.ler() as f:
        assert {frozenset(x) for x in J.pares_unidos(f)} == {frozenset(x) for x in ((t.A, t.B), (t.B, t.C), (t.E1, t.E2))}
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t)
    assentar(t)
    esperado = {t.A, t.B, t.C, t.D, t.X, t.E1, t.E2, t.N, t.Z, t.K} | ({t.M} if ligacao._hibrido_moveis_ativo() else set())
    assert set(na_tela(t)) == esperado, "M barrado: sem linha no completo (so o hibrido o desenha)"
    t.calculadas.clear()
    yield t
    assert erros == []


# --- passos ---
def _mover(t, gs, v, **k):
    ED.mover(t.pr.sessao, t.pr.historico, gs, v, **k)
    t.fazer(None)


def _apagar(t, gs):
    assert ED.apagar(t.pr.sessao, t.pr.historico, gs).resumo is not None
    t.fazer(None)


def _andar_movel(t, g, dx, dy):
    def fn(f):
        loc, k = f.by_guid(g).ObjectPlacement.RelativePlacement.Location, PA._k(f)
        x, y, z = loc.Coordinates
        loc.Coordinates = (x + dx * k, y + dy * k, z)
    t.bruto(fn)


def _trocar_de_nivel(t, g, nivel):
    def fn(f):
        e, n = f.by_guid(g), f.by_guid(t.niveis[nivel])
        r = e.ContainedInStructure[0]
        r.RelatedElements = [x for x in r.RelatedElements if x != e]
        S7.conter(f, n, e)
        e.ObjectPlacement.PlacementRelTo = n.ObjectPlacement
    t.bruto(fn)


def _outro_material(t):
    s, h = t.pr.sessao, t.pr.historico
    tipo = PA.criar_tipo(s, h, "Concreto 15", 0.15, "Concreto")
    t.fazer(None)
    PA.mudar(s, h, t.C, tipo=getattr(tipo, "guid", tipo))
    t.fazer(None)


def _deslizar(t):
    ES.deslizar(t.pr.sessao, t.pr.historico, t.P, 3.0)
    t.fazer(None)


def _nao_juntar(t):
    J.nao_juntar(t.pr.sessao, t.pr.historico, t.A, "fim")
    t.fazer(None)


def _rapido(t):
    """Cinco passos sem esperar desenho nenhum; o ultimo desfaz o quarto."""
    _mover(t, [t.N], (0.5, 0.0, 0.0))
    _andar_movel(t, t.K, 0.1, 0.0)
    _mover(t, [t.N], (0.0, 0.5, 0.0))
    _apagar(t, [t.D])
    t.w.desfazer_global()


DESFAZ, REFAZ = (lambda t: t.w.desfazer_global()), (lambda t: t.w.desfazer_global(True))
# nome -> (pecas que tem de mudar em relacao ao comeco, passos)
PARCIAIS = {
    "mover parede solta": ("N", [lambda t: _mover(t, [t.N], (0.5, 0.25, 0.0)), DESFAZ, REFAZ]),
    "mover movel cortado": ("K", [lambda t: _andar_movel(t, t.K, 0.1, 0.0), DESFAZ, REFAZ]),
    "mover movel baixo que segue encostado na parede": ("", [lambda t: _andar_movel(t, t.M, 0.1, 0.0), DESFAZ]),
    "mover parede com porta": ("D", [lambda t: _mover(t, [t.D], (0.0, 0.5, 0.0))]),
    "deslizar a porta": ("D", [_deslizar, DESFAZ]),
    "apagar a porta": ("D", [lambda t: _apagar(t, [t.P]), DESFAZ]),
    "afastar parede junta": ("AB", [lambda t: _mover(t, [t.A], (0.0, -1.0, 0.0), desconectar=True), DESFAZ, REFAZ]),
    "nao juntar a ponta": ("AB", [_nao_juntar, DESFAZ]),
    "apagar o meio da cadeia": ("ABC", [lambda t: _apagar(t, [t.B]), DESFAZ, REFAZ]),
    "material separa a juncao": ("C", [_outro_material]),
    "afastar parede com camadas": (("E1", "E2"), [lambda t: _mover(t, [t.E1], (0.0, -1.0, 0.0), desconectar=True), DESFAZ]),
    "criar parede que fecha a cadeia": ("AC", [lambda t: t.parede((0.0, 3.0), (0.0, 0.0)), DESFAZ, REFAZ]),
    "peca vai para outro nivel": ("N", [lambda t: _trocar_de_nivel(t, t.N, "Cobertura"), DESFAZ]),
}


@pytest.mark.parametrize("caso", PARCIAIS)
def test_1_depois_do_passo_igual_ao_do_zero_sem_recalcular_a_parede_longe(casa, caso):
    t = casa
    mudam, passos = PARCIAIS[caso]
    antes = na_tela(t)
    for i, passo in enumerate(passos):
        passo(t)
        assentar(t)
        agora = conferir(t)
        if i == 0:
            iguais = [n for n in mudam if agora.get(getattr(t, n)) == antes[getattr(t, n)]]
            assert not iguais, f"pre-condicao: o passo muda o desenho de {iguais}"
    assert t.Z not in t.calculadas, "a parede longe foi recalculada (pedido do pavimento inteiro)"


def test_1b_mudancas_rapidas_em_sequencia(casa):
    t = casa
    antes = na_tela(t)
    _rapido(t)
    assentar(t)
    agora = conferir(t)
    assert agora[t.N] != antes[t.N] and agora[t.K] != antes[t.K] and agora[t.D] == antes[t.D]
    assert t.Z not in t.calculadas, "a parede longe foi recalculada (pedido do pavimento inteiro)"


def _corte_alto(f):
    import ifcopenshell.api
    import ifcopenshell.util.element as U
    v = next(a for a in f.by_type("IfcAnnotation") if a.Name == "Planta Térreo")
    d = U.get_pset(v, "OBIM_View")
    p = f.by_id(d["id"]) if d else ifcopenshell.api.run("pset.add_pset", f, product=v, name="OBIM_View")
    ifcopenshell.api.run("pset.edit_pset", f, pset=p, properties={"CutHeight": 2.3})  # acima da porta


@pytest.mark.parametrize("caso", ["movel desencosta da parede", "apagar a parede que barrava", "altura do corte"])
def test_2_guarda_casos_em_que_as_outras_pecas_tambem_mudam(casa, caso):
    """O movel solto passa a ser desenhado pelo motor rapido; o corte alto muda pecas que o passo nao tocou."""
    t = casa
    antes = na_tela(t)
    {"movel desencosta da parede": lambda: _andar_movel(t, t.M, 8.0, 0.0), "apagar a parede que barrava": lambda: _apagar(t, [t.X]),
     "altura do corte": lambda: t.bruto(_corte_alto)}[caso]()
    assentar(t)
    agora = conferir(t)
    if caso == "altura do corte":
        assert agora[t.D] != antes[t.D], "pre-condicao: acima da porta a parede sai inteira"
    else:
        assert t.M in agora, "pre-condicao: solto, o motor rapido desenha o movel"
    _mover(t, [t.N], (0.5, 0.0, 0.0))  # e o passo seguinte continua certo
    assentar(t)
    conferir(t)
    if caso != "altura do corte":
        t.w.desfazer_global()
        t.w.desfazer_global()  # o movel volta a ser barrado e some do completo
        assentar(t)
        assert conferir(t) == antes


def test_3_guarda_subjacencia_e_outra_planta_nao_estragam_o_completo(casa):
    t = casa
    lig_ter = t.lig
    _mover(t, [t.N], (0.5, 0.0, 0.0))
    assentar(t)
    t.lig = abrir(t, "Planta Cobertura")
    t.lig.definir_subjacencia(t.niveis["Térreo"])
    assert t.lig.aguardar(15.0) and t.lig.subjacencia() == t.niveis["Térreo"]
    _trocar_de_nivel(t, t.N, "Cobertura")  # as duas abas recebem o passo
    for lig in (lig_ter, t.lig):
        t.lig = lig
        assentar(t)
        conferir(t)
    assert t.N in na_tela(t) and t.N not in _resumir(lig_ter.widget._completo, {})


def test_4_guarda_do_comparador(casa):
    t = casa
    zero = do_zero(t)
    assert zero and zero == do_zero(t) == na_tela(t), "dois inteiros do mesmo estado sao iguais"
    assert all(z[1] or z[2] for z in zero.values()), "toda peca tem linha"
    assert zero[t.A][4] and zero[t.E1][4], "junta e com camadas: tracos proprios"
    assert zero[t.A][6] or zero[t.E1][6], "hachura entra na comparacao"


def test_5_gerador_diz_o_que_refez_e_quem_e_do_motor(casa):
    from openbim_app.desenho.gerente import _motor_padrao
    t = casa

    def gerar(**op):
        t.calculadas.clear()
        return _motor_padrao("planta", t.pr.sessao._arquivo, t.lig.gid, {"sem_projecao": True, **op}, cancelar=threading.Event(),
                             progresso=lambda *_: None, cache=None)
    d = gerar()
    assert d.get("motor_pecas") == [] and d.get("so_guids") is None and t.Z in t.calculadas, "inteiro: ninguem no motor"
    fora = "0" * 21 + "Z"
    for pedidos in ([], [fora]):
        d = gerar(so_guids=pedidos)
        assert t.Z not in t.calculadas and set(pedidos) <= set(d["so_guids"]), "vazio ou guid que sumiu nao vira inteiro"
        assert "<path" not in d["svg"]
    d = gerar(so_guids=[t.A])
    assert t.A in d["so_guids"]
    assert t.Z not in d["so_guids"] and t.Z not in t.calculadas and t.A in d["svg"]
    _andar_movel(t, t.M, 8.0, 0.0)
    assentar(t)
    with t.pr.sessao.ler() as f:
        assert gerar().get("motor_pecas") == [f.by_guid(t.M).id()]
    d = gerar(so_guids=[t.M])
    assert d.get("so_guids") is None and t.Z in t.calculadas, "o motor entra: faz o inteiro no mesmo pedido"


@pytest.mark.parametrize("passo", ["mover", "trocar de pavimento", "apagar"])
def test_6_corrente_solta_o_movel_longe_da_parede_mexida(casa, passo):
    """Movel baixo so barrado por X atraves da corrente piso-W1-W2-W3-X. Mexer em W2 abre a corrente: o motor passa a desenhar
    o movel, que o passo nao tocou e que esta longe de W2."""
    t = casa
    t.parede((13.4, -0.9), (20.0, -0.9))
    w2 = t.parede((20.0, -0.9), (20.0, 6.0))
    t.parede((20.0, 6.0), (14.0, 4.0))

    def movel_e_piso(f):
        k = PA._k(f)
        m = S7.caixa(f, "IfcFurniture", "Banco", 13.0 * k, 0.3 * k, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        p = S7.caixa(f, "IfcSlab", "Piso", 13.2 * k, -1.0 * k, 0.0, 0.4 * k, 1.5 * k, 0.1 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), m, p)
        return m.GlobalId
    m = t.bruto(movel_e_piso)
    assentar(t)
    antes = conferir(t)
    assert m not in antes, "pre-condicao: barrado pela corrente"
    {"mover": lambda: _mover(t, [w2], (3.0, 0.0, 0.0), desconectar=True),
     "trocar de pavimento": lambda: _trocar_de_nivel(t, w2, "Cobertura"), "apagar": lambda: _apagar(t, [w2])}[passo]()
    assentar(t)
    assert m in do_zero(t), "pre-condicao: corrente aberta, o motor desenha o movel"
    conferir(t)
    t.w.desfazer_global()
    assentar(t)
    assert conferir(t) == antes


@pytest.mark.parametrize("outro", [False, True], ids=["so o tipo", "tipo e logo outro passo"])
def test_7_passo_so_do_tipo_nao_se_perde_no_acumulado(casa, outro):
    """Trocar as camadas so na relacao do tipo muda E1 e E2 sem que elas entrem no resumo."""
    t = casa
    antes = na_tela(t)

    def trocar(f):
        tipo = next(x for x in f.by_type("IfcWallType") if x.Name == "Externa 19")
        rel = next(r for r in tipo.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        k, velho = PA._k(f), rel.RelatingMaterial
        novas = []
        for c, e in zip(velho.MaterialLayers, (0.05, 0.11, 0.03)):  # mesma espessura total, divisa em outro lugar
            dados = {n: v for n, v in c.get_info().items() if n not in ("id", "type")}
            novas.append(f.create_entity("IfcMaterialLayer", **{**dados, "LayerThickness": e * k}))
        rel.RelatingMaterial = f.create_entity("IfcMaterialLayerSet", MaterialLayers=novas, LayerSetName=velho.LayerSetName)
    t.bruto(trocar)
    r = t.pr.historico.ultimo_resumo
    assert not {t.E1, t.E2} & {*r.criados, *r.alterados}, "pre-condicao: o passo so avisa o tipo"
    if outro:
        _mover(t, [t.N], (0.5, 0.0, 0.0))  # sem esperar o desenho do primeiro
    assentar(t)
    zero = do_zero(t)
    assert zero[t.E1] != antes[t.E1] and zero[t.E2] != antes[t.E2], "pre-condicao: as linhas de camada andam"
    conferir(t)


def test_8_parcial_na_fila_do_desenho_nao_segura_o_modelo(casa, monkeypatch):
    """Outra vista ocupa a fila dos desenhos: o parcial espera, mas com a leitura solta (regra da C8a) e a edicao entra."""
    from openbim_app.desenho import auxiliar
    from openbim_app.sessao_modelo import ModeloOcupado
    t = casa
    antes = na_tela(t)
    preparou, original = threading.Event(), auxiliar.preparar

    def preparar(*a, **k):
        preparou.set()  # o pedido ja esta com o modelo na mao
        return original(*a, **k)
    monkeypatch.setattr(auxiliar, "preparar", preparar)
    assert auxiliar._TRAVA_FILHO.acquire(timeout=10.0)
    try:
        _mover(t, [t.N], (0.5, 0.0, 0.0))
        assert _aguardar(preparou.is_set, 15.0), "pre-condicao: o parcial comecou"
        for i in range(5):
            try:
                with t.pr.sessao.escrever(espera=3.0):  # folga para a janela normal, que dura menos de 1 s
                    pass
            except ModeloOcupado:
                pytest.fail(f"tentativa {i}: o parcial espera a fila com o modelo preso; a edicao e recusada")
            _aguardar(lambda: False, 0.3)
        assert t.lig._chave is not None and t.lig._completo[0] < t.pr.historico.revisao, "pre-condicao: ainda na fila"
        _andar_movel(t, t.K, 0.1, 0.0)
    finally:
        auxiliar._TRAVA_FILHO.release()
    assentar(t)
    agora = conferir(t)
    assert agora[t.N] != antes[t.N] and agora[t.K] != antes[t.K]
    assert t.Z not in t.calculadas


@pytest.mark.parametrize("passo", ["parcial", "sem prova: vira inteiro", "apagar: nada a desenhar"])
def test_9_edicao_entra_com_o_processo_da_prova_parado(casa, monkeypatch, passo):
    """O processo de geometria parado logo no comeco, com a fila livre: a leitura ja esta solta, e a edicao com o prazo das
    ferramentas (0,2 s) entra sempre."""
    from openbim_app.desenho import auxiliar
    from openbim_app.sessao_modelo import ModeloOcupado
    t = casa
    antes = na_tela(t)
    parado, soltar, original = threading.Event(), threading.Event(), auxiliar._executar_filho

    def executar_filho(*a, **k):
        parado.set()
        assert soltar.wait(30.0)
        return original(*a, **k)
    monkeypatch.setattr(auxiliar, "_executar_filho", executar_filho)
    try:
        {"parcial": lambda: _mover(t, [t.N], (0.5, 0.0, 0.0)), "sem prova: vira inteiro": lambda: _andar_movel(t, t.M, 8.0, 0.0),
         "apagar: nada a desenhar": lambda: _apagar(t, [t.N])}[passo]()
        assert _aguardar(parado.is_set, 15.0), "pre-condicao: o pedido chegou ao processo de geometria"
        for i in range(5):
            try:
                with t.pr.sessao.escrever(espera=0.2):
                    pass
            except ModeloOcupado:
                pytest.fail(f"tentativa {i}: a leitura fica presa enquanto o processo calcula; a edicao e recusada")
        assert t.lig._chave is not None and t.lig._completo[0] < t.pr.historico.revisao, "pre-condicao: ainda calculando"
        _mover(t, [t.D], (0.0, 0.5, 0.0))  # edicao de verdade, com o pedido anterior no meio
    finally:
        soltar.set()
    assentar(t)
    agora = conferir(t)
    assert agora[t.D] != antes[t.D]
    assert {"parcial": agora.get(t.N) != antes[t.N], "sem prova: vira inteiro": t.M in agora,
            "apagar: nada a desenhar": t.N not in agora}[passo], "o primeiro passo tambem chegou a tela"
    if passo != "sem prova: vira inteiro":
        assert t.Z not in t.calculadas, "a parede longe foi recalculada (pedido do pavimento inteiro)"
