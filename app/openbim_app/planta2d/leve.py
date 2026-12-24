# SPDX-License-Identifier: AGPL-3.0-or-later
"""Camada leve da planta 2D: corte, aneis e arestas por peca, com indice em grade (F2-V2D-A-C2, spec §6.1).
Sem Qt e sem geometria do ifcopenshell. O corte e os aneis vem de obim_geometria (importados, nao copiados).
Thread: a CamadaLeve nao e thread-safe; calcular no fundo e aplicar so na thread da tela (a trava e do C7)."""
from __future__ import annotations

import itertools
import logging
import math
from collections import namedtuple
from dataclasses import dataclass

import numpy as np
from openbim_app.planta2d import hachura as H
from openbim_app.viewport.captura_geometria import MAX_TRIANGULOS_CAPTURA, arestas_de_malha

FOLGA_PLANO = 1e-6  # o plano de corte fica em z_c + FOLGA_PLANO (face horizontal em z_c nao some)
ESCALA_PADRAO = 100.0
MAX_TRIANGULOS_PLANTA = 2_000_000  # teto da planta (o maior movel medido tem 1,6 milhao); o 3D segue no da captura
_CELULA = 5.0  # m, lado da celula da grade
_MAX_CELULAS = 4096  # por peca; acima disso (terreno, vertice perdido a km) fica fora da grade: lista a parte
_GRADE_SOLDA = 1e-5  # mesma grade da captura; o corte exige malha soldada

_SERIE = itertools.count()
MAX_SEGMENTOS_HACHURA = 200_000  # por peca; acima disso a hachura cai para a generica e, se ainda estourar, para None
_log = logging.getLogger(__name__)


def aneis_de_segmentos(*args):  # import tardio (regra 9): a janela abre e o --selftest passa sem obim_geometria
    from obim_geometria.aneis import aneis_de_segmentos as f
    return f(*args)


def cortar_malha_no_plano(*args):
    from obim_geometria.corte_plano import cortar_malha_no_plano as f
    return f(*args)

def _linhas_do_motor(v, t, oclusores=None) -> np.ndarray:
    """Linhas (n, 4) que se veem de cima numa malha ja soldada; `oclusores` sao triangulos (m, 3, 3) das vizinhas."""
    from obim_geometria.visib_base import CONTORNO_DE_PE  # import tardio (regra 9)
    from obim_geometria.visibilidade import linhas_visiveis_multi
    ficha = CONTORNO_DE_PE.set(True)
    try:
        pols = linhas_visiveis_multi([(v, t)], angulo_graus=30.0,
                                     oclusores_extra=None if oclusores is None else [oclusores])[0]
    finally:
        CONTORNO_DE_PE.reset(ficha)
    if not len(pols):
        return np.zeros((0, 4))
    return _juntar(np.vstack([np.hstack([p[:-1], p[1:]]) for p in pols]))


def _juntar(s: np.ndarray, tol: float = 1e-5, folga: float = 1e-4) -> np.ndarray:
    """Junta trechos colineares que se tocam e tira repetidos; as pontas sao pontos originais (os cantos coincidem)."""
    # shortcut: uma passada por reta distinta (20 mil retas = 7 s no fundo); agrupar por grade se aparecer peca assim
    s = s[np.argsort(-np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]), kind="stable")]  # o mais longo da a reta
    saida = []
    while len(s):
        a, d = s[0, :2], s[0, 2:] - s[0, :2]
        d = d / np.hypot(*d)
        rel = s.reshape(-1, 2, 2) - a
        na_reta = (np.abs(rel[:, :, 1] * d[0] - rel[:, :, 0] * d[1]) <= tol).all(axis=1)
        na_reta[0] = True
        pts, pos = s[na_reta].reshape(-1, 2, 2), rel[na_reta] @ d
        ordem = np.argsort(pos, axis=1)
        linhas = np.arange(len(pos))[:, None]
        pts, pos = pts[linhas, ordem], pos[linhas, ordem]
        atual = None  # [ponta inicial, ponta final, posicao final]
        for i in np.argsort(pos[:, 0], kind="stable"):
            if atual is not None and pos[i, 0] <= atual[2] + folga:
                if pos[i, 1] > atual[2]:
                    atual[1], atual[2] = pts[i, 1], pos[i, 1]
            else:
                if atual is not None:
                    saida.append((*atual[0], *atual[1]))
                atual = [pts[i, 0], pts[i, 1], pos[i, 1]]
        saida.append((*atual[0], *atual[1]))
        s = s[~na_reta]
    return np.array(saida, float).reshape(-1, 4)


