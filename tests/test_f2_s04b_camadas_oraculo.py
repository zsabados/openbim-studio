# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04b, cartão A (Opus; só o Opus edita): tipo de parede com camadas, sentido e 6 linhas de localização.
Fonte: decisões do PO de 21/12 e docs/state/reports/F2-S04b/spec-camadas.md. Hoje falha: a API não existe.
API fixada (metros; camada = (material, espessura, funcao); funcao = "estrutura" | "acabamento"):
  Ordem das camadas = ordem do IFC: a 1ª fica à DIREITA de quem anda de p1 a p2 (`invertida` False) ou à esquerda (True).
  paredes.Geo ganha o último campo `invertida=False`. Parede de 1 camada: sempre False.
  paredes.criar_tipo_camadas(sessao, historico, nome, camadas) -> guid          paredes.camadas_do_tipo(f, guid) -> tupla de 3-uplas
  paredes.recuo(camadas, linha, invertida=False) -> y da face direita do corpo, medido da linha (esquerda = positivo)
  linhas: eixo, direita, esquerda, nucleo_eixo, nucleo_direita, nucleo_esquerda. Empate na leitura: vale a primeira desta ordem.
Um arquivo por cartão: `_b` (editar), `_c` (encontros), `_d` (planta e tela)."""
import numpy as np
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import edicao as ED
from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, ESQ, _abrir, _corpo, _eixo, _hist, _igual, _sao
from test_f2_s07_m1_oraculo import _n0

# assimétrica de propósito: 2 cm de um lado, 3 cm do outro; total 19 cm
M = (("Gesso", 0.02, "acabamento"), ("Bloco", 0.14, "estrutura"), ("Reboco", 0.03, "acabamento"))
T = 0.19
# face direita do corpo até a linha: (normal, invertida). Contas à mão
RECUO = {"eixo": (-0.095, -0.095), "direita": (0.0, 0.0), "esquerda": (-0.19, -0.19),
         "nucleo_eixo": (-0.09, -0.10), "nucleo_direita": (-0.02, -0.03), "nucleo_esquerda": (-0.16, -0.17)}


def _tipo(x, camadas=M, nome="Externa 19"):
    return PA.criar_tipo_camadas(x.s, x.h, nome, camadas)


def _wc(x, seg, tipo, linha="eixo", inv=False, alt=2.8, juntar=True):
    esp = sum(c[1] for c in PA.camadas_do_tipo(x.f, tipo))
    return PA.criar(x.s, x.h, PA.Geo(_n0(x.f), *seg, 0.0, alt, esp, linha, tipo, inv), juntar=juntar)


def _iguais(tem, quer):
    assert [(m, fn) for m, _, fn in tem] == [(m, fn) for m, _, fn in quer]
    assert [e for _, e, _ in tem] == pytest.approx([e for _, e, _ in quer], abs=1e-9)


def _faixa(p1, p2, y0, y1):  # retângulo entre y0 e y1 à esquerda da reta p1->p2
    a, b = np.array(p1, float), np.array(p2, float)
    u = (b - a) / np.linalg.norm(b - a)
    n = np.array((-u[1], u[0]))
    return [a + n * y0, b + n * y0, b + n * y1, a + n * y1]


def _uso(x, g):
    [u] = [r.RelatingMaterial for r in x.f.by_guid(g).HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    return u


@pytest.mark.parametrize("esq,un,k", ESQ)
def test_tipo_com_camadas_no_ifc(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    antes = x.foto()
    g = _tipo(x)
    tp = x.f.by_guid(g)
    assert tp.is_a("IfcWallType") and tp.Name == "Externa 19"
    [ls] = [r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    assert ls.is_a("IfcMaterialLayerSet") and [ly.Material.Name for ly in ls.MaterialLayers] == ["Gesso", "Bloco", "Reboco"]
    assert [ly.LayerThickness for ly in ls.MaterialLayers] == pytest.approx([0.02 * k, 0.14 * k, 0.03 * k])
    if esq == "IFC4":
        assert [ly.Category for ly in ls.MaterialLayers] == ["Finish", "LoadBearing", "Finish"]
    _iguais(PA.camadas_do_tipo(x.f, g), M)
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), antes) == []  # um passo só


def test_tipo_simples_de_hoje_e_uma_camada_de_estrutura(novo):  # noqa: F811
    x = _abrir(novo)
    _iguais(PA.camadas_do_tipo(x.f, PA.criar_tipo(x.s, x.h, "P15", 0.15, "Alvenaria")), [("Alvenaria", 0.15, "estrutura")])


@pytest.mark.parametrize("ruim", [
    (), None, "Gesso", [("Gesso", 0.1)], [("", 0.1, "estrutura")], [("G", 0.1, "outra")], [("G", 0.0005, "estrutura")],
    [("G", float("nan"), "estrutura")], [("G", True, "estrutura")], [("G", 0.005, "estrutura")],
    [("G", 1.5, "estrutura"), ("H", 0.6, "estrutura")], [("G", 0.05, "estrutura")] * 11])
def test_tipo_recusa_e_nada_muda(novo, ruim):  # noqa: F811
    x = _abrir(novo)
    _tipo(x)  # controle: a API existe
    antes = x.foto()
    with pytest.raises(PA.ParedeInvalida):
        _tipo(x, ruim, "Ruim")
    with pytest.raises(PA.ParedeInvalida):
        _tipo(x)  # nome repetido
    assert R.diferencas(x.foto(), antes) == []


@pytest.mark.parametrize("inv", [False, True])
@pytest.mark.parametrize("linha", RECUO)
def test_recuo(linha, inv):
    assert PA.recuo(M, linha, inv) == pytest.approx(RECUO[linha][inv], abs=1e-12)


def test_recuo_nucleo_vai_da_primeira_a_ultima_estrutura():
    dupla = (("R", 0.02, "acabamento"), ("B", 0.10, "estrutura"), ("Lã", 0.05, "acabamento"), ("B", 0.10, "estrutura"), ("G", 0.01, "acabamento"))
    assert PA.recuo(dupla, "nucleo_direita") == pytest.approx(-0.02)
    assert PA.recuo(dupla, "nucleo_esquerda") == pytest.approx(-0.27)
    assert PA.recuo(dupla, "nucleo_eixo") == pytest.approx(-0.145)
    so = (("G", 0.02, "acabamento"), ("R", 0.03, "acabamento"))  # sem estrutura: o núcleo é a parede toda
    assert PA.recuo(so, "nucleo_direita") == 0.0 and PA.recuo(so, "nucleo_esquerda") == pytest.approx(-0.05)


@pytest.mark.parametrize("esq,un,k", ESQ)
@pytest.mark.parametrize("inv", [False, True])
def test_criar_e_ler_nas_seis_linhas(novo, inv, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    tp = _tipo(x)
    for n, (linha, r) in enumerate(RECUO.items()):
        seg = (0.0, 2.0 * n), (3.0, 2.0 * n + 0.5)
        g = _wc(x, seg, tp, linha, inv)
        _igual(_corpo(x, g), _faixa(*seg, r[inv], r[inv] + T), linha)
        geo = PA.ler(x.f, g)
        assert (geo.linha, geo.invertida, geo.tipo) == (linha, inv, tp) and geo.espessura == pytest.approx(T)
        _eixo(x, g, *seg)
        u = _uso(x, g)
        assert u.LayerSetDirection == "AXIS2" and u.DirectionSense == ("NEGATIVE" if inv else "POSITIVE")
        assert u.OffsetFromReferenceLine == pytest.approx((r[inv] + (T if inv else 0.0)) * k, abs=1e-6 * k)
        assert u.ForLayerSet == next(q.RelatingMaterial for q in x.f.by_guid(tp).HasAssociations if q.is_a("IfcRelAssociatesMaterial"))
    _sao(x)


def test_empate_vale_o_nome_antigo(novo):  # noqa: F811  parede simples ou simétrica
    x = _abrir(novo)
    tp = _tipo(x, (("R", 0.02, "acabamento"), ("B", 0.14, "estrutura"), ("R", 0.02, "acabamento")), "Sim")
    assert PA.ler(x.f, _wc(x, A, tp, "nucleo_eixo")).linha == "eixo"
    s = PA.criar_tipo(x.s, x.h, "P15", 0.15, "Alvenaria")
    for nome, volta in (("nucleo_eixo", "eixo"), ("nucleo_direita", "direita"), ("nucleo_esquerda", "esquerda")):
        geo = PA.ler(x.f, _wc(x, ((0.0, 5.0), (3.0, 5.0)), s, nome, juntar=None))
        assert (geo.linha, geo.invertida) == (volta, False)


def test_so_a_parede_simples_nasce_sozinha(novo):  # noqa: F811  decisão 2: tipo com camadas nunca é escolhido sem pedir
    x = _abrir(novo)
    tp = _tipo(x, (("A", 0.05, "acabamento"), ("B", 0.10, "estrutura")), "A 15")
    g = PA.criar(x.s, x.h, PA.Geo(_n0(x.f), *A, 0.0, 2.8, 0.15, "eixo", None), fabrica=("Parede 15 cm", "Alvenaria"))
    assert PA.ler(x.f, g).tipo != tp
    _iguais(PA.camadas_do_tipo(x.f, PA.ler(x.f, g).tipo), [("Alvenaria", 0.15, "estrutura")])
    antes = x.foto()
    for geo in (PA.Geo(_n0(x.f), *A, 0.0, 2.8, 0.10, "eixo", tp), PA.Geo(_n0(x.f), *A, 0.0, 2.8, 0.15, "centro", tp),
                PA.Geo(_n0(x.f), *A, 0.0, 2.8, 0.15, "eixo", tp, "sim")):
        with pytest.raises(PA.ParedeInvalida):
            PA.criar(x.s, x.h, geo)
    assert R.diferencas(x.foto(), antes) == []


@pytest.mark.parametrize("esq", ["IFC4", "IFC2X3"])
def test_importada_sem_funcao_vira_editavel(novo, esq):  # noqa: F811  decisão 12 da S04: camada sem função conta como estrutura
    x = _abrir(novo, esq)
    tp = _tipo(x)
    g = _wc(x, A, tp, "nucleo_direita", True)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        t = esc.arquivo.by_guid(tp)
        if esq == "IFC4":
            for ly in _uso(x, g).ForLayerSet.MaterialLayers:
                ly.Category = None
        else:
            for ps in t.HasPropertySets:
                ps.Name = "Outro"
    _iguais(PA.camadas_do_tipo(x.f, tp), [(m, e, "estrutura") for m, e, _ in M])
    assert PA.reconhecer_editavel(x.f, g).motivo == "linha"  # sem núcleo, 3 cm da face não é nenhuma das 6
    h = _wc(x, ((0.0, 5.0), (3.0, 5.0)), tp, "direita", True)
    assert PA.reconhecer_editavel(x.f, h).estado == "editavel" and PA.ler(x.f, h).invertida is True


def test_camadas_da_parede_diferentes_do_tipo_continuam_travadas(novo):  # noqa: F811  regravar trocaria as camadas dela
    x = _abrir(novo)
    g = _wc(x, A, _tipo(x))
    assert PA.reconhecer_editavel(x.f, g).estado == "editavel"
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        f, u = esc.arquivo, _uso(x, g)
        u.ForLayerSet = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(ly.Material, e * x.k) for ly, e in
                                                     zip(u.ForLayerSet.MaterialLayers, (0.03, 0.13, 0.03))], "Outro")
    assert PA.reconhecer_editavel(x.f, g) == ("travada", "camadas")


@pytest.mark.parametrize("inv", [False, True])
def test_mexer_na_parede_nao_vira_as_camadas(novo, inv):  # noqa: F811  altura, alça, mover, girar e copiar mantêm sentido e linha
    x = _abrir(novo)
    g = _wc(x, A, _tipo(x), "nucleo_direita", inv)
    quer = ("nucleo_direita", inv)
    r = RECUO["nucleo_direita"][inv]
    PA.mudar(x.s, x.h, g, altura=3.0)
    ED.mover_pontas(x.s, x.h, g, (0.0, 0.0), (5.0, 1.0))
    PA.mover(x.s, x.h, [g], (0.0, 1.0, 0.0))
    geo = PA.ler(x.f, g)
    assert (geo.linha, geo.invertida) == quer and geo.altura == pytest.approx(3.0)
    _igual(_corpo(x, g), _faixa((0.0, 1.0), (5.0, 2.0), r, r + T))
    c = ED.copiar(x.s, x.h, [g], (0.0, 4.0, 0.0)).mapa[g]
    geo = PA.ler(x.f, c)
    assert (geo.linha, geo.invertida) == quer
    _sao(x)
