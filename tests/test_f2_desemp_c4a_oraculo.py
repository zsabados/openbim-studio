# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP-C4a (Opus; so o autor do oraculo edita): planta leve sem buracos nem retangulos provisorios.
a) Malha aberta (superficie sem espessura): a linha do corte aparece como corte, sem anel, sem hachura e sem ser provisoria, e atrai
   o ima (CamadaLeve.segmentos). A folha da porta, que tambem e linha de corte sem anel, continua sem atrair.
b) Peca com partes acima e abaixo do corte, sem nenhum triangulo no plano: arestas de vista so da parte de baixo.
c) Peca do nivel da vista entra quando a base fica abaixo do topo da faixa OU do plano de corte (nivel seguinte mais baixo que o corte).
   Vale na conta (_calcular) e no pedido de malha (_carga_inicial). De outro nivel (F2-AJ-MOV, PO 30/12): entra, em vista ou cortada,
   quem passa do piso e comeca abaixo do corte, mesmo acima do topo da faixa.
   Na planta, quem começa acima do corte não aparece (F2-S13-V09).
d) Peca acima de 200 mil triangulos sai com o desenho real; a carga inicial mostra as outras antes de calcular a pesada.
Tudo sintetico, numeros calculados a mao. Continua valendo test_f2_v2d_c2_oraculo_c: corte que some (faces duplicadas) = retangulo."""
import contextlib
import threading
from types import SimpleNamespace as N

import numpy as np
import pytest

from openbim_app.planta2d import leve, ligacao as L

NV, OUTRO, BAIXO = "n", "cima", "b"
Z_C = 1.2
CAMADA_DO_TESTE = leve.CamadaLeve  # a de verdade, mesmo quando um teste espia a da ligacao


def _caixa(x0, y0, z0, x1, y1, z1):
    v = np.array([(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], float)
    q = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return v, np.array([t for a, b, c, d in q for t in ((a, b, c), (a, c, d))])


def _junta(*malhas):
    vs, ts, n = [], [], 0
    for v, t in malhas:
        vs.append(v)
        ts.append(t + n)
        n += len(v)
    return np.vstack(vs), np.vstack(ts)


def _folhas(pts, z0, z1):
    """Superficie vertical aberta que segue a polilinha `pts`, sem tampas."""
    v = np.array([(x, y, z) for x, y in pts for z in (z0, z1)], float)
    return v, np.array([t for i in range(0, 2 * len(pts) - 2, 2) for t in ((i, i + 2, i + 3), (i, i + 3, i + 1))])


def _segs(s):
    return sorted(tuple(sorted(((round(a, 4) + 0.0, round(b, 4) + 0.0), (round(c, 4) + 0.0, round(d, 4) + 0.0))))
                  for a, b, c, d in np.asarray(s, float).reshape(-1, 4))


def _comprimento_por_reta(s):
    """Comprimento total por reta horizontal/vertical: nao depende de em quantos pedacos a linha saiu."""
    tot = {}
    for a, b, c, d in np.asarray(s, float).reshape(-1, 4):
        k = ("x", round(a, 4)) if abs(a - c) < 1e-6 else ("y", round(b, 4)) if abs(b - d) < 1e-6 else "torta"
        tot[k] = tot.get(k, 0.0) + float(np.hypot(c - a, d - b))
    return {k: pytest.approx(x, abs=1e-6) for k, x in tot.items()}


U = [(0.0, 0.0), (0.0, 2.0), (3.0, 2.0), (3.0, 0.0)]
LINHAS_U = {("x", 0.0): 2.0, ("y", 2.0): 3.0, ("x", 3.0): 2.0}


def _camada(**malhas):
    c = leve.CamadaLeve(NV, Z_C, (0.0, 3.0))
    c.adicionar({g: leve.Malha(*m, NV) for g, m in malhas.items()})
    return c


# ---------- a) malha aberta ----------

def test_malha_aberta_sai_como_linha_de_corte():
    p = _camada(u=_folhas(U, 0.0, 3.0)).peca("u")
    assert not p.provisoria and not p.aneis and p.hachura is None and len(p.arestas) == 0
    assert _comprimento_por_reta(p.segmentos) == LINHAS_U
    assert np.allclose(p.caixa, (0, 0, 3, 2), atol=1e-6)


def test_parte_aberta_junto_de_parte_fechada_nao_some():
    p = _camada(m=_junta(_caixa(5, 0, 0, 6, 1, 3), _folhas(U, 0.0, 3.0))).peca("m")
    assert not p.provisoria and len(p.aneis) == 1
    assert _comprimento_por_reta(p.segmentos) == {**LINHAS_U, ("x", 5.0): 1.0, ("x", 6.0): 1.0, ("y", 0.0): 1.0, ("y", 1.0): 1.0}


def test_malha_aberta_atrai_o_ima_tambem_depois_de_mover():
    c = _camada(u=_folhas(U, 0.0, 3.0))
    assert _comprimento_por_reta(c.segmentos()) == LINHAS_U
    assert len(c.segmentos(ocultos=("u",))) == 0
    c.transladar(["u"], (10.0, 0.0))
    assert _comprimento_por_reta(c.segmentos()) == {("x", 10.0): 2.0, ("y", 2.0): 3.0, ("x", 13.0): 2.0}


def test_folha_da_porta_continua_sem_atrair_o_ima():
    c = _camada()
    d = leve.preparar_esquadria(NV, "porta", 0.0, 0.0, 1.0, 0.0, 0.8, 0.15, True, True, 0.0, Z_C)
    c.aplicar({"porta": d})
    folha = _segs(d["segs"])
    assert len(folha) == 1 and len(c.peca("porta").segmentos) == 1
    assert len(c.segmentos()) == len(d["ar"]) and folha[0] not in _segs(c.segmentos())


# ---------- b) partes acima e abaixo, nada no plano ----------

def test_peca_com_vao_na_altura_do_corte_mostra_a_vista_da_parte_de_baixo():
    p = _camada(m=_junta(_caixa(0, 0, 0, 1, 2, 0.8), _caixa(4, 0, 2.0, 5, 1, 2.5))).peca("m")
    assert not p.provisoria and len(p.segmentos) == 0 and not p.aneis and p.hachura is None
    assert _segs(p.arestas) == _segs([(0, 0, 1, 0), (1, 0, 1, 2), (0, 2, 1, 2), (0, 0, 0, 2)])
    assert np.allclose(p.caixa, (0, 0, 1, 2), atol=1e-6)


# ---------- c) e d): ligacao com o 3D falso ----------

class _Lig:
    """Metodos reais da ligacao sobre um 3D e um modelo falsos; os calculos ficam em `fila`, na ordem do pedido."""
    _calcular, _trabalho = L.LigacaoPlanta._calcular, L.LigacaoPlanta._trabalho
    _carga_inicial, _fora_da_faixa = L.LigacaoPlanta._carga_inicial, L.LigacaoPlanta._fora_da_faixa
    _camadas_leves = L.LigacaoPlanta._camadas_leves

    def __init__(self, monkeypatch, pecas, topo, tipo="PLANTA"):
        """pecas: guid -> (malha, nivel, classe)."""
        monkeypatch.setattr(L, "niveis_das_pecas", lambda a, gs: {g: pecas[g][1] for g in gs})
        monkeypatch.setattr(L.materiais, "materiais_das_pecas", lambda a, gs: {})
        monkeypatch.setattr(L.juncoes, "pares_unidos", lambda a: frozenset())
        arq = N(by_guid=lambda g: N(is_a=lambda c=None: pecas[g][2] if c is None else pecas[g][2] == c))
        self._pr = N(sessao=N(ler=lambda espera=None: contextlib.nullcontext(arq)))
        self._params = (NV, Z_C, (0.0, topo), (0.0, 0.0, 0.0), (BAIXO, (-3.0, 0.0)))
        self._gl, self._gp, self._tipo, self._ligado, self._escala = 0, 0, tipo, True, 100.0
        self._tr, self._guarda, self._mats_guarda = threading.Lock(), {}, {}
        self._cam, self._cam_grupos, self._cam_params = {}, {}, None
        self.pecas, self.fila, self.pedidos = pecas, [], {}
        self._v = N(_caixas={g: (p[0][0].min(axis=0), p[0][0].max(axis=0)) for g, p in pecas.items()},
                    geometria_peca=self._geometria)

    def _geometria(self, g, maximo):  # como a cena real: acima do limite pedido nao ha malha
        self.pedidos[g] = maximo
        v, t = self.pecas[g][0]
        return None if len(t) > maximo else (v, t)

    def _submeter(self, fn, depois=None):
        self.fila.append(fn)

    def carregar(self):
        """[(guid -> dados) de cada calculo]; a camada final fica em self.camada."""
        self._carga_inicial()
        self.camada, passos = CAMADA_DO_TESTE(NV, Z_C, (0.0, 1.0)), []
        for fn in self.fila:
            c = fn()
            self.camada.remover(c.remover)
            self.camada.aplicar(c.preparado)
            passos.append(c.preparado)
        return passos


def _baixas():
    def cx(k, z0, z1):
        return _caixa(3.0 * k, 0, z0, 3.0 * k + 1, 1, z1)
    return {  # topo da faixa em 0,5 (menos que o corte, 1,2)
        "cruza": (cx(0, 1.0, 2.1), NV, "IfcStairFlight"),
        "cruza_por_pouco": (cx(1, 1.15, 1.9), NV, "IfcSlab"),  # base acima do topo + 0,5
        "entre": (cx(2, 0.7, 1.0), NV, "IfcFlowTerminal"),
        "acima": (cx(3, 1.3, 2.0), NV, "IfcFlowTerminal"),
        "comum": (cx(4, 0.0, 2.8), NV, "IfcWall"),
        "cruza_de_cima": (cx(5, 1.0, 2.1), OUTRO, "IfcWall"),
        "viga_de_cima": (cx(6, 0.7, 1.5), OUTRO, "IfcBeam"),
        "viga_perto": (cx(7, 0.7, 1.0), OUTRO, "IfcBeam"),
    }


CORTADAS = {"cruza", "cruza_por_pouco", "comum"}


def test_nivel_seguinte_abaixo_do_corte_nao_esconde_peca_do_nivel(monkeypatch):
    pecas = _baixas()
    lig = _Lig(monkeypatch, pecas, 0.5)
    c = lig._calcular({g: leve.Malha(*m, n, eh_viga=k == "IfcBeam") for g, (m, n, k) in pecas.items()}, (), lig._params, 0, None)
    ficou = {g for g, d in c.preparado.items() if d is not None}
    em_vista = {"entre", "viga_perto"}
    assert ficou == CORTADAS | em_vista | {"viga_de_cima", "cruza_de_cima"}  # as de cima tambem: F2-AJ-MOV
    assert {g for g in ficou if len(c.preparado[g]["aneis"]) == 1} == ficou - em_vista
    for g in em_vista:
        assert len(c.preparado[g]["segs"]) == 0 and len(c.preparado[g]["ar"]) == 4
    assert set(c.remover) == {"acima"}


def test_carga_inicial_pede_a_malha_dessas_pecas(monkeypatch):
    lig = _Lig(monkeypatch, _baixas(), 0.5)
    lig.carregar()
    todas = CORTADAS | {"entre", "viga_de_cima", "viga_perto", "cruza_de_cima"}
    assert set(lig.pedidos) == todas and set(lig.camada.guids()) == todas
    assert not any(lig.camada.peca(g).provisoria for g in lig.camada.guids())


def test_carga_inicial_pede_janela_erguida_do_nivel(monkeypatch):
    lig = _Lig(monkeypatch, {"j": (_caixa(0, 0, 1.1, 1, 0.1, 2.1), NV, "IfcWindow")}, 0.5)
    lig._carga_inicial()
    assert set(lig.pedidos) == {"j"}


def test_planta_de_forro_segue_a_mesma_regra(monkeypatch):
    pecas = _baixas()
    lig = _Lig(monkeypatch, pecas, 0.5, "FORRO")
    c = lig._calcular({g: leve.Malha(*m, n) for g, (m, n, _k) in pecas.items() if n == NV}, (), lig._params, 0, None)
    assert {g for g, d in c.preparado.items() if d is not None} == CORTADAS  # "entre" fica abaixo do corte: nao e forro


@pytest.mark.parametrize("tipo, na_tela", [("PLANTA", set()), ("FORRO", {"alta"})])
def test_nivel_alto_continua_ate_o_topo_da_faixa(monkeypatch, tipo, na_tela):
    pecas = {"alta": (_caixa(0, 0, 2.5, 1, 1, 2.9), NV, "IfcFlowTerminal"), "passou": (_caixa(3, 0, 3.1, 4, 1, 3.4), NV, "IfcFlowTerminal")}
    lig = _Lig(monkeypatch, pecas, 3.0, tipo)
    lig.carregar()
    assert set(lig.pedidos) == {"alta"} and set(lig.camada.guids()) == na_tela


# ---------- d) peca pesada ----------

L_CANTOS = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2)]
L_LADOS = [(*L_CANTOS[i], *L_CANTOS[(i + 1) % 6]) for i in range(6)]
MAIOR_VISTA = 2_000_000  # a maior peca medida tem 1,6 milhao de triangulos


def _pesada(z0, z1, n=132):
    """Solido fechado em L com as duas tampas em grade fina: mais de 200 mil triangulos, so 6 lados em planta."""
    i, j = (a.reshape(-1) for a in np.meshgrid(np.arange(2 * n), np.arange(2 * n), indexing="ij"))
    fica = (i < n) | (j < n)
    a = i[fica] * (2 * n + 1) + j[fica]
    b, c, d = a + 2 * n + 1, a + 2 * n + 2, a + 1
    topo = np.vstack([np.c_[a, b, c], np.c_[a, c, d]])
    arestas = np.vstack([topo[:, [0, 1]], topo[:, [1, 2]], topo[:, [2, 0]]])
    _, prim, vezes = np.unique(np.sort(arestas, axis=1), axis=0, return_index=True, return_counts=True)
    p, q = arestas[prim[vezes == 1]].T
    m = (2 * n + 1) ** 2
    xy = np.stack(np.meshgrid(np.arange(2 * n + 1), np.arange(2 * n + 1), indexing="ij"), axis=-1).reshape(-1, 2) / n
    v = np.vstack([np.c_[xy, np.full(m, z)] for z in (z1, z0)])
    t = np.vstack([topo, topo[:, ::-1] + m, np.c_[q, p, p + m], np.c_[q, p + m, q + m]])
    usados, t = np.unique(t, return_inverse=True)
    return v[usados], t.reshape(-1, 3)


@pytest.mark.parametrize("z1, cortada", [(0.8, False), (2.0, True)], ids=["em_vista", "cortada"])
def test_peca_pesada_sai_com_o_desenho_real_e_nao_atrasa_as_outras(monkeypatch, z1, cortada):
    malha = _pesada(0.0, z1)
    assert len(malha[1]) > 200_000
    limites = []

    class Espia(leve.CamadaLeve):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            limites.append(self.max_triangulos)
    monkeypatch.setattr(leve, "CamadaLeve", Espia)
    lig = _Lig(monkeypatch, {"pesada": (malha, NV, "IfcFurniture"), "leve": (_caixa(5, 0, 0, 6, 1, 3), NV, "IfcWall")}, 3.0)
    passos = lig.carregar()
    assert lig.pedidos["pesada"] >= MAIOR_VISTA and min(limites) >= MAIOR_VISTA
    assert "leve" in passos[0] and passos[0].get("pesada", {"prov": True})["prov"], "a pesada segurou o primeiro desenho"
    p = lig.camada.peca("pesada")
    assert not p.provisoria and len(p.aneis) == (1 if cortada else 0)
    if cortada:
        assert sorted(map(tuple, np.round(p.aneis[0], 4) + 0.0)) == sorted(L_CANTOS) and p.hachura is not None
    else:
        assert _segs(p.arestas) == _segs(L_LADOS)


def test_lote_de_edicao_com_peca_pesada_tambem_sai_real(monkeypatch):
    lig = _Lig(monkeypatch, {}, 3.0)
    d = lig._calcular({"p": leve.Malha(*_pesada(0.0, 0.8), NV)}, (), lig._params, 0, None).preparado["p"]
    assert not d["prov"] and _segs(d["ar"]) == _segs(L_LADOS)