def _nada_tapa(v, t, teto) -> bool:
    """Peca prismatica (ex.: laje reta): toda aresta abaixo do topo coincide em planta com uma do topo."""
    n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    nz = np.abs(n[:, 2]) / np.maximum(np.linalg.norm(n, axis=1), 1e-30)
    if ((nz > 1e-6) & (nz < 1 - 1e-6)).any():
        return False  # face inclinada: ha contorno de curva
    ar = np.round(arestas_de_malha(v, t, teto) / _GRADE_SOLDA).astype(np.int64)
    if not len(ar):
        return False
    topo = ar[:, :, 2].min(axis=1) >= np.round(v[t, 2].max() / _GRADE_SOLDA) - 1
    plano = [frozenset(map(tuple, a)) for a in ar[:, :, :2].tolist()]
    em_cima = {p for p, alto in zip(plano, topo) if alto}
    return all(len(p) < 2 or p in em_cima for p in plano)


def _passa_por(linhas, caixas) -> np.ndarray:
    """Para cada caixa (k, 4): alguma linha (n, 4) passa por dentro dela? (encostar na borda nao conta)"""
    x0, y0, x1, y1 = (caixas + (1e-6, 1e-6, -1e-6, -1e-6)).T[:, :, None]
    ax, ay, bx, by = linhas.T[:, None, :]
    cruza = (np.minimum(ax, bx) <= x1) & (np.maximum(ax, bx) >= x0) & (np.minimum(ay, by) <= y1) & (np.maximum(ay, by) >= y0)
    lados = np.stack([(bx - ax) * (y - ay) - (by - ay) * (x - ax) for x in (x0, x1) for y in (y0, y1)])
    return (cruza & (lados.min(axis=0) <= 0) & (lados.max(axis=0) >= 0)).any(axis=1)


def _comprimento(s) -> float:
    return float(np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]).sum())


class Vizinhanca:
    """Pecas vistas de cima que se escondem entre si. Guarda as malhas: a vizinha pode ter vindo em outro calculo.
    Nao e thread-safe: um dono por vez (o fundo da ligacao, ou quem chama CamadaLeve.adicionar)."""

    def __init__(self):
        self.pecas, self.params, self.escondidos = {}, None, frozenset()

    def atualizar(self, preparado, remover=(), escondidos=()) -> dict:
        """preparado + as vizinhas cujas linhas mudaram, ja recortadas."""
        escondidos, sujas = frozenset(escondidos), []
        for g in (*remover, *(g for g, d in preparado.items() if d is None or "malha" not in d)):
            if (e := self.pecas.pop(g, None)) is not None:
                sujas.append(e["caixa"])
        for g, d in preparado.items():
            if d is not None and "malha" in d:
                if g in self.pecas:
                    sujas.append(self.pecas[g]["caixa"])
                self.pecas[g] = d
                sujas.append(d["caixa"])
        sujas += [self.pecas[g]["caixa"] for g in escondidos ^ self.escondidos if g in self.pecas]
        self.escondidos = escondidos
        saida = dict(preparado)
        if not sujas or not self.pecas:
            return saida
        guids = list(self.pecas)
        cx = np.array([self.pecas[g]["caixa"] for g in guids], float)
        tocadas = np.zeros(len(guids), bool)
        for x0, y0, x1, y1 in sujas:
            tocadas |= (cx[:, 0] <= x1) & (cx[:, 2] >= x0) & (cx[:, 1] <= y1) & (cx[:, 3] >= y0)
        # piso nao esconde (e sua sapata continua como hoje); quem esta escondido pelo usuario tambem nao
        topo = np.array([-np.inf if (e := self.pecas[g])["piso"] or g in escondidos else e["z_topo"] for g in guids])
        for i in np.nonzero(tocadas)[0]:
            g = guids[i]
            d = self.pecas[g]
            if d["como_hoje"]:  # a passada da propria peca falhou: nada some
                continue
            sel = ((topo > d["z0"] + 1e-4) & (cx[:, 0] < cx[i, 2]) & (cx[:, 2] > cx[i, 0])
                   & (cx[:, 1] < cx[i, 3]) & (cx[:, 3] > cx[i, 1]))
            sel[i] = False
            k = np.nonzero(sel)[0]
            if len(k):
                k = k[_passa_por(d["proprias"], cx[k])]
            chave = frozenset(self.pecas[guids[j]]["serie"] for j in k)
            if chave == d.get("chave"):
                continue
            rec, tapam = d["proprias"], frozenset()
            if len(k):
                try:
                    tri = np.concatenate([v[t] for v, t in (self.pecas[guids[j]]["malha"] for j in k)])
                    visto = _linhas_do_motor(*d["malha"], tri)
                    if _comprimento(visto) < _comprimento(rec) - 1e-4:  # nada tapado: ficam as linhas de antes
                        rec, tapam = visto, frozenset(guids[j] for j in k)
                except Exception:
                    _log.warning("peca %s: vizinhas ignoradas, motor falhou", g, exc_info=True)
            novo = {**d, "chave": chave, "ar": rec, "recortada": rec, "tapam": tapam}
            self.pecas[g] = novo
            if g in preparado or tapam != d["tapam"] or not np.array_equal(rec, d["recortada"]):
                saida[g] = novo
        return saida


