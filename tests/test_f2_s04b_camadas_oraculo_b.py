# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04b, cartão B (Opus; só o Opus edita): editar parede e tipo com camadas. API: docstring de test_f2_s04b_camadas_oraculo.
  paredes.editar_tipo_camadas(sessao, historico, tipo, *, nome=None, camadas=None, continuar_travadas=False) -> resumo | None
  paredes.mudar(linha=, inverter=, tipo=) valem para as 6 linhas; inverter e espelhar trocam o lado das camadas."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import edicao as ED
from openbim_app import esquadrias as ES
from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import M, RECUO, T, _faixa, _iguais, _tipo, _uso, _wc
from test_f2_s04c_oraculo import A, B, ESQ, _abrir, _corpo, _eixo, _hist, _igual, _rels, _sao, _w
from test_f2_s07_m1_oraculo import _validar

PAR = {"eixo": "eixo", "direita": "esquerda", "esquerda": "direita", "nucleo_eixo": "nucleo_eixo",
       "nucleo_direita": "nucleo_esquerda", "nucleo_esquerda": "nucleo_direita"}


@pytest.mark.parametrize("inv", [False, True])
@pytest.mark.parametrize("linha", RECUO)
def test_mudar_a_linha_nao_move_a_parede(novo, linha, inv):  # noqa: F811
    x = _abrir(novo)
    g = _wc(x, A, _tipo(x), "eixo", inv)
    antes = _corpo(x, g)
    r = PA.mudar(x.s, x.h, g, linha=linha)
    assert (r is None) == (linha == "eixo")
    geo = PA.ler(x.f, g)
    assert (geo.linha, geo.invertida) == (linha, inv)
    _igual(_corpo(x, g), antes, linha)
    y = -0.095 - RECUO[linha][inv]  # a linha anda até o novo lugar
    _eixo(x, g, (0.0, y), (4.0, y))
    _sao(x)


@pytest.mark.parametrize("linha", RECUO)
def test_inverter_espelha_na_linha_e_duas_vezes_volta(novo, linha):  # noqa: F811
    x = _abrir(novo)
    g = _wc(x, A, _tipo(x), linha)
    antes = _corpo(x, g)
    assert PA.mudar(x.s, x.h, g, inverter=True) is not None, "com camadas, inverter vale também no eixo"
    geo = PA.ler(x.f, g)
    assert (geo.linha, geo.invertida) == (PAR[linha], True)
    _eixo(x, g, *A)
    y = RECUO[linha][0]
    _igual(_corpo(x, g), _faixa(*A, -y - T, -y), linha)  # espelho em torno da linha
    PA.mudar(x.s, x.h, g, inverter=True)
    assert (PA.ler(x.f, g).linha, PA.ler(x.f, g).invertida) == (linha, False)
    _igual(_corpo(x, g), antes)
    _sao(x)


def test_inverter_parede_simples_no_eixo_continua_sem_efeito(novo):  # noqa: F811  GUARDA (já passa)
    x = _abrir(novo)
    assert PA.mudar(x.s, x.h, _w(x, A), inverter=True) is None


@pytest.mark.parametrize("copiar", [False, True])
@pytest.mark.parametrize("linha", ["eixo", "nucleo_direita", "nucleo_eixo"])
def test_espelhar_troca_o_lado_das_camadas(novo, linha, copiar):  # noqa: F811
    x = _abrir(novo)
    g = _wc(x, A, _tipo(x), linha)
    r = ED.espelhar(x.s, x.h, [g], (0.0, 1.0), (1.0, 1.0), copiar=copiar)
    c = r.mapa[g] if copiar else g
    geo = PA.ler(x.f, c)
    assert (geo.linha, geo.invertida) == (PAR[linha], True)
    y = RECUO[linha][0]
    _igual(_corpo(x, c), [(0, 2 - y), (4, 2 - y), (4, 2 - y - T), (0, 2 - y - T)], "reflexo do corpo em y = 1")
    _sao(x)


def test_trocar_para_tipo_com_camadas_e_voltar(novo):  # noqa: F811
    x = _abrir(novo)
    g = _w(x, A, linha="direita")
    simples, tp = PA.ler(x.f, g).tipo, _tipo(x)
    PA.mudar(x.s, x.h, g, tipo=tp)
    geo = PA.ler(x.f, g)
    assert (geo.tipo, geo.linha, geo.invertida) == (tp, "direita", False) and geo.espessura == pytest.approx(T)
    _igual(_corpo(x, g), _faixa(*A, 0.0, T))
    PA.mudar(x.s, x.h, g, inverter=True)
    PA.mudar(x.s, x.h, g, tipo=simples)
    geo = PA.ler(x.f, g)
    assert (geo.linha, geo.invertida) == ("esquerda", False), "1 camada não tem sentido"
    _igual(_corpo(x, g), _faixa(*A, -0.15, 0.0))
    _sao(x)


