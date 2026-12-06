# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N1: pedidos novos da `Cena` para a captura (acertos, visiveis, geometria, projetar). Nao editar na
implementacao. Spec F1-S07 secoes 1.2, 2 e 6 (N1).

API exigida (nomes fixados aqui; ponte C++/Python `obimcore.Cena`). Todos (menos `geometria`) usam a camera, o tamanho,
o `perto` e a escala (dpr) do ULTIMO quadro apresentado, como `selecionar` e `raio`; antes do 1o quadro: `ValueError`.
Coordenadas sempre no espaco LOCAL (sem o `deslocamento` do lote; nunca somado).
- `Cena.acertos(pixels)`: `pixels` float (N, 2) em pixels logicos, N <= 64 (N = 0: lista vazia). Devolve lista de N itens, na ordem:
  `None` ou `(guid, (x, y, z))`, igual bit a bit a `selecionar(x, y)` e `ponto_em(x, y)` em cada pixel (ocultos e corte
  valem). Pixel fora da janela: `None` (sem erro). Lote sem tabela de objetos: guid `""` com o ponto. NaN/infinito,
  forma errada (ex.: (N, 3)) ou N > 64: `ValueError`.
- `Cena.visiveis(pontos)`: `pontos` float (N, 3), N <= 256 (mesma validacao de `acertos`). Lista de N bool. Verdadeiro
  quando: o ponto esta na regiao mantida pelo corte (cada plano >= -(1e-4 + 1e-6*L)); esta a frente do plano `perto`; e
  o raio da camera ate o ponto nao acerta triangulo (ocultos e corte valem; peca TRANSPARENTE tapa) com t < L - tol,
  L = distancia camera-ponto, tol = 1e-3 + 1e-4*L m. Camera em cima do ponto (L < 1e-9): falso.
- `Cena.geometria(guid, max_triangulos)`: `None` (mais de `max_triangulos`) ou `(pontos float64 (n, 3), triangulos
  uint32 (m, 3))`, juntando todas as entradas do GUID em todos os lotes, indices reajustados, sem deslocamento. GUID
  desconhecido, depois de `limpar()` ou removido por `atualizar`: `ValueError`. Copia nova a cada chamada.
- `Cena.projetar(pontos)`: float64 (N, 2) em pixels LOGICOS; inverso de `raio_do_pixel` (45 graus vertical, Z para cima,
  dpr). Ponto atras da camera ou no plano dela: NaN. N <= 4096; N maior ou forma errada: `ValueError`.