def _soldar(v, t):
    chaves = np.round(v / _GRADE_SOLDA).astype(np.int64)
    _, prim, inv = np.unique(chaves, axis=0, return_index=True, return_inverse=True)
    return v[prim], inv.reshape(-1)[t]


Malha = namedtuple("Malha", "verts tris nivel caixa eh_piso eh_viga eh_forro eh_rodape", defaults=(None, False, False, False, False))


def escala_denominador(texto) -> float:
    """Converte '1:50', '1/50' ou '2:100' no denominador em relacao a 1; invalido devolve ESCALA_PADRAO."""
    if texto is None:
        return ESCALA_PADRAO
    partes = str(texto).strip().replace("/", ":").split(":")
    if len(partes) != 2:
        return ESCALA_PADRAO
    try:
        a, b = float(partes[0]), float(partes[1])
    except (ValueError, TypeError):
        return ESCALA_PADRAO
    if not (math.isfinite(a) and math.isfinite(b)) or a <= 0 or b <= 0:
        return ESCALA_PADRAO
    r = b / a
    return r if math.isfinite(r) and r > 0 else ESCALA_PADRAO


def _estimar_hachura(aneis, padrao, esc) -> float:
    """Limite superior barato do numero de segmentos de linhas_hachura (sem gerar nada)."""
    E = H._arestas(aneis)
    s = padrao.espacamento_mm * esc / 1000.0
    if padrao.familia not in ("linhas", "cruzado", "pontos") or not len(E) or s <= 0:
        return 0.0
    angs = padrao.angulos[:1] if padrao.familia == "pontos" else padrao.angulos
    n = 0.0
    for ang in angs:  # cada reta cruza um numero par de vezes; segmentos = cruzamentos / 2
        t = math.radians(ang)
        d = np.abs((E[:, 2:] - E[:, :2]) @ np.array([-math.sin(t), math.cos(t)]))
        n += float(np.sum(d / s + 1)) / 2
    if padrao.familia == "pontos":
        ps = padrao.passo_mm * esc / 1000.0
        if ps <= 0:
            return 0.0
        n += sum(_area_anel(a) for a in aneis) / (s * ps)
    return n


@dataclass(frozen=True)
class Peca:
    nivel: str
    segmentos: np.ndarray
    aneis: tuple
    arestas: np.ndarray
    caixa: tuple
    outro_nivel: bool
    provisoria: bool
    eixo: np.ndarray | None
    hachura: np.ndarray | None = None
    z_topo: float = 0.0
    aneis_vista: tuple = ()
    eh_viga: bool = False
    eh_rodape: bool = False  # aparece na planta, mas não atrai o ímã


def _limpar_colineares(anel: np.ndarray, tol: float = 1e-6) -> np.ndarray:
    while len(anel) > 3:
        a, b = np.roll(anel, 1, axis=0), np.roll(anel, -1, axis=0)
        d = b - a
        comp = np.hypot(d[:, 0], d[:, 1])
        cruz = np.abs(d[:, 0] * (anel[:, 1] - a[:, 1]) - d[:, 1] * (anel[:, 0] - a[:, 0]))
        dist = np.where(comp > 1e-12, cruz / np.maximum(comp, 1e-12), np.hypot(*(anel - a).T))
        ruim = dist <= tol
        ruim &= ~np.roll(ruim, 1)  # nunca dois vizinhos juntos: um depende do outro
        if not ruim.any():
            break
        anel = anel[~ruim]
    return anel


