# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C8a2: casas decimais por grandeza na formatacao e na ficha de propriedades, sem Qt (oraculo, Opus).

Nao depende do C8a1: as preferencias entram como dict puro (formato v2 do bloco `preferencias_projeto`, fixado no
oraculo C8a1: `unidade_comprimento`, `unidade_area`, `unidade_volume`, `casas` = {comprimento, area, volume}; tambem
a v1, so com `unidade_comprimento`, e None).
Contrato (nomes exatos):
- `unidades.numero(valor, simbolo, casas=None)` e `unidades.formatar(valor_si, simbolo, casas=None)`: arredonda meio
  para longe do zero sobre o decimal escrito (0,015 m com 2 casas = 0,02), virgula, sem "-0", sem milhar.
  casas None = padrao da unidade (m 2, cm 1, mm 0; area e volume pela unidade base: m² 2, cm³ 1; outra unidade: ate
  4 casas sem zeros a direita). `formatar` aceita "m²", "cm²", "mm²", "m³", "cm³", "mm³" (valor em m², m³) e "in"
  (um IFC em polegada chega por `unidade_mostrada`); simbolo desconhecido = ValueError (nunca KeyError).
- `unidades.escolhas(preferencias, arquivo)` -> {"comprimento"|"area"|"volume": (simbolo, si_por_unidade, casas)}:
  None resolvido (comprimento pelo IFC; area e volume = comprimento + "²"/"³"; casas pelo padrao da unidade; casas
  None so em unidade sem padrao, ex. ft).
- `propriedades_modelo.ficha_propriedades(modelo, guid, unidade=None)` aceita tambem esse dict: comprimento (psets,
  quantidades, camada, cota), area e volume cada um com sua unidade e suas casas (a tupla de `unidade_mostrada` do
  C7 continua valendo).
- Rodada 2 (revisao Opus, item 1): `numero` nunca levanta por tamanho. Finito grande sai com todos os digitos, sem
  notacao cientifica, a partir do decimal escrito (repr) e com as casas pedidas: numero(1e30, "m", 2) = "1" + 30
  zeros + ",00". Nao finito sai como o `str` do Python, igual ao main antes do C8a2: "inf", "-inf", "nan"
  (minusculo). A ficha com IFCLENGTHMEASURE(1.E30) ou (1.E308) (sentinela de exportador) sai sem erro.