Guarda: pula so sem o modulo `obimcore` (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1 vira
falha. Metodo novo ausente = FALHA (AttributeError no subprocesso; nao pula). Cada caso grafico roda em subprocesso xvfb.

Mutantes que este oraculo mata:
- acertos ignora corte ou ocultos, guid None no lote sem tabela, erro no pixel fora, sem limite de 64 -> test_acertos
- visiveis sem tolerancia (ponto sobre a face ou 0,5 mm atras sai falso) -> test_visiveis
- visiveis com deslocamento somado (ponto de tras sai verdadeiro: o raio vai a 7500 km) -> test_visiveis
- visiveis: oculta tapa, cortada tapa, transparente nao tapa, ignora `perto` ou o corte do proprio ponto -> test_visiveis
- geometria sem reajuste de indice no 2o lote (ou sem descontar o 1o vertice), com deslocamento somado, teto errado
  (11/12), sem ValueError depois de limpar/atualizar -> test_geometria
- projetar sem dpr (devolve pixel fisico com escala 1,25 e 1,5) -> test_projetar; ponto atras da camera sem NaN -> idem
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso: o modulo nativo entra antes do Qt (ordem de test_s04_selecao_c)
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
    import ifcopenshell, obimcore  # noqa: E401,F401

import importlib.util
import os
import shutil
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from obrigatorio import pular
from test_f1_s02_n9b_oraculo import CAM_SEP, CAM_SEP2, GA, GB, GC, SEPARADAS, _lote, _paleta
from test_f1_s06_n2_oraculo import _apresentar, _cena, _imagem, _pos_camera, _recusa

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"
GD, GE = "D" * 22, "E" * 22
DESL = np.array([500000.0, 7500000.0, 100.0])
CUBO = ((0.1, 0.3, 0.2), (1.1, 1.3, 1.2))  # cubo de 1 m fora da grade inteira (float32 arredonda)
PLACA = ((-3.0, -1.6, -3.0), (5.0, -1.4, 5.0))  # entre a camera de CAM_CUBO e o cubo
CAM_CUBO = ((0.6, 0.8, 0.7), 6.0, -70.0, 20.0)  # ve as faces +x, -y e +z do cubo


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: acertos / visiveis / geometria / projetar (F1-S07-N1) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N1 NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_regua_cenas_com_api_de_hoje(nativo):
    """Roda HOJE (so API existente): cenas sobem com deslocamento, corte e oculto mudam a selecao na grade, a placa tapa
    o cubo e `dados_lote` guarda as posicoes montadas (local, float32)."""
    assert _caso("regua")["ok"]


def test_acertos(nativo):
    """Grade inteira em lotes de 64: igual a selecionar/ponto_em bit a bit (sem corte, com corte, com oculto, com
    transparente); fora da janela None; lote sem tabela da guid ""; NaN, forma (N, 3) e N = 65 dao ValueError."""
    assert _caso("acertos")["ok"]


def test_projetar(nativo):
    """projetar(ponto_em(x, y)) volta a (x, y) (< 0,5 px) com escala 1, 1,25 e 1,5; atras/no plano da camera NaN."""
    assert _caso("projetar")["ok"]


def test_visiveis(nativo):
    """Cubo de 1 m com deslocamento: frente/sobre a face/0,5 mm atras verdadeiro; tras e 5 cm atras falso; placa
    oculta e cortada nao tapam, transparente tapa; corte, atras da camera, antes do `perto`: falso."""
    assert _caso("visiveis")["ok"]


def test_geometria(nativo):
    """Cubo e peca em dois lotes: triangulos do lote, sem deslocamento; teto; ValueError depois de limpar/atualizar."""
    assert _caso("geometria")["ok"]


# ---------- auxiliares (rodam no subprocesso, sob tela virtual) ----------
def _com_desl(lt): return replace(lt, deslocamento=DESL.copy())  # noqa: E704


def _cena_cubo(c):
    yield from _cena(c, [_com_desl(_lote({GD: CUBO, GB: PLACA}, dict(zip((GD, GB), _paleta()[:2])), 0))])


def _logico(c, w):
    larg, alt, _ = c.capturar()
    dpr = float(w.devicePixelRatio())
    return float(larg) / dpr, float(alt) / dpr


def _grade(lg, al, passo=3.0):
    xs, ys = np.arange(0.5, lg, passo), np.arange(0.5, al, passo)
    return np.array([(x, y) for y in ys for x in xs], float)


def _esperado(c, x, y):
    g, p = c.selecionar(x, y), c.ponto_em(x, y)
    return None if p is None else ("" if g is None else g, p)


def _conferir_acertos(c, px):
    """Compara acertos com selecionar/ponto_em pixel a pixel; devolve quantos acertaram cada guid."""
    conta = Counter()
    for i in range(0, len(px), 64):
        bloco = px[i:i + 64]
        got = c.acertos(bloco)
        assert len(got) == len(bloco), f"acertos devolveu {len(got)} itens para {len(bloco)} pixels"
        for (x, y), r in zip(bloco, got):
            esp = _esperado(c, float(x), float(y))
            assert _igual(r, esp), f"acertos({x}, {y}) = {r!r}, esperado {esp!r}"
            conta[esp and esp[0]] += 1
    return conta


def _igual(r, esp):
    return r is None if esp is None else (r is not None and r[0] == esp[0] and tuple(r[1]) == esp[1])


def _contar_sel(c, px): return Counter(c.selecionar(float(x), float(y)) for x, y in px)  # noqa: E704


def _frente(cam):
    pos = _pos_camera(cam)
    return pos, (np.array(cam["alvo"], float) - pos) / np.linalg.norm(np.array(cam["alvo"], float) - pos)


def _f32(p): return np.asarray(p, np.float32).astype(np.float64)  # noqa: E704


# ---------- casos (rodam no subprocesso, sob tela virtual) ----------
def c_regua(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    lt = _com_desl(_lote(SEPARADAS, cores, 0))
    yield from _cena(c, [lt])
    yield from _imagem(c, CAM_SEP)
    px = _grade(*_logico(c, w))
    base = _contar_sel(c, px)
    assert all(base.get(g, 0) >= 20 for g in SEPARADAS) and base.get(None, 0) >= 20, f"regua: grade fraca {base}"
    c.definir_corte([(1.0, 0.0, 0.0, -1.0), (-1.0, 0.0, 0.0, 11.0)])
    yield from _apresentar(c)
    corte = _contar_sel(c, px)
    assert base[GA] - corte.get(GA, 0) >= 20 and base[GC] - corte.get(GC, 0) >= 20, f"regua: corte nao muda {corte}"
    c.definir_corte([])
    c.definir_ocultos([GB])
    yield from _apresentar(c)
    assert _contar_sel(c, px).get(GB, 0) == 0, "regua: oculto continua selecionavel"
    c.definir_ocultos([])

    yield from _cena_cubo(c)
    yield from _imagem(c, CAM_CUBO)
    larg, alt = _logico(c, w)
    assert c.selecionar(larg / 2, alt / 2) == GB, "regua: a placa nao tapa o cubo no centro da vista"
    c.definir_ocultos([GB])
    yield from _apresentar(c)
    assert c.selecionar(larg / 2, alt / 2) == GD, "regua: sem a placa, o centro da vista nao e o cubo"
    yield from _cena(c, _lotes_geometria())  # mesmo GUID em dois lotes: os dois entram (contagem conferida em _cena)
    res["ok"] = True
    c.parar()


def c_acertos(res):
    from test_s04_viewport import novo
    from openbim_app.viewport.formato_malha import DTYPE_OBJETO
    c, w, _ = novo(0)
    _recusa(lambda: c.acertos(np.array([[10.0, 10.0]])), "acertos antes do 1o quadro")

    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_com_desl(_lote(SEPARADAS, cores, 0))])
    for cam in (CAM_SEP, CAM_SEP2):
        yield from _imagem(c, cam)
        px = _grade(*_logico(c, w))
        conta = _conferir_acertos(c, px)
        assert all(conta.get(g, 0) >= 20 for g in SEPARADAS), f"regua: poucos acertos {conta}"
    yield from _imagem(c, CAM_SEP)
    c.definir_corte([(1.0, 0.0, 0.0, -1.0), (-1.0, 0.0, 0.0, 11.0)])
    yield from _apresentar(c)
    _conferir_acertos(c, px)
    c.definir_corte([])
    c.definir_ocultos([GB])
    yield from _apresentar(c)
    assert GB not in _conferir_acertos(c, px), "acertos achou peca oculta"
    c.definir_ocultos([])
    c.definir_transparencias({GA: 0.4})
    yield from _apresentar(c)
    _conferir_acertos(c, px)
    c.definir_transparencias({})

    # Fora da janela: None, sem erro, e os pixels validos do mesmo lote seguem certos
    lg, al = _logico(c, w)
    misto = np.array([[-1.0, 10.0], [10.0, -1.0], [lg + 1.0, 10.0], [10.0, al + 1.0], [lg / 2, al / 2], [3.5, 3.5]])
    got = c.acertos(misto)
    assert list(got[:4]) == [None] * 4, f"pixel fora da janela deve dar None: {got[:4]!r}"
    for (x, y), r in zip(misto[4:], got[4:]):
        assert _igual(r, _esperado(c, float(x), float(y))), f"pixel valido junto de pixel fora: {r!r}"

    # Limites e validacao: 64 aceita; 65, NaN, infinito e forma (N, 3) recusam
    assert len(c.acertos(np.full((64, 2), 5.0))) == 64 and list(c.acertos(np.zeros((0, 2)))) == []
    for nome, arr in (("N=65", np.full((65, 2), 5.0)), ("NaN", np.array([[np.nan, 5.0]])),
                      ("inf", np.array([[5.0, np.inf]])), ("forma (N, 3)", np.full((4, 3), 5.0))):
        _recusa(lambda a=arr: c.acertos(a), f"acertos {nome}")

    # Lote sem tabela de objetos: guid "" com o ponto (selecionar da None, ponto_em da o ponto)
    sem = replace(_lote({GE: ((0, 0, 0), (2, 2, 2))}, {GE: _paleta()[0]}, 0), objetos=np.zeros(0, DTYPE_OBJETO))
    yield from _cena(c, [_com_desl(sem)])
    yield from _imagem(c, ((1.0, 1.0, 1.0), 8.0, -90.0, 10.0))
    lg, al = _logico(c, w)
    p = c.ponto_em(lg / 2, al / 2)
    assert p is not None and c.selecionar(lg / 2, al / 2) is None, "regua: lote sem tabela"
    r = c.acertos(np.array([[lg / 2, al / 2]]))[0]
    assert r is not None and r[0] == "" and tuple(r[1]) == p, f"lote sem tabela: esperado ('', {p}), deu {r!r}"
    res["ok"] = True
    c.parar()


