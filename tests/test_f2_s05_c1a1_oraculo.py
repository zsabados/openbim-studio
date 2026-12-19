# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S05-C1a1 (Opus; só o Opus edita): tipos de piso (criar_tipo e listar_tipos).
API fixada de `app/openbim_app/pisos.py` (metros; conversão para a unidade do arquivo lá dentro):
  PisoInvalido(ValueError).
  Camada = namedtuple("Camada", "material espessura funcao")  # m; "estrutura"|"acabamento"; baixo->cima.
  TipoPiso = namedtuple("TipoPiso", "guid nome camadas editavel")  # camadas: tupla de Camada em m.
  listar_tipos(arquivo) -> list[TipoPiso]  todos os IfcSlabType, ordenada por nome (sem IfcWallType).
  criar_tipo(sessao, historico, nome, camadas) -> GlobalId  transação "Criar tipo de piso" (1 passo;
      Desfazer/Refazer voltam tudo, material inclusive). `camadas`: sequência de Camada ou tuplas de 3.
      Nome sem espaços nas pontas, 1..255, único entre IfcSlabType; 1..10 camadas; espessura 0,001..2,00 m;
      total 0,01..3,00 m; material 1..255; função só "estrutura"|"acabamento"; tudo validado antes da
      transação (recusa: PisoInvalido, arquivo intacto, sem passo). Não finito/bool/None recusa.
