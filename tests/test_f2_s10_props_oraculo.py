# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-A (Opus; só o Opus edita): motor de editar propriedades em lote. Hoje falha: `propriedades_edicao` não existe.
API nova, `openbim_app.propriedades_edicao` (sem Qt, metros):
  VARIOS                      sentinela: as peças têm valores diferentes.
  Campo(valor, editavel, motivo)   namedtuple; motivo = texto de por que não edita ("" se edita).
  ler(arquivo, lateral, guids) -> {campo: Campo}   só os campos que TODAS as peças têm. Aceita Historico ou Lateral.
  mudar(sessao, historico, guids, *, continuar=False, **campos) -> transacao.Resumo | None
      tudo num passo só; None = nada mudou (sem passo). Valida tudo antes da transação; recusa não muda nada.
  PropriedadeInvalida(ValueError)              pedido que não tem conserto (nem com continuar=True).
  PrecisaContinuar(PropriedadeInvalida)        .problemas = tupla de Problema(guid, nome, texto): a peça que atrapalha.
Campos deste cartão: altura (parede, pilar), deslocamento (parede e pilar: base; piso e viga: topo; forro: face de baixo), peitoril.
Só leitura: espessura (parede, piso, forro), secao (pilar, viga), largura e altura de porta e janela (motivo "do tipo").
Ajuste com continuar=True: baixa o peitoril até caber (nunca < 0); se ainda não cabe, só aquela peça passa a um tipo com a altura
que cabe (reaproveita tipo igual em largura, altura, material e dados; senão cria), o tipo original não muda; altura < 0,20 m: PropriedadeInvalida."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import esquadrias as ES, estrutura as ET, forros as FO, paredes as PA, pisos as PI
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _eixo, _hist, _n0, _rels, _sao, _w

ESQ = pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])


def pe():
    from openbim_app import propriedades_edicao
    return propriedades_edicao


def mudar(x, gs, **kw):
    return pe().mudar(x.s, x.h, [gs] if isinstance(gs, str) else list(gs), **kw)


def ler(x, *gs):
    return pe().ler(x.f, x.h, list(gs))


def tipo_esq(x, fab):
    cat = "porta" if fab in ES.FABRICA_PORTAS else "janela"
    return next((t.guid for t in ES.listar_tipos(x.f, cat) if t.nome == fab[0]), None) or ES.criar_tipo(x.s, x.h, cat, *fab)


def esquadria(x, w, pos, fab=ES.FABRICA_PORTAS[1], peitoril=None):
    cat = "porta" if fab in ES.FABRICA_PORTAS else "janela"
    return ES.criar(x.s, x.h, ES.GeoEsquadria(cat, w, pos, fab[1], fab[2], peitoril, True, False, tipo_esq(x, fab)))


def pilar(x, ponto=(8.0, 8.0), altura=2.8, base=0.0):
    return ET.criar_pilar(x.s, x.h, ET.GeoPilar(_n0(x.f), ponto, base, altura, "retangular", 0.2, 0.3, None, 0.0, True, None),
                          fabrica=("Pilar 20x30", "Concreto"))


def viga(x, p1=(10.0, 0.0), p2=(14.0, 0.0)):
    return ET.criar_viga(x.s, x.h, ET.GeoViga(_n0(x.f), p1, p2, 2.8, 0.15, 0.4, None), fabrica=("Viga 15x40", "Concreto"))


def piso(x, desl=0.0):
    t = PI.criar_tipo(x.s, x.h, "Laje 10", (("Concreto", 0.10, "estrutura"),))
    reg = PI.Regiao(((20.0, 0.0), (24.0, 0.0), (24.0, 3.0), (20.0, 3.0)), ())
    return PI.criar(x.s, x.h, PI.GeoPiso(_n0(x.f), (reg,), desl, t, False))


def geo(x, g):
    mot, d = PA._analisar(x.f, g, permitir_abertura=True)
    assert mot is None, mot
    return d


def recusa(x, exc, gs, **kw):
    antes = x.foto()
    with pytest.raises(exc) as e:
        mudar(x, gs, **kw)
    assert R.diferencas(x.foto(), antes) == [], "recusa não muda nada"
    return e.value


def um_passo(x, antes):  # um desfazer volta tudo, um refazer repete; arquivo são
    depois = x.foto()
    assert R.diferencas(depois, antes) != []
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), antes) == []
    assert _hist(x, refazer=True) and R.diferencas(x.foto(), depois) == []


