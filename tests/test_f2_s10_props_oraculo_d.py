# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-D (Opus; só o Opus edita): campo `nivel` (GlobalId do IfcBuildingStorey) em `propriedades_edicao`.
A peça vai para a mesma posição em planta e o mesmo deslocamento, no outro nível; portas e janelas da parede vão junto.
Não editável em porta, janela e rodapé (é o da parede). Vizinhas que ficaram: não se mexem, a junção se desfaz.
Topo preso: passa ao nível logo acima do novo; sem nível acima, o topo solta e a altura fica.
Piso ou forro ligado a parede que sai sem ele: PrecisaContinuar (guid do piso); com continuar=True ele fica onde está e solto.
Piso levado sozinho também solta, sem pergunta (é a peça que o usuário escolheu). Tudo junto: nada se solta e nada se pergunta."""
import ifcopenshell.util.element as UE
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import esquadrias as ES, estrutura as ET, niveis as N, paredes as PA, pisos as PI
from openbim_app.estado_projeto import codificar_guid_id
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _corpo, _eixo, _n0, _rels, _w
from test_f2_s05_m2a_oraculo import _casa_2_comodos, _niveis
from test_f2_s10_props_oraculo import ESQ, esquadria, geo, ler, mudar, pe, pilar, piso, recusa, um_passo, viga
from test_f2_s07_m1_oraculo import _orfaos


def _z(x, g):
    return PA.U.get_local_placement(x.f.by_guid(g).ObjectPlacement)[2, 3] / x.k


def _em(x, g):  # um só nível, e nenhuma relação de contenção vazia
    rels = x.f.by_guid(g).ContainedInStructure
    assert len(rels) == 1 and all(r.RelatedElements for r in x.f.by_type("IfcRelContainedInSpatialStructure"))
    return rels[0].RelatingStructure.GlobalId


@ESQ
def test_parede_sobe_com_a_porta_e_solta_da_vizinha(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n1 = _niveis(x.f)[1].GlobalId  # Cobertura, 3 m
    a, b = _w(x, A, base=0.2), _w(x, B)
    p = esquadria(x, a, 2.0)
    antes, z = x.foto(), _z(x, p)
    mudar(x, a, nivel=n1)
    g = geo(x, a)
    assert g.nivel == n1 and (g.base, g.altura) == pytest.approx((0.2, 2.8), abs=1e-6)
    assert _em(x, a) == n1 and _em(x, p) == n1 and _em(x, b) == _n0(x.f)
    assert _z(x, a) == pytest.approx(3.2, abs=1e-6) and _z(x, p) - z == pytest.approx(3.0, abs=1e-6)
    assert ES.ler(x.f, p).pos_m == pytest.approx(2.0, abs=1e-6)
    _eixo(x, a, *A)
    _eixo(x, b, *B)
    assert _rels(x) == set()
    um_passo(x, antes)


def test_canto_sobe_junto_e_continua_unido(novo):  # noqa: F811
    x = _abrir(novo)
    n1 = _niveis(x.f)[1].GlobalId
    a, b = _w(x, A), _w(x, B)
    rels, ca, cb = _rels(x), _corpo(x, a), _corpo(x, b)
    mudar(x, (a, b), nivel=n1)
    assert _rels(x) == rels and _corpo(x, a).equals_exact(ca, 1e-6) and _corpo(x, b).equals_exact(cb, 1e-6)


@ESQ
def test_lote_pilar_viga_piso(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n1 = _niveis(x.f)[1].GlobalId
    c, v, s = pilar(x, base=0.1), viga(x), piso(x, -0.05)
    antes, zs = x.foto(), [_z(x, g) for g in (c, v, s)]
    mudar(x, (c, v, s), nivel=n1)
    assert [_z(x, g) - z for g, z in zip((c, v, s), zs)] == pytest.approx([3.0] * 3, abs=1e-6)
    assert ET.ler_pilar(x.f, c).base == pytest.approx(0.1) and ET.ler_viga(x.f, v).deslocamento == pytest.approx(2.8)
    assert PI.ler(x.f, s).deslocamento == pytest.approx(-0.05) and {_em(x, g) for g in (c, v, s)} == {n1}
    um_passo(x, antes)


def test_campo_e_varios(novo):  # noqa: F811
    x = _abrir(novo)
    n0, n1 = (n.GlobalId for n in _niveis(x.f)[:2])
    a, b = _w(x, A), _w(x, B, nivel=n1)
    p = esquadria(x, a, 2.0)
    assert ler(x, a)["nivel"].valor == n0 and ler(x, a, b)["nivel"] == pe().Campo(pe().VARIOS, True, "")
    assert not ler(x, p)["nivel"].editavel and "parede" in ler(x, p)["nivel"].motivo
    recusa(x, pe().PropriedadeInvalida, a, nivel=a)
    assert mudar(x, a, nivel=n0) is None


@ESQ
def test_topo_preso_vai_para_o_proximo_ou_solta(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n0, n1 = (n.GlobalId for n in _niveis(x.f)[:2])
    N.aplicar(x.s, x.h, [N.Inserir(n1, True, "Ático", 7.0 * k)])
    n2 = _niveis(x.f)[2].GlobalId
    a = _w(x, A)
    PA.mudar(x.s, x.h, a, topo_preso=True)
    i = codificar_guid_id(a)
    assert geo(x, a).altura == pytest.approx(3.0)
    antes = x.foto()
    mudar(x, a, nivel=n1)
    assert geo(x, a).altura == pytest.approx(4.0, abs=1e-6) and x.h._lat.obter("paredes", i)["topo_nivel"] == n2
    um_passo(x, antes)
    mudar(x, a, nivel=n2)
    assert geo(x, a).altura == pytest.approx(4.0, abs=1e-6) and x.h._lat.obter("paredes", i) is None


def _comodo(novo):
    x, n0, _tp, ws = _casa_2_comodos(novo)
    x.orf = _orfaos(x.f)
    reg, lig = PI.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    t = PI.criar_tipo(x.s, x.h, "Laje 10", (("Concreto", 0.10, "estrutura"),))
    g = PI.criar(x.s, x.h, PI.GeoPiso(n0, (reg,), 0.0, t, False), vinculo=PI.Vinculo("face_interna", tuple(lig), ((1.5, 1.5),)))
    return x, _niveis(x.f)[1].GlobalId, ws, g


def test_piso_que_fica_pergunta_e_solta(novo):  # noqa: F811
    x, n1, ws, s = _comodo(novo)
    regs = PI.ler(x.f, s).regioes
    assert [p.guid for p in recusa(x, pe().PrecisaContinuar, ws[0], nivel=n1).problemas] == [s]
    antes = x.foto()
    mudar(x, ws[0], nivel=n1, continuar=True)
    assert PI.solto(x.h, s) and PI.ler(x.f, s).regioes == regs and _em(x, s) == _n0(x.f)
    um_passo(x, antes)


def test_comodo_inteiro_sobe_sem_pergunta_e_sem_soltar(novo):  # noqa: F811
    x, n1, ws, s = _comodo(novo)
    mudar(x, (*ws, s), nivel=n1)
    assert not PI.solto(x.h, s) and PI.ler(x.f, s).nivel == n1
    assert UE.get_container(x.f.by_guid(s)).GlobalId == n1


def test_piso_sozinho_sobe_e_solta(novo):  # noqa: F811
    x, n1, _ws, s = _comodo(novo)
    mudar(x, s, nivel=n1)
    assert PI.solto(x.h, s) and PI.ler(x.f, s).nivel == n1
