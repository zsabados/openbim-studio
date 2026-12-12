# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C8b1: a tela le as preferencias de unidade do projeto (oraculo).

Contrato novo (nomes exatos, sem tocar em main_window; a fiacao la e do C8b2):
- `medicao.formatar_comprimento(metros, simbolo, mpu, casas=None)` e `medicao.texto_barra(res, simbolo, mpu, casas=None)`:
  casas None = comportamento de hoje; inteiro = `unidades.numero(metros/mpu, simbolo, casas)`.
- `medicao_controle.definir_unidade(simbolo, mpu, casas=None)` guarda as casas e as usa em `texto_barra`.
- `ControladorPropriedades.definir_unidades(escolhas)` (retorno de `unidades.escolhas`) e repassado a `ficha_propriedades`.
- `unidades.escolhas`: casas fora de 0..6, bool ou nao inteiras sao ignoradas (vale o padrao da unidade).
- Barra de estado: `definir_unidade(simbolo)` com o simbolo de `escolhas(...)["comprimento"]`.
"""
import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.guid
import pytest
from PySide6.QtWidgets import QApplication, QStatusBar

from openbim_app import unidades
from openbim_app.viewport import medicao
from openbim_app.viewport.medicao_controle import ControladorMedicao  # noqa: F401  (existencia da classe)

RES = medicao.ResultadoMedicao(modo="distancia", distancia=0.015, delta=(0.015, 0.0, 0.0), total=0.015, trecho=0.015,
                               n_pontos=2)


@pytest.mark.parametrize("simbolo, mpu, casas, esperado", [
    ("m", 1.0, 2, "0,02 m"), ("m", 1.0, 3, "0,015 m"), ("mm", 0.001, 2, "15,00 mm"), ("m", 1.0, None, "0,015 m"),
])
def test_medida_usa_unidade_e_casas(simbolo, mpu, casas, esperado):
    assert medicao.formatar_comprimento(0.015, simbolo, mpu, casas) == esperado
    assert medicao.formatar_comprimento(0.015, simbolo, mpu, casas) in medicao.texto_barra(RES, simbolo, mpu, casas)


def test_texto_barra_deltas_seguem_as_casas():
    assert medicao.texto_barra(RES, "mm", 0.001, 2) == "Distância 15,00 mm  ΔX 15,00  ΔY 0,00  ΔZ 0,00"


def _arquivo(unidade="MILLIMETERS"):
    f = ifcopenshell.file(schema="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    api.run("unit.assign_unit", f, length={"is_metric": True, "raw": unidade})
    return f


def _parede(f):
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name="W")
    qts = [f.create_entity(f"IfcQuantity{t}", Name=t, **{f"{t}Value": v}) for t, v in (("Area", 12.0), ("Volume", 1.8))]
    f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w],
                    RelatingPropertyDefinition=f.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(),
                                                               Name="Qto", Quantities=qts))
    return w.GlobalId


def _prefs(comp="m", u_area=None, u_volume=None, **casas):
    return {"versao": 2, "unidade_comprimento": comp, "unidade_area": u_area, "unidade_volume": u_volume,
            "casas": {"comprimento": None, "area": None, "volume": None, **casas}, "atalhos": {}}


@pytest.mark.parametrize("prefs, area, volume", [
    (_prefs(area=3, volume=1), ("12,000", "m²"), ("1,8", "m³")),
    (_prefs(u_area="cm²", u_volume="cm³", area=0, volume=0), ("120000", "cm²"), ("1800000", "cm³")),
])
def test_ficha_da_parede_via_controlador(prefs, area, volume):
    from openbim_app.propriedades_ligacao import ControladorPropriedades
    from openbim_app.propriedades_painel import PainelPropriedades
    QApplication.instance() or QApplication([])
    f = _arquivo()
    guid = _parede(f)
    painel = PainelPropriedades()
    ctrl = ControladorPropriedades(painel)
    ctrl.definir_modelo(f)
    ctrl.definir_unidades(unidades.escolhas(prefs, f))
    ctrl.selecao_mudou([guid])
    linhas = {l.nome: (l.valor, l.unidade) for g in painel._ficha.grupos for l in g.linhas}
    assert (linhas["Area"], linhas["Volume"]) == (area, volume)


def test_sem_preferencia_vale_m_com_2_casas():
    f = _arquivo("METRES")
    assert unidades.escolhas(None, f)["comprimento"] == ("m", 1.0, 2)
    assert unidades.escolhas({}, f)["comprimento"] == ("m", 1.0, 2)


@pytest.mark.parametrize("casas", [-1, 7, 92, True, 2.5, "2"])
def test_casas_invalidas_sao_ignoradas(casas):
    assert unidades.escolhas(_prefs(comprimento=casas), _arquivo())["comprimento"][2] == 2


@pytest.mark.parametrize("casas", [0, 6])
def test_casas_nos_limites_valem(casas):
    assert unidades.escolhas(_prefs(comprimento=casas), _arquivo())["comprimento"][2] == casas


def test_barra_mostra_unidade_do_projeto():
    from openbim_app.barra_estado import BarraEstadoStudio
    QApplication.instance() or QApplication([])
    barra = BarraEstadoStudio(QStatusBar())
    barra.definir_unidade(unidades.escolhas(_prefs("cm"), _arquivo())["comprimento"][0])
    assert barra._unidade.text() == "Unidade: cm"