def _aneis(segs: np.ndarray) -> tuple:
    if not len(segs):
        return ()
    return tuple(_limpar_colineares(np.asarray(r, float)) for r in aneis_de_segmentos(segs)[0])


def _aneis_vista(segs: np.ndarray) -> tuple:
    try:
        return tuple(a for a in _aneis(segs) if len(a) >= 3 and _area_anel(a) > 1e-9)
    except Exception:
        return ()


def _retangulo(x0, y0, x1, y1) -> np.ndarray:
    return np.array([(x0, y0, x1, y0), (x1, y0, x1, y1), (x0, y1, x1, y1), (x0, y0, x0, y1)], float)


def _area_anel(a: np.ndarray) -> float:
    x, y = a[:, 0], a[:, 1]
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2


def _caixa_de(*grupos) -> tuple:
    pts = np.vstack([np.asarray(g, float).reshape(-1, 2) for g in grupos if len(g)])
    return (*pts.min(axis=0), *pts.max(axis=0))


def _arestas_de_vista(v: np.ndarray, t: np.ndarray, teto: int) -> np.ndarray:
    ar = arestas_de_malha(v, t, teto)[:, :, :2].reshape(-1, 4)
    ar = ar[np.hypot(ar[:, 2] - ar[:, 0], ar[:, 3] - ar[:, 1]) >= 1e-9]
    a, b = ar[:, :2], ar[:, 2:]
    troca = (a[:, 0] > b[:, 0]) | ((a[:, 0] == b[:, 0]) & (a[:, 1] > b[:, 1]))
    norm = np.where(troca[:, None], ar[:, (2, 3, 0, 1)], ar)
    _, idx = np.unique(np.round(norm, 9), axis=0, return_index=True)
    return ar[np.sort(idx)]


