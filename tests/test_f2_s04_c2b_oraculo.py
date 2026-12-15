# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C2b (Opus; só o Opus edita): `editar_tipo` com travadas (spec §3.5, decisões 14 e 19), `mudar` em parede
importada (§2.3 NEGATIVE, §3.1 primeira gravação relativa ao nível, R16) e espessura na borda da tolerância do C3.
Hoje falha com AttributeError (`editar_tipo`, `TipoComTravadas` e `mudar` não existem). Ajudantes: test_f2_s04_c2a_oraculo.
API fixada:
  TipoComTravadas(ParedeInvalida)  .lista = tupla dos GlobalId das paredes travadas do tipo, em ordem de GlobalId.
  editar_tipo(sessao, historico, tipo, nome, espessura, material, *, continuar_travadas=False) -> Resumo | None
      Retorno (rodada 2, revisão Opus REV2 item 3): Resumo (t.resumo) quando há passo; None quando não há.
      Um passo "Editar tipo de parede". Nome e material como criar_tipo (nome único entre os OUTROS IfcWallType; o próprio
      nome pode ficar; IfcMaterial reusado pelo nome); espessura nova em [0,01; 2,00] m. Nada mudou: sem passo, sem erro.
      Espessura igual (1e-6 m): só nome e material; paredes não são regravadas (mesma posição e representação).
      Espessura nova: com parede travada do tipo e continuar_travadas=False: TipoComTravadas, nada muda, sem passo.
      Sem travada, ou com continuar_travadas=True: a camada do tipo passa à espessura nova; cada parede editável do tipo é
      regravada mantendo p1, p2 e linha (nada órfão); cada travada fica com a forma (mesma posição e representação) e passa
      a um tipo cópia "<nome antigo> (espessura antiga)" com layer set próprio de 1 camada (espessura e material antigos),
      e o usage dela aponta esse layer set (usage = perfil). Recusa: tipo inexistente, não IfcWallType ou sem 1 camada.
