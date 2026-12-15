# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C3 parte c (recusas, peça travada, `$` em ~30 atributos, rede no limite de confiança).
API e escolhas: docstring de test_f2_s06_c3a_oraculo.py. Aqui:
  Recusa = `EstruturaInvalida` (nunca outra exceção, nunca HistoricoQuebrado), ANTES de abrir `historico.transacao`, arquivo
      intacto (foto), nenhum passo novo, `h._quebrado` falso; o histórico segue usável. Entradas recusadas: número não finito,
      overflow (1e308, 10**400), bool como número, texto; altura <= 0, > 100 ou Depth 0 na unidade (1e-7 m em METRE);
      |base|, |deslocamento| > 1000; |rotacao| > 1e6; estrutural/topo_preso não bool; topo_preso=True (C6); guid None, int,
      inexistente ou de outra classe; tipo não texto, inexistente, de outra classe ou sem seção legível; nivel não texto,
      inexistente, que não é IfcBuildingStorey, sem posição, singular ou inclinado.
  Peça travada (reconhecer_editavel_* = "travada"): EstruturaInvalida com o motivo na mensagem; nada muda.
  `$` (None) em atributo da peça, do tipo de destino, do nível de destino ou do Pset: ou EstruturaInvalida com tudo intacto,
      ou passo normal depois do qual a peça é editável e ler_* bate com a caixa de create_shape. Nunca outra exceção.
  Rede: exceção inesperada (RuntimeError, KeyError, ZeroDivisionError, RecursionError) dentro do motor, inclusive dentro da
      transação (remove_deep2, 1º `entidade.Attr = x`) -> EstruturaInvalida, arquivo intacto, histórico não quebrado."""
import math

import ifcopenshell
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _sem_edit_placement  # noqa: F401
from test_f2_s06_c2a3_oraculo import _com_limite
from test_f2_s06_c2a_oraculo import _r4_r7, montar, raiz, rep
from test_f2_s06_c3a_oraculo import ESQ2, abrir, caixa, corpo, ida_e_volta, intacto, passo, pilar, tipo_de
from test_f2_s06_c3b_oraculo import viga

NAN, INF = float("nan"), float("inf")
FORA = "nao-existe-0000000000x"
# `peca.Attr = x` passa aqui (create_entity não: entidade criada pela metade fica fora do descarte do ifcopenshell)
_MIX = next(c for c in ifcopenshell.entity_instance.__mro__ if "__setattr__" in c.__dict__ and c is not object)


class _Bomba(BaseException):
    """BaseException: não é engolida pelo `except Exception` do motor."""


def recusa(m, fn, gid, **kw):
    antes, n = m.foto(), len(m.h._lh)
    with pytest.raises(_es().EstruturaInvalida) as exc:
        _com_limite(lambda: fn(m.s, m.h, gid, **kw), 5.0)
    intacto(m, antes, n)
    return str(exc.value)


def cenario(m):
    f, E = m.f, _es()
    gp, gv = pilar(m), viga(m)
    d = lambda *v: f.createIfcDirection(v)  # noqa: E731
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        pl = lambda z, x: f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., 0.)), z, x))  # noqa: E731
        fichas = {"@pilar": gp, "@viga": gv, "@nivel": nivel(f, "Térreo").GlobalId, "@edificio": f.by_type("IfcBuilding")[0].GlobalId,
                  "@tipo_pilar": tipo_de(f, f.by_guid(gp)).GlobalId, "@tipo_viga": tipo_de(f, f.by_guid(gv)).GlobalId,
                  "@pilar_sem_secao": raiz(f, "IfcColumnType", Name="Sem seção", PredefinedType="NOTDEFINED").GlobalId,
                  "@viga_sem_secao": raiz(f, "IfcBeamType", Name="Sem seção", PredefinedType="NOTDEFINED").GlobalId,
                  "@torto": raiz(f, "IfcBuildingStorey", Name="Torto", ObjectPlacement=pl(d(0., math.sin(.2), math.cos(.2)), d(1., 0., 0.))).GlobalId,
                  "@singular": raiz(f, "IfcBuildingStorey", Name="Singular", ObjectPlacement=pl(d(1., 0., 0.), d(1., 0., 0.))).GlobalId,
                  "@sem_pl": raiz(f, "IfcBuildingStorey", Name="Sem posição").GlobalId}
    return E, gp, gv, fichas


PILAR = [*[("altura", v) for v in (NAN, INF, -INF, 1e308, 10**400, True, "3", 0.0, -1.0, 100.0001)],
         *[("base", v) for v in (NAN, INF, 1000.5, -1000.5, 1e308, True, "0")],
         *[("rotacao", v) for v in (NAN, INF, 1e6 + 1, -1e6 - 1, 1e308, 10**400, False, "0")],
         *[("estrutural", v) for v in (1, 0, "sim")], *[("topo_preso", v) for v in (True, 1, "x")],
         *[("tipo", v) for v in (123, FORA, "@tipo_viga", "@pilar_sem_secao", "@nivel", "@pilar")]]
VIGA = [*[("deslocamento", v) for v in (NAN, INF, -INF, 1000.5, -1000.5, 1e308, 10**400, True, "0")],
        *[("nivel", v) for v in (42, FORA, "@edificio", "@pilar", "@torto", "@singular", "@sem_pl")],
        *[("tipo", v) for v in (7, FORA, "@tipo_pilar", "@viga_sem_secao", "@viga")]]


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_recusa_antes_da_transacao(novo, esquema, unidade):
    m = abrir(novo, esquema, unidade)
    E, gp, gv, fx = cenario(m)
    tx = lambda v: fx.get(v, v) if isinstance(v, str) else v  # noqa: E731
    casos = [(E.mudar_pilar, gp, {c: tx(v)}) for c, v in PILAR] + [(E.mudar_viga, gv, {c: tx(v)}) for c, v in VIGA]
    casos += [(E.mudar_pilar, gp, dict(topo_preso=True, altura=3.0)), (E.mudar_viga, gv, dict(deslocamento=NAN, tipo=fx["@tipo_viga"]))]
    casos += [(E.mudar_pilar, g, dict(altura=3.0)) for g in (None, 42, FORA, gv, fx["@nivel"])]
    casos += [(E.mudar_viga, g, dict(deslocamento=-0.2)) for g in (None, 42, FORA, gp, fx["@edificio"])]
    if unidade == "METRE":
        casos.append((E.mudar_pilar, gp, dict(altura=1e-7)))

    def bomba(*a, **kw):
        raise _Bomba("transação aberta antes de validar")
    m.h.transacao = bomba
    try:
        for fn, gid, kw in casos:
            try:
                recusa(m, fn, gid, **kw)
            except _Bomba:
                pytest.fail(f"validou dentro da transação: {fn.__name__} {gid!r} {kw!r}")
            except BaseException as e:
                raise AssertionError(f"{fn.__name__} {gid!r} {kw!r}: {e!r}") from e
    finally:
        del m.h.transacao
    passo(m, E.mudar_pilar, gp, "Editar pilar", altura=3.0)
    passo(m, E.mudar_viga, gv, "Editar viga", deslocamento=-0.2)


TRAVADAS = ["R4_partes", "R5_abertura", "R6_mapeado", "R7_Clipping", "R8_ret_hollow", "R9_obliqua_2e-3", "R10_incl_02rad"]


@pytest.mark.parametrize("caso", TRAVADAS + ["viga_partes", "viga_abertura", "viga_mapeado"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_peca_travada_recusa(novo, esquema, unidade, caso):
    E = _es()
    if caso.startswith("viga"):
        m, motivo = abrir(novo, esquema, unidade), caso[5:]
        alvo = m.f.by_guid(viga(m))
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
            _r4_r7(m, alvo, m.k, motivo)
        motivo = {"partes": "partes", "abertura": "abertura", "mapeado": "mapeado"}[motivo]
        pedidos = [(E.mudar_viga, dict(deslocamento=-0.2)), (E.mudar_viga, dict(nivel=nivel(m.f, "Térreo").GlobalId))]
    else:
        m, alvo, motivo = montar(novo, caso, esquema, unidade)
        pedidos = [(E.mudar_pilar, dict(altura=3.1)), (E.mudar_pilar, dict(estrutural=False)), (E.mudar_pilar, dict(rotacao=1.0))]
    msgs = [recusa(m, fn, alvo.GlobalId, **kw) for fn, kw in pedidos]  # mudar antes de reconhecer: vermelho uniforme no main
    rec = (E.reconhecer_editavel_viga if caso.startswith("viga") else E.reconhecer_editavel_pilar)(m.f, alvo.GlobalId)
    assert rec == ("travada", motivo), rec
    assert all(motivo in s for s in msgs), msgs


def _alvos(f, peca, tp_dest, ter):
    ex, rp = corpo(peca), peca.ObjectPlacement.RelativePlacement
    r_tp = next(r for r in f.by_type("IfcRelDefinesByType") if peca in r.RelatedObjects)
    r_ps = next(r for r in peca.IsDefinedBy if r.is_a("IfcRelDefinesByProperties"))
    ps = r_ps.RelatingPropertyDefinition
    r_mt = next(r for r in tp_dest.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
    if f.schema == "IFC4":
        mp = r_mt.RelatingMaterial.MaterialProfiles[0]
        sec, mps, mat = (mp.Profile, "XDim"), (r_mt.RelatingMaterial, "MaterialProfiles"), (mp, "Material")
    else:
        sec_ps = tp_dest.HasPropertySets[0]
        sec, mps, mat = (sec_ps.HasProperties[1], "NominalValue"), (sec_ps, "HasProperties"), (tp_dest, "HasPropertySets")
    trp = ter.ObjectPlacement.RelativePlacement
    return {"Representation": (peca, "Representation"), "Representations": (peca.Representation, "Representations"),
            "Items": (rep(peca, "Body"), "Items"), "Position": (ex, "Position"), "ObjectPlacement": (peca, "ObjectPlacement"),
            "PlacementRelTo": (peca.ObjectPlacement, "PlacementRelTo"), "Axis": (rp, "Axis"), "RefDirection": (rp, "RefDirection"),
            "Location": (rp, "Location"), "ExtrudedDirection": (ex, "ExtrudedDirection"), "Depth": (ex, "Depth"),
            "SweptArea": (ex, "SweptArea"), "XDim": (ex.SweptArea, "XDim"), "YDim": (ex.SweptArea, "YDim"),
            "RelatingType": (r_tp, "RelatingType"), "RelatingStructure": (peca.ContainedInStructure[0], "RelatingStructure"),
            "Name": (peca, "Name"), "tipo_RelatingMaterial": (r_mt, "RelatingMaterial"), "tipo_secao": sec, "tipo_perfis": mps,
            "tipo_material": mat, "pset_HasProperties": (ps, "HasProperties"), "pset_NominalValue": (ps.HasProperties[0], "NominalValue"),
            "pset_RelatingPropertyDefinition": (r_ps, "RelatingPropertyDefinition"), "nivel_ObjectPlacement": (ter, "ObjectPlacement"),
            "nivel_Location": (trp, "Location"), "nivel_Axis": (trp, "Axis"), "nivel_RefDirection": (trp, "RefDirection"),
            "nivel_PlacementRelTo": (ter.ObjectPlacement, "PlacementRelTo")}


NOMES = ["Representation", "Representations", "Items", "Position", "ObjectPlacement", "PlacementRelTo", "Axis", "RefDirection",
         "Location", "ExtrudedDirection", "Depth", "SweptArea", "XDim", "YDim", "RelatingType", "RelatingStructure", "Name",
         "tipo_RelatingMaterial", "tipo_secao", "tipo_perfis", "tipo_material", "pset_HasProperties", "pset_NominalValue",
         "pset_RelatingPropertyDefinition", "nivel_ObjectPlacement", "nivel_Location", "nivel_Axis", "nivel_RefDirection",
         "nivel_PlacementRelTo"]


@pytest.mark.parametrize("alvo", ["pilar", "viga"])
@pytest.mark.parametrize("nome", NOMES)
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_cifrao_nunca_excecao_crua(novo, esquema, unidade, nome, alvo):
    from openbim_app import transacao as T
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = pilar(m) if alvo == "pilar" else viga(m)
    peca, ter = m.f.by_guid(gid), nivel(m.f, "Térreo")
    tp = m.f.by_guid(E.criar_tipo_pilar(m.s, m.h, "P 30x50", "retangular", "Aço", largura=0.30, profundidade=0.50) if alvo == "pilar"
                     else E.criar_tipo_viga(m.s, m.h, "V 30x60", 0.30, 0.60, "Aço"))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        ent, attr = _alvos(m.f, peca, tp, ter)[nome]
        setattr(ent, attr, None)
    fn, kw = (E.mudar_pilar, dict(tipo=tp.GlobalId, altura=3.1, estrutural=False, rotacao=1.0)) if alvo == "pilar" else (
        E.mudar_viga, dict(tipo=tp.GlobalId, nivel=ter.GlobalId, deslocamento=-0.2))
    antes, n = m.foto(), len(m.h._lh)
    try:
        r = _com_limite(lambda: fn(m.s, m.h, gid, **kw), 5.0)
    except E.EstruturaInvalida:
        intacto(m, antes, n)
        return
    assert isinstance(r, T.Resumo) and len(m.h._lh) == n + 1 and not m.h._quebrado, r
    rec = (E.reconhecer_editavel_pilar if alvo == "pilar" else E.reconhecer_editavel_viga)(m.f, gid)
    assert rec == ("editavel", None), f"aceitou e deixou a peça {rec}"
    caixa(m, peca, (E.ler_pilar if alvo == "pilar" else E.ler_viga)(m.f, gid))
    ida_e_volta(m, antes, m.foto())


@pytest.mark.parametrize("exc", [RuntimeError("x"), KeyError("k"), ZeroDivisionError("z"), RecursionError("r")], ids=lambda e: type(e).__name__)
@pytest.mark.parametrize("onde", ["remove_deep2", "escrita_1x", "get_local_placement"])
@pytest.mark.parametrize("alvo", ["pilar", "viga"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_rede_excecao_inesperada(novo, esquema, unidade, alvo, onde, exc):
    from openbim_app import transacao as T
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = pilar(m) if alvo == "pilar" else viga(m)
    fn, kw = (E.mudar_pilar, dict(altura=3.1, estrutural=False)) if alvo == "pilar" else (E.mudar_viga, dict(deslocamento=-0.2, nivel=nivel(m.f, "Térreo").GlobalId))
    dono, nome = {"remove_deep2": (UE, "remove_deep2"), "get_local_placement": (U, "get_local_placement"),
                  "escrita_1x": (_MIX, "__setattr__")}[onde]
    orig, vez = getattr(dono, nome), []

    def explode(*a, **k):
        if onde == "escrita_1x" and vez:
            return orig(*a, **k)
        vez.append(1)
        raise exc
    antes, n = m.foto(), len(m.h._lh)
    setattr(dono, nome, explode)
    try:
        r = _com_limite(lambda: fn(m.s, m.h, gid, **kw), 5.0)
    except E.EstruturaInvalida:
        r = None
    except BaseException as e:
        setattr(dono, nome, orig)
        pytest.fail(f"exceção crua escapou: {e!r}")
    finally:
        setattr(dono, nome, orig)
    if r is None:
        intacto(m, antes, n)
    else:
        assert isinstance(r, T.Resumo) and not vez, "a injeção disparou e mesmo assim gravou"
    passo(m, fn, gid, f"Editar {alvo}", **({"altura": 3.3} if alvo == "pilar" else {"deslocamento": -0.4}))