class CamadaLeve:
    def __init__(self, nivel, z_c, faixa, *, max_triangulos=MAX_TRIANGULOS_CAPTURA, niveis_referencia=(),
                 escala_denominador=ESCALA_PADRAO):
        self.nivel, self.z_c, self.faixa, self.max_triangulos = nivel, z_c, faixa, max_triangulos
        self.niveis_referencia = frozenset(niveis_referencia)  # nivel de baixo: entra em vista mesmo sem cruzar o plano
        self.escala_denominador = float(escala_denominador)
        if not (math.isfinite(self.escala_denominador) and self.escala_denominador > 0):
            raise ValueError("escala_denominador deve ser finito e > 0")
        self._p: dict[str, dict] = {}
        self._grade: dict[tuple, set] = {}
        self._grandes: set = set()
        self.versao = 0
        self.de_cima = True  # False na planta de forro: olha-se para cima, nada e escondido
        self.vizinhanca, self._escondidos = Vizinhanca(), frozenset()
        self._segs_cache = None
        self._centros_cache = None

    # --- indice em grade ---
    def _celulas(self, cx):
        """None quando a caixa cobre celulas demais (a memoria cresceria com a area, sem limite)."""
        i0, j0, i1, j1 = (int(np.floor(c / _CELULA)) for c in cx)
        if (i1 - i0 + 1) * (j1 - j0 + 1) > _MAX_CELULAS:
            return None
        return [(i, j) for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)]

    def _indexar(self, g, ligar):
        celulas = self._celulas(self._p[g]["caixa"])
        if celulas is None:
            (self._grandes.add if ligar else self._grandes.discard)(g)
            return
        for c in celulas:
            if ligar:
                self._grade.setdefault(c, set()).add(g)
            elif c in self._grade:
                self._grade[c].discard(g)
                if not self._grade[c]:
                    del self._grade[c]

    def _por(self, g, d):  # troca os dados da peca e refaz o indice
        if g in self._p:
            self._indexar(g, False)
        self._p[g] = d
        self._indexar(g, True)
        self.versao += 1

    def _tirar(self, g):
        if g in self._p:
            self._indexar(g, False)
            del self._p[g]
            self.versao += 1

    # --- operacoes ---
    def adicionar(self, malhas, materiais=None) -> None:
        self.aplicar(self.vizinhanca.atualizar(self.preparar(malhas, materiais), (), self._escondidos))

    def preparar(self, malhas, materiais=None) -> dict:
        """Parte pura (pode rodar no fundo): guid -> dados da peca, ou None quando a peca sai. Nao toca a camada."""
        mats = materiais or {}
        saida = {}
        for g, m in malhas.items():
            try:
                saida[g] = self._montar(m, mats.get(g))
            except Exception:  # peca ruim vira retangulo provisorio e nao derruba o lote
                logging.getLogger(__name__).warning("peca %s: corte falhou, retangulo provisorio", g, exc_info=True)
                saida[g] = self._retangulo_prov(m)
        return saida

    def aplicar(self, preparado) -> None:
        """Muda a camada (so na thread da tela) pelo funil _por/_tirar."""
        for g, d in preparado.items():
            if d is None:
                self._tirar(g)
            else:
                d["eixo"] = self._p[g]["eixo"] if g in self._p else None
                self._por(g, self._efetiva(d))

    def _efetiva(self, d) -> dict:
        """Com um tapador escondido pelo usuario, valem as linhas proprias da peca."""
        if "tapam" not in d:
            return d
        ar = d["proprias"] if d["tapam"] & self._escondidos else d["recortada"]
        return d if ar is d["ar"] else {**d, "ar": ar}

    def definir_escondidos(self, guids) -> None:
        self._escondidos = frozenset(guids)
        for g, d in list(self._p.items()):
            if (novo := self._efetiva(d)) is not d:
                self._por(g, novo)

    def linhas_inteiras(self, guid):
        """Linhas da peca sem o recorte das vizinhas (realce da selecao), ou None."""
        return self._p.get(guid, {}).get("proprias")

    def _retangulo_prov(self, m):
        v = None if m.verts is None else np.asarray(m.verts, np.float64)
        cx = m.caixa if v is None or not len(v) else (*v.min(axis=0), *v.max(axis=0))
        r = _retangulo(cx[0], cx[1], cx[3], cx[4])
        return {"nivel": m.nivel, "outro": m.nivel != self.nivel, "eixo": None, "segs": np.zeros((0, 4)),
                "aneis": (), "ar": r, "caixa": _caixa_de(r), "prov": True, "hachura": None,
                "z_topo": float(cx[5]), "aneis_vista": (), "eh_rodape": bool(getattr(m, "eh_rodape", False))}

    def _montar(self, m, mat=None):
        outro = m.nivel != self.nivel
        zp = self.z_c + FOLGA_PLANO
        v = None if m.verts is None else np.asarray(m.verts, np.float64)
        if v is None or not len(v):
            z0, z1 = m.caixa[2], m.caixa[5]
        else:
            z0, z1 = float(v[:, 2].min()), float(v[:, 2].max())
        eh_viga = bool(getattr(m, "eh_viga", False))
        cruza = z0 < zp < z1
        if outro and not cruza and m.nivel not in self.niveis_referencia and not (eh_viga and z1 > zp):
            return None
        base = {"nivel": m.nivel, "outro": outro, "eixo": None, "z_topo": float(z1), "eh_viga": eh_viga,
                "eh_rodape": bool(getattr(m, "eh_rodape", False))}
        t = None if m.tris is None else np.asarray(m.tris).reshape(-1, 3)
        if v is None or t is None or len(t) > self.max_triangulos:
            cx = m.caixa if v is None else (*v.min(axis=0), *v.max(axis=0))
            r = _retangulo(cx[0], cx[1], cx[3], cx[4])
            return {**base, "segs": np.zeros((0, 4)), "aneis": (), "ar": r, "caixa": _caixa_de(r), "prov": True,
                    "hachura": None, "aneis_vista": ()}
        if cruza:
            segs = cortar_malha_no_plano(*_soldar(v, t), zp)[2]
            if not len(segs):  # vao na altura do corte: nenhum triangulo cruza o plano, vale a vista do que esta abaixo
                z = v[t, 2]
                if not ((z.min(axis=1) < zp) & (z.max(axis=1) > zp)).any():
                    t, cruza = t[z.max(axis=1) <= zp], False
        if cruza:
            fechados, abertos = aneis_de_segmentos(segs) if len(segs) else ([], [])
            aneis = tuple(_limpar_colineares(np.asarray(r, float)) for r in fechados)
            if not any(_area_anel(a) > 1e-12 for a in aneis):
                if not abertos:
                    raise ValueError("corte sem anel com area")
                return {**base, "segs": segs, "aneis": (), "ar": np.zeros((0, 4)), "caixa": _caixa_de(segs), "prov": False,
                        "hachura": None, "aneis_vista": (), "aberta": True}  # superficie sem espessura: so a linha
            nome, cat_ifc = (mat[0], mat[1]) if mat is not None else (None, None)
            padrao = H.PADROES[H.categoria_de(nome, cat_ifc)]
            esc = self.escala_denominador
            if _estimar_hachura(aneis, padrao, esc) > MAX_SEGMENTOS_HACHURA:
                padrao = H.PADROES["generica"]
                _log.warning("hachura acima do teto de %d segmentos por peca (escala %s): padrao generico",
                             MAX_SEGMENTOS_HACHURA, esc)
            hach = (None if _estimar_hachura(aneis, padrao, esc) > MAX_SEGMENTOS_HACHURA
                    else H.linhas_hachura(aneis, padrao, esc))
            return {**base, "segs": segs, "aneis": aneis, "ar": np.zeros((0, 4)),
                    "caixa": _caixa_de(segs), "prov": False, "hachura": hach, "aneis_vista": ()}
        ar = _arestas_de_vista(v, t, self.max_triangulos)
        malha, como_hoje = None, False
        if self.de_cima and not getattr(m, "eh_forro", False) and len(t) and v[t, 2].max() <= zp:
            try:
                malha = vs, ts = _soldar(v, t)
                if not _nada_tapa(vs, ts, self.max_triangulos):
                    visto = _linhas_do_motor(vs, ts)
                    como_hoje = not len(visto)  # motor sem linha: fica o de hoje, nada some
                    ar = ar if como_hoje else visto
            except Exception:
                como_hoje = True
                _log.warning("linhas escondidas falharam: peca sai com todas as arestas", exc_info=True)
        if not len(ar):
            raise ValueError("peca sem aresta de vista")
        piso = bool(getattr(m, "eh_piso", False))
        d = {**base, "segs": np.zeros((0, 4)), "aneis": (), "ar": ar, "caixa": _caixa_de(ar), "prov": False,
             "hachura": None, "aneis_vista": _aneis_vista(ar) if piso or getattr(m, "eh_forro", False) else ()}
        if malha is not None and not outro:  # participa da vizinhanca
            d.update(malha=malha, z0=float(v[t, 2].min()), piso=piso, como_hoje=como_hoje, serie=next(_SERIE),
                     proprias=ar, recortada=ar, tapam=frozenset())
        return d

    def remover(self, guids) -> None:
        for g in guids:
            self._tirar(g)

    def trocar_provisoria(self, guid, segmentos) -> None:
        segs = np.array(segmentos, float).reshape(-1, 4)  # copia: o buffer do chamador pode mudar
        if not len(segs):
            raise ValueError("segmentos vazios; use remover")
        antigo = self._p.get(guid)
        d = {"nivel": self.nivel, "outro": False, "eixo": None, "z_topo": 0.0, "eh_viga": False} if antigo is None else \
            {k: antigo.get(k, 0.0 if k == "z_topo" else False if k in ("eh_viga", "eh_rodape") else None)
             for k in ("nivel", "outro", "eixo", "z_topo", "eh_viga", "eh_rodape")}
        self._por(guid, {**d, "segs": segs, "aneis": _aneis(segs), "ar": np.zeros((0, 4)),
                         "caixa": _caixa_de(segs), "prov": True, "hachura": None, "aneis_vista": ()})

    def transladar(self, guids, vetor) -> None:
        dx, dy = float(vetor[0]), float(vetor[1])
        for g in guids:
            if g not in self._p:
                continue
            d = dict(self._p[g])
            d["segs"] = d["segs"] + (dx, dy, dx, dy)
            d["ar"] = d["ar"] + (dx, dy, dx, dy)
            d["aneis"] = tuple(a + (dx, dy) for a in d["aneis"])
            d["aneis_vista"] = tuple(a + (dx, dy) for a in d.get("aneis_vista", ()))
            d["caixa"] = (d["caixa"][0] + dx, d["caixa"][1] + dy, d["caixa"][2] + dx, d["caixa"][3] + dy)
            d["eixo"] = None if d["eixo"] is None else d["eixo"] + (dx, dy)
            if d.get("hachura") is not None:
                d["hachura"] = d["hachura"] + (dx, dy, dx, dy)
            d["prov"] = True
            if "tapam" in d:  # movida: inteira ate o fundo refazer
                d["ar"] = d.pop("proprias") + (dx, dy, dx, dy)
                del d["tapam"]
            self._por(g, d)

    def consultar_caixa(self, xmin, ymin, xmax, ymax):
        i0, j0, i1, j1 = (int(np.floor(c / _CELULA)) for c in (xmin, ymin, xmax, ymax))
        cand = self._grandes.union(*(g for (i, j), g in self._grade.items() if i0 <= i <= i1 and j0 <= j <= j1))
        return [g for g in cand if (c := self._p[g]["caixa"])[0] <= xmax and c[2] >= xmin and c[1] <= ymax and c[3] >= ymin]

    def eixos(self, guid, linha) -> None:
        e = None if linha is None else np.asarray(linha, float).reshape(2, 2)
        if e is not None and np.linalg.norm(e[1] - e[0]) < 1e-9:
            raise ValueError("eixo de comprimento zero")
        self._p[guid]["eixo"] = e
        self.versao += 1

    def peca(self, guid):
        d = self._p.get(guid)
        if d is None:
            return None
        hach = d.get("hachura")
        return Peca(d["nivel"], d["segs"].copy(), tuple(a.copy() for a in d["aneis"]), d["ar"].copy(), tuple(d["caixa"]),
                    d["outro"], d["prov"], None if d["eixo"] is None else d["eixo"].copy(),
                    None if hach is None else hach.copy(),
                    float(d.get("z_topo", 0.0)), tuple(a.copy() for a in d.get("aneis_vista", ())),
                    bool(d.get("eh_viga", False)), bool(d.get("eh_rodape", False)))

    def guids(self):
        return list(self._p)

    def eh_referencia(self, guid) -> bool:
        d = self._p.get(guid)
        return d is not None and d["outro"] and d["nivel"] in self.niveis_referencia

    @staticmethod
    def _segmentos_de(d) -> np.ndarray:
        partes = []
        for anel in d["aneis"]:
            a = np.asarray(anel, float).reshape(-1, 2)
            if len(a) > 1 and np.allclose(a[0], a[-1]):
                a = a[:-1]
            if len(a) >= 2:
                partes.append(np.hstack([a, np.roll(a, -1, axis=0)]))
        if len(d["ar"]):
            partes.append(np.asarray(d["ar"], float).reshape(-1, 4))
        if d.get("aberta"):  # malha aberta nao tem anel: a linha do corte atrai o ima (a folha da porta nao)
            partes.append(d["segs"])
        if d["eixo"] is not None:
            partes.append(np.asarray(d["eixo"], float).reshape(1, 4))
        return np.vstack(partes) if partes else np.empty((0, 4))

    def segmentos(self, ocultos=()) -> np.ndarray:
        """Segmentos (n, 4) das pecas visiveis: um array em cache pela versao da camada."""
        if self._segs_cache is None or self._segs_cache[0] != self.versao:
            partes, faixas, n = [], {}, 0
            for g, d in self._p.items():
                if d.get("eh_rodape"):
                    continue
                seg = self._segmentos_de(d)
                if len(seg):
                    partes.append(seg)
                    faixas[g] = (n, n + len(seg))
                    n += len(seg)
            segs = np.vstack(partes) if partes else np.empty((0, 4))
            self._segs_cache = (self.versao, segs, faixas)
        _, segs, faixas = self._segs_cache
        ocultos = set(ocultos)
        if not any(g in faixas for g in ocultos):
            return segs
        mask = np.ones(len(segs), bool)
        for g in ocultos:
            if g in faixas:
                i, j = faixas[g]
                mask[i:j] = False
        return segs[mask]

    def centros(self, ocultos=()) -> list:
        """Centros dos aneis das pecas visiveis, em cache pela versao da camada."""
        if self._centros_cache is None or self._centros_cache[0] != self.versao:
            todos = [(g, c) for g, d in self._p.items() for c in centros_de((*d["aneis"], *d.get("aneis_vista", ())))]
            self._centros_cache = (self.versao, todos)
        ocultos = set(ocultos)
        return [c for g, c in self._centros_cache[1] if g not in ocultos]


