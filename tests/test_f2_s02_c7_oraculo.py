# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C7: unidades, regra e conversao, sem Qt (oraculo, sonnet).

Contrato: `unidades.unidade_mostrada`, `unidades.converter`, `unidades.formatar` e
`propriedades_modelo.ficha_propriedades(modelo, guid, unidade=None)`.
Fixado aqui alem do cartao:
- `arquivo` de `unidade_mostrada` e o `ifcopenshell.file`; `unidade` da ficha e o retorno dela;
- `converter` devolve o valor ja na unidade de destino;
- `formatar` devolve "numero simbolo", sem "+" (o sinal da cota e da ficha) e sem "-0";
- na ficha o numero vai em `valor` e o simbolo em `unidade`; sem separador de milhar;
- pavimento sem `Elevation` nao ganha cota inventada;
- arquivo em pes sem preferencia: a ficha segue em "ft" (casas decimais livres).
"""
import dataclasses
import os
import subprocess
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.guid
import pytest

from openbim_app import novo_projeto
from openbim_app.propriedades_modelo import ficha_propriedades


def _u():  # import tardio: sem o modulo, cada teste falha sozinho em vez de parar a coleta
    from openbim_app import unidades
    return unidades


def _arquivo(**unidades_ifc):
    f = ifcopenshell.file(schema="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    if unidades_ifc:
        api.run("unit.assign_unit", f, **unidades_ifc)
    return f


MM = {"is_metric": True, "raw": "MILLIMETERS"}
METRO = {"is_metric": True, "raw": "METERS"}
PE = {"is_metric": False, "raw": "FEET"}


def _parede(f, area=12.0, volume=1.8):
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name="W")
    medidas = {"Width": ("IfcPositiveLengthMeasure", 150.0), "Offset": ("IfcLengthMeasure", -250.0),
               "Gap": ("IfcNonNegativeLengthMeasure", 20.0), "PsetArea": ("IfcAreaMeasure", area),
               "PsetVolume": ("IfcVolumeMeasure", volume), "Nota": ("IfcLabel", "150"),
               "Contagem": ("IfcInteger", 4), "Giro": ("IfcPlaneAngleMeasure", 90.0),
               "Razao": ("IfcReal", 150.0)}
    props = [f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.create_entity(c, v))
             for n, (c, v) in medidas.items()]
    pset = f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name="Medidas", HasProperties=props)
    quantidades = [f.create_entity(f"IfcQuantity{t}", Name=t, **{f"{t}Value": v})
                   for t, v in (("Length", 4000.0), ("Area", area), ("Volume", volume), ("Count", 3.0), ("Weight", 7.0))]
    qto = f.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(), Name="Qto", Quantities=quantidades)
    for definicao in (pset, qto):
        f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w],
                        RelatingPropertyDefinition=definicao)
    return w.GlobalId


def _linhas(ficha, grupo):
    return {l.nome: (l.valor, l.unidade) for g in ficha.grupos if g.nome == grupo for l in g.linhas}


def _mostrada(f, guid, preferencia):
    return ficha_propriedades(f, guid, unidade=_u().unidade_mostrada(preferencia, f))


@pytest.mark.parametrize("preferencia, unidades_ifc, esperado", [
    ("m", {"length": MM}, ("m", 1.0)),
    (None, {"length": MM}, ("mm", 0.001)),
    ("", {"length": MM}, ("mm", 0.001)),
    (None, {"length": METRO}, ("m", 1.0)),
    (None, {}, ("m", 1.0)),
    ("cm", {}, ("cm", 0.01)),
    ("dm", {"length": MM}, ("dm", 0.1)),
    ("km", {"length": MM}, ("km", 1000.0)),
    (None, {"length": PE}, ("ft", 0.3048)),
])
def test_unidade_mostrada(preferencia, unidades_ifc, esperado):
    simbolo, metros = _u().unidade_mostrada(preferencia, _arquivo(**unidades_ifc))
    assert (simbolo, metros) == (esperado[0], pytest.approx(esperado[1]))


def test_converter():
    assert _u().converter(150, 0.001, 1.0) == pytest.approx(0.15)
    assert _u().converter(150, 0.001, 0.01) == pytest.approx(15)
    assert _u().converter(3, 1.0, 0.001) == pytest.approx(3000)


@pytest.mark.parametrize("metros, simbolo, esperado", [
    (0.15, "m", "0,15 m"), (4, "m", "4,00 m"), (0.15, "cm", "15,0 cm"), (4, "cm", "400,0 cm"),
    (3, "mm", "3000 mm"), (1234.5, "m", "1234,50 m"), (-2.5, "m", "-2,50 m"), (-0.0001, "m", "0,00 m"),
])
def test_formatar(metros, simbolo, esperado):
    assert _u().formatar(metros, simbolo) == esperado


def test_formatar_com_casas_pedidas():
    assert _u().formatar(0.15, "m", casas=3) == "0,150 m"


@pytest.mark.parametrize("preferencia, esperado", [
    ("m", {"Width": ("0,15", "m"), "Offset": ("-0,25", "m"), "Gap": ("0,02", "m"), "Length": ("4,00", "m")}),
    ("cm", {"Width": ("15,0", "cm"), "Offset": ("-25,0", "cm"), "Gap": ("2,0", "cm"), "Length": ("400,0", "cm")}),
    ("mm", {"Width": ("150", "mm"), "Offset": ("-250", "mm"), "Gap": ("20", "mm"), "Length": ("4000", "mm")}),
])
def test_comprimentos_de_psets_e_quantidades(preferencia, esperado):
    f = _arquivo(length=MM)
    guid = _parede(f)
    antes = f.to_string()
    ficha = _mostrada(f, guid, preferencia)
    linhas = {**_linhas(ficha, "Medidas"), **_linhas(ficha, "Qto")}
    assert {n: linhas[n] for n in esperado} == esperado
    assert f.to_string() == antes  # o arquivo nunca muda


# arquivo: comprimento sempre mm; area e volume em m2/m3 (como o `construir`) ou em mm2/mm3
@pytest.mark.parametrize("extra, area, volume", [({}, 12.0, 1.8), ({"area": MM, "volume": MM}, 12e6, 18e8)],
                         ids=["m2", "mm2"])
@pytest.mark.parametrize("preferencia, fator", [("m", 1), ("cm", 100), ("mm", 1000)])
def test_area_e_volume_partem_da_unidade_do_arquivo(extra, area, volume, preferencia, fator):
    f = _arquivo(length=MM, **extra)
    ficha = _mostrada(f, _parede(f, area, volume), preferencia)
    for grupo, nome_area, nome_volume in (("Medidas", "PsetArea", "PsetVolume"), ("Qto", "Area", "Volume")):
        linhas = _linhas(ficha, grupo)
        for nome, simbolo, valor in ((nome_area, "²", 12.0 * fator**2), (nome_volume, "³", 1.8 * fator**3)):
            assert linhas[nome][1] == preferencia + simbolo
            assert float(linhas[nome][0].replace(",", ".")) == pytest.approx(valor)
        if preferencia == "m":
            assert (linhas[nome_area][0], linhas[nome_volume][0]) == ("12,00", "1,80")


def test_arquivo_em_pes_sem_preferencia_continua_em_pes():
    f = _arquivo(length=PE, area=PE, volume=PE)
    linhas = _linhas(_mostrada(f, _parede(f), None), "Qto")
    assert linhas["Length"][1] == "ft"
    assert float(linhas["Length"][0].replace(",", ".")) == pytest.approx(4000)


def test_o_que_nao_e_medida_nao_muda():
    f = _arquivo(length=MM)
    guid = _parede(f)
    hoje, cm = ficha_propriedades(f, guid), _mostrada(f, guid, "cm")
    for grupo, nomes in (("Medidas", ("Nota", "Contagem", "Giro", "Razao")), ("Qto", ("Count", "Weight"))):
        antes, depois = _linhas(hoje, grupo), _linhas(cm, grupo)
        assert {n: depois[n] for n in nomes} == {n: antes[n] for n in nomes}


def test_sem_unidade_mantem_valores_crus():
    f = _arquivo(length=MM)
    guid = _parede(f)
    ficha = ficha_propriedades(f, guid, unidade=None)
    assert ficha == ficha_propriedades(f, guid)
    assert _linhas(ficha, "Medidas")["Width"] == ("150", "mm")
    assert [_linhas(ficha, "Qto")[n][0] for n in ("Length", "Area")] == ["4000", "12"]


def _brasil(**troca):
    pasta = Path(novo_projeto.__file__).parent / "modelos_projeto"
    modelo = dataclasses.replace(novo_projeto.ler_modelo(pasta / "brasil.json"), **troca)
    return novo_projeto.construir(modelo, "Casa", "pt_BR")


def _cota(ficha):
    return [(l.valor, l.unidade) for g in ficha.grupos if g.categoria == "posicao"
            for l in g.linhas if l.nome == "Cota"]


SUBSOLO = ({"name": "Subsolo", "elevation": -2.5}, {"name": "Térreo", "elevation": 0.0},
           {"name": "Cobertura", "elevation": 3.0})


@pytest.mark.parametrize("unidade_arquivo", ["MILLIMETRE", "METRE"])
@pytest.mark.parametrize("preferencia, cotas", [
    ("m", ["-2,50", "0,00", "+3,00"]), ("cm", ["-250,0", "0,0", "+300,0"]), ("mm", ["-2500", "0", "+3000"]),
])
def test_cota_do_pavimento(unidade_arquivo, preferencia, cotas):
    f = _brasil(length_unit=unidade_arquivo, storeys=SUBSOLO)
    pavimentos = sorted(f.by_type("IfcBuildingStorey"), key=lambda p: p.Elevation)
    obtidas = [_cota(_mostrada(f, p.GlobalId, preferencia)) for p in pavimentos]
    assert obtidas == [[(c, preferencia)] for c in cotas]


def test_cota_so_com_unidade_e_com_elevation():
    f = _brasil()
    pavimento = f.by_type("IfcBuildingStorey")[0]
    assert _cota(ficha_propriedades(f, pavimento.GlobalId)) == []
    pavimento.Elevation = None
    assert _cota(_mostrada(f, pavimento.GlobalId, "m")) in ([], [("-", "")])


def test_unidades_sem_qt():
    codigo = "import sys, openbim_app.unidades; sys.exit(any(m.startswith('PySide') for m in sys.modules))"
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
