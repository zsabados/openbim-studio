# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C4 parte a (editar tipo sem travadas; spec F2-S06 §1, §2, §5, §7 T7, §8 C4). Travadas: c4b; recusas, rede: c4c;
tipo dividido com outro tipo: c4d. Hoje falha: `editar_tipo_pilar`/`editar_tipo_viga` não existem (AttributeError).
API fixada em `openbim_app.estrutura` (metros):
  editar_tipo_pilar(sessao, historico, tipo, *, nome=None, forma=None, largura=None, profundidade=None, diametro=None,
      material=None, continuar_travadas=False) -> transacao.Resumo | None      rótulo do passo "Editar tipo de pilar"
  editar_tipo_viga(sessao, historico, tipo, *, nome=None, largura=None, altura=None, material=None, continuar_travadas=False)
      -> transacao.Resumo | None                                              rótulo do passo "Editar tipo de viga"
  tipo: GlobalId de IfcColumnType / IfcBeamType com seção legível (listar_tipos_* editavel=True). Argumento None = fica.
  Pilar: mesma forma muda só as medidas pedidas; retangular -> circular exige diametro; circular -> retangular exige largura
      e profundidade; medida da outra forma pedida = recusa. Seção em [0.05, 5.00] m; nome e material como criar_tipo_*
      (strip; nome único entre os tipos da mesma classe).
  Sem mudança real (nada pedido, nome igual após strip, material igual, medidas a 1e-6 m): None, sem passo.
  Com mudança: UM sessao.escrever(espera=0.2) e UMA transação; devolve o Resumo. listar_tipos_* mostra o tipo com nome,
      seção e material novos. Material: IfcMaterial reusado pelo nome (cria se não há); o IfcMaterial antigo não é renomeado.
  Só nome/material: nenhuma peça muda de forma (vértices iguais), todas seguem editáveis; IFC4: o Usage de cada peça aponta
      o IfcMaterialProfileSet do tipo, cujo IfcMaterialProfile tem o material novo.
  Seção mudada: toda peça editável do tipo é regravada com a seção nova (guid em Resumo.alterados): pilar mantém centro, base,
      altura e rotação (circular lê rotacao 0.0; circular -> retangular volta com rotacao 0.0); viga mantém p1, p2 e o TOPO
      (deslocamento): cresce ou encolhe para baixo, de pé (largura no plano, altura na vertical). Peças de outro tipo ficam.
  Sempre: nada órfão (entidade sem IfcRoot e sem inverso) a mais; editar e voltar ao de antes devolve a mesma contagem de
      entidades; Desfazer/Refazer exatos em 1 passo; validate(express_rules=True) 0 erros; IFC4 mm/m e IFC2X3 mm/m.