@pytest.mark.parametrize("esq,un,k", ESQ)
def test_editar_camadas_do_tipo_muda_todas_as_paredes(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    tp = _tipo(x)
    a, b = _wc(x, A, tp, "nucleo_direita"), _wc(x, ((0.0, 5.0), (4.0, 5.0)), tp, "nucleo_direita", True)
    antes = x.foto()
    novas = (("Gesso", 0.01, "acabamento"), ("Bloco", 0.19, "estrutura"), ("Reboco", 0.02, "acabamento"), ("Pedra", 0.03, "acabamento"))
    assert PA.editar_tipo_camadas(x.s, x.h, tp, nome="Externa 25", camadas=novas) is not None
    _iguais(PA.camadas_do_tipo(x.f, tp), novas)
    assert x.f.by_guid(tp).Name == "Externa 25"
    _igual(_corpo(x, a), _faixa(*A, -0.01, 0.24), "a linha fica na face do núcleo")
    _igual(_corpo(x, b), _faixa((0.0, 5.0), (4.0, 5.0), -0.05, 0.20), "invertida")
    for g, inv in ((a, False), (b, True)):
        assert (PA.ler(x.f, g).linha, PA.ler(x.f, g).invertida) == ("nucleo_direita", inv)
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), antes) == []  # um passo só


@pytest.mark.parametrize("novas,y", [
    ((("Gesso", 0.04, "acabamento"), ("Bloco", 0.12, "estrutura"), ("Reboco", 0.03, "acabamento")), -0.04),
    ((("Gesso", 0.02, "estrutura"), ("Bloco", 0.14, "estrutura"), ("Reboco", 0.03, "acabamento")), 0.0)], ids=["espessuras", "so_a_funcao"])
def test_mesmo_total_com_outro_nucleo_tambem_regrava(novo, novas, y):  # noqa: F811  o total igual não basta para pular
    x = _abrir(novo)
    tp = _tipo(x)
    g = _wc(x, A, tp, "nucleo_direita")
    PA.editar_tipo_camadas(x.s, x.h, tp, camadas=novas)
    _igual(_corpo(x, g), _faixa(*A, y, y + T))
    _eixo(x, g, *A)
    _sao(x)


def test_so_material_ou_nome_nao_regrava_parede(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    g = _wc(x, A, tp)
    w = x.f.by_guid(g)
    forma = (w.ObjectPlacement, w.Representation)
    novas = (M[0], ("Concreto", 0.14, "estrutura"), M[2])
    assert PA.editar_tipo_camadas(x.s, x.h, tp, camadas=novas) is not None
    assert (w.ObjectPlacement, w.Representation) == forma and _uso(x, g).ForLayerSet.MaterialLayers[1].Material.Name == "Concreto"
    antes = x.foto()
    assert PA.editar_tipo_camadas(x.s, x.h, tp, nome="Externa 19", camadas=novas) is None
    assert R.diferencas(x.foto(), antes) == []
    _validar(x.f)  # o material que saiu de uso fica no arquivo, como hoje


def test_editar_tipo_com_travada_avisa_e_depois_separa(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, b = _wc(x, A, tp), _wc(x, ((0.0, 5.0), (4.0, 5.0)), tp)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        _uso(x, b).LayerSetDirection = "AXIS3"
    novas = (*M[:2], ("Reboco", 0.05, "acabamento"))
    antes, corpo = x.foto(), _corpo(x, b)
    with pytest.raises(PA.TipoComTravadas) as e:
        PA.editar_tipo_camadas(x.s, x.h, tp, camadas=novas)
    assert e.value.lista == (b,) and R.diferencas(x.foto(), antes) == []
    PA.editar_tipo_camadas(x.s, x.h, tp, camadas=novas, continuar_travadas=True)
    assert PA.ler(x.f, a).espessura == pytest.approx(0.21)
    _igual(_corpo(x, b), corpo, "travada fica")
    [r] = [r for r in x.f.by_type("IfcRelDefinesByType") if x.f.by_guid(b) in r.RelatedObjects]
    assert r.RelatingType.GlobalId != tp
    _iguais(PA.camadas_do_tipo(x.f, r.RelatingType.GlobalId), M)


def test_recusas_do_editar_nada_muda(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    _tipo(x, nome="Outra")
    _wc(x, A, tp)
    antes = x.foto()
    for t, kw in ((tp, dict(nome="Outra")), (tp, dict(nome="")), (tp, dict(camadas=())), (tp, dict(camadas=[("G", 0.1, "x")])),
                  ("0" * 22, dict(nome="Z")), (None, dict(nome="Z"))):
        with pytest.raises(PA.ParedeInvalida):
            PA.editar_tipo_camadas(x.s, x.h, t, **kw)
    with pytest.raises(PA.ParedeInvalida):  # a função antiga, de 1 camada, não achata um tipo com camadas
        PA.editar_tipo(x.s, x.h, tp, "Externa 19", 0.19, "Bloco")
    assert R.diferencas(x.foto(), antes) == []


@pytest.mark.parametrize("inv", [False, True])
def test_vizinha_esticada_e_porta_mantem_as_camadas(novo, inv):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, b = _wc(x, A, tp), _wc(x, B, tp, "nucleo_eixo", inv)
    d = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", b, 2.0, 0.80, 2.10, 0.0, True, True, None), fabrica=("Porta 80x210", "Madeira"))
    rels = _rels(x)
    assert len(rels) == 1
    PA.mover(x.s, x.h, [a], (0.0, 1.0, 0.0))
    _eixo(x, b, (4, 1), (4, -3))
    geo = PA._analisar(x.f, b, permitir_abertura=True)[1]
    assert (geo.linha, geo.invertida) == ("nucleo_eixo", inv) and _rels(x) == rels
    assert ES.ler(x.f, d).pos_m == pytest.approx(3.0, abs=1e-6)  # parada no mundo, medida da ponta que andou
    _sao(x)