def c_projetar(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    _recusa(lambda: c.projetar(np.array([[0.0, 0.0, 0.0]])), "projetar antes do 1o quadro")
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_com_desl(_lote(SEPARADAS, cores, 0))])
    for cam, escala in ((CAM_SEP, None), (CAM_SEP2, None), (CAM_SEP2, 1.25), (CAM_SEP, 1.5)):  # escala fica na Cena: por ultimo
        if escala:
            c.definir_escala_teste(escala)
        yield from _imagem(c, cam)
        lg, al = _logico(c, w)
        r = escala or 1.0
        px = _grade(lg * float(w.devicePixelRatio()) / r, al * float(w.devicePixelRatio()) / r, passo=3.0)
        pares = [((x, y), c.ponto_em(float(x), float(y))) for x, y in px]
        pares = [(xy, p) for xy, p in pares if p is not None]
        assert len(pares) >= 60, f"regua: poucos pixels sobre pecas ({len(pares)})"
        got = np.asarray(c.projetar(np.array([p for _, p in pares], float)))
        assert got.shape == (len(pares), 2) and got.dtype == np.float64, f"projetar: forma/tipo {got.shape} {got.dtype}"
        erro = np.abs(got - np.array([xy for xy, _ in pares])).max()
        assert erro < 0.5, f"projetar(ponto_em(x, y)) longe de (x, y): {erro:.3f} px (escala {r})"

    cam = c.camera()
    pos, f = _frente(cam)
    lado = np.cross(f, (0.0, 0.0, 1.0))
    lado /= np.linalg.norm(lado)
    atras = np.asarray(c.projetar(np.array([pos - 3.0 * f, pos + 2.0 * lado, pos + 4.0 * f + 0.5 * lado])))
    assert np.isnan(atras[0]).all(), f"ponto atras da camera deve dar NaN: {atras[0]}"
    assert np.isnan(atras[1]).all(), f"ponto no plano da camera deve dar NaN: {atras[1]}"
    assert np.isfinite(atras[2]).all(), f"ponto a frente da camera deve dar numero: {atras[2]}"
    assert np.asarray(c.projetar(np.zeros((4096, 3)))).shape == (4096, 2)
    _recusa(lambda: c.projetar(np.zeros((4097, 3))), "projetar N=4097")
    _recusa(lambda: c.projetar(np.zeros((3, 2))), "projetar forma (N, 2)")
    res["ok"] = True
    c.parar()


