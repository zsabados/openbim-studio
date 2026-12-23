# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de camadas nao perde dado do que veio de fora (F2-S04b-E, revisao)."""
import ifcopenshell.util.element as E
from PySide6.QtWidgets import QDialog

from openbim_app import paredes
from test_f2_s04_c8b_oraculo import _limpa, _pastas_isoladas, m, novo, qapp  # noqa: F401
from test_f2_s04b_camadas_e2 import _d, _ok

TRES = [("A", 0.02, "acabamento"), ("B", 0.14, "estrutura"), ("C", 0.03, "acabamento")]


def _tipo_rico(m, camadas=TRES, mexer=lambda f, tp, lys: None):
    tp = paredes.criar_tipo_camadas(m.s, m.h, "Rico", camadas)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="de fora"):
        f = esc.arquivo
        t = f.by_guid(tp)
        lys = t.HasAssociations[0].RelatingMaterial.MaterialLayers
        mexer(f, t, lys)
    return tp


def _enfeitar(f, tp, lys):
    v = f.createIfcPropertySingleValue("Fabricante", None, f.createIfcLabel("X"), None)
    ps = paredes._rel(f, "IfcPropertySet", Name="Pset_Fora", HasProperties=[v])
    tp.HasPropertySets = [*(tp.HasPropertySets or ()), ps]
    cl = f.createIfcClassificationReference(None, "2C", "Alvenaria", None)
    paredes._rel(f, "IfcRelAssociatesClassification", RelatedObjects=[tp], RelatingClassification=cl)
    for ly in lys:
        ly.IsVentilated = True


def _ventiladas(m, tipo):
    with m.s.ler() as f:
        t = f.by_guid(tipo)
        ls = next(r.RelatingMaterial for r in t.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        return [ly.IsVentilated for ly in ls.MaterialLayers]


def test_mais_de_10_camadas_trava(qapp, m):
    def onze(f, tp, lys):
        ls = tp.HasAssociations[0].RelatingMaterial
        ls.MaterialLayers = [*lys, *(f.createIfcMaterialLayer(lys[0].Material, lys[0].LayerThickness) for _ in range(8))]

    tp = _tipo_rico(m, mexer=onze)
    w, _ = _d(m, tp)
    assert not w.valido and "11 camadas" in w.lbl_erro.text()
    assert not w.btn_ok.isEnabled() and not w.btn_novo.isEnabled()


def test_salvar_como_novo_leva_psets_classificacao_e_atributos(qapp, m):
    tp = _tipo_rico(m, mexer=_enfeitar)
    w, _ = _d(m, tp)
    w.edt_nome.setText("Copia")
    w._linhas[0][2].setText("4")
    w.btn_novo.click()
    assert w.result() == QDialog.DialogCode.Accepted, w.lbl_erro.text()
    with m.s.ler() as f:
        t = f.by_guid(w.guid_tipo)
        assert E.get_pset(t, "Pset_Fora", "Fabricante") == "X"
        assert any(r.is_a("IfcRelAssociatesClassification") for r in t.HasAssociations)
    assert _ventiladas(m, w.guid_tipo) == [True] * 3 == _ventiladas(m, tp)


def test_mudar_espessura_e_funcao_mantem_atributos(qapp, m):
    tp = _tipo_rico(m, mexer=_enfeitar)
    w, _ = _d(m, tp)
    w._linhas[0][2].setText("4")
    w._linhas[1][3].setCurrentIndex(0)
    w.btn_add.click()
    w._linhas[3][1].setCurrentText("Nova")
    assert _ok(w)
    v = _ventiladas(m, tp)  # a nova entra por dentro (1a do IFC) sem atributo; as antigas mantem
    assert v[1:] == [True] * 3 and not v[0]


def test_camada_fina_e_sem_material_nao_impede_renomear(qapp, m):
    def ruim(f, tp, lys):
        lys[0].Material = None
        lys[2].LayerThickness = lys[2].LayerThickness / 60  # 0,5 mm

    tp = _tipo_rico(m, mexer=ruim)
    for botao, nome in (("btn_ok", "Outro nome"), ("btn_novo", "Copia")):
        w, avisos = _d(m, tp)
        w.edt_nome.setText(nome)
        getattr(w, botao).click()
        assert w.result() == QDialog.DialogCode.Accepted, (w.lbl_erro.text(), avisos)
    with m.s.ler() as f:
        assert len(paredes.camadas_do_tipo(f, tp)) == 3 and paredes.camadas_do_tipo(f, tp)[0][0] is None


def test_so_material_e_tipo_de_1_camada_dividido_mantem_atributos(qapp, m):
    tp = _tipo_rico(m, mexer=_enfeitar)
    w, _ = _d(m, tp)
    w._linhas[2][1].setCurrentText("Trocado")  # so material: muda no proprio conjunto
    assert _ok(w) and _ventiladas(m, tp) == [True] * 3

    def dividir(f, t, lys):
        ls = t.HasAssociations[0].RelatingMaterial
        lys[0].IsVentilated = True
        outro = paredes._rel(f, "IfcWallType", Name="Vizinho", PredefinedType="NOTDEFINED")
        paredes._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[outro], RelatingMaterial=ls)

    um = paredes.criar_tipo(m.s, m.h, "Um", 0.2, "A")
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="de fora"):
        t = esc.arquivo.by_guid(um)
        dividir(esc.arquivo, t, t.HasAssociations[0].RelatingMaterial.MaterialLayers)
    paredes.editar_tipo(m.s, m.h, um, "Um", 0.25, "A")
    assert _ventiladas(m, um) == [True]
