# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04b-E (opus): editar ou copiar um tipo de parede de fora nao perde dado sem aviso.
1. Material com espaco na ponta do nome: a camada que o usuario nao trocou mantem o MESMO IfcMaterial, com as propriedades.
2. IfcMaterialProperties presas a camada ou ao conjunto (so IFC4) seguem para o tipo editado e para a copia; ao editar, nenhum
   conjunto, camada ou propriedade velha fica solta no arquivo.
3. "+ Camada" num tipo de 1 camada de acabamento mantem a funcao dela."""
import pytest
from PySide6.QtWidgets import QDialog

from openbim_app import paredes
from test_f2_s04_c2a_oraculo import ESQ, abrir, ida_e_volta, parede
from test_f2_s04_c8b_oraculo import CM, _app, _limpa, _pastas_isoladas, novo, qapp  # noqa: F401

# ordem do IFC (de dentro para fora); na tela sai ao contrario
TRES = [("A", 0.02, "acabamento"), ("B", 0.14, "estrutura"), ("C", 0.03, "acabamento")]
IFC4 = [e for e in ESQ if e[0] == "IFC4"]


def _ls(m, tp):
    return next(r.RelatingMaterial for r in m.f.by_guid(tp).HasAssociations if r.is_a("IfcRelAssociatesMaterial"))


def _props(f, alvo, nome):
    p = f.createIfcPropertySingleValue("k", None, f.createIfcLabel("v"), None)
    if f.schema == "IFC4":
        return f.create_entity("IfcMaterialProperties", Name=nome, Properties=[p], Material=alvo)
    return f.create_entity("IfcExtendedMaterialProperties", Name=nome, ExtendedProperties=[p], Material=alvo)


def _tipo(m, camadas, mexer=lambda f, ls: None):  # tipo usado por 1 parede, depois mexido "por outro programa"
    w = parede(m)
    tp = paredes.criar_tipo_camadas(m.s, m.h, "Rico", camadas)
    paredes.mudar(m.s, m.h, w.GlobalId, tipo=tp)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="de fora"):
        mexer(esc.arquivo, _ls(m, tp))
    return tp


def _janela(m, tp):
    from openbim_app.dialogo_tipo_parede import DialogoTipoParede
    return DialogoTipoParede(m.s, m.h, CM, tipo=tp, avisar=lambda t: pytest.fail(t))


def _salvar(w, copia=False):
    if copia:
        w.edt_nome.setText("Copia")
    (w.btn_novo if copia else w.btn_ok).click()
    assert w.result() == QDialog.DialogCode.Accepted, w.lbl_erro.text()
    return w.guid_tipo


# ---- 1. material com espaco na ponta do nome

@pytest.mark.parametrize("nome", ["B ", " B", "B"])
@pytest.mark.parametrize("acao", ["espessura", "nova", "tirar", "material_de_outra", "copia"])
@pytest.mark.parametrize("esq,un", ESQ)
def test_material_com_espaco_fica_o_mesmo(novo, esq, un, acao, nome):
    m = abrir(novo, esq, un)

    def fora(f, ls):
        ls.MaterialLayers[1].Material.Name = nome
        _props(f, ls.MaterialLayers[1].Material, "PMat")

    tp = _tipo(m, TRES, fora)
    mat, n = _ls(m, tp).MaterialLayers[1].Material, len(m.f.by_type("IfcMaterial"))
    antes, w = m.foto(), _janela(m, tp)
    if acao == "nova":
        w.btn_add.click()
        w._linhas[3][1].setCurrentText("C")
    elif acao == "tirar":
        w.remover_camada(0)
    elif acao == "material_de_outra":
        w._linhas[0][1].setCurrentText("A")
    else:
        w._linhas[0][2].setText("4")
    tp2 = _salvar(w, acao == "copia")
    lys = _ls(m, tp2).MaterialLayers
    [ly] = [x for x in lys if x.Material.Name.strip() == "B"]
    assert ly.Material == mat and mat.Name == nome, "a camada nao tocada trocou de material"
    assert [p.Name for p in m.f.get_inverse(mat) if p.is_a("IfcMaterialProperties")] == ["PMat"]
    assert len(m.f.by_type("IfcMaterial")) <= n, "material repetido criado"
    ida_e_volta(m, antes, m.foto())


@pytest.mark.parametrize("mexe", [False, True])
@pytest.mark.parametrize("esq,un", ESQ)
def test_material_com_espaco_em_tipo_de_1_camada(novo, esq, un, mexe):
    m = abrir(novo, esq, un)

    def fora(f, ls):
        ls.MaterialLayers[0].Material.Name = "B "
        _props(f, ls.MaterialLayers[0].Material, "PMat")

    tp = _tipo(m, [("B", 0.15, "estrutura")], fora)
    mat, passos, w = _ls(m, tp).MaterialLayers[0].Material, len(m.h._lh), _janela(m, tp)
    if mexe:
        w.edt_espessura.setText("20")
    _salvar(w)
    assert _ls(m, tp).MaterialLayers[0].Material == mat and mat.Name == "B "
    assert len(m.h._lh) == passos + mexe, "OK sem mexer nao grava"


# ---- 2. propriedades na camada e no conjunto

def _com_props(f, ls):
    _props(f, ls.MaterialLayers[1], "PCam")
    _props(f, ls, "PConj")


def _valores(ent):
    return [(p.Name, [(q.Name, q.NominalValue.wrappedValue) for q in p.Properties]) for p in ent.HasProperties]


def _confere(m, tp, i=1):
    ls, kv = _ls(m, tp), [("k", "v")]
    assert _valores(ls) == [("PConj", kv)], "o conjunto perdeu as propriedades"
    assert [_valores(x) for x in ls.MaterialLayers] == [[("PCam", kv)] if j == i else [] for j in range(len(ls.MaterialLayers))]


def _nada_solto(m):
    usados = {r.RelatingMaterial for r in m.f.by_type("IfcRelAssociatesMaterial")}
    usados |= {u.ForLayerSet for u in usados if u.is_a("IfcMaterialLayerSetUsage")}
    conjuntos = m.f.by_type("IfcMaterialLayerSet")
    assert set(conjuntos) <= usados, "conjunto velho solto"
    em_uso = {ly for ls in conjuntos for ly in ls.MaterialLayers}
    assert set(m.f.by_type("IfcMaterialLayer")) <= em_uso, "camada velha solta"


OPS = {  # camadas novas, origem, posicao da camada B
    "espessura": ([("A", 0.04, "acabamento"), *TRES[1:]], [0, 1, 2], 1),
    "propria": ([TRES[0], ("B", 0.19, "estrutura"), TRES[2]], [0, 1, 2], 1),
    "funcao": ([("A", 0.02, "estrutura"), *TRES[1:]], [0, 1, 2], 1),
    "material": ([("Z", 0.02, "acabamento"), *TRES[1:]], [0, 1, 2], 1),
    "tirar": (TRES[1:], [1, 2], 0),
    "nova": ([("N", 0.01, "acabamento"), *TRES], [None, 0, 1, 2], 2),
}


@pytest.mark.parametrize("op", OPS)
@pytest.mark.parametrize("esq,un", IFC4)
def test_editar_leva_propriedades_e_nao_deixa_resto(novo, esq, un, op):
    m = abrir(novo, esq, un)
    tp = _tipo(m, TRES, _com_props)
    _confere(m, tp)
    antes = m.foto()
    camadas, origem, i = OPS[op]
    paredes.editar_tipo_camadas(m.s, m.h, tp, camadas=camadas, origem=origem)
    _confere(m, tp, i)
    _nada_solto(m)
    assert sorted(p.Name for p in m.f.by_type("IfcMaterialProperties")) == ["PCam", "PConj"], "propriedade velha solta"
    ida_e_volta(m, antes, m.foto())


@pytest.mark.parametrize("op", [None, *OPS])
@pytest.mark.parametrize("esq,un", IFC4)
def test_salvar_como_novo_copia_propriedades(novo, esq, un, op):
    m = abrir(novo, esq, un)
    tp = _tipo(m, TRES, _com_props)
    antes = m.foto()
    camadas, origem, i = OPS[op] if op else (None, None, 1)
    cp = paredes.salvar_tipo_como(m.s, m.h, tp, "Copia", camadas, origem)
    _confere(m, cp, i)
    _confere(m, tp)  # o original continua com as dele
    _nada_solto(m)
    ida_e_volta(m, antes, m.foto())


@pytest.mark.parametrize("espessura,material", [(0.2, "B"), (0.15, "Z")])
@pytest.mark.parametrize("esq,un", IFC4)
def test_editar_tipo_de_1_camada_leva_propriedades(novo, esq, un, espessura, material):
    m = abrir(novo, esq, un)

    def fora(f, ls):
        _props(f, ls.MaterialLayers[0], "PCam")
        _props(f, ls, "PConj")

    tp = _tipo(m, [("B", 0.15, "estrutura")], fora)
    antes = m.foto()
    paredes.editar_tipo(m.s, m.h, tp, "Rico", espessura, material)
    _confere(m, tp, 0)
    _nada_solto(m)
    assert sorted(p.Name for p in m.f.by_type("IfcMaterialProperties")) == ["PCam", "PConj"]
    ida_e_volta(m, antes, m.foto())


# ---- 3. "+ Camada" em tipo de 1 camada

@pytest.mark.parametrize("funcao", ["acabamento", "estrutura"])
@pytest.mark.parametrize("copia", [False, True])
@pytest.mark.parametrize("esq,un", ESQ)
def test_mais_camada_mantem_a_funcao_da_unica(novo, esq, un, copia, funcao):
    m = abrir(novo, esq, un)
    tp = _tipo(m, [("Gesso", 0.05, funcao)])
    w = _janela(m, tp)
    w.btn_add.click()
    assert [c[2] for c in w.camadas_tela()] == [funcao, "acabamento"]
    w._linhas[1][1].setCurrentText("Reboco")
    tp2 = _salvar(w, copia)
    assert [(c[0], c[2]) for c in paredes.camadas_do_tipo(m.f, tp2)] == [("Reboco", "acabamento"), ("Gesso", funcao)]


# ---- 4. propriedade so na camada, ou so no conjunto: vai junto, sem sobra e sem dobro

@pytest.mark.parametrize("copia", [False, True])
@pytest.mark.parametrize("op", OPS)
@pytest.mark.parametrize("onde", ["PCam", "PConj"])
@pytest.mark.parametrize("esq,un", IFC4)
def test_propriedade_num_lugar_so(novo, esq, un, onde, op, copia):
    m = abrir(novo, esq, un)
    tp = _tipo(m, TRES, lambda f, ls: _props(f, ls.MaterialLayers[1] if onde == "PCam" else ls, onde))
    antes = m.foto()
    camadas, origem, i = OPS[op]
    if copia:
        alvos = [(tp, 1), (paredes.salvar_tipo_como(m.s, m.h, tp, "Copia", camadas, origem), i)]
    else:
        paredes.editar_tipo_camadas(m.s, m.h, tp, camadas=camadas, origem=origem)
        alvos = [(tp, i)]
    esperado = [(onde, [("k", "v")])]
    for t, j in alvos:
        ls = _ls(m, t)
        assert _valores(ls) == (esperado if onde == "PConj" else [])
        assert [_valores(x) for x in ls.MaterialLayers] == [esperado if onde == "PCam" and n == j else []
                                                           for n in range(len(ls.MaterialLayers))]
    _nada_solto(m)
    assert [p.Name for p in m.f.by_type("IfcMaterialProperties")] == [onde] * len(alvos), "propriedade em dobro"
    ida_e_volta(m, antes, m.foto())
