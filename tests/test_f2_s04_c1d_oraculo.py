# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C1d (Opus): achados da 3ª revisão do motor de parede. Toda recusa = ParedeInvalida (nunca IndexError/
StopIteration/AttributeError/RuntimeError/HistoricoQuebrado), arquivo intacto, sem passo de Desfazer, histórico não quebrado.
(1) nome e material (criar_tipo e `fabrica`): só caracteres imprimíveis (`str.isprintable`): recusa surrogate solto, \\x7f,
U+2028; acentos e 255 caracteres seguem aceitos. (2) `ler` confere a forma que o C1 grava (contida, tipo, usage AXIS2/
POSITIVE, Axis e Body); fora disso ParedeInvalida, sem mudar o arquivo (C3: sem usage, sem tipo e StandardCase leem; ver
LE). (3) nível com posição singular, inclinado (z local != z do mundo) ou sem ObjectPlacement: recusa ANTES da transação.
(4) Depth gravado nunca <= 0 (METRE, altura 1e-7).
(5) `geo` que não é Geo: recusa. (6) topo_preso=True: recusa citando o C4 (nenhum oráculo c1/c1b/c1c usa topo_preso=True)."""
import ifcopenshell.api.root
import ifcopenshell.guid
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, criar, geo
from test_f2_s04_c1b_oraculo import _intacto
from openbim_app import vistas_ifc as V

FAB = ("Parede 15 cm", "Alvenaria")
RUINS = {"surrog_d800": "A\ud800B", "surrog_dfff": "Al\udfffv", "del_7f": "A\x7fB", "u2028": "A B"}


def _recusa(m, fn, antes_da_transacao=False, monkeypatch=None):
    antes = m.foto()
    if antes_da_transacao:
        monkeypatch.setattr(m.h, "transacao", lambda *a, **k: pytest.fail("recusa deve vir antes da transação"))
    with pytest.raises(_pa().ParedeInvalida) as e:
        fn()
    _intacto(m, antes)
    return e.value


@pytest.mark.parametrize("onde", ["tipo_nome", "tipo_material", "fab_nome", "fab_material"])
@pytest.mark.parametrize("ruim", list(RUINS))
def test_texto_nao_imprimivel(novo, onde, ruim):
    P, m, r = _pa(), novo(casa(), 1000), RUINS[ruim]
    fn = {"tipo_nome": lambda: P.criar_tipo(m.s, m.h, r, 0.1, "Alvenaria"),
          "tipo_material": lambda: P.criar_tipo(m.s, m.h, "Tipo A", 0.1, r),
          "fab_nome": lambda: P.criar(m.s, m.h, geo(m), fabrica=(r, "Alvenaria")),
          "fab_material": lambda: P.criar(m.s, m.h, geo(m), fabrica=("Parede", r))}[onde]
    _recusa(m, fn)


def test_texto_aceito(novo):  # controle: acentos e 255 caracteres seguem aceitos
    P, m = _pa(), novo(casa(), 1000)
    assert m.f.by_guid(P.criar_tipo(m.s, m.h, "Tijolo cerâmico ç", 0.1, "y" * 255)).Name == "Tijolo cerâmico ç"
    assert criar(m, fabrica=("Á" * 255, "Cerâmica")).Name == "Á" * 255 and not m.h._quebrado


def _fora(f, cls, contida):
    w = f.create_entity(cls, GlobalId=ifcopenshell.guid.new(), **V._kw(f))
    if contida:
        f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatedElements=[w],
                        RelatingStructure=nivel(f, "Térreo"))
    return w


def _sem_tipo(f, w):
    rt = next(r for r in f.by_type("IfcRelDefinesByType") if w in r.RelatedObjects)
    rt.RelatedObjects = [o for o in rt.RelatedObjects if o != w]


def _sem_rep(i):
    return lambda f, w: setattr(w.Representation, "Representations",
                                [r for r in w.Representation.Representations if r.RepresentationIdentifier != i])


ESTRAGOS = {"sem_usage": lambda f, w: [f.remove(r) for r in list(w.HasAssociations)], "sem_tipo": _sem_tipo,
            "rep_none": lambda f, w: setattr(w, "Representation", None),
            "sem_axis": _sem_rep("Axis"), "sem_body": _sem_rep("Body"),
            "standardcase_nossa": lambda f, w: ifcopenshell.api.root.reassign_class(f, w, "IfcWallStandardCase"),
            "negative": lambda f, w: setattr(next(r.RelatingMaterial for r in w.HasAssociations), "DirectionSense", "NEGATIVE")}
# Arbitragem Opus (revisão C3, 13/12): a spec §3.2 vence o C1d nestes 3. sem_usage = R16 (sem material na parede, camada do
# tipo = perfil); sem_tipo = §3.1 Geo.tipo "ou None" (c3b sem_tipo); standardcase_nossa = §2.1 "ler os dois como iguais"
# (R2). `ler` LÊ (tipo None só no sem_tipo), sem mudar o arquivo. "negative" sem mudar o offset é incoerente: segue recusa.
LE = {"sem_usage": True, "sem_tipo": False, "standardcase_nossa": True}  # caso: tem tipo


@pytest.mark.parametrize("caso", ["wall_solta", "wall_contida_sem_rep", "standardcase", *ESTRAGOS])
def test_ler_recusa(novo, caso):
    P, f = _pa(), casa()
    fora = {"wall_solta": ("IfcWall", False), "wall_contida_sem_rep": ("IfcWall", True), "standardcase": ("IfcWallStandardCase", True)}
    g = _fora(f, *fora[caso]).GlobalId if caso in fora else None
    m = novo(f, 1000)
    boa = criar(m, linha="direita")
    assert P.ler(m.f, boa.GlobalId).linha == "direita"  # controle: a nossa, intacta, lê
    if g is None:
        w = criar(m, linha="direita")
        g = w.GlobalId
        with m.s.escrever(espera=0.2) as esc, m.h.transacao(esc, rotulo="estragar"):
            ESTRAGOS[caso](m.f, w)
        assert m.f.by_guid(g).is_a() == ("IfcWallStandardCase" if caso == "standardcase_nossa" else "IfcWall")
    antes, passos = m.foto(), len(m.h._lh)
    if caso in LE:
        b, x = P.ler(m.f, boa.GlobalId), P.ler(m.f, g)
        assert x == b._replace(tipo=b.tipo if LE[caso] else None), (x, b)  # mesma forma da `boa` (mesmos dados de criar)
    else:
        with pytest.raises(P.ParedeInvalida):
            P.ler(m.f, g)
    assert R.diferencas(antes, m.foto()) == [] and len(m.h._lh) == passos and not m.h._quebrado


def _a2p(f, z, x):
    return f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)), f.createIfcDirection(z), f.createIfcDirection(x))


NIVEIS = {"singular": lambda f, n: setattr(n.ObjectPlacement, "RelativePlacement", _a2p(f, (0.0, 0.0, 1.0), (0.0, 0.0, 1.0))),
          "inclinado": lambda f, n: setattr(n.ObjectPlacement, "RelativePlacement", _a2p(f, (0.0, 1.0, 0.0), (1.0, 0.0, 0.0))),
          "sem_posicao": lambda f, n: setattr(n, "ObjectPlacement", None)}


@pytest.mark.parametrize("caso", list(NIVEIS))
def test_nivel_estranho(novo, monkeypatch, caso):
    f = casa()
    NIVEIS[caso](f, nivel(f, "Térreo"))
    m = novo(f, 1000)
    _recusa(m, lambda: _pa().criar(m.s, m.h, geo(m), fabrica=FAB), True, monkeypatch)


@pytest.mark.parametrize("altura", [1e-7, 1e-10])
def test_altura_minuscula_metre(novo, altura):
    m = novo(casa("IFC4", "METRE"), 1)
    _recusa(m, lambda: _pa().criar(m.s, m.h, geo(m, altura=altura), fabrica=FAB))


def test_altura_1cm_metre_aceita(novo):  # controle
    P, m = _pa(), novo(casa("IFC4", "METRE"), 1)
    w = criar(m, altura=0.01)
    assert all(e.Depth > 0 for e in m.f.by_type("IfcExtrudedAreaSolid")) and P.ler(m.f, w.GlobalId).altura == pytest.approx(0.01)


@pytest.mark.parametrize("g", [None, ("a",), {"nivel": 1}, object()], ids=["none", "tupla_curta", "dict", "objeto"])
def test_geo_invalido(novo, monkeypatch, g):
    m = novo(casa(), 1000)
    _recusa(m, lambda: _pa().criar(m.s, m.h, g, fabrica=FAB), True, monkeypatch)


def test_topo_preso_e_do_c4(novo):
    m = novo(casa(), 1000)
    e = _recusa(m, lambda: _pa().criar(m.s, m.h, geo(m), True, fabrica=FAB))
    assert "C4" in str(e)