def centros_de(aneis) -> list:
    out = []
    for anel in aneis:
        a = np.asarray(anel, float).reshape(-1, 2)
        if len(a) > 1 and np.allclose(a[0], a[-1]):
            a = a[:-1]
        if len(a) >= 3:
            out.append((float(a[:, 0].mean()), float(a[:, 1].mean())))
    return out


def retangulo_parede(p1, p2, espessura, linha, camadas=None, invertida=False) -> np.ndarray:
    """4 lados do corpo da parede; mesmo lado e deslocamento de paredes._gravar."""
    from openbim_app.paredes import recuo
    a, b = np.asarray(p1, float), np.asarray(p2, float)
    comp = np.linalg.norm(b - a)
    if comp < 1e-9:
        raise ValueError("parede de comprimento zero")
    u = (b - a) / comp
    n = np.array((-u[1], u[0]))  # normal a esquerda de p1->p2
    off = recuo(camadas or (("", espessura, "estrutura"),), linha, invertida)
    c = [a + n * off, b + n * off, b + n * (off + espessura), a + n * (off + espessura)]
    return np.array([(*c[i], *c[(i + 1) % 4]) for i in range(4)], float)


def simbolo_esquadria_segs(cat, cx, cy, ux, uy, larg, esp, ab_esq, dob_ini) -> tuple[np.ndarray, np.ndarray]:
    """(segs_corte, segs_vista) 2D para porta (folha 90 + arco; ou fechada se None) e janela (2 linhas finas)."""
    nx, ny = -uy, ux
    if cat == "porta":
        if ab_esq is not None and dob_ini is not None:
            s_h = -larg / 2.0 if dob_ini else larg / 2.0
            hx, hy = cx + s_h * ux, cy + s_h * uy
            lado = 1.0 if ab_esq else -1.0
            ax, ay = hx + lado * larg * nx, hy + lado * larg * ny
            segs = np.array([[hx, hy, ax, ay]], float)
            ang0 = math.atan2(-s_h * uy, -s_h * ux)
            ang1 = math.atan2(lado * ny, lado * nx)
            da = (ang1 - ang0 + math.pi) % (2.0 * math.pi) - math.pi
            n_seg = 16
            pts = [(hx + larg * math.cos(ang0 + da * i / n_seg), hy + larg * math.sin(ang0 + da * i / n_seg))
                   for i in range(n_seg + 1)]
            ar = np.array([[pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]] for i in range(n_seg)], float)
            return segs, ar
        p0x, p0y = cx - (larg / 2.0) * ux, cy - (larg / 2.0) * uy
        p1x, p1y = cx + (larg / 2.0) * ux, cy + (larg / 2.0) * uy
        return np.array([[p0x, p0y, p1x, p1y]], float), np.zeros((0, 4), float)
    off = min(0.03, max(0.01, float(esp) * 0.25))
    p0x, p0y = cx - (larg / 2.0) * ux, cy - (larg / 2.0) * uy
    p1x, p1y = cx + (larg / 2.0) * ux, cy + (larg / 2.0) * uy
    ar = np.array([[p0x + d * nx, p0y + d * ny, p1x + d * nx, p1y + d * ny] for d in (-off, off)], float)
    return np.zeros((0, 4), float), ar


