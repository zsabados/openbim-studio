# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C2, parte a (Opus; so o autor do oraculo edita): camada leve da planta, malhas montadas.
Spec F2-V2D §6.1, §6.2, §10.4; cartao F2-V2D-A-C2. Hoje falha por ModuleNotFoundError (openbim_app.planta2d.leve nao existe).
API fixada (modulo `app/openbim_app/planta2d/leve.py`, sem Qt; detalhe em docs/state/reports/F2-V2D/C2-api-oraculo.md):
  FOLGA_PLANO = 1e-6  (o plano de corte fica em z_c + FOLGA_PLANO)
  Malha = namedtuple("Malha", "verts tris nivel caixa", defaults=(None,))  verts (n,3) float32/64 ou None; tris (m,3) ou plano (3m,);
      nivel = GlobalId do nivel da peca; caixa = (xmin, ymin, zmin, xmax, ymax, zmax), obrigatoria so quando verts is None.
  CamadaLeve(nivel, z_c, faixa, *, max_triangulos=captura_geometria.MAX_TRIANGULOS_CAPTURA)  atributos de mesmo nome.
  .adicionar({guid: Malha}) troca a peca inteira (limpa provisoria, mantem eixo); .remover(guids) (guid ausente: ignora);
  .trocar_provisoria(guid, segmentos (k,4)); .transladar(guids, (dx, dy)); .consultar_caixa(xmin, ymin, xmax, ymax) -> guids
  sem repeticao cuja caixa 2D toca ou cruza o retangulo (fechado); .eixos(guid, ((x0,y0),(x1,y1)) ou None) (guid ausente: KeyError);
  .peca(guid) -> Peca ou None; .guids() -> guids presentes.
  Peca: nivel, segmentos (k,4) float64, aneis (tupla de (n,2), sem vertice a <= 1e-6 m da reta dos vizinhos), arestas (k,4) de vista
      (sem comprimento < 1e-9, sem repetidas), caixa (xmin, ymin, xmax, ymax) do contorno 2D (segmentos + arestas), outro_nivel, provisoria, eixo.
  Regra: cruza = zmin < z_c + FOLGA_PLANO < zmax. Do nivel: cruza -> corte (arestas vazias); nao cruza -> so arestas de vista (a faixa nao
  filtra peca do nivel). Outro nivel (F2-AJ-MOV, PO 29/12), sempre outro_nivel=True: cruza -> corte; nao cruza, mas passa do fundo da
  faixa e fica abaixo do corte -> so arestas de vista; fora da faixa -> fora (peca None, fora do indice).
  Acima de max_triangulos ou verts None: 4 lados do retangulo da caixa xy em `arestas`, segmentos e aneis vazios, provisoria=True."""
import numpy as np
import pytest

NV, OUTRO = "NIVEL_TERREO", "NIVEL_SUPERIOR"


def _leve():
    from openbim_app.planta2d import leve
    return leve


def _extrudar(pol, tri_pol, mapa):
    """Malha soldada fechada: poligono 2D `pol`, triangulos da tampa `tri_pol`, mapa(a, b, t) -> ponto 3D (t = 0 ou 1)."""
    n = len(pol)
    v = [mapa(a, b, t) for t in (0, 1) for a, b in pol]
    tris = [(i, k, j) for i, j, k in tri_pol] + [(i + n, j + n, k + n) for i, j, k in tri_pol]
    for i in range(n):
        j = (i + 1) % n
        tris += [(i, j, j + n), (i, j + n, i + n)]
    return np.array(v, float), np.array(tris, int)


def _caixa(x0, y0, z0, x1, y1, z1, dtype=float):
    v, t = _extrudar([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], [(0, 1, 2), (0, 2, 3)], lambda a, b, s: (a, b, z0 + s * (z1 - z0)))
    return v.astype(dtype), t


def _lados(x0, y0, x1, y1):
    return {((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x0, y1), (x1, y1)), ((x0, y0), (x0, y1))}


def _segs_set(segs):  # segmentos sem direcao, arredondados a 1e-6
    out = set()
    for x0, y0, x1, y1 in np.asarray(segs, float).reshape(-1, 4):
        a, b = (round(x0, 6) + 0.0, round(y0, 6) + 0.0), (round(x1, 6) + 0.0, round(y1, 6) + 0.0)
        out.add((min(a, b), max(a, b)))
    return out


def _anel_eh(anel, cantos, tol=1e-6):
    anel = np.asarray(anel, float)
    assert anel.shape == (len(cantos), 2), f"anel com {len(anel)} vertices, esperado {len(cantos)} (sem colineares)"
    for c in cantos:
        assert np.min(np.hypot(*(anel - c).T)) <= tol, f"canto {c} ausente do anel {anel.tolist()}"


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _cam(z_c=1.2, **kw):
    return _leve().CamadaLeve(NV, z_c, (0.0, 3.0), **kw)


def _foto(p):
    if p is None:
        return None
    arr = lambda a: np.round(np.asarray(a, float), 9).tobytes()  # noqa: E731
    return (p.nivel, arr(p.segmentos), tuple(arr(a) for a in p.aneis), arr(p.arestas), tuple(np.round(p.caixa, 9)),
            p.outro_nivel, p.provisoria, None if p.eixo is None else arr(p.eixo))


def test_constantes_e_construtor():
    from openbim_app.viewport.captura_geometria import MAX_TRIANGULOS_CAPTURA
    L = _leve()
    assert L.FOLGA_PLANO == 1e-6
    c = L.CamadaLeve(NV, 1.2, (0.0, 3.0))
    assert (c.nivel, c.z_c, tuple(c.faixa), c.max_triangulos) == (NV, 1.2, (0.0, 3.0), MAX_TRIANGULOS_CAPTURA)
    assert c.peca("x") is None and not list(c.guids())


@pytest.mark.parametrize("dtype", [np.float64, np.float32])
def test_caixa_1x2x3_um_anel_retangular_exato(dtype):
    c = _cam()
    c.adicionar({"A": _leve().Malha(*_caixa(0, 0, 0, 1, 2, 3, dtype), NV)})
    p = c.peca("A")
    assert len(p.aneis) == 1
    _anel_eh(p.aneis[0], _rect(0, 0, 1, 2))
    s = np.asarray(p.segmentos, float)
    assert s.shape[1] == 4 and np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]).sum() == pytest.approx(6.0, abs=1e-6)
    assert np.allclose(p.caixa, (0, 0, 1, 2), atol=1e-6)
    assert len(p.arestas) == 0 and not p.outro_nivel and not p.provisoria and p.eixo is None and p.nivel == NV


def test_parede_com_vao_de_porta_dois_aneis():
    # elevacao x-z: parede 4 x 3 m, porta de 1 x 2,1 m entre x=1,5 e 2,5; espessura 0,2 m em y
    pol = [(0, 0), (1.5, 0), (1.5, 2.1), (2.5, 2.1), (2.5, 0), (4, 0), (4, 3), (0, 3)]
    tri = [(0, 1, 2), (0, 2, 7), (7, 2, 3), (7, 3, 6), (3, 4, 5), (3, 5, 6)]
    v, t = _extrudar(pol, tri, lambda a, b, s: (a, 0.2 * s, b))
    c = _cam()
    c.adicionar({"P": _leve().Malha(v, t, NV)})
    p = c.peca("P")
    assert len(p.aneis) == 2
    a, b = sorted(p.aneis, key=lambda r: float(np.min(np.asarray(r)[:, 0])))
    _anel_eh(a, _rect(0, 0, 1.5, 0.2))
    _anel_eh(b, _rect(2.5, 0, 4, 0.2))
    assert np.allclose(p.caixa, (0, 0, 4, 0.2), atol=1e-6)


def test_caixa_2d_e_a_do_contorno_nao_a_da_malha():
    # T invertido em elevacao x-z: sapata x 0..2 (z 0..0,3), haste x 0,8..1,2 (z 0,3..3); espessura 0,2 em y
    pol = [(0, 0), (2, 0), (2, 0.3), (1.2, 0.3), (1.2, 3), (0.8, 3), (0.8, 0.3), (0, 0.3)]
    tri = [(0, 1, 2), (0, 2, 7), (6, 3, 4), (6, 4, 5)]
    v, t = _extrudar(pol, tri, lambda a, b, s: (a, 0.2 * s, b))
    c = _cam()
    c.adicionar({"T": _leve().Malha(v, t, NV)})
    p = c.peca("T")
    assert len(p.aneis) == 1
    _anel_eh(p.aneis[0], _rect(0.8, 0, 1.2, 0.2))
    assert np.allclose(p.caixa, (0.8, 0, 1.2, 0.2), atol=1e-6)
    assert set(c.consultar_caixa(0.1, 0.05, 0.3, 0.1)) == set()


def test_malha_nao_soldada_da_os_mesmos_aneis():
    v, t = _caixa(0, 0, 0, 1, 2, 3)
    rng = np.random.default_rng(7)
    sol = v[t].reshape(-1, 3) + rng.uniform(-1e-8, 1e-8, (len(t) * 3, 3))  # cada triangulo com 3 vertices proprios
    c = _cam()
    c.adicionar({"A": _leve().Malha(sol, np.arange(len(sol)).reshape(-1, 3), NV)})
    p = c.peca("A")
    assert len(p.aneis) == 1
    _anel_eh(p.aneis[0], _rect(0, 0, 1, 2))
    assert np.allclose(p.caixa, (0, 0, 1, 2), atol=1e-6)


def test_face_horizontal_exatamente_em_z_c():
    L, c = _leve(), _cam()
    c.adicionar({"sobe": L.Malha(*_caixa(0, 0, 1.2, 1, 1, 3), NV),  # base no plano: o corte em z_c + 1e-6 pega
                 "desce": L.Malha(*_caixa(2, 0, 0, 3, 1, 1.2), NV)})  # topo no plano: fica abaixo, so vista
    s = c.peca("sobe")
    assert len(s.aneis) == 1 and len(s.segmentos) >= 4
    _anel_eh(s.aneis[0], _rect(0, 0, 1, 1))
    d = c.peca("desce")
    assert len(d.segmentos) == 0 and not d.aneis and _segs_set(d.arestas) == _lados(2, 0, 3, 1)


def test_peca_abaixo_do_corte_so_arestas_de_vista():
    c = _cam()
    c.adicionar({"laje": _leve().Malha(*_caixa(-1, -1, -0.2, 5, 4, 0.0), NV)})  # laje do nivel, abaixo da faixa (0, 3): aparece
    p = c.peca("laje")
    assert len(p.segmentos) == 0 and not p.aneis and not p.provisoria and not p.outro_nivel
    ar = np.asarray(p.arestas, float)
    assert len(ar) == 4 and _segs_set(ar) == _lados(-1, -1, 5, 4)
    assert np.allclose(p.caixa, (-1, -1, 5, 4), atol=1e-6)


def test_limite_de_triangulos_vira_retangulo_provisorio():
    L = _leve()
    v, t = _caixa(0, 0, 0, 1, 2, 3)  # 12 triangulos, cruza o corte
    c = _cam(max_triangulos=11)
    c.adicionar({"G": L.Malha(v, t, NV), "N": L.Malha(None, None, NV, (5, 5, 0, 6, 7, 1))})
    for g, r in (("G", (0, 0, 1, 2)), ("N", (5, 5, 6, 7))):
        p = c.peca(g)
        assert p.provisoria and len(p.segmentos) == 0 and not p.aneis, g
        assert _segs_set(p.arestas) == _lados(*r) and np.allclose(p.caixa, r, atol=1e-6), g
    c12 = _cam(max_triangulos=12)
    c12.adicionar({"G": L.Malha(v, t.reshape(-1), NV)})  # 12 no limite: corta normal (tris plano tambem vale)
    assert not c12.peca("G").provisoria and len(c12.peca("G").aneis) == 1


def test_outro_nivel_cruza_ou_fica_fora():
    L, c = _leve(), _cam()
    c.adicionar({"pilar": L.Malha(*_caixa(0, 0, -3, 0.3, 0.3, 3), OUTRO),
                 "baixo": L.Malha(*_caixa(2, 0, -3, 3, 1, -0.5), OUTRO)})
    p = c.peca("pilar")
    assert p.outro_nivel and len(p.aneis) == 1 and len(p.arestas) == 0 and p.nivel == OUTRO
    _anel_eh(p.aneis[0], _rect(0, 0, 0.3, 0.3))
    assert c.peca("baixo") is None and "baixo" not in set(c.guids())
    assert set(c.consultar_caixa(-10, -10, 10, 10)) == {"pilar"}


def test_outro_nivel_dentro_da_faixa_em_vista():
    L, c = _leve(), _cam()  # corte 1,2; faixa (0, 3)
    c.adicionar({"movel": L.Malha(*_caixa(0, 0, 0, 1, 2, 0.7), OUTRO), "cruza_piso": L.Malha(*_caixa(3, 0, -0.5, 4, 1, 0.5), OUTRO),
                 "acima": L.Malha(*_caixa(6, 0, 1.5, 7, 1, 2.2), OUTRO), "abaixo": L.Malha(*_caixa(9, 0, -1, 10, 1, -0.3), OUTRO)})
    assert set(c.guids()) == set(c.consultar_caixa(-20, -20, 20, 20)) == {"movel", "cruza_piso"}
    for g, r in (("movel", (0, 0, 1, 2)), ("cruza_piso", (3, 0, 4, 1))):
        p = c.peca(g)
        assert p.outro_nivel and p.nivel == OUTRO and not p.provisoria and len(p.segmentos) == 0 and not p.aneis
        assert _segs_set(p.arestas) == _lados(*r) and np.allclose(p.caixa, r, atol=1e-6)


def test_transladar_e_trocar_provisoria_so_nos_guids_pedidos():
    L, c = _leve(), _cam()
    c.adicionar({g: L.Malha(*_caixa(x, 0, 0, x + 1, 1, 3), NV) for g, x in (("a", 0), ("b", 3), ("c", 6))})
    c.eixos("a", ((0, 0.5), (1, 0.5)))
    antes = {g: _foto(c.peca(g)) for g in "abc"}
    c.transladar(["a"], (0.5, -0.25))
    a = c.peca("a")
    _anel_eh(a.aneis[0], _rect(0.5, -0.25, 1.5, 0.75))
    assert np.allclose(a.caixa, (0.5, -0.25, 1.5, 0.75), atol=1e-6) and a.provisoria
    assert np.allclose(np.asarray(a.eixo, float), [(0.5, 0.25), (1.5, 0.25)], atol=1e-9)
    assert {g: _foto(c.peca(g)) for g in "bc"} == {g: antes[g] for g in "bc"}
    assert set(c.consultar_caixa(0.1, 0.8, 0.4, 0.95)) == set() and set(c.consultar_caixa(1.2, -0.2, 1.4, -0.1)) == {"a"}  # indice: so o lugar novo
    novo = [(3.0, 0.0, 4.0, 0.0), (4.0, 0.0, 4.0, 2.0), (4.0, 2.0, 3.0, 2.0), (3.0, 2.0, 3.0, 0.0)]
    meio = {g: _foto(c.peca(g)) for g in "ac"}
    c.trocar_provisoria("b", novo)
    b = c.peca("b")
    assert b.provisoria and _segs_set(b.segmentos) == _lados(3, 0, 4, 2) and len(b.arestas) == 0
    _anel_eh(b.aneis[0], _rect(3, 0, 4, 2))
    assert np.allclose(b.caixa, (3, 0, 4, 2), atol=1e-9) and set(c.consultar_caixa(3.5, 1.5, 3.6, 1.9)) == {"b"}
    assert {g: _foto(c.peca(g)) for g in "ac"} == meio
    c.trocar_provisoria("nova", novo)  # parede nova, antes da malha: nasce provisoria do nivel da camada
    n = c.peca("nova")
    assert n.provisoria and not n.outro_nivel and n.nivel == NV and {g: _foto(c.peca(g)) for g in "ac"} == meio


def test_remover_indice_e_readicionar():
    L, c = _leve(), _cam()
    c.adicionar({"a": L.Malha(*_caixa(0, 0, 0, 1, 1, 3), NV), "b": L.Malha(*_caixa(2, 0, 0, 3, 1, 3), NV)})
    res = list(c.consultar_caixa(1.0, 0.2, 2.0, 0.4))  # toca as duas so na borda: conta
    assert sorted(res) == ["a", "b"] and len(res) == len(set(res))
    assert set(c.consultar_caixa(1.1, 0.2, 1.9, 0.4)) == set()
    c.eixos("a", ((0, 0.5), (1, 0.5)))
    c.transladar(["a"], (0.0, 1.0))
    c.adicionar({"a": L.Malha(*_caixa(0, 1, 0, 1, 2, 3), NV)})  # malha nova chegou: troca tudo, limpa provisoria, eixo fica
    a = c.peca("a")
    assert not a.provisoria and np.allclose(a.caixa, (0, 1, 1, 2), atol=1e-6) and a.eixo is not None
    assert set(c.consultar_caixa(0.2, 0.2, 0.4, 0.4)) == set() and len(list(c.guids())) == 2
    c.remover(["a", "inexistente"])
    assert c.peca("a") is None and set(c.consultar_caixa(-10, -10, 10, 10)) == {"b"} and set(c.guids()) == {"b"}
    with pytest.raises(KeyError):
        c.eixos("a", ((0, 0), (1, 0)))
    c.eixos("b", None)
    assert c.peca("b").eixo is None
