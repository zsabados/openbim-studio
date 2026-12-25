# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10, parede "Até nível" com porta ou janela (Opus; só o Opus edita).
Hoje falha: mudar a cota de um nível (ou só inserir ou renomear um) solta a parede com vão, e `paredes.mudar` a recusa.
Regras (sem API nova; metros na API, unidade do arquivo nos níveis):
  - parede com vão continua presa: `niveis.aplicar` acerta a altura, a prévia não a lista e o registro fica;
  - o vão cabe se peitoril + altura <= altura nova da parede (tolerância 1e-6 m). Se a altura muda e não cabe, ou o vão não se lê: fica a
    altura de antes e a parede continua ligada (registro "invertida": True, em `previa().invertidas`); quando o nível volta, ela acompanha;
  - `paredes.mudar(topo_preso= / topo_nivel=)` aceita parede com vão. Não cabe: ParedeInvalida, nada muda;
  - porta e janela não mudam de medida, tipo, lugar nem desenho;
  - `ler`, `reconhecer_editavel` e o resto de `paredes.mudar` seguem recusando parede com vão (testes `guarda`: já passam)."""
import pytest

from openbim_app import esquadrias as ES, niveis as N, paredes as PA
from openbim_app.dialogo_niveis import DialogoNiveis
from openbim_app.estado_projeto import codificar_guid_id as cod
from s05_conteudo_aux import diferencas
from test_f2_adendo_altura import _escolher
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04_c3a_oraculo import _outros
from test_f2_s04c_oraculo import A, B, _abrir, _eixo, _rels, _w
from test_f2_s10_f_painel import _cena, app  # noqa: F401  (fixture)
from test_f2_s10_porta_propria_oraculo import FORMAS, _confere, _propria
from test_f2_s10_props_oraculo import ESQ, _limpa, esquadria, geo, um_passo  # noqa: F401  (_limpa: fixture autouse)
from test_f2_s10_props_oraculo_d2 import acima, n1_de

JANELA = ES.FABRICA_JANELAS[1]  # 1,20 x 1,20; com peitoril 1,00 o topo fica a 2,20 m


def reg(x, g):
    return x.h._lat.obter("paredes", cod(g))


def cota(x, m, guid=None):  # plano que põe a Cobertura (ou outro nível) nessa cota
    return [N.MudarCota(guid or n1_de(x), m * x.k, False)]


def avisos(x, plano):  # (invertidas, soltas) da prévia, só os GlobalId
    pv = N.previa(x.f, plano, lateral=x.h._lat)
    return [g for g, _ in pv.invertidas], [g for g, _ in pv.soltas]


def aplicar(x, plano):
    return N.aplicar(x.s, x.h, plano)


def vaos(x, *gs):
    return [tuple(ES.ler(x.f, g)) for g in gs]


def z(x, g):
    return PA.U.get_local_placement(x.f.by_guid(g).ObjectPlacement)[2, 3] / x.k


def presa(novo, *un):  # noqa: F811  parede presa a 3,00 m com porta (2,10) e janela (2,20), unida a B
    x = _abrir(novo, *un)
    a, b = _w(x, A), _w(x, B)
    PA.mudar(x.s, x.h, a, topo_preso=True)  # antes dos vãos: hoje só assim dá para prender
    p, j = esquadria(x, a, 1.0), esquadria(x, a, 2.8, JANELA, 1.0)
    assert reg(x, a) == PA._registro(n1_de(x)) and geo(x, a).altura == pytest.approx(3.0, abs=1e-6)
    return x, a, b, p, j


# --- níveis ---
@ESQ
@pytest.mark.parametrize("h", [3.5, 2.5, 2.2])  # 2,20: o topo da janela encosta no da parede e ainda cabe
def test_cota_do_nivel_leva_a_parede_com_vaos(novo, esq, un, k, h):  # noqa: F811
    x, a, b, p, j = presa(novo, esq, un, k)
    antes, lidos, rels, r = x.foto(), vaos(x, p, j), _rels(x), reg(x, a)
    assert avisos(x, cota(x, h)) == ([], [])
    aplicar(x, cota(x, h))
    assert geo(x, a).altura == pytest.approx(h, abs=1e-6) and geo(x, b).altura == pytest.approx(2.8, abs=1e-6)
    assert reg(x, a) == r and vaos(x, p, j) == lidos and _rels(x) == rels
    _eixo(x, a, *A)
    um_passo(x, antes)


@ESQ
def test_nivel_da_base_desce_e_o_topo_fica(novo, esq, un, k):  # noqa: F811
    x, a, _b, p, _j = presa(novo, esq, un, k)
    plano, z0, r = cota(x, -0.5, geo(x, a).nivel), z(x, p), reg(x, a)
    antes = x.foto()
    assert avisos(x, plano) == ([], [])
    aplicar(x, plano)
    assert geo(x, a).altura == pytest.approx(3.5, abs=1e-6) and reg(x, a) == r
    assert z(x, p) - z0 == pytest.approx(-0.5, abs=1e-6)
    um_passo(x, antes)


@pytest.mark.parametrize("qual", ["inserir", "renomear"])
def test_plano_que_nao_mexe_na_altura_nao_solta(novo, qual):  # noqa: F811
    x, a, *_ = presa(novo)
    n1, r = n1_de(x), reg(x, a)
    plano = [N.Inserir(n1, True, "Ático", 6.0 * x.k) if qual == "inserir" else N.Renomear(n1, "Telhado")]
    assert avisos(x, plano) == ([], [])
    aplicar(x, plano)
    assert reg(x, a) == r and geo(x, a).altura == pytest.approx(3.0, abs=1e-6)


def test_guarda_nivel_do_topo_apagado_avisa_e_solta(novo):  # noqa: F811
    x, a, *_ = presa(novo)
    plano = [N.Apagar(n1_de(x), geo(x, a).nivel)]
    assert avisos(x, plano) == ([], [a])
    aplicar(x, plano)
    assert reg(x, a) is None and geo(x, a).altura == pytest.approx(3.0, abs=1e-6)


@ESQ
@pytest.mark.parametrize("h", [2.15, 2.0])  # 2,15: só a janela não cabe (o peitoril conta)
def test_vao_que_nao_cabe_mantem_a_altura_e_a_ligacao(novo, esq, un, k, h):  # noqa: F811
    x, a, _b, p, j = presa(novo, esq, un, k)
    antes, lidos, r = x.foto(), vaos(x, p, j), reg(x, a)
    assert avisos(x, cota(x, h)) == ([a], [])
    aplicar(x, cota(x, h))
    assert geo(x, a).altura == pytest.approx(3.0, abs=1e-6) and vaos(x, p, j) == lidos
    assert reg(x, a) == {**r, "invertida": True}
    um_passo(x, antes)
    assert avisos(x, cota(x, 3.2)) == ([], [])
    aplicar(x, cota(x, 3.2))
    assert geo(x, a).altura == pytest.approx(3.2, abs=1e-6) and reg(x, a) == r


@ESQ
def test_vao_que_nao_se_le_mantem_a_altura_e_a_ligacao(novo, esq, un, k):  # noqa: F811
    x, a, *_ = presa(novo, esq, un, k)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de outro programa"):
        _outros(x, x.f.by_guid(a), x.k, "abertura")  # vão sem forma
    r = reg(x, a)
    assert avisos(x, [N.Renomear(n1_de(x), "Telhado")]) == ([], []), "altura igual: nada a avisar"
    assert avisos(x, cota(x, 3.5)) == ([a], [])
    aplicar(x, cota(x, 3.5))
    assert geo(x, a).altura == pytest.approx(3.0, abs=1e-6) and reg(x, a) == {**r, "invertida": True}


def test_pergunta_dos_niveis_fala_da_porta(app, novo):  # noqa: F811
    x, a, *_ = presa(novo)
    d = DialogoNiveis(x.s, x.h, "m", 1.0, confirmar=lambda t: False)
    texto = d._texto_paredes(N.previa(x.f, cota(x, 2.0), lateral=x.h._lat)).lower()
    assert "porta" in texto and "altura" in texto and x.f.by_guid(a).Name.lower() in texto


@FORMAS
def test_desenho_proprio_fica_igual(novo, esq, un, k, forma):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    PA.mudar(x.s, x.h, a, topo_preso=True)
    p = _propria(x, a, 2.0, forma)
    _confere(x, p, lambda: aplicar(x, cota(x, 3.5)))
    assert geo(x, a).altura == pytest.approx(3.5, abs=1e-6)
    _confere(x, p, lambda: PA.mudar(x.s, x.h, a, topo_preso=False))
    _confere(x, p, lambda: PA.mudar(x.s, x.h, a, topo_nivel=n1_de(x)))


# --- Altura fixa <-> Até nível ---
@ESQ
def test_troca_o_modo_com_porta_e_janela(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n1, n2 = n1_de(x), acima(x, 4.5)
    a, b = _w(x, A), _w(x, B)
    p, j = esquadria(x, a, 1.0), esquadria(x, a, 2.8, JANELA, 1.0)
    lidos, rels = vaos(x, p, j), _rels(x)
    for kw, h, topo in (({"topo_preso": True}, 3.0, n1), ({"topo_nivel": n2}, 4.5, n2), ({"topo_preso": False}, 4.5, None)):
        antes = x.foto()
        assert PA.mudar(x.s, x.h, a, **kw) is not None
        assert geo(x, a).altura == pytest.approx(h, abs=1e-6) and geo(x, b).altura == pytest.approx(2.8, abs=1e-6)
        assert reg(x, a) == (topo and PA._registro(topo))
        assert vaos(x, p, j) == lidos and _rels(x) == rels
        _eixo(x, a, *A)
        um_passo(x, antes)
        assert PA.mudar(x.s, x.h, a, **kw) is None, "já está assim: sem passo"


@pytest.mark.parametrize("h,cabe", [(2.2, True), (2.15, False)])
def test_prender_so_onde_a_janela_cabe(novo, h, cabe):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    esquadria(x, a, 2.0, JANELA, 1.0)
    aplicar(x, cota(x, h))
    antes = x.foto()
    if cabe:
        PA.mudar(x.s, x.h, a, topo_preso=True)
        assert geo(x, a).altura == pytest.approx(h, abs=1e-6)
        return
    with pytest.raises(PA.ParedeInvalida, match="porta ou janela"):
        PA.mudar(x.s, x.h, a, topo_preso=True)
    assert diferencas(x.foto(), antes) == []


def test_guarda_o_resto_segue_travado(novo):  # noqa: F811
    x, a, *_ = presa(novo)
    t = PA.criar_tipo(x.s, x.h, "Parede 25 cm", 0.25, "Alvenaria")
    antes = x.foto()
    assert PA.reconhecer_editavel(x.f, a) == ("travada", "abertura")
    with pytest.raises(PA.ParedeInvalida):
        PA.ler(x.f, a)
    for kw in ({"linha": "direita"}, {"inverter": True}, {"tipo": t}, {"topo_preso": False, "altura": 2.9},
               {"topo_preso": False, "linha": "direita"}):
        with pytest.raises(PA.ParedeInvalida):
            PA.mudar(x.s, x.h, a, **kw)
    assert diferencas(x.foto(), antes) == []


# --- painel ---
def test_painel_troca_o_modo_da_parede_com_porta(app, novo):  # noqa: F811
    x = _cena(app, novo)
    n1, n2 = n1_de(x), acima(x, 4.5)
    esquadria(x, x.a, 2.0)
    x.c.selecao_mudou([x.a])
    modo, ate = x.p.cmb_modo, x.p.cmb_ate
    assert modo.isEnabled() and "porta" not in modo.toolTip().lower()
    _escolher(modo, "Até nível")
    assert ate.currentData() == n1 and geo(x, x.a).altura == pytest.approx(3.0, abs=1e-6)
    _escolher(ate, "Ático")
    assert ate.currentData() == n2 and geo(x, x.a).altura == pytest.approx(4.5, abs=1e-6)
    _escolher(modo, "Altura fixa")
    assert ate.isHidden() and not x.p.campos["altura"].isHidden() and reg(x, x.a) is None and len(x.passos) == 3