Escolhas deste oráculo (a spec não fixa; listadas ao líder):
  - Espessura de 9,5 a 10 mm (e de 2,00 a 2,0005 m), aceita pelo reconhecer (tolerância 0,5 mm do C3), é editável: `mudar`
    sem tipo novo regrava mantendo a espessura que está lá; o limite 0,01-2,00 m vale só para espessura NOVA (LOG 13/12, C3).
  - Importada (c3b): a primeira gravação normaliza NEGATIVE para POSITIVE e passa a posição para relativa ao nível, sem mover
    a parede no mundo. Parede sem tipo ou com tipo sem material (R16): `mudar(tipo=...)` cria a relação de tipo e o usage;
    altura, linha e inverter nela: ParedeInvalida (sem tipo de 1 camada não há espessura). `tipo=` de 0 camada: ParedeInvalida.
  - O nome da cópia nasce no motor (decisão 19); a tradução fica para a tela."""
import ifcopenshell.geom
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, camada, confere_caixa, tipo, usage
from test_f2_s04_c2a_oraculo import (ESQ, NAN, ZN, _duas_camadas, _travada, abrir, igual, intacto, orfaos, parede, sem_passo,
                                     um_passo, valido)
from test_f2_s04_c3a_oraculo import CT, perfil, raiz, ret, sem_material, tira

INF = float("inf")


def editar(m, t, nome, esp, mat="Alvenaria", **kw):
    return _pa().editar_tipo(m.s, m.h, t.GlobalId, nome, esp, mat, **kw)


def vertices(w):
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    v = numpy.array(ifcopenshell.geom.create_shape(s, w).geometry.verts).reshape(-1, 3)
    return v[numpy.lexsort(v.T.round(6))]


def passo(m, rotulo, fn):  # fn faz a edição; 1 passo com Resumo, nada órfão (só IfcMaterial sem uso pode ficar), Ctrl+Z e Ctrl+Y
    from openbim_app.transacao import Resumo
    from test_f2_s04_c2a_oraculo import ida_e_volta
    antes, orf, n = m.foto(), orfaos(m.f), len(m.h._lh)
    assert isinstance(r := fn(), Resumo), f"passo sem Resumo: {r!r}"
    assert len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == rotulo
    assert not (x := {i for i in orfaos(m.f) - orf if not m.f.by_id(i).is_a("IfcMaterial")}), f"sobrou entidade órfã: {sorted(x)[:8]}"
    valido(m.f)
    ida_e_volta(m, antes, m.foto())
    return r


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_nome_e_material(novo, esquema, unidade):
    P, m = _pa(), abrir(novo, esquema, unidade)
    a, b = parede(m), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0), linha="esquerda")
    ta = tipo(m.f, a)
    P.criar_tipo(m.s, m.h, "Parede 25 cm", 0.25, "Concreto")
    forma = [(w.ObjectPlacement, w.Representation) for w in (a, b)]
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, "Tijolo", 0.15, "Concreto"))
    assert ta.Name == "Tijolo" and camada(ta)[1].Material.Name == "Concreto"
    assert camada(ta)[1].LayerThickness == pytest.approx(0.15 * m.k)
    assert [x.Name for x in m.f.by_type("IfcMaterial")].count("Concreto") == 1, "material reusado pelo nome"
    assert [(w.ObjectPlacement, w.Representation) for w in (a, b)] == forma, "sem mudar espessura, nada é regravado"
    assert usage(a).ForLayerSet == usage(b).ForLayerSet == camada(ta)[0], "o layer set do tipo é o mesmo, editado"
    antes, n = m.foto(), len(m.h._lh)
    for args in (("Tijolo", 0.15, "Concreto"), (" Tijolo ", 0.15 + 1e-9, "Concreto")):  # o próprio nome pode ficar
        assert editar(m, ta, *args) is None
        intacto(m, antes, n)
    dupla = m.f.by_guid(_duas_camadas(m))
    antes, n = m.foto(), len(m.h._lh)
    ruins = [("Parede 25 cm", 0.15, "X"), ("", 0.15, "X"), ("x" * 256, 0.15, "X"), (5, 0.15, "X"), ("Y", 0.15, None),
             ("Y", 0.15, ""), *[("Y", e, "X") for e in (NAN, INF, -INF, 0.0, -0.15, 0.005, 2.5, True, "0.2", None)]]
    for args in ruins:
        with pytest.raises(P.ParedeInvalida):
            editar(m, ta, *args)
    for t in ("0" * 22, nivel(m.f, "Térreo").GlobalId, a.GlobalId, dupla.GlobalId, None, 5):
        with pytest.raises(P.ParedeInvalida):
            P.editar_tipo(m.s, m.h, t, "Y", 0.2, "X")
    intacto(m, antes, n)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_espessura_sem_travadas(novo, esquema, unidade):
    P, m = _pa(), abrir(novo, esquema, unidade)
    ws = [parede(m, linha=ln, p1=(0.0, 3.0 * i), p2=(4.0, 3.0 * i + 1)) for i, ln in enumerate(("eixo", "direita", "esquerda"))]
    d = parede(m, espessura=0.25, fabrica=("Parede 25 cm", "Concreto"))
    ta, g0, gd = tipo(m.f, ws[0]), [P.ler(m.f, w.GlobalId) for w in ws], P.ler(m.f, d.GlobalId)
    r = passo(m, "Editar tipo de parede", lambda: editar(m, ta, ta.Name, 0.2))
    assert {w.GlobalId for w in ws} <= set(r.alterados), "Resumo com as paredes regravadas"
    assert camada(ta)[1].LayerThickness == pytest.approx(0.2 * m.k) and len(m.f.by_type("IfcWallType")) == 2
    for w, g in zip(ws, g0):
        igual(P.ler(m.f, w.GlobalId), g._replace(espessura=0.2))
        confere_caixa(w, g._replace(espessura=0.2), ZN)
        assert usage(w).ForLayerSet == camada(ta)[0]
    igual(P.ler(m.f, d.GlobalId), gd)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_espessura_com_travadas(novo, esquema, unidade):
    P, m = _pa(), abrir(novo, esquema, unidade)
    a, t1, t2 = parede(m, linha="direita"), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0)), parede(m, p1=(0.0, 1.0), p2=(0.0, 4.0))
    _travada(m, t1)
    _travada(m, t2)
    ta, nome = tipo(m.f, a), tipo(m.f, a).Name
    ga, vt = P.ler(m.f, a.GlobalId), {w: (vertices(w), w.ObjectPlacement, w.Representation) for w in (t1, t2)}
    antes, n = m.foto(), len(m.h._lh)
    for kw in ({}, dict(continuar_travadas=False)):
        with pytest.raises(P.TipoComTravadas) as e:
            editar(m, ta, nome, 0.2, **kw)
        assert isinstance(e.value, P.ParedeInvalida) and e.value.lista == tuple(sorted((t1.GlobalId, t2.GlobalId)))
        intacto(m, antes, n)
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, nome, 0.2, continuar_travadas=True))
    igual(P.ler(m.f, a.GlobalId), ga._replace(espessura=0.2))
    confere_caixa(a, ga._replace(espessura=0.2), ZN)
    assert camada(ta)[1].LayerThickness == pytest.approx(0.2 * m.k) and tipo(m.f, a) == ta
    [velho] = [t for t in m.f.by_type("IfcWallType") if t != ta]
    assert velho.Name == f"{nome} (espessura antiga)" and tipo(m.f, t1) == tipo(m.f, t2) == velho
    ls, ly = camada(velho)
    assert ls != camada(ta)[0] and ly.LayerThickness == pytest.approx(0.15 * m.k) and ly.Material.Name == "Alvenaria"
    for w in (t1, t2):
        assert usage(w).ForLayerSet == ls, "usage da travada = perfil (layer set antigo)"
        v, pl, rp = vt[w]
        assert (w.ObjectPlacement, w.Representation) == (pl, rp) and numpy.allclose(vertices(w), v, atol=1e-6)
        assert P.reconhecer_editavel(m.f, w.GlobalId) == ("travada", "abertura")
    nomes = [t.Name for t in m.f.by_type("IfcWallType")]
    assert len(set(nomes)) == len(nomes)


def _absoluta(m, w, k):  # posição de fora: absoluta, mesmo lugar no mundo
    import ifcopenshell.util.placement as U
    M, f, velha = U.get_local_placement(w.ObjectPlacement), m.f, w.ObjectPlacement
    w.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint([float(x) for x in M[:3, 3]]), f.createIfcDirection((0.0, 0.0, 1.0)),
        f.createIfcDirection([float(x) for x in M[:3, 0]])))
    f.remove(velha)


def _negativa(m, w, k):
    u = usage(w)
    u.DirectionSense, u.OffsetFromReferenceLine = "NEGATIVE", u.OffsetFromReferenceLine + 0.15 * k


def _base(m, w, k):
    q = w.ObjectPlacement.RelativePlacement.Location
    q.Coordinates = (*q.Coordinates[:2], 0.5 * k)


def _borda(esp):  # camada, perfil e usage com a espessura real esp (eixo)
    def fn(m, w, k):
        perfil(ret(0, 5.0, -esp / 2, esp / 2))(m, w, k)
        camada(tipo(m.f, w))[1].LayerThickness = esp * k
        usage(w).OffsetFromReferenceLine = -esp / 2 * k
    return fn


IMPORTADAS = {"absoluta": (_absoluta, "direita", 0.15), "negativa": (_negativa, "esquerda", 0.15), "base_0,5": (_base, "eixo", 0.15),
              "9,7mm": (_borda(0.0097), "eixo", 0.01), "2,0004m": (_borda(2.0004), "eixo", 2.0)}


@pytest.mark.parametrize("caso", list(IMPORTADAS))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_importada(novo, esquema, unidade, caso):
    P, m = _pa(), abrir(novo, esquema, unidade)
    muda, ln, esp = IMPORTADAS[caso]
    w = parede(m, linha=ln, espessura=esp, fabrica=(f"Parede {esp}", "Alvenaria"))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        muda(m, w, m.k)
    g0 = P.ler(m.f, w.GlobalId)
    assert P.reconhecer_editavel(m.f, w.GlobalId) == ("editavel", None) and g0.linha == ln
    um_passo(m, w, altura=3.1)
    g = P.ler(m.f, w.GlobalId)
    igual(g, g0._replace(altura=3.1))
    confere_caixa(w, g, ZN)
    um_passo(m, w, linha="direita" if ln != "direita" else "eixo")
    confere_caixa(w, g, ZN)  # mudar a linha não move o corpo
    valido(m.f)


@pytest.mark.parametrize("caso", ["sem_tipo", "tipo_sem_material"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_r16_ganha_tipo(novo, esquema, unidade, caso):
    P, m = _pa(), abrir(novo, esquema, unidade)
    w = parede(m, linha="direita")
    tb = m.f.by_guid(P.criar_tipo(m.s, m.h, "Parede 25 cm", 0.25, "Concreto"))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        tira(m.f, w, *CT[1]) if caso == "sem_tipo" else sem_material(m.f, w)
        for u in m.f.by_type("IfcMaterialLayerSetUsage"):
            m.f.get_total_inverses(u) or m.f.remove(u)  # usage solto da montagem invalidaria o IFC4
    g0 = P.ler(m.f, w.GlobalId)
    um_passo(m, w, tipo=tb.GlobalId)
    assert tipo(m.f, w) == tb
    igual(P.ler(m.f, w.GlobalId), g0._replace(tipo=tb.GlobalId, espessura=0.25))
    confere_caixa(w, P.ler(m.f, w.GlobalId), ZN)
    valido(m.f)
    sem_passo(m, w, tipo=tb.GlobalId)


@pytest.mark.parametrize("caso", ["sem_tipo", "tipo_sem_material", "tipo_0_camada"])
def test_r16_so_troca_de_tipo(novo, caso):  # sem tipo de 1 camada não há espessura para regravar: só `tipo=` vale
    P, m = _pa(), abrir(novo, "IFC4", "MILLIMETRE")
    w = parede(m, linha="direita")
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        if caso == "tipo_0_camada":
            zero = raiz(m.f, "IfcWallType", Name="Sem camada", PredefinedType="NOTDEFINED")
        else:
            tira(m.f, w, *CT[1]) if caso == "sem_tipo" else sem_material(m.f, w)
    antes, n = m.foto(), len(m.h._lh)
    for kw in ([dict(tipo=zero.GlobalId)] if caso == "tipo_0_camada" else [dict(altura=3.0), dict(linha="eixo"), dict(inverter=True)]):
        with pytest.raises(P.ParedeInvalida):
            P.mudar(m.s, m.h, w.GlobalId, **kw)
        intacto(m, antes, n)