# --- parede com porta e vizinha ---
@ESQ
def test_altura_de_parede_com_porta_e_vizinha(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    p = esquadria(x, a, 2.0)
    rels, antes = _rels(x), x.foto()
    assert mudar(x, a, altura=3.2) is not None
    assert geo(x, a).altura == pytest.approx(3.2, abs=1e-6) and geo(x, b).altura == pytest.approx(2.8, abs=1e-6)
    e = ES.ler(x.f, p)
    assert (e.pos_m, e.largura, e.altura, e.peitoril) == pytest.approx((2.0, 0.8, 2.1, 0.0), abs=1e-6)
    _eixo(x, a, *A)
    assert _rels(x) == rels
    um_passo(x, antes)


@ESQ
def test_base_da_parede_leva_a_porta(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    p = esquadria(x, a, 2.0)
    antes = x.foto()
    z0 = PA.U.get_local_placement(x.f.by_guid(p).ObjectPlacement)[2, 3] / k
    mudar(x, a, deslocamento=0.4)
    assert (geo(x, a).base, geo(x, a).altura) == pytest.approx((0.4, 2.8), abs=1e-6)
    assert PA.U.get_local_placement(x.f.by_guid(p).ObjectPlacement)[2, 3] / k - z0 == pytest.approx(0.4, abs=1e-6)
    um_passo(x, antes)


# --- interferência ---
@ESQ
def test_janela_que_nao_cabe_pergunta_e_baixa_o_peitoril(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    j = esquadria(x, a, 2.0, ES.FABRICA_JANELAS[1], 1.0)  # 120x120
    e = recusa(x, pe().PrecisaContinuar, a, altura=2.0)
    assert [p.guid for p in e.problemas] == [j] and e.problemas[0].nome == "Janela 120x120" and e.problemas[0].texto.strip()
    antes, tipo = x.foto(), ES.ler(x.f, j).tipo
    assert mudar(x, a, altura=2.0, continuar=True) is not None
    d = ES.ler(x.f, j)
    assert (d.peitoril, d.altura, d.largura) == pytest.approx((0.8, 1.2, 1.2), abs=1e-6) and d.tipo == tipo
    um_passo(x, antes)


@ESQ
def test_portas_altas_ganham_um_tipo_so_e_o_original_fica(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    p1, p2, fora = esquadria(x, a, 1.0), esquadria(x, a, 3.0), esquadria(x, b, 1.5)
    t0 = ES.ler(x.f, fora).tipo
    assert {p.guid for p in recusa(x, pe().PrecisaContinuar, a, altura=2.0).problemas} == {p1, p2}
    antes = x.foto()
    mudar(x, a, altura=2.0, continuar=True)
    d1, d2 = ES.ler(x.f, p1), ES.ler(x.f, p2)
    for d in (d1, d2):
        assert (d.largura, d.altura, d.peitoril) == pytest.approx((0.8, 2.0, 0.0), abs=1e-6)
    assert d1.tipo == d2.tipo != t0
    assert ES.ler(x.f, fora).tipo == t0 and ES.ler(x.f, fora).altura == pytest.approx(2.1, abs=1e-6)
    ts = ES.listar_tipos(x.f, "porta")
    assert len(ts) == 2 and len({t.nome for t in ts}) == 2 and {t.material for t in ts} == {"Madeira"}
    um_passo(x, antes)


def test_sem_conserto_recusa_mesmo_com_continuar(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    esquadria(x, a, 2.0)
    e = recusa(x, pe().PropriedadeInvalida, a, altura=0.15, continuar=True)
    assert not isinstance(e, pe().PrecisaContinuar)
    e = recusa(x, pe().PropriedadeInvalida, a, altura=0.15)
    assert not isinstance(e, pe().PrecisaContinuar), "não oferecer Continuar se não há conserto"


def test_peitoril_alto_demais_usa_o_maior_que_cabe(novo):  # noqa: F811
    x = _abrir(novo)
    j = esquadria(x, _w(x, A), 2.0, ES.FABRICA_JANELAS[1], 1.0)
    recusa(x, pe().PrecisaContinuar, j, peitoril=2.0)
    mudar(x, j, peitoril=2.0, continuar=True)
    assert ES.ler(x.f, j).peitoril == pytest.approx(1.6, abs=1e-6)
    mudar(x, j, peitoril=0.9)
    assert ES.ler(x.f, j).peitoril == pytest.approx(0.9, abs=1e-6)


# --- lote ---
@ESQ
def test_lote_parede_e_pilar_um_passo(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b, c = _w(x, A), _w(x, B, alt=3.0), pilar(x)
    esquadria(x, a, 2.0)
    assert ler(x, a, b, c)["altura"] == pe().Campo(pe().VARIOS, True, "")
    antes = x.foto()
    mudar(x, (a, b, c, a), altura=2.6)
    assert [geo(x, g).altura for g in (a, b)] + [ET.ler_pilar(x.f, c).altura] == pytest.approx([2.6] * 3, abs=1e-6)
    assert ler(x, a, b, c)["altura"].valor == pytest.approx(2.6, abs=1e-6)
    um_passo(x, antes)
    assert mudar(x, (a, b, c), altura=2.6) is None


def test_lote_com_uma_recusada_nao_muda_nenhuma(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    j = esquadria(x, b, 1.5, ES.FABRICA_JANELAS[1], 1.0)
    e = recusa(x, pe().PrecisaContinuar, (a, b), altura=2.0)
    assert [p.guid for p in e.problemas] == [j]


@ESQ
def test_deslocamento_de_piso_forro_viga_e_pilar(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    s, v, c = piso(x), viga(x), pilar(x)
    tf = FO.criar_tipo(x.s, x.h, "Gesso", (("Gesso", 0.0125, "acabamento"),))
    fo = FO.criar(x.s, x.h, FO.GeoForro(_n0(x.f), PI.ler(x.f, s).regioes, 2.5, tf))
    antes = x.foto()
    mudar(x, (s, v, c, fo), deslocamento=0.3)
    assert [PI.ler(x.f, s).deslocamento, ET.ler_viga(x.f, v).deslocamento, ET.ler_pilar(x.f, c).base, FO.ler(x.f, fo).altura] \
        == pytest.approx([0.3] * 4, abs=1e-6)
    um_passo(x, antes)


# --- leitura ---
def test_campos_por_classe_e_o_que_e_do_tipo(novo):  # noqa: F811
    x = _abrir(novo)
    a, c, s = _w(x, A), pilar(x), piso(x)
    p = esquadria(x, a, 2.0)
    d = ler(x, a)
    assert d["altura"].valor == pytest.approx(2.8) and d["altura"].editavel and d["deslocamento"].valor == pytest.approx(0.0)
    assert d["espessura"].valor == pytest.approx(0.15) and not d["espessura"].editavel and "tipo" in d["espessura"].motivo
    d = ler(x, p)
    assert d["peitoril"].editavel and not d["altura"].editavel and not d["largura"].editavel and "tipo" in d["largura"].motivo
    assert not ler(x, c)["secao"].editavel
    assert "altura" not in ler(x, a, s) and "deslocamento" in ler(x, a, s) and "peitoril" not in ler(x, a, p)
    recusa(x, pe().PropriedadeInvalida, a, espessura=0.2)
    recusa(x, pe().PropriedadeInvalida, (a, s), altura=2.0)


def test_topo_preso_e_travada_nao_editam_e_dizem_por_que(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, ((0.0, 5.0), (4.0, 5.0)))
    PA.mudar(x.s, x.h, a, topo_preso=True)
    assert not ler(x, a)["altura"].editavel and ler(x, a)["altura"].motivo
    assert not ler(x, a, b)["altura"].editavel
    recusa(x, pe().PropriedadeInvalida, (a, b), altura=2.0)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="estraga"):  # vão vazio: a parede trava
        op = PA._rel(x.f, "IfcOpeningElement", Name="v")
        PA._rel(x.f, "IfcRelVoidsElement", RelatingBuildingElement=x.f.by_guid(b), RelatedOpeningElement=op)
    assert not ler(x, b)["altura"].editavel and ler(x, b)["altura"].motivo


@pytest.mark.parametrize("v", [0, -1, 101, float("nan"), float("inf"), True, "2"])
def test_valor_ruim_recusa_sem_passo(novo, v):  # noqa: F811
    x = _abrir(novo)
    recusa(x, pe().PropriedadeInvalida, _w(x, A), altura=v)


def test_guid_ruim_e_lista_vazia(novo):  # noqa: F811
    x = _abrir(novo)
    recusa(x, pe().PropriedadeInvalida, ["nada"], altura=2.0)
    assert mudar(x, [], altura=2.0) is None and ler(x) == {}
