# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-POS-S04-B1c: a conferência de transbordo do B1 não pode varrer a geometria (revisão Opus REV3a, item 1).
API sem mudança: niveis.previa, niveis.aplicar, NivelInvalido. O painel Níveis chama previa a cada edição de célula;
um modelo importado com sólidos facetados tem milhões de IfcCartesianPoint. Regras (por comportamento, sem relógio):
  B1c-1. Só a Location da RelativePlacement das IfcLocalPlacement recebe dz (_somar). Ponto de geometria (fora de
      posição) com coordenada no máximo do float não faz o plano ser recusado: MudarCota com dz 1e299 aplica, 1 passo.
      Guarda: a mesma coordenada numa posição de peça continua recusando (b1b test_transbordo_dz_pequeno_recusa).
  B1c-2. Nem previa nem aplicar leem a lista de IfcCartesianPoint do arquivo: 20 000 pontos a mais de geometria não
      aumentam o que file.by_type entrega (contado por espião) em plano com MudarCota, vazio ou só Renomear.
  B1c-3. Plano sem dz != 0 (vazio ou só Renomear) não lê as posições: 20 000 IfcLocalPlacement a mais não aumentam o
      que file.by_type entrega na previa nem no aplicar.
Hoje falha: _planejar varre todo IfcCartesianPoint em todo plano (2,8 s por edição com 1 milhão de pontos)."""
from collections import Counter

import ifcopenshell
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_pos_s04_b1_oraculo import peca
from test_f2_s03_c2_oraculo import mover, nivel
from test_f2_s04_c4a_oraculo import ESQ, _nv, aplicar, novo, um_passo  # noqa: F401

MAX = 1.7976931348623157e308
K = 20_000


def _espiao(monkeypatch):  # soma, por tipo pedido, quantas entidades file.by_type entregou
    vistos, orig = Counter(), ifcopenshell.file.by_type

    def by_type(self, tipo, *a, **kw):
        r = orig(self, tipo, *a, **kw)
        vistos[tipo] += len(r)
        return r
    monkeypatch.setattr(ifcopenshell.file, "by_type", by_type)
    return vistos


def _criar(m, n, posicoes):  # n pontos de geometria soltos, ou n IfcLocalPlacement (cada uma com seu ponto)
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        for i in range(n):
            p = f.createIfcCartesianPoint((float(i), 1.0, 2.0))
            if posicoes:
                f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(p, None, None))


def _lido(m, vistos, plano, chamar):
    vistos.clear()
    chamar(plano)
    return sum(vistos.values())


def _planos(m):
    N, t, c = _nv(), nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    return {"vazio": [], "renomear": [N.Renomear(c, "Telhado")], "mudar": [N.MudarCota(t, 0.1 * m.k, True)]}


def _custo(m, monkeypatch, nome, quem):  # entidades entregues por by_type: (antes, depois de criar K de `quem`)
    N, vistos = _nv(), _espiao(monkeypatch)
    for _ in range(5):
        peca(m, "Térreo", 0.5 * m.k)
    plano = _planos(m)[nome]
    chamar = {"previa": lambda p: N.previa(m.f, p), "aplicar": lambda p: aplicar(m, *p) and mover(m, True)}
    r = {}
    for fase in ("antes", "depois"):
        if fase == "depois":
            _criar(m, K, quem == "posicoes")
        r[fase] = {k: _lido(m, vistos, plano, f) for k, f in chamar.items()}
    return r


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_ponto_de_geometria_no_maximo_nao_recusa(novo, esquema, unidade):
    N, m = _nv(), novo(esquema, unidade)
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):  # polilinha de geometria, fora de posição
        f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0, 0.0)), f.createIfcCartesianPoint((MAX, 0.0, 0.0))])
    g = peca(m, "Térreo", 0.5 * m.k, rel=None)
    t, antes = nivel(f, "Térreo").GlobalId, m.foto()
    N.previa(f, [N.MudarCota(t, 1e299, True)])
    assert aplicar(m, N.MudarCota(t, 1e299, True)) is not None, "ponto de geometria fez recusar"
    assert f.by_guid(t).Elevation == pytest.approx(1e299, rel=1e-12)
    assert f.by_guid(g).ObjectPlacement.RelativePlacement.Location.Coordinates[2] == pytest.approx(1e299, rel=1e-12)
    um_passo(m, antes, "Editar níveis")


@pytest.mark.parametrize("nome", ["vazio", "renomear", "mudar"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_nao_varre_pontos(novo, monkeypatch, esquema, unidade, nome):
    m = novo(esquema, unidade)
    r = _custo(m, monkeypatch, nome, "pontos")
    for k in r["antes"]:
        assert r["depois"][k] - r["antes"][k] < K // 10, f"{k} ({nome}) leu os pontos de geometria: {r}"


@pytest.mark.parametrize("nome", ["vazio", "renomear"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_sem_dz_nao_le_posicoes(novo, monkeypatch, esquema, unidade, nome):
    m = novo(esquema, unidade)
    r = _custo(m, monkeypatch, nome, "posicoes")
    for k in r["antes"]:
        assert r["depois"][k] - r["antes"][k] < K // 10, f"{k} ({nome}) leu as posições sem dz: {r}"