def preparar_esquadria(nivel_ativo, cat, cx, cy, ux, uy, larg, esp, ab_esq, dob_ini, peitoril_abs, z_c):
    """Entrada pronta para CamadaLeve.aplicar, ou None quando janela alta fica oculta acima de z_c."""
    if cat == "janela" and peitoril_abs > z_c + 1e-6:
        return None
    segs, ar = simbolo_esquadria_segs(cat, cx, cy, ux, uy, larg, esp, ab_esq, dob_ini)
    return {
        "nivel": nivel_ativo, "outro": False, "eixo": None,
        "segs": segs, "aneis": (), "ar": ar, "caixa": _caixa_de(segs, ar),
        "prov": False, "z_topo": float(peitoril_abs), "aneis_vista": (), "eh_viga": False,
    }


def z_corte(ifc, gid_vista, desl_z) -> float:
    """z_c local = Planta.altura_corte do gerar_planta menos o deslocamento z da cena."""
    import ifcopenshell.util.unit
    from openbim_app import vistas_ifc
    from openbim_app.desenho.planta import _altura_corte, _origem_pavimento
    from openbim_app.desenho.selecao import SelecaoInvalida, _resolver_pavimento
    tipo = vistas_ifc.ler_vista(ifc, gid_vista).get("tipo")
    if tipo not in ("PLANTA", "FORRO"):
        raise SelecaoInvalida(f"Vista {gid_vista} nao e do tipo PLANTA (tipo={tipo})")
    anot = ifc.by_guid(gid_vista)
    pav = _resolver_pavimento(ifc, anot, None)
    if pav is None:
        raise SelecaoInvalida(f"vista {gid_vista} sem pavimento")
    if getattr(pav, "Elevation", None) is None:
        raise SelecaoInvalida(f"Pavimento {pav.Name or pav.GlobalId} sem cota (Elevation)")
    escala = float(ifcopenshell.util.unit.calculate_unit_scale(ifc))
    return _origem_pavimento(ifc, pav)[2] * escala + _altura_corte(ifc, anot) - float(desl_z)
