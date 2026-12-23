"""F2-S04-C1 (parte 2 do oraculo, movida sem alteracao de casos para caber no limite de 400 linhas do PR): recusas que nao mudam nada."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, criar


@pytest.mark.parametrize("caso", ["comprimento_0", "comprimento_5mm", "espessura_0", "espessura_neg", "espessura_2m5", "altura_0",
                                  "altura_neg", "altura_101", "nivel_inexistente", "nivel_edificio", "linha_centro", "tipo_inexistente", "tipo_nivel",
                                  "tipo_2_camadas_outra_espessura", "sem_fabrica"])
def test_recusas_nada_muda(novo, caso):  # num arquivo sem tipo ainda: criar o tipo e só depois validar deixa restos
    import ifcopenshell.guid
    P, f = _pa(), casa()  # o tipo de 2 camadas não é reusável: o arquivo continua sem tipo usável
    t2 = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(), Name="Dupla", PredefinedType="NOTDEFINED")
    ly = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(f.by_type("IfcMaterial")[0], x) for x in (50.0, 100.0)])
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[t2], RelatingMaterial=ly)
    m, ed, t = novo(f), f.by_type("IfcBuilding")[0].GlobalId, nivel(f, "Térreo").GlobalId
    kw = {"comprimento_0": dict(p2=(1.0, 2.0)), "comprimento_5mm": dict(p2=(1.005, 2.0)), "espessura_0": dict(espessura=0.0),
          "espessura_neg": dict(espessura=-0.15), "espessura_2m5": dict(espessura=2.5), "altura_0": dict(altura=0.0),
          "altura_neg": dict(altura=-1.0), "altura_101": dict(altura=101.0), "nivel_inexistente": dict(nivel="0" * 22),
          "nivel_edificio": dict(nivel=ed), "linha_centro": dict(linha="centro"), "tipo_inexistente": dict(tipo="0" * 22),
          "tipo_nivel": dict(tipo=t), "tipo_2_camadas_outra_espessura": dict(tipo=t2.GlobalId, espessura=0.2), "sem_fabrica": dict(fabrica=None)}[caso]
    antes = m.foto()
    with pytest.raises(P.ParedeInvalida):
        criar(m, **kw)
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer and issubclass(P.ParedeInvalida, ValueError)
    for g in (t, "0" * 22):
        with pytest.raises(P.ParedeInvalida):
            P.ler(m.f, g)
