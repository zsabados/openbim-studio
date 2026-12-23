# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04b, cartão B: casos que o oráculo não cobre (L com camadas, linha mais próxima, conjunto próprio igual, IFC2X3)."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import M, _tipo, _uso, _wc
from test_f2_s04c_oraculo import A, B, _abrir, _rels, _sao


def test_l_com_camadas_mantem_a_juncao(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, b = _wc(x, A, tp), _wc(x, B, tp, "nucleo_direita")
    rels = _rels(x)
    PA.mudar(x.s, x.h, a, linha="nucleo_esquerda")
    PA.mudar(x.s, x.h, b, inverter=True)
    PA.editar_tipo_camadas(x.s, x.h, tp, camadas=(*M[:2], ("Reboco", 0.05, "acabamento")))
    assert len(_rels(x)) == len(rels) == 1
    assert [(PA.ler(x.f, g).linha, PA.ler(x.f, g).invertida) for g in (a, b)] == [("nucleo_esquerda", False), ("nucleo_esquerda", True)]
    _sao(x)


@pytest.mark.parametrize("fora,linhas", [(0.0203, ("eixo", "nucleo_eixo")), (0.02, ("eixo", "eixo"))], ids=["quase", "simetrica"])
def test_le_a_linha_mais_proxima(novo, fora, linhas):  # noqa: F811  0,15 mm entre eixo e eixo do núcleo
    x = _abrir(novo)
    tp = _tipo(x, (("A", 0.02, "acabamento"), ("B", 0.10, "estrutura"), ("C", fora, "acabamento")))
    for i, (linha, quer) in enumerate(zip(("eixo", "nucleo_eixo"), linhas)):
        assert PA.ler(x.f, _wc(x, ((0.0, 5.0 * i), (4.0, 5.0 * i)), tp, linha)).linha == quer


def test_conjunto_proprio_igual_segue_editavel_depois_de_trocar_material(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    g = _wc(x, A, tp)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        f, u = esc.arquivo, _uso(x, g)
        u.ForLayerSet = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(ly.Material, ly.LayerThickness, Category=ly.Category)
                                                     for ly in u.ForLayerSet.MaterialLayers], "Cópia")
    PA.editar_tipo_camadas(x.s, x.h, tp, camadas=(M[0], ("Concreto", 0.14, "estrutura"), M[2]))
    assert PA.reconhecer_editavel(x.f, g).estado == "editavel"
    assert _uso(x, g).ForLayerSet.MaterialLayers[1].Material.Name == "Concreto"


def test_ifc2x3_so_a_funcao_regrava_e_desfaz(novo):  # noqa: F811
    x = _abrir(novo, "IFC2X3")
    tp = _tipo(x)
    g = _wc(x, A, tp, "nucleo_esquerda")
    antes = x.foto()
    novas = (("Gesso", 0.02, "estrutura"), *M[1:])
    PA.editar_tipo_camadas(x.s, x.h, tp, camadas=novas)
    assert [c[2] for c in PA.camadas_do_tipo(x.f, tp)] == [c[2] for c in novas]
    assert PA.ler(x.f, g).linha == "nucleo_esquerda"
    _sao(x)
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), antes) == []


def test_conjunto_dividido_leva_as_travadas_junto_no_material(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, b = _wc(x, A, tp), _wc(x, ((0.0, 5.0), (4.0, 5.0)), tp)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        ls = _uso(x, b).ForLayerSet
        _uso(x, b).LayerSetDirection = "AXIS3"
        outro = PA._rel(esc.arquivo, "IfcWallType", Name="Outro", PredefinedType="NOTDEFINED")
        PA._rel(esc.arquivo, "IfcRelAssociatesMaterial", RelatedObjects=[outro], RelatingMaterial=ls)
    antes = x.foto()
    PA.editar_tipo_camadas(x.s, x.h, tp, camadas=(M[0], ("Concreto", 0.14, "estrutura"), M[2]))
    assert [_uso(x, g).ForLayerSet.MaterialLayers[1].Material.Name for g in (a, b)] == ["Concreto"] * 2
    assert PA.camadas_do_tipo(x.f, outro.GlobalId)[1][0] == "Bloco"
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), antes) == []


@pytest.mark.parametrize("campo", ["Material", "Category"])
def test_material_ou_funcao_diferente_do_tipo_trava(novo, campo):  # noqa: F811
    x = _abrir(novo)
    g = _wc(x, A, _tipo(x))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        f, u = esc.arquivo, _uso(x, g)
        lys = [f.createIfcMaterialLayer(ly.Material, ly.LayerThickness, Category=ly.Category) for ly in u.ForLayerSet.MaterialLayers]
        setattr(lys[1], campo, f.createIfcMaterial("Outro") if campo == "Material" else "Finish")
        u.ForLayerSet = f.createIfcMaterialLayerSet(lys, "Próprio")
    assert PA.reconhecer_editavel(x.f, g) == ("travada", "camadas")
