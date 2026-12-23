# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-A, 2ª parte (Opus; só o Opus edita): o que a revisão pediu. Complementa test_f2_s10_props_oraculo.py.
Os `test_defeito_*` falham até o motor ser corrigido:
  - tipo criado mais baixo leva descrição, operação e psets do tipo antigo (cópias; OBIM_Esquadria com a medida nova);
  - peça sem nome é chamada de "Porta" ou "Janela" no texto; parede presa não recebe texto de pilar.
Os demais protegem o que já funciona, um por mutante."""
import pytest

from openbim_app import esquadrias as ES, estrutura as ET, forros as FO, paredes as PA, pisos as PI, rodapes as RO
from openbim_app.estado_projeto import codificar_guid_id as cod
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, L_15, _abrir, _n0, _rels, _sao, _une, _w
from test_f2_s10_props_oraculo import (  # noqa: F401  (_limpa: fixture autouse)
    ESQ, _limpa, esquadria, geo, mudar, pe, pilar, piso, recusa, um_passo, viga)

JANELA = ES.FABRICA_JANELAS[1]  # 120x120


def editar(x, fn):  # mexe no arquivo ou no .obim num passo
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="prepara") as t:
        fn(t)


def rodape(x, a):
    [r] = RO.criar(x.s, x.h, [RO.face_da_parede(x.f, a, (2.0, -1.0))], fabrica=RO.TIPOS_FABRICA[0])
    return r


def trechos(x, r):
    return len(RO.ler(x.f, r).trechos)


# --- peças ligadas ---
def test_juncao_acompanha_no_corpo_e_na_relacao(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    rels = _rels(x)
    assert rels
    mudar(x, a, altura=3.2)
    assert _rels(x) == rels
    _une(x, (a, b), L_15)
    mudar(x, a, deslocamento=3.5)  # acima da vizinha (0 a 2,80): a junção se desfaz
    assert _rels(x) == set()
    mudar(x, a, deslocamento=0.0)
    assert _rels(x) == rels
    _une(x, (a, b), L_15)
    _sao(x)


def test_parede_baixa_leva_janela_ao_chao_e_corta_o_rodape(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    j = esquadria(x, a, 2.0, JANELA, 1.0)
    r = rodape(x, a)
    assert trechos(x, r) == 1
    antes = x.foto()
    mudar(x, a, altura=1.2, continuar=True)
    assert ES.ler(x.f, j).peitoril == pytest.approx(0.0, abs=1e-6) and trechos(x, r) == 2
    um_passo(x, antes)


def test_peitoril_corta_e_fecha_o_rodape(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    j = esquadria(x, a, 2.0, JANELA, 1.0)
    r = rodape(x, a)
    antes = x.foto()
    mudar(x, j, peitoril=0.0)
    assert trechos(x, r) == 2
    um_passo(x, antes)
    mudar(x, j, peitoril=1.0)
    assert trechos(x, r) == 1


# --- topo preso e registro no .obim ---
@ESQ
def test_pilar_preso_mantem_o_topo_ao_mudar_a_base(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    c = pilar(x)
    ET.mudar_pilar(x.s, x.h, c, topo_preso=True)
    h, antes = ET.ler_pilar(x.f, c).altura, x.foto()
    mudar(x, c, deslocamento=0.25)
    g = ET.ler_pilar(x.f, c)
    assert (g.base, g.altura) == pytest.approx((0.25, h - 0.25), abs=1e-6)
    um_passo(x, antes)


@pytest.mark.parametrize("colecao", ["paredes", "estrutura"])
def test_presa_invertida_volta_ao_normal_no_registro(novo, colecao):  # noqa: F811
    x = _abrir(novo)
    if colecao == "paredes":
        g = _w(x, A)
        PA.mudar(x.s, x.h, g, topo_preso=True)
    else:
        g = pilar(x)
        ET.mudar_pilar(x.s, x.h, g, topo_preso=True)
    reg = x.h._lat.obter(colecao, cod(g))
    editar(x, lambda t: t.lado.alterar(colecao, cod(g), {**reg, "invertida": True}))
    mudar(x, g, deslocamento=0.3)
    assert x.h._lat.obter(colecao, cod(g)) == {**reg, "invertida": False}


def test_viga_que_acompanha_grava_o_novo_deslocamento(novo):  # noqa: F811
    x = _abrir(novo)
    v = viga(x)
    if x.h._lat.obter("estrutura", cod(v)) is None:
        ET.mudar_viga(x.s, x.h, v, acompanhar=True)
    reg = x.h._lat.obter("estrutura", cod(v))
    assert reg is not None and reg["deslocamento_topo"] != pytest.approx(2.0)
    mudar(x, v, deslocamento=2.0)
    assert x.h._lat.obter("estrutura", cod(v)) == {**reg, "deslocamento_topo": pytest.approx(2.0)}


# --- troca de tipo e recusa ---
@pytest.mark.parametrize("dado", ["P1", None])
def test_nome_dado_pelo_usuario_fica(novo, dado):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    d = esquadria(x, a, 2.0)
    if dado:
        editar(x, lambda t: setattr(x.f.by_guid(d), "Name", dado))
    mudar(x, a, altura=2.0, continuar=True)
    e = x.f.by_guid(d)
    assert e.Name == (dado or ES.UE.get_type(e).Name)


def test_tipo_de_outro_material_nao_serve_e_nome_nao_repete(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    d = esquadria(x, a, 2.0)
    vidro = ES.criar_tipo(x.s, x.h, "porta", "Porta 80x200", 0.8, 2.0, "Vidro")
    mudar(x, a, altura=2.0, continuar=True)
    ts = {t.guid: t for t in ES.listar_tipos(x.f, "porta")}
    tipo = ES.ler(x.f, d).tipo
    assert tipo != vidro and ts[tipo].material == "Madeira"
    assert len(ts) == 3 and len({t.nome for t in ts.values()}) == 3


@pytest.mark.parametrize("v", [0.0, -0.1])
def test_forro_no_piso_ou_abaixo_recusa(novo, v):  # noqa: F811
    x = _abrir(novo)
    tipo = FO.criar_tipo(x.s, x.h, "Gesso", (("Gesso", 0.0125, "acabamento"),))
    fo = FO.criar(x.s, x.h, FO.GeoForro(_n0(x.f), PI.ler(x.f, piso(x)).regioes, 2.5, tipo))
    recusa(x, pe().PropriedadeInvalida, fo, deslocamento=v)


# --- defeitos da revisão ---
def _dados(tp, operacao):  # o que o usuário ou o fabricante pôs no tipo
    ps = {p.Name: p for p in tp.HasPropertySets}
    assert len(ps) == len(tp.HasPropertySets), "pset repetido"
    return tp.Description, getattr(tp, operacao), {
        n: {q.Name: (q.NominalValue.is_a(), q.NominalValue.wrappedValue) for q in p.HasProperties}
        for n, p in ps.items() if n != ES._PSET}


@ESQ
@pytest.mark.parametrize("fab,valor,h", [(ES.FABRICA_PORTAS[1], "SINGLE_SWING_LEFT", 2.0), (JANELA, "DOUBLE_PANEL_VERTICAL", 1.0)],
                         ids=["porta", "janela"])
def test_defeito_tipo_mais_baixo_leva_os_dados_do_original(novo, esq, un, k, fab, valor, h):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    d = esquadria(x, a, 2.0, fab)
    velho = ES.UE.get_type(x.f.by_guid(d))
    operacao = "PartitioningType" if velho.is_a("IfcWindowType") else "OperationType"

    def dar_dados(_t):
        velho.Description = "corta-fogo"
        setattr(velho, operacao, valor)
        for nome, prop, v in (("Pset_Comum", "FireRating", "P90"), ("Fabricante", "Linha", "Forte")):
            p = x.f.createIfcPropertySingleValue(prop, None, x.f.createIfcLabel(v), None)
            velho.HasPropertySets = [*velho.HasPropertySets, PA._rel(x.f, "IfcPropertySet", Name=nome, HasProperties=[p])]

    editar(x, dar_dados)
    esperado, antes = _dados(velho, operacao), x.foto()
    guid_velho, alt_velha = velho.GlobalId, ES.ler(x.f, d).altura
    mudar(x, a, altura=h, continuar=True)
    velho, tp = x.f.by_guid(guid_velho), ES.UE.get_type(x.f.by_guid(d))
    assert tp != velho and _dados(tp, operacao) == esperado
    medidas = {t.guid: t.altura for t in ES.listar_tipos(x.f, "porta" if fab in ES.FABRICA_PORTAS else "janela")}
    assert medidas[tp.GlobalId] == pytest.approx(h, abs=1e-6), "a medida é a nova"
    assert _dados(velho, operacao) == esperado and medidas[guid_velho] == pytest.approx(alt_velha, abs=1e-6)
    pv, pn = velho.HasPropertySets, tp.HasPropertySets
    assert not {p.GlobalId for p in pv} & {p.GlobalId for p in pn}, "pset compartilhado"
    assert not {q.id() for p in pv for q in p.HasProperties} & {q.id() for p in pn for q in p.HasProperties}, "propriedade compartilhada"
    um_passo(x, antes)


@pytest.mark.parametrize("nome", [None, ""])
@pytest.mark.parametrize("fab,chama", [(ES.FABRICA_PORTAS[1], "Porta"), (JANELA, "Janela")], ids=["porta", "janela"])
@pytest.mark.parametrize("h", [1.1, 0.15], ids=["ajusta", "sem_conserto"])
def test_defeito_peca_sem_nome_no_texto(novo, nome, fab, chama, h):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    d = esquadria(x, a, 2.0, fab)
    editar(x, lambda t: setattr(x.f.by_guid(d), "Name", nome))
    e = recusa(x, pe().PropriedadeInvalida, a, altura=h)
    assert isinstance(e, pe().PrecisaContinuar) == (h > 1)
    textos = [str(e), *(p.texto for p in getattr(e, "problemas", ()))]
    assert all(t.startswith(chama) and "None" not in t for t in textos), textos


def test_defeito_parede_presa_nao_fala_de_pilar(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    PA.mudar(x.s, x.h, a, topo_preso=True)
    texto = str(recusa(x, pe().PropriedadeInvalida, a, deslocamento=50.0)).lower()
    assert "parede" in texto and "pilar" not in texto, texto


# --- reaproveitar tipo exige os mesmos dados ---
def dar(x, tp, op, fr):
    def fn(_):
        tp.OperationType = op
        if fr:
            p = x.f.createIfcPropertySingleValue("FireRating", None, x.f.createIfcLabel(fr), None)
            tp.HasPropertySets = [*tp.HasPropertySets, PA._rel(x.f, "IfcPropertySet", Name="Pset_DoorCommon", HasProperties=[p])]
    editar(x, fn)
def le(x, d):
    tp = ES.UE.get_type(x.f.by_guid(d)); return tp.Name, tp.OperationType, [p.Name for p in tp.HasPropertySets], getattr(x.f.by_guid(d), "OperationType", "-")

@ESQ
@pytest.mark.parametrize("lote", [True, False])
def test_dois_tipos(novo, esq, un, k, lote):
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    t2 = ES.criar_tipo(x.s, x.h, "porta", "Comum", 0.8, 2.1, "Madeira")
    d1 = esquadria(x, a, 2.0)
    from openbim_app.esquadrias import GeoEsquadria
    d2 = esquadria(x, b, 1.5)
    editar(x, lambda t: PA._vincular(x.f, x.f.by_guid(d2), x.f.by_guid(t2)))
    dar(x, ES.UE.get_type(x.f.by_guid(d1)), "SINGLE_SWING_LEFT", "P90")
    dar(x, x.f.by_guid(t2), "SINGLE_SWING_RIGHT", None)
    A0 = le(x, d1), le(x, d2)
    if lote: mudar(x, [a, b], altura=2.0, continuar=True)
    else:
        mudar(x, a, altura=2.0, continuar=True); mudar(x, b, altura=2.0, continuar=True)
    print("\nANTES", A0, "\nDEPOIS", le(x, d1), le(x, d2))
    assert le(x, d1)[1:] [0] == "SINGLE_SWING_LEFT" and "Pset_DoorCommon" in le(x, d1)[2]
    assert le(x, d2)[1] == "SINGLE_SWING_RIGHT" and "Pset_DoorCommon" not in le(x, d2)[2]