"""
import dataclasses
import math
import re
from pathlib import Path

import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.guid
import pytest

from openbim_app import novo_projeto as np
from openbim_app.propriedades_modelo import ficha_propriedades

PASTA = Path(np.__file__).parent / "modelos_projeto"
V1 = {"versao": 1, "unidade_comprimento": "cm", "atalhos": {"cortar": "QQ"}}
V2 = {"versao": 2, "unidade_comprimento": "m", "unidade_area": "cm²", "unidade_volume": "m³",
      "casas": {"comprimento": 3, "area": 0, "volume": None}, "atalhos": {"cortar": "QQ"}}


def _u():  # import tardio: falta de funcao nova falha o teste, nao a coleta
    from openbim_app import unidades
    return unidades


# ------------------------------------------------------------------ numero, formatar, escolhas, ficha
@pytest.mark.parametrize("valor, simbolo, casas, esperado", [
    (0.015, "m", 2, "0,02 m"), (0.015, "m", 3, "0,015 m"), (0.015, "mm", 2, "15,00 mm"), (2.675, "m", 2, "2,68 m"),
    (1.005, "m", 2, "1,01 m"), (2.5, "m", 0, "3 m"), (0.4, "m", 0, "0 m"), (-0.015, "m", 2, "-0,02 m"),
    (-0.004, "m", 2, "0,00 m"), (-0.4, "m", 0, "0 m"), (0, "cm", 3, "0,000 cm"), (1.5, "m", 6, "1,500000 m"),
    (1234.5, "m", 1, "1234,5 m"), (12, "m²", None, "12,00 m²"), (12, "cm²", 0, "120000 cm²"),
    (12, "mm²", None, "12000000 mm²"), (1.8, "m³", 1, "1,8 m³"), (0.0018, "cm³", None, "1800,0 cm³"),
    (0.0254, "in", None, "1 in"),
])
def test_formatar_com_casas(valor, simbolo, casas, esperado):
    assert _u().formatar(valor, simbolo, casas) == esperado


def test_formatar_15_mm_convertido_e_numero_com_casas():
    u = _u()
    assert u.formatar(u.converter(15, 0.001, 1.0), "m", 2) == "0,02 m"
    assert (u.numero(0.015, "m", 2), u.numero(0.015, "m", 3), u.numero(15, "mm", 2)) == ("0,02", "0,015", "15,00")


@pytest.mark.parametrize("simbolo", ["xyz", "", "M", "m⁴"])
def test_simbolo_desconhecido_erro_claro(simbolo):
    with pytest.raises(ValueError) as erro:
        _u().formatar(1.0, simbolo)
    assert not isinstance(erro.value, KeyError)


def _arquivo():
    f = ifcopenshell.file(schema="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "MILLIMETERS"})  # area m², volume m³
    return f


def _parede(f, largura=15.0):
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name="W")
    props = [f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.create_entity(c, v)) for n, c, v in
             (("Width", "IfcPositiveLengthMeasure", largura), ("PsetArea", "IfcAreaMeasure", 12.0),
              ("PsetVolume", "IfcVolumeMeasure", 1.8))]
    qts = [f.create_entity(f"IfcQuantity{t}", Name=t, **{f"{t}Value": v})
           for t, v in (("Length", 4000.0), ("Area", 12.0), ("Volume", 1.8))]
    for d in (f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name="Medidas", HasProperties=props),
              f.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(), Name="Qto", Quantities=qts)):
        f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w],
                        RelatingPropertyDefinition=d)
    return w.GlobalId


def _linhas(ficha):
    return {l.nome: (l.valor, l.unidade) for g in ficha.grupos for l in g.linhas}


@pytest.mark.parametrize("prefs, esperado", [
    (None, {"comprimento": ("mm", 0.001, 0), "area": ("mm²", 1e-6, 0), "volume": ("mm³", 1e-9, 0)}),
    (V1, {"comprimento": ("cm", 0.01, 1), "area": ("cm²", 1e-4, 1), "volume": ("cm³", 1e-6, 1)}),
    (V2, {"comprimento": ("m", 1.0, 3), "area": ("cm²", 1e-4, 0), "volume": ("m³", 1.0, 2)}),
])
def test_escolhas_resolve_padroes(prefs, esperado):
    obtido = _u().escolhas(prefs, _arquivo())
    assert set(obtido) == set(esperado)
    for k, (s, fator, casas) in esperado.items():
        assert (obtido[k][0], obtido[k][1], obtido[k][2]) == (s, pytest.approx(fator), casas)


def _v2(comp="m", u_area=None, u_volume=None, **casas):
    return {**V2, "unidade_comprimento": comp, "unidade_area": u_area, "unidade_volume": u_volume,
            "casas": {"comprimento": None, "area": None, "volume": None, **casas}}


@pytest.mark.parametrize("prefs, esperado", [
    (_v2(comprimento=2), {"Width": ("0,02", "m"), "Length": ("4,00", "m"), "Area": ("12,00", "m²")}),
    (_v2(comprimento=3), {"Width": ("0,015", "m"), "Length": ("4,000", "m"), "Area": ("12,00", "m²")}),
    (_v2("mm", comprimento=2), {"Width": ("15,00", "mm"), "Length": ("4000,00", "mm"), "Area": ("12000000", "mm²")}),
    (V2, {"Width": ("0,015", "m"), "Length": ("4,000", "m"), "PsetArea": ("120000", "cm²"), "Area": ("120000", "cm²"),
          "PsetVolume": ("1,80", "m³"), "Volume": ("1,80", "m³")}),
    (_v2("cm", "m²", "cm³", comprimento=0, area=3, volume=0),
     {"Width": ("2", "cm"), "Area": ("12,000", "m²"), "Volume": ("1800000", "cm³")}),
])
def test_ficha_cada_grandeza_com_sua_unidade_e_casas(prefs, esperado):
    f = _arquivo()
    guid = _parede(f)
    antes = f.to_string()
    linhas = _linhas(ficha_propriedades(f, guid, unidade=_u().escolhas(prefs, f)))
    assert {n: linhas[n] for n in esperado} == esperado
    assert f.to_string() == antes


@pytest.mark.parametrize("casas, cotas", [(0, ["-3", "0", "+3"]), (3, ["-2,500", "0,000", "+3,000"])])
def test_cota_do_pavimento_com_casas(casas, cotas):
    modelo = dataclasses.replace(np.ler_modelo(PASTA / "brasil.json"), storeys=(
        {"name": "Subsolo", "elevation": -2.5}, {"name": "Térreo", "elevation": 0.0}, {"name": "Topo", "elevation": 3.0}))
    f = np.construir(modelo, "Casa", "pt_BR")
    escolha = _u().escolhas(_v2(comprimento=casas), f)
    pavs = sorted(f.by_type("IfcBuildingStorey"), key=lambda p: p.Elevation)
    obtidas = [_linhas(ficha_propriedades(f, p.GlobalId, unidade=escolha)).get("Cota") for p in pavs]
    assert obtidas == [(c, "m") for c in cotas]




# ------------------------------------------------------------------ rodada 2: valor grande e nao finito
@pytest.mark.parametrize("valor, simbolo, casas, esperado", [
    (1e30, "m", 2, "1" + "0" * 30 + ",00"), (1e26, "m", 2, "1" + "0" * 26 + ",00"), (1e28, "m", 0, "1" + "0" * 28),
    (3.4e38, "mm", 3, "34" + "0" * 37 + ",000"), (-1e30, "m", 2, "-1" + "0" * 30 + ",00"),
    (1e308, "m", None, "1" + "0" * 308 + ",00"),
])
def test_numero_grande_sai_com_todos_os_digitos(valor, simbolo, casas, esperado):
    assert _u().numero(valor, simbolo, casas) == esperado


@pytest.mark.parametrize("valor, esperado", [(math.inf, "inf"), (-math.inf, "-inf"), (math.nan, "nan")])
@pytest.mark.parametrize("casas", [None, 0, 2])
def test_numero_nao_finito_nao_levanta(valor, esperado, casas):
    assert _u().numero(valor, "m", casas) == esperado


@pytest.mark.parametrize("largura", [1e30, 1e308])
@pytest.mark.parametrize("unidade", ["tupla_mm", "tupla_m", "dict"])
def test_ficha_com_medida_sentinela_nao_quebra(largura, unidade):
    f = _arquivo()
    guid = _parede(f, largura)
    unidade = {"tupla_mm": ("mm", 0.001), "tupla_m": ("m", 1.0)}.get(unidade) or _u().escolhas(_v2(comprimento=2), f)
    valor, simbolo = _linhas(ficha_propriedades(f, guid, unidade=unidade))["Width"]
    assert simbolo in ("mm", "m") and re.fullmatch(r"\d+(,\d+)?|inf", valor)