def c_visiveis(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    _recusa(lambda: c.visiveis(np.array([[0.0, 0.0, 0.0]])), "visiveis antes do 1o quadro")
    yield from _cena_cubo(c)
    c.definir_ocultos([GB])
    yield from _imagem(c, CAM_CUBO)
    (x0, y0, z0), (x1, y1, z1) = CUBO
    v = lambda pts: [bool(b) for b in c.visiveis(np.asarray(pts, float))]  # noqa: E731

    frente, tras = _f32((x1, y0, z1)), _f32((x0, y1, z0))  # canto das 3 faces vistas; canto oposto
    assert v([frente, tras]) == [True, False], "vertice da frente deve ser visivel e o de tras nao"
    rng = np.random.default_rng(7)
    uv = rng.uniform(0.05, 0.95, (40, 2))
    a, b = _f32((x0, y0, z0)), _f32((x1, y0, z1))  # face -y (y = y0), arredondada como no lote
    sobre = [_f32((a[0] + u * (b[0] - a[0]), a[1], a[2] + t * (b[2] - a[2]))) for u, t in uv]
    sobre += [_f32((_f32(x1)[()], _f32(y0)[()] + u, _f32(z0)[()] + t)) for u, t in uv[:20]]  # face +x
    assert all(v(sobre)), "ponto sobre face vista (float32) deve ser visivel (tolerancia)"
    meio_mm = [p + (0.0, 0.0005, 0.0) for p in sobre[:20]]  # 0,5 mm atras da face -y: dentro da tolerancia
    assert all(v(meio_mm)), "ponto 0,5 mm atras da face vista deve ser visivel (tol = 1e-3 + 1e-4 L)"
    cinco_cm = [p + (0.0, 0.05, 0.0) for p in sobre[:20]] + [_f32((x0 + 0.5, y0 + 0.5, z1 - 0.05))]
    assert not any(v(cinco_cm)), "ponto 5 cm atras de face vista deve ser falso"

    # Placa: com ela a mostra, tapa; oculta nao tapa; transparente tapa; cortada nao tapa e ponto dentro dela e falso
    c.definir_ocultos([])
    yield from _apresentar(c)
    assert v([frente]) == [False], "regua/visiveis: a placa visivel deve tapar o vertice da frente"
    c.definir_transparencias({GB: 0.4})
    yield from _apresentar(c)
    assert v([frente]) == [False], "peca transparente deve tapar (igual ao clique de selecao)"
    c.definir_transparencias({})
    c.definir_ocultos([GB])
    yield from _apresentar(c)
    assert v([frente]) == [True], "peca oculta nao deve tapar"
    c.definir_ocultos([])
    c.definir_corte([(0.0, 1.0, 0.0, 1.0)])  # mantem y >= -1: remove a placa inteira
    yield from _apresentar(c)
    livre = (x1 - 0.2, -1.0, z1 - 0.2)
    assert v([frente, (1.0, -1.5, 1.0)]) == [True, False], "parte cortada nao tapa; ponto dentro dela e falso"
    assert v([livre, (livre[0], -1.00005, livre[2]), (livre[0], -1.001, livre[2])]) == [True, True, False], (
        "ponto no plano do corte (tolerancia 1e-4) visivel; 1 mm fora do corte falso")
    c.definir_corte([])
    yield from _apresentar(c)

    # Camera: atras, antes do plano `perto` e em cima do ponto: falso; meio metro a frente no vazio: verdadeiro
    pos, f = _frente(c.camera())
    assert v([pos - 2.0 * f, pos + 0.01 * f, pos, pos + 0.5 * f]) == [False, False, False, True], (
        "atras da camera, antes do perto e na camera: falso; a frente no vazio: verdadeiro")
    assert len(v(np.zeros((256, 3)) + pos + 0.5 * f)) == 256 and v(np.zeros((0, 3))) == []
    for nome, arr in (("N=257", np.zeros((257, 3))), ("NaN", np.array([[np.nan, 0.0, 0.0]])),
                      ("inf", np.array([[0.0, np.inf, 0.0]])), ("forma (N, 2)", np.zeros((3, 2)))):
        _recusa(lambda a=arr: c.visiveis(a), f"visiveis {nome}")
    res["ok"] = True
    c.parar()


def _tris_do_lote(lt, guid):
    o = lt.objetos[[bytes(g).decode() for g in lt.objetos["guid"]].index(guid)]
    ids = lt.indices[int(o["primeiro_indice"]):int(o["primeiro_indice"]) + int(o["n_indices"])]
    return lt.vertices["pos"][ids].astype(np.float64).reshape(-1, 3, 3)


def _chaves(tris):  # multiconjunto de triangulos, sem depender da ordem nem do vertice inicial
    return sorted(tuple(sorted(map(tuple, np.asarray(t, float)))) for t in tris)


def _conferir_geo(r, esperados, nome):
    assert r is not None, f"{nome}: geometria devolveu None"
    pts, tri = r
    pts, tri = np.asarray(pts), np.asarray(tri)
    assert pts.dtype == np.float64 and pts.ndim == 2 and pts.shape[1] == 3, f"{nome}: pontos {pts.dtype} {pts.shape}"
    assert tri.dtype == np.uint32 and tri.ndim == 2 and tri.shape[1] == 3, f"{nome}: triangulos {tri.dtype} {tri.shape}"
    assert len(tri) == len(esperados) and int(tri.max()) < len(pts), f"{nome}: {len(tri)} triangulos"
    assert _chaves(pts[tri]) == _chaves(esperados), f"{nome}: triangulos reconstruidos diferem dos do lote"
    return pts


def _lotes_geometria():
    cores = dict(zip((GD, GA, GB, GC), (*_paleta(), _paleta()[0])))
    l0 = _com_desl(_lote({GD: CUBO, GA: ((2.0, 0.0, 0.0), (3.0, 1.0, 1.0))}, cores, 0))
    l1 = _com_desl(_lote({GB: ((5.0, 0.0, 0.0), (6.0, 1.0, 1.0)), GC: ((8.0, 0.0, 0.0), (9.0, 1.0, 1.0)),
                          GA: ((2.5, 3.0, 0.5), (4.0, 5.0, 2.5))}, cores, 1))  # GA no 2o lote: 1o vertice 48
    return [l0, l1]


def c_geometria(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    l0, l1 = _lotes_geometria()
    yield from _cena(c, [l0, l1])

    pts = _conferir_geo(c.geometria(GD, 12), _tris_do_lote(l0, GD), "cubo")
    assert np.abs(pts).max() < 10.0, "geometria somou o deslocamento"
    assert c.geometria(GD, 11) is None, "cubo de 12 triangulos com teto 11 deve dar None"
    esp_a = np.concatenate([_tris_do_lote(l0, GA), _tris_do_lote(l1, GA)])
    _conferir_geo(c.geometria(GA, 24), esp_a, "peca em dois lotes")
    assert c.geometria(GA, 23) is None, "peca de 24 triangulos com teto 23 deve dar None"

    r1, r2 = c.geometria(GD, 100), c.geometria(GD, 100)
    assert not np.shares_memory(np.asarray(r1[0]), np.asarray(r2[0])), "geometria deve devolver copia nova"

    _recusa(lambda: c.geometria("Z" * 22, 100), "geometria de GUID desconhecido")
    c.atualizar(None, [GD])
    yield from _apresentar(c)
    _recusa(lambda: c.geometria(GD, 100), "geometria de GUID removido por atualizar")
    _conferir_geo(c.geometria(GA, 100), esp_a, "peca em dois lotes depois de atualizar outra")
    c.limpar()
    _recusa(lambda: c.geometria(GA, 100), "geometria depois de limpar")
    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