Escolhas mínimas (spec não fixa): (1) o Name das peças depois de renomear o tipo não é fixado; (2) mesmo-tipo-ou-cópia do
  IfcMaterialProfileSet/perfil/Pset do tipo não é fixado (só o efeito); (3) continuar_travadas não-bool não é fixado."""
import math

import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import mover, nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import ESQ, _es, _girar_cobertura, _sem_edit_placement, _verts, casa_ok, geop, geov, valido  # noqa: F401

tipo_de = lambda f, e: next((r.RelatingType for r in f.by_type("IfcRelDefinesByType") if e in r.RelatedObjects), None)  # noqa: E731
mats = lambda e: [r.RelatingMaterial for r in e.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]  # noqa: E731
ROT = {"pilar": "Editar tipo de pilar", "viga": "Editar tipo de viga"}


def abrir(novo, esquema, unidade):  # noqa: F811
    k = 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    return novo(f, k)


def orfaos(f):
    return {e.id() for e in f if not e.is_a("IfcRoot") and f.get_total_inverses(e) == 0}


def igual(a, b):
    assert type(a) is type(b), (a, b)
    for nm, x, y in zip(a._fields, a, b):
        if isinstance(x, float) or isinstance(y, float) or isinstance(x, tuple):
            assert x is not None and y is not None and numpy.allclose(x, y, atol=1e-6), (nm, a, b)
        else:
            assert x == y, (nm, a, b)


def caixa(m, e, g):
    """Caixa de create_shape no mundo == Geo (pilar: eixos do perfil girados; viga: u, lateral, z abaixo do topo)."""
    zn = float(U.get_local_placement(m.f.by_guid(g.nivel).ObjectPlacement)[2, 3]) / m.k
    v = _verts(e)
    if hasattr(g, "rotacao"):
        c, s = math.cos(g.rotacao), math.sin(g.rotacao)
        loc = (v - (g.ponto[0], g.ponto[1], zn + g.base)) @ numpy.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]).T
        if g.forma == "circular":
            r = numpy.hypot(loc[:, 0], loc[:, 1])
            assert r.max() == pytest.approx(g.diametro / 2, abs=1e-5) and r.min() >= g.diametro / 2 * math.cos(math.pi / 6) - 1e-5
        else:
            assert (loc[:, 0].min(), loc[:, 0].max(), loc[:, 1].min(), loc[:, 1].max()) == pytest.approx(
                (-g.largura / 2, g.largura / 2, -g.profundidade / 2, g.profundidade / 2), abs=1e-5), g
        assert (loc[:, 2].min(), loc[:, 2].max()) == pytest.approx((0., g.altura), abs=1e-5), g
        return
    L = math.hypot(g.p2[0] - g.p1[0], g.p2[1] - g.p1[1])
    u = ((g.p2[0] - g.p1[0]) / L, (g.p2[1] - g.p1[1]) / L)
    loc = (v - (g.p1[0], g.p1[1], zn + g.deslocamento)) @ numpy.array([[u[0], u[1], 0], [-u[1], u[0], 0], [0, 0, 1]]).T
    assert (loc[:, 0].min(), loc[:, 0].max(), loc[:, 1].min(), loc[:, 1].max(), loc[:, 2].min(), loc[:, 2].max()) == pytest.approx(
        (0., L, -g.largura / 2, g.largura / 2, -g.altura, 0.), abs=1e-5), g


def intacto(m, antes, passos):
    assert R.diferencas(antes, m.foto()) == [] and len(m.h._lh) == passos and not m.h._quebrado, "recusa mexeu"


def passo(m, fn, tipo, rotulo, **kw):  # 1 passo com Resumo, nada órfão a mais; devolve (antes, depois, resumo)
    from openbim_app import transacao as T
    antes, orf, n = m.foto(), orfaos(m.f), len(m.h._lh)
    r = fn(m.s, m.h, tipo, **kw)
    assert isinstance(r, T.Resumo), r
    assert len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == rotulo and not m.h._quebrado, "um passo só"
    assert orfaos(m.f) <= orf, f"sobrou entidade órfã: {sorted(orfaos(m.f) - orf)[:8]}"
    return antes, m.foto(), r


def ida_e_volta(m, antes, depois):
    assert mover(m, True) is not None and R.diferencas(antes, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"


def sem_passo(m, fn, tipo, **kw):
    antes, n = m.foto(), len(m.h._lh)
    assert fn(m.s, m.h, tipo, **kw) is None, kw
    intacto(m, antes, n)


def ler(f, g):
    E = _es()
    return (E.ler_viga if f.by_guid(g).is_a("IfcBeam") else E.ler_pilar)(f, g)


def listado(m, cls, tipo):
    E = _es()
    return next(t for t in (E.listar_tipos_viga if cls == "viga" else E.listar_tipos_pilar)(m.f) if t.guid == tipo)


def cena(m, cls, forma="retangular"):
    """Tipo T com 2 peças (Cobertura girada e Térreo), tipo B da mesma seção e material com 1 peça; tipo C de material Aço."""
    E = _es()
    if cls == "viga":
        nt = lambda n, mt: E.criar_tipo_viga(m.s, m.h, n, 0.20, 0.40, mt)  # noqa: E731
        T, B, _ = nt("T", "Concreto"), nt("B", "Concreto"), nt("C", "Aço")
        ps = [E.criar_viga(m.s, m.h, geov(m, "Cobertura", tipo=T)), E.criar_viga(m.s, m.h, geov(m, "Térreo", p1=(0., 0.), p2=(0., 4.), deslocamento=0., tipo=T)),
              E.criar_viga(m.s, m.h, geov(m, "Térreo", p1=(5., 0.), p2=(9., 0.), tipo=B))]
        return E.editar_tipo_viga, T, B, ps
    sec = dict(diametro=0.30) if forma == "circular" else dict(largura=0.25, profundidade=0.40)
    nt = lambda n, mt: E.criar_tipo_pilar(m.s, m.h, n, forma, mt, **sec)  # noqa: E731
    T, B, _ = nt("T", "Concreto"), nt("B", "Concreto"), nt("C", "Aço")
    ps = [E.criar_pilar(m.s, m.h, geop(m, "Cobertura", forma=forma, rotacao=0.7 if forma == "retangular" else 0., tipo=T)),
          E.criar_pilar(m.s, m.h, geop(m, "Térreo", forma=forma, ponto=(-3., 1.), tipo=T)),
          E.criar_pilar(m.s, m.h, geop(m, "Térreo", forma=forma, ponto=(6., 6.), tipo=B))]
    return E.editar_tipo_pilar, T, B, ps


@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_nome_e_material(novo, esquema, unidade, cls):
    E, m = _es(), abrir(novo, esquema, unidade)
    fn, T, B, ps = cena(m, cls)
    t0, b0 = listado(m, cls, T), listado(m, cls, B)
    med = "altura" if cls == "viga" else "profundidade"
    for kw in (dict(), dict(nome="T"), dict(nome="  T "), dict(material="Concreto"), dict(nome="T", material="Concreto"),
               {"largura": t0.largura + 1e-8, med: getattr(t0, med) - 1e-8}, dict(continuar_travadas=True)):
        sem_passo(m, fn, T, **kw)
    gs, vs = [ler(m.f, g) for g in ps], [_verts(m.f.by_guid(g)) for g in ps]
    antes, depois, _ = passo(m, fn, T, ROT[cls], nome=" T novo ", material="Aço")
    assert listado(m, cls, T) == t0._replace(nome="T novo", material="Aço")
    assert listado(m, cls, B) == b0, "o material de outro tipo mudou junto (IfcMaterial renomeado?)"
    assert sorted(x.Name for x in m.f.by_type("IfcMaterial") if x.Name in ("Aço", "Concreto")) == ["Aço", "Concreto"], "material não reusado"
    for g, g0, v0 in zip(ps, gs, vs):
        igual(ler(m.f, g), g0)
        assert numpy.allclose(_verts(m.f.by_guid(g)), v0, atol=1e-6), "só nome/material e a peça mudou de forma"
    if esquema == "IFC4":
        [mps] = mats(m.f.by_guid(T))
        assert [mp.Material.Name for mp in mps.MaterialProfiles] == ["Aço"]
        for g in ps[:2]:
            [u] = mats(m.f.by_guid(g))
            assert u.is_a("IfcMaterialProfileSetUsage") and u.ForProfileSet == mps, "Usage da peça não segue o tipo"
    ida_e_volta(m, antes, depois)
    valido(m.f)


PILAR = {"ret_ret": ("retangular", dict(largura=0.35)), "ret_circ": ("retangular", dict(forma="circular", diametro=0.50)),
         "circ_ret": ("circular", dict(forma="retangular", largura=0.30, profundidade=0.45)), "circ_circ": ("circular", dict(diametro=0.45)),
         "viga": (None, dict(altura=0.60, largura=0.25)), "viga_menor": (None, dict(altura=0.30))}


@pytest.mark.parametrize("caso", list(PILAR))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_secao_regrava_pecas(novo, esquema, unidade, caso):
    E, m = _es(), abrir(novo, esquema, unidade)
    forma, kw = PILAR[caso]
    cls = "viga" if forma is None else "pilar"
    fn, T, B, ps = cena(m, cls, forma)
    contagem, t0, b0 = len(list(m.f)), listado(m, cls, T), listado(m, cls, B)
    gs, vb = [ler(m.f, g) for g in ps], _verts(m.f.by_guid(ps[2]))
    antes, depois, r = passo(m, fn, T, ROT[cls], **kw)
    sec = {k: v for k, v in kw.items() if k != "forma"}
    if kw.get("forma") == "circular":
        sec.update(largura=None, profundidade=None)
    elif kw.get("forma") == "retangular":
        sec.update(diametro=None)
    assert listado(m, cls, T) == t0._replace(**{**sec, **({"forma": kw["forma"]} if "forma" in kw else {})})
    for g, g0 in zip(ps[:2], gs):
        assert g in r.alterados, r
        g1 = g0._replace(**sec, **({} if cls == "viga" else {"forma": kw.get("forma", forma)}))
        if cls == "pilar" and g1.forma == "circular":
            g1 = g1._replace(rotacao=0.0)
        igual(ler(m.f, g), g1)
        caixa(m, m.f.by_guid(g), g1)
        assert (E.reconhecer_editavel_viga if cls == "viga" else E.reconhecer_editavel_pilar)(m.f, g) == ("editavel", None)
    assert listado(m, cls, B) == b0 and numpy.allclose(_verts(m.f.by_guid(ps[2])), vb, atol=1e-6), "peça de outro tipo mudou"
    igual(ler(m.f, ps[2]), gs[2])
    ida_e_volta(m, antes, depois)
    valido(m.f)
    volta = {k: getattr(t0, k) for k in kw if k != "forma"}
    if "forma" in kw:
        volta = dict(forma=forma, **({"diametro": t0.diametro} if forma == "circular" else {"largura": t0.largura, "profundidade": t0.profundidade}))
    passo(m, fn, T, ROT[cls], **volta)
    assert listado(m, cls, T) == t0
    for g, g0 in zip(ps, gs):  # retangular -> circular -> retangular perde o giro (circular não tem)
        igual(ler(m.f, g), g0._replace(rotacao=0.0) if caso == "ret_circ" and g != ps[2] else g0)
    assert len(list(m.f)) == contagem, "editar e voltar deixou entidade a mais ou a menos"