Gravação: IfcSlabType PredefinedType=NOTDEFINED sem RepresentationMaps; IfcRelAssociatesMaterial ->
  IfcMaterialLayerSet(LayerSetName=nome) baixo->cima, LayerThickness=esp*k; IfcMaterial reusado por nome.
  IFC4: IfcMaterialLayer.Category="LoadBearing"|"Finish" e Name=material.
  IFC2X3: IfcPropertySet "OBIM_Camadas" em tipo.HasPropertySets com IfcPropertySingleValue "Funcoes"
      = IfcLabel "estrutura;acabamento;..." na ordem do IFC.
  editavel=False (sem exceção) para tipo de fora inválido; listar_tipos não altera o arquivo."""
import math
import sys

import ifcopenshell.guid
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, mover, novo  # noqa: F401  (novo = fixture)

ESQ = [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE"), ("IFC2X3", "METRE")]
CAT = {"estrutura": "LoadBearing", "acabamento": "Finish"}
LAJE = ("Concreto", 0.10, "estrutura")
PISO = [LAJE, ("Argamassa", 0.03, "acabamento"), ("Ceramica", 0.01, "acabamento")]


def _pi():
    import openbim_app.pisos as P  # hoje: ModuleNotFoundError em cada caso
    return P


@pytest.fixture(autouse=True)
def _sem_edit_placement(monkeypatch):
    R.exigir()
    import ifcopenshell.api.geometry as G
    orig = G.edit_object_placement

    def vigia(*a, **kw):
        q = sys._getframe(1)
        while q:
            assert q.f_globals.get("__name__") != "openbim_app.pisos", "pisos não usa edit_object_placement"
            q = q.f_back
        return orig(*a, **kw)
    monkeypatch.setattr(G, "edit_object_placement", vigia)
    monkeypatch.setattr(sys.modules["ifcopenshell.api.geometry.edit_object_placement"], "edit_object_placement", vigia)


def _camadas_ifc(tp):
    rels = [r for r in (tp.HasAssociations or ()) if r.is_a("IfcRelAssociatesMaterial")]
    assert len(rels) == 1 and rels[0].RelatingMaterial.is_a("IfcMaterialLayerSet")
    return rels[0].RelatingMaterial


def _ps_funcoes(tp):
    return [ps for ps in (tp.HasPropertySets or ()) if ps.Name == "OBIM_Camadas"]


def _confere_tipo(f, esquema, k, guid, nome, esperada):
    tp = f.by_guid(guid)
    assert tp.is_a("IfcSlabType") and tp.Name == nome
    assert tp.PredefinedType == "NOTDEFINED" and not tp.RepresentationMaps  # mata: tipo errado / mapeado
    ls = _camadas_ifc(tp)
    assert ls.LayerSetName == nome and len(ls.MaterialLayers) == len(esperada)  # mata: LayerSetName / ordem
    for ly, (mat, esp, fn) in zip(ls.MaterialLayers, esperada):
        assert ly.Material.Name == mat
        assert ly.LayerThickness == pytest.approx(esp * k, abs=1e-9 * k)  # mata: sem conversão m<->unid
        if esquema == "IFC4":
            assert ly.Category == CAT[fn] and ly.Name == mat  # mata: função/Name IFC4 trocados
    if esquema == "IFC2X3":
        [ps] = _ps_funcoes(tp)
        [prop] = ps.HasProperties
        assert prop.Name == "Funcoes" and prop.NominalValue.is_a("IfcLabel")
        assert prop.NominalValue.wrappedValue == ";".join(fn for _, _, fn in esperada)  # mata: 2X3 ordem/sep


def _confere_lido(item, guid, nome, esperada):
    assert (item.guid, item.nome, item.editavel) == (guid, nome, True)
    assert isinstance(item.camadas, tuple) and len(item.camadas) == len(esperada)
    for c, (mat, esp, fn) in zip(item.camadas, esperada):
        assert (c.material, c.funcao) == (mat, fn)
        assert c.espessura == pytest.approx(esp, abs=1e-6)  # mata: leitura sem dividir por k


def _cria_externo(f, nome, *, assoc="layer_set", camadas=(), funcoes=None):
    from openbim_app import vistas_ifc as V
    tp = f.create_entity("IfcSlabType", GlobalId=ifcopenshell.guid.new(), **V._kw(f), Name=nome, PredefinedType="NOTDEFINED")
    if assoc == "nenhum":
        return tp
    if assoc == "simples":
        rel_mat = f.create_entity("IfcMaterial", Name="Concreto")
    else:
        lys = []
        for mat, esp, fn in camadas:
            m = None if mat is None else f.create_entity("IfcMaterial", Name=mat)
            kw = {"Material": m, "LayerThickness": 1.0 if esp is None else esp}
            if f.schema == "IFC4" and fn is not None:
                kw.update(Name=mat or "", Category=CAT[fn])
            ly = f.create_entity("IfcMaterialLayer", **kw)
            if esp is None:
                ly.LayerThickness = None
            lys.append(ly)
        rel_mat = f.create_entity("IfcMaterialLayerSet", MaterialLayers=lys, LayerSetName=nome)
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), **V._kw(f),
                    RelatedObjects=[tp], RelatingMaterial=rel_mat)
    if funcoes is not None:
        p = f.create_entity("IfcPropertySingleValue", Name="Funcoes", NominalValue=f.create_entity("IfcLabel", funcoes))
        ps = f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), **V._kw(f), Name="OBIM_Camadas", HasProperties=[p])
        tp.HasPropertySets = tuple(tp.HasPropertySets or ()) + (ps,)
    return tp


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_matriz_criar_ler_reuso_desfazer(novo, esquema, unidade):
    P, k = _pi(), 1000 if unidade == "MILLIMETRE" else 1
    m = novo(casa(esquema, unidade), k)
    f = m.f
    concretos = [x.Name for x in f.by_type("IfcMaterial")].count("Concreto")  # 2X3: casa() nasce sem materiais
    assert concretos == (1 if esquema == "IFC4" else 0)
    antes = m.foto()
    g1 = P.criar_tipo(m.s, m.h, "Laje 10 cm", [P.Camada(*LAJE)])
    assert m.h.rotulo_desfazer == "Criar tipo de piso"
    depois1 = m.foto()
    _confere_tipo(f, esquema, k, g1, "Laje 10 cm", [LAJE])
    assert mover(m, True) is not None and not m.h.pode_desfazer  # mata: criar em >1 passo
    assert R.diferencas(antes, m.foto()) == []  # mata: desfazer não remove material/tipo/rel
    assert mover(m, False) is not None and R.diferencas(depois1, m.foto()) == []
    g2 = P.criar_tipo(m.s, m.h, "Piso ceramico", [P.Camada(*c) for c in PISO])
    depois2 = m.foto()
    _confere_tipo(f, esquema, k, g2, "Piso ceramico", PISO)
    nomes_mat = [x.Name for x in f.by_type("IfcMaterial")]
    assert nomes_mat.count("Concreto") == 1  # mata: duplicação de material (existente ou criado no 1º tipo)
    assert nomes_mat.count("Argamassa") == 1 and nomes_mat.count("Ceramica") == 1
    g3 = P.criar_tipo(m.s, m.h, "Piso extra", PISO[1:])  # tuplas puras + reuso de Argamassa/Ceramica
    assert [x.Name for x in f.by_type("IfcMaterial")].count("Argamassa") == 1
    assert [x.Name for x in f.by_type("IfcMaterial")].count("Ceramica") == 1
    lidos = P.listar_tipos(f)
    assert [t.nome for t in lidos] == ["Laje 10 cm", "Piso ceramico", "Piso extra"]  # mata: sem ordenação
    _confere_lido(lidos[0], g1, "Laje 10 cm", [LAJE])
    _confere_lido(lidos[1], g2, "Piso ceramico", PISO)
    _confere_lido(lidos[2], g3, "Piso extra", PISO[1:])
    valido(f)
    # Desfazer do segundo tipo volta exatamente ao estado depois1 (remove Argamassa/Ceramica só quando sobrar)
    assert mover(m, True) is not None and mover(m, True) is not None
    assert R.diferencas(depois1, m.foto()) == []  # mata: material órfão após desfazer
    assert mover(m, False) is not None and R.diferencas(depois2, m.foto()) == []


@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")])
def test_nome_repetido_e_walltype_ignorado(novo, esquema, unidade):
    from openbim_app import vistas_ifc as V
    P, k = _pi(), 1000 if unidade == "MILLIMETRE" else 1
    f0 = casa(esquema, unidade)
    f0.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(), **V._kw(f0), Name="Parede Unica", PredefinedType="NOTDEFINED")
    m = novo(f0, k)
    g_ok = P.criar_tipo(m.s, m.h, "  Parede Unica  ", [LAJE])  # nome de IfcWallType não colide + strip
    assert m.f.by_guid(g_ok).Name == "Parede Unica"
    antes = m.foto()
    for bad in ("Parede Unica", "  Parede Unica", "Parede Unica  "):
        with pytest.raises(P.PisoInvalido):
            P.criar_tipo(m.s, m.h, bad, [LAJE])  # mata: checagem antes do strip ou sem unicidade
    assert R.diferencas(antes, m.foto()) == [] and [t.nome for t in P.listar_tipos(m.f)] == ["Parede Unica"]


def test_bordas_validacao(novo):
    P = _pi()
    m = novo(casa("IFC4", "MILLIMETRE"), 1000)
    ok_10 = [("M", 0.001, "acabamento")] * 10  # 10 camadas x 0.001 = 0.01 (mínimo exato)
    P.criar_tipo(m.s, m.h, "Min10", ok_10)
    P.criar_tipo(m.s, m.h, "Max2", [("M", 2.0, "estrutura")])
    P.criar_tipo(m.s, m.h, "Tot3", [("M", 1.5, "estrutura"), ("M", 1.5, "acabamento")])
    P.criar_tipo(m.s, m.h, "N" * 255, [LAJE])
    antes = m.foto()
    rotulo = m.h.rotulo_desfazer
    ruins = [
        ("Vazio", []),
        ("Onze", [("M", 0.01, "estrutura")] * 11),
        ("Fina", [("M", 0.0009, "estrutura"), ("M", 0.01, "estrutura")]),
        ("Grossa", [("M", 2.0001, "estrutura")]),
        ("TotBaixo", [("M", 0.005, "estrutura")]),
        ("TotAlto", [("M", 1.5, "estrutura"), ("M", 1.5001, "estrutura")]),
        ("FuncaoRuim", [("M", 0.1, "x")]),
        ("MatVazio", [("", 0.1, "estrutura")]),
        ("MatEspaco", [("   ", 0.1, "estrutura")]),
        ("MatLongo", [("x" * 256, 0.1, "estrutura")]),
        ("", [LAJE]),
        ("   ", [LAJE]),
        ("n" * 256, [LAJE]),
        ("NaN", [("M", math.nan, "estrutura")]),
        ("Inf", [("M", math.inf, "estrutura")]),
        ("DictCam", {("M", 0.1, "estrutura"): 1}),
        ("FnLista", [("M", 0.1, ["estrutura"])]),
        ("Negativa", [("M", -0.1, "estrutura")]),
        ("MatCtl", [("a\nb", 0.1, "estrutura")]),
        ("BoolT", [("M", True, "estrutura")]),
        ("BoolF", [("M", False, "estrutura")]),
        ("NoneEsp", [("M", None, "estrutura")]),
    ]
    for nome, cams in ruins:
        with pytest.raises(P.PisoInvalido, match=r".+"):
            P.criar_tipo(m.s, m.h, nome, cams)  # mata: validação ausente ou tardia
    assert R.diferencas(antes, m.foto()) == [] and m.h.rotulo_desfazer == rotulo


@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC2X3", "MILLIMETRE")])
def test_tipos_externos_editavel_e_idempotencia(novo, esquema, unidade):
    P, k = _pi(), 1000
    a = casa(esquema, unidade)
    fn_ok = "estrutura" if esquema == "IFC2X3" else None
    if True:  # tipos de fora entram no arquivo antes de abrir a sessão (edição só em transação)
        _cria_externo(a, "A_SemMat", assoc="nenhum")
        _cria_externo(a, "B_Vazio", camadas=[])
        _cria_externo(a, "C_EspNone", camadas=[("Concreto", None, "estrutura")], funcoes=fn_ok)
        _cria_externo(a, "D_EspZero", camadas=[("Concreto", 0.0, "estrutura")], funcoes=fn_ok)
        _cria_externo(a, "E_MatNone", camadas=[(None, 100.0, "estrutura")], funcoes=fn_ok)
        _cria_externo(a, "F_Simples", assoc="simples")
        _cria_externo(a, "Z_Ok", camadas=[("Concreto", 100.0, "estrutura")], funcoes=fn_ok)
        if esquema == "IFC2X3":
            _cria_externo(a, "G_SemPset", camadas=[("Concreto", 100.0, "estrutura")], funcoes=None)
            _cria_externo(a, "H_ContErr", camadas=[("Concreto", 100.0, "estrutura")], funcoes="estrutura;acabamento")
            _cria_externo(a, "I_FnRuim", camadas=[("Concreto", 100.0, "estrutura")], funcoes="invalida")
        _cria_externo(a, "J_MatVazio", camadas=[("", 100.0, "estrutura")], funcoes=fn_ok)
        _cria_externo(a, "K_Negativa", camadas=[("Concreto", -5.0, "estrutura")], funcoes=fn_ok)
    m = novo(a, k)
    f = m.f
    antes = m.foto()
    lidos = {t.nome: t for t in P.listar_tipos(f)}
    assert lidos["Z_Ok"].editavel is True
    assert lidos["Z_Ok"].camadas == (P.Camada("Concreto", pytest.approx(0.10, abs=1e-6), "estrutura"),)
    for ruim in ("A_SemMat", "B_Vazio", "C_EspNone", "D_EspZero", "E_MatNone", "F_Simples", "J_MatVazio", "K_Negativa"):
        assert lidos[ruim].editavel is False, ruim  # mata: tratar externo inválido como editável ou erro
    if esquema == "IFC2X3":
        for ruim in ("G_SemPset", "H_ContErr", "I_FnRuim"):
            assert lidos[ruim].editavel is False, ruim
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer  # mata: listar_tipos muta arquivo


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_materiais_repetidos_funcoes_distintas(novo, esquema, unidade):
    P, k = _pi(), 1000 if unidade == "MILLIMETRE" else 1
    m = novo(casa(esquema, unidade), k)
    cams = [("Concreto", 0.12, "estrutura"), ("Concreto", 0.04, "acabamento"), ("Concreto", 0.02, "estrutura")]
    g = P.criar_tipo(m.s, m.h, "Triplo Concreto", cams)
    [t] = P.listar_tipos(m.f)
    _confere_lido(t, g, "Triplo Concreto", cams)
    assert [x.Name for x in m.f.by_type("IfcMaterial")].count("Concreto") == 1
