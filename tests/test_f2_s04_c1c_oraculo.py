# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C1c (Opus): validação de entrada COMPLETA do motor de parede (cartão C1, reescrita de 13/12), num `_validar`
antes da transação. Entrada inválida de qualquer tipo = ParedeInvalida (nunca IndexError/TypeError/AttributeError/
HistoricoQuebrado), arquivo intacto, sem passo de Desfazer, histórico não quebrado. Regras: p1/p2 com exatamente 2 coordenadas
numéricas finitas, |x|,|y| <= 1e6 m; |base| <= 1000; altura em (0, 100]; espessura em [0,01; 2,00]; nome (criar_tipo e
`fabrica`) e material: texto, 1 a 255 após tirar espaços das pontas (o C1 aceita " Meio tijolo " e grava "Meio tijolo"; a
fábrica segue a MESMA regra), sem caractere de controle (\\x00 a \\x1f). Fábrica com nome já usado por tipo de outra
espessura: ParedeInvalida com mensagem própria, diferente da de "sem tipo reusável e sem fábrica"."""
import ifcopenshell.guid
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, criar
from test_f2_s04_c1b_oraculo import _intacto

NAN, INF, M = float("nan"), float("inf"), 1e6
NOMES = ["", "   ", None, 5, "x" * 300, "A\x00B", "A\x07B", "A\nB"]
GEO = {"p1_1coord": dict(p1=(1.0,)), "p2_1coord": dict(p2=(4.0,)), "p1_3coord": dict(p1=(1.0, 2.0, 0.0)),
       "p2_3coord": dict(p2=(4.0, 6.0, 0.0)), "p1_z_nan": dict(p1=(1.0, 2.0, NAN)), "p2_z_inf": dict(p2=(4.0, 6.0, INF)),
       "p2_texto": dict(p2="ab"), "p2_coord_texto": dict(p2=("a", 2.0)), "p1_none": dict(p1=None), "p2_coord_none": dict(p2=(None, 2.0)),
       "p2_1e306": dict(p2=(1e306, 0.0)), "hypot_inf": dict(p1=(-1e308, 0.0), p2=(1e308, 0.0)), "x2_1e6+1": dict(p2=(M + 1, 0.0)),
       "x1_-1e6-1": dict(p1=(-M - 1, 2.0)), "y2_1e6+1": dict(p2=(4.0, M + 1)), "y1_-1e6-1": dict(p1=(1.0, -M - 1)),
       "base_none": dict(base=None), "base_texto": dict(base="0"), "altura_nan": dict(altura=NAN), "altura_inf": dict(altura=INF),
       "altura_none": dict(altura=None), "altura_texto": dict(altura="2.8"), "esp_nan": dict(espessura=NAN), "esp_inf": dict(espessura=INF),
       "esp_none": dict(espessura=None), "esp_texto": dict(espessura="0.15"), "fab_curta": dict(fabrica=("A",)), "fab_int": dict(fabrica=5)}
GEO |= {f"fab_nome_{i}": dict(fabrica=(n, "Alvenaria")) for i, n in enumerate(NOMES)}
GEO |= {f"fab_mat_{i}": dict(fabrica=("Parede", x)) for i, x in enumerate(["x" * 300, "Al\x00v", "Al\x07v", "Al\nv"])}


@pytest.mark.parametrize("caso", list(GEO))
@pytest.mark.parametrize("k,un", [(1000, "MILLIMETRE"), (1, "METRE")])
def test_criar_recusa(novo, caso, k, un):
    m = novo(casa("IFC4", un), k)
    antes = m.foto()
    with pytest.raises(_pa().ParedeInvalida):
        criar(m, **GEO[caso])
    _intacto(m, antes)


@pytest.mark.parametrize("nome,mat", [(n, "Alvenaria") for n in NOMES] + [("Tipo A", x) for x in ["x" * 300, "Al\x00v", "Al\x07v", "Al\nv"]])
def test_criar_tipo_recusa(novo, nome, mat):
    P, m = _pa(), novo(casa(), 1000)
    antes = m.foto()
    with pytest.raises(P.ParedeInvalida):
        P.criar_tipo(m.s, m.h, nome, 0.1, mat)
    _intacto(m, antes)


@pytest.mark.parametrize("nome", ["Parede 15 cm", " Parede 15 cm "])
def test_fabrica_nome_ocupado_msg_propria(novo, nome):
    P, f = _pa(), casa()  # tipo "Parede 15 cm" de 0,20 m posto antes do histórico: nenhum passo de Desfazer
    t = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(), Name="Parede 15 cm", PredefinedType="NOTDEFINED")
    ls = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(f.by_type("IfcMaterial")[0], 200.0)])
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[t], RelatingMaterial=ls)
    m = novo(f)
    antes = m.foto()
    with pytest.raises(P.ParedeInvalida) as ocupado:
        criar(m, espessura=0.15, fabrica=(nome, "Alvenaria"))
    _intacto(m, antes)
    with pytest.raises(P.ParedeInvalida) as sem:
        criar(m, espessura=0.15, fabrica=None)
    _intacto(m, antes)
    assert str(ocupado.value) != str(sem.value), "recusa por nome ocupado tem mensagem própria"


@pytest.mark.parametrize("kw", [dict(p1=(-M, 0.0), p2=(M, 0.0)), dict(p1=(0.0, -M), p2=(0.0, M)), dict(base=1000.0), dict(base=-1000.0),
                                dict(espessura=0.01), dict(espessura=2.0), dict(fabrica=("x" * 255, "Alvenaria")),
                                dict(fabrica=("Tijolo cerâmico", "Cerâmica ç")), dict(fabrica=("Parede", "y" * 255))])
@pytest.mark.parametrize("k,un", [(1000, "MILLIMETRE"), (1, "METRE")])
def test_limites_aceitos(novo, kw, k, un):
    P, m = _pa(), novo(casa("IFC4", un), k)
    w = criar(m, **kw)
    g = P.ler(m.f, w.GlobalId)
    assert m.h.pode_desfazer and not m.h._quebrado and w.Name == (kw.get("fabrica") or ("Parede 15 cm",))[0]
    assert g.p2 == pytest.approx(kw.get("p2", (4.0, 6.0)), abs=1e-6) and g.base == pytest.approx(kw.get("base", 0.0), abs=1e-6)


def test_espacos_nas_pontas_tirados(novo):  # mesma regra do criar_tipo (C1 linha 168): tira e grava sem espaços
    P, m = _pa(), novo(casa(), 1000)
    assert criar(m, fabrica=("  Parede 15 cm ", "Alvenaria")).Name == "Parede 15 cm"
    assert m.f.by_guid(P.criar_tipo(m.s, m.h, " " + "z" * 255 + " ", 0.2, "Alvenaria")).Name == "z" * 255
