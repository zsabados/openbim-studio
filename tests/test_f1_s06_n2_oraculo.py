# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S06-N2: pick com corte, Cena.raio e Cena.ponto_em no motor nativo `obimcore`. Nao editar na implementacao.

API exigida (nomes fixados aqui; ponte C++/Python `obimcore.Cena`):
- `Cena.selecionar(x, y)`: aplica o corte ativo ao raio `[tmin, tmax]` pelos semiespacos. Candidato com entrada da
  caixa > `tmax` e descartado; acerto de triangulo fora de `[tmin, tmax]` e ignorado. Clicar na regiao removida acerta
  a peca de tras, a face interna ou `None`. Peca transparente cortada continua clicavel na parte mantida.
- `Cena.raio(x, y) -> tuple[tuple[float, float, float], tuple[float, float, float]]`:
  devolve `(origem, direcao)` usando a mesma camera, tamanho, `perto` e dpr do ultimo quadro apresentado. `origem` e
  a posicao da camera (conferida com `camera()`), `direcao` e unitaria e no centro da janela aponta para `alvo`.
  Levanta `ValueError` fora da janela, com NaN/infinito ou antes do 1o quadro apresentado. Nao depende do corte.
- `Cena.ponto_em(x, y) -> tuple[float, float, float] | None`:
  devolve `(x, y, z)` do acerto mais perto (mesmas regras de `selecionar`: ocultos e corte valem) ou `None` no fundo.
  Levanta `ValueError` fora da janela, com NaN/infinito ou antes do 1o quadro apresentado.

Guarda: pula so sem o modulo `obimcore` (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1 vira
falha. Metodo novo ausente = FALHA (nao pula). Cada caso grafico roda em subprocesso xvfb.

Mutantes que este oraculo mata:
- pick ignora corte -> test_grade_pixels_com_corte_e_regiao_removida, test_mutantes_caixa_recortada_e_tmax
- so a caixa candidata recortada (acerto dentro da caixa mas fora do corte) -> test_mutantes_caixa_recortada_e_tmax
- tmax sem uso -> test_mutantes_caixa_recortada_e_tmax
- raio sem origem na camera, direcao nao unitaria, centro nao aponta para o alvo ou sem ValueError -> test_cena_raio
- ponto_em impreciso, nao devolve None no fundo ou ignora ocultos/corte -> test_cena_ponto_em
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
from pathlib import Path

import numpy as np
import pytest
from obrigatorio import pular
from test_f1_s02_n9b_oraculo import (CAM_FRENTE, CAM_SEP, CAM_SEP2, FRENTE, GA, GB, GC, SEPARADAS,
                                     _erodir, _lote, _mascaras, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: pick com corte / raio / ponto_em (F1-S06-N2) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N2 NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_grade_pixels_com_corte_e_regiao_removida(nativo):
    """Grade de pixels com GA, GB, GC de cores distintas e corte ligado: selecionar bate com a cor na captura
    em cada ponto da grade; clique na regiao removida acerta a peca de tras ou None (inclusive transparente)."""
    assert _caso("grade_corte")["ok"]


def test_mutantes_caixa_recortada_e_tmax(nativo):
    """Mata mutantes: (1) so a caixa candidata recortada com plano inclinado (acerto dentro da AABB mas fora do corte)
    e (2) tmax sem uso (plano que remove tudo atras de um limite de distancia)."""
    assert _caso("mutantes_pick")["ok"]


def test_cena_raio(nativo):
    """Cena.raio(x, y): ValueError antes do 1o quadro e fora da janela; origem = posicao da camera; direcao unitaria;
    raio do centro aponta para o alvo; independe do corte."""
    assert _caso("raio")["ok"]


def test_cena_ponto_em(nativo):
    """Cena.ponto_em(x, y): ponto sobre face conhecida (erro < 1e-4), None no fundo, respeita ocultos e corte,
    e ValueError antes do 1o quadro e fora da janela."""
    assert _caso("ponto_em")["ok"]


# ---------- auxiliares (rodam no subprocesso, sob tela virtual) ----------
def _apresentar(c, n=3):
    from test_s04_viewport import agora, esperar, quadros
    t0 = agora()
    ok = yield from esperar(lambda: len(quadros(c, t0)) >= n, 6000)
    assert ok, "regua: a cena parou de apresentar quadros"


def _imagem(c, cam):
    from test_s04_viewport import captura
    c.definir_camera(alvo=cam[0], distancia=cam[1], azimute=cam[2], elevacao=cam[3])
    yield from _apresentar(c)
    return captura(c)[..., :3].copy()


def _cena(c, lotes):
    from test_s04_viewport import esperar
    c.limpar()
    for lt in lotes:
        c.adicionar_lote(lt)
    n = sum(int(lt.indices.size) // 3 for lt in lotes)
    assert (yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == n, 8000)), "regua: lote nao subiu"
    yield from _apresentar(c)


def _recusa(acao, nome):
    try:
        acao()
    except ValueError:
        return
    raise AssertionError(f"{nome}: esperado ValueError")


def _pos_camera(cam):
    alvo = np.array(cam["alvo"], float)
    az = np.radians(float(cam["azimute"]))
    el = np.radians(float(cam["elevacao"]))
    para = np.array([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)])
    return alvo + float(cam["distancia"]) * para


def _grade_varredura(c, img, cores, dpr, passo=4, borda=2):
    ms = _mascaras(img, cores)
    fundo = np.abs(img.astype(int) - img[0, 0].astype(int)).max(axis=2) <= 6
    alvos = [(g, _erodir(ms[g], borda)) for g in cores] + [(None, _erodir(fundo, borda + 1))]
    for esperado, m in alvos:
        ys, xs = np.nonzero(m)
        assert len(ys) >= 20, f"regua: mascara insuficiente para {esperado}"
        sel = (ys % passo == 0) & (xs % passo == 0)
        if not sel.any():
            sel[0] = True
        for x, y in zip(xs[sel], ys[sel]):
            got = c.selecionar((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr)
            assert got == esperado, f"selecionar({x}, {y}) = {got!r}, esperado {esperado!r}"


# ---------- casos (rodam no subprocesso, sob tela virtual) ----------
def c_grade_corte(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    dpr = float(w.devicePixelRatio())

    # 1) Grade com GA, GB, GC de cores distintas e corte ligado (corta GA à esquerda e GC à direita)
    cores_sep = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores_sep, 0)])
    base_sep = yield from _imagem(c, CAM_SEP)
    ms_base = _mascaras(base_sep, cores_sep)
    col = np.arange(base_sep.shape[1])[None, :]
    ys_a, xs_a = np.nonzero(ms_base[GA])
    x_esq_a = int(xs_a.min() + 0.25 * (xs_a.max() - xs_a.min()))
    removida_a = _erodir(ms_base[GA], 2) & (col <= x_esq_a)
    assert removida_a.sum() >= 15, "regua: regiao removida de GA insuficiente"

    c.definir_corte([(1.0, 0.0, 0.0, -1.0), (-1.0, 0.0, 0.0, 11.0)])
    img_cort = yield from _imagem(c, CAM_SEP)
    _grade_varredura(c, img_cort, cores_sep, dpr, passo=4, borda=2)

    # Clique na regiao removida de GA (onde antes era GA e agora e fundo) devolve None
    ys_r, xs_r = np.nonzero(removida_a)
    for x, y in zip(xs_r[::5], ys_r[::5]):
        assert c.selecionar((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr) is None, (
            f"regiao removida de GA em ({x}, {y}) deveria devolver None"
        )

    # 2) Peca da frente cortada revela a peca de tras: clique na regiao removida acerta GA atras
    cores_fr = dict(zip(FRENTE, _paleta()))
    yield from _cena(c, [_lote({GA: FRENTE[GA]}, cores_fr, 0)])
    img_so_a = yield from _imagem(c, CAM_FRENTE)
    so_a = _erodir(_mascaras(img_so_a, {GA: cores_fr[GA]})[GA], 2)

    yield from _cena(c, [_lote(FRENTE, cores_fr, 0)])
    base_fr = yield from _imagem(c, CAM_FRENTE)
    ms_fr = _mascaras(base_fr, cores_fr)
    sobreposto = so_a & _erodir(ms_fr[GB], 2)
    assert sobreposto.sum() >= 25, "regua: sobreposicao frente/tras insuficiente"

    c.definir_corte([(0.0, 1.0, 0.0, -2.5)])  # remove GB (y in [0,2]) e mantem GA (y in [4,8])
    img_sem_b = yield from _imagem(c, CAM_FRENTE)
    _grade_varredura(c, img_sem_b, {GA: cores_fr[GA]}, dpr, passo=4, borda=2)

    ys_s, xs_s = np.nonzero(sobreposto)
    for x, y in zip(xs_s[::4], ys_s[::4]):
        got = c.selecionar((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr)
        assert got == GA, f"regiao removida de GB sobre GA em ({x}, {y}) deveria acertar GA, deu {got!r}"

    # 3) Peca transparente cortada: parte mantida continua clicavel, parte removida acerta fundo
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    yield from _cena(c, [_lote(SEPARADAS, cores_sep, 0)])
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    c.definir_transparencias({GA: 0.4})
    yield from _imagem(c, CAM_SEP)
    ys_m, xs_m = np.nonzero(_erodir(ms_base[GA], 2) & (col >= int(xs_a.min() + 0.75 * (xs_a.max() - xs_a.min()))))
    assert len(ys_m) >= 10, "regua: parte mantida de GA transparente insuficiente"
    for x, y in zip(xs_m[::4], ys_m[::4]):
        assert c.selecionar((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr) == GA, (
            "peca transparente cortada deve continuar clicavel na parte mantida"
        )
    for x, y in zip(xs_r[::6], ys_r[::6]):
        assert c.selecionar((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr) is None, (
            "parte removida de peca transparente deve devolver None"
        )

    res["ok"] = True
    c.parar()


def c_mutantes_pick(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    dpr = float(w.devicePixelRatio())

    # 1) Mata mutante "so a caixa candidata recortada (acerto dentro da caixa mas fora do corte)":
    #    Plano inclinado (1, 0, 1, -2.2) sobre cubo GA [0..2, 0..2, 0..2]:
    #    Os cantos (2,*,0.2) e (0.2,*,2) satisfazem x+z >= 2.2, entao a AABB recortada continua quase [0..2, 0..2, 0..2],
    #    mas o canto inferior esquerdo (x+z < 2.2) esta fora do corte e visivel como fundo na captura.
    cores = dict(zip((GA,), _paleta()[:1]))
    yield from _cena(c, [_lote({GA: ((0, 0, 0), (2, 2, 2))}, cores, 0)])
    cam_diag = ((1.0, 1.0, 1.0), 8.0, -90.0, 0.0)
    img_base = yield from _imagem(c, cam_diag)
    m_base = _erodir(_mascaras(img_base, cores)[GA], 2)

    c.definir_corte([(1.0, 0.0, 1.0, -2.2)])  # mantem x + z >= 2.2
    img_diag = yield from _imagem(c, cam_diag)
    fundo_diag = _erodir(np.abs(img_diag.astype(int) - img_diag[0, 0].astype(int)).max(axis=2) <= 6, 2)
    removida_dentro_aabb = m_base & fundo_diag
    assert removida_dentro_aabb.sum() >= 25, "regua: regiao removida por corte inclinado insuficiente"
    ys_d, xs_d = np.nonzero(removida_dentro_aabb)
    for x, y in zip(xs_d[::4], ys_d[::4]):
        got = c.selecionar((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr)
        assert got is None, (
            f"mutante caixa recortada: pixel ({x}, {y}) fora do corte inclinado retornou {got!r}"
        )

    # 2) Mata mutante "tmax sem uso":
    #    Camera em -Y olhando para +Y; GA em y in [4, 8]. Plano (0, -1, 0, 3.0) mantem y <= 3.0.
    #    O raio nasce na camera (y < 0) dentro do corte e sai em y = 3.0 (tmax finito).
    #    Sem usar tmax, o raio continua alem de y = 3.0 e acerta GA em y in [4, 8].
    cores_fr = dict(zip(FRENTE, _paleta()))
    yield from _cena(c, [_lote({GA: FRENTE[GA]}, cores_fr, 0)])
    img_a = yield from _imagem(c, CAM_FRENTE)
    m_a = _erodir(_mascaras(img_a, {GA: cores_fr[GA]})[GA], 3)
    assert m_a.sum() >= 25, "regua: GA nao visivel antes do corte tmax"

    c.definir_corte([(0.0, -1.0, 0.0, 3.0)])  # mantem y <= 3.0; remove GA (y >= 4)
    yield from _apresentar(c)
    ys_t, xs_t = np.nonzero(m_a)
    for x, y in zip(xs_t[::5], ys_t[::5]):
        got = c.selecionar((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr)
        assert got is None, f"mutante tmax sem uso: pixel ({x}, {y}) alem de tmax acertou {got!r}"

    res["ok"] = True
    c.parar()


def c_raio(res):
    from test_s04_viewport import novo
    c, w, cont = novo(0)

    # Antes do 1o quadro apresentado: ValueError (se o metodo nao existir, AttributeError falha o teste)
    _recusa(lambda: c.raio(10.0, 10.0), "raio antes do 1o quadro")

    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])

    for cam in (CAM_SEP, CAM_SEP2):
        yield from _imagem(c, cam)
        larg, alt, _ = c.capturar()
        dpr = float(w.devicePixelRatio())
        larg_log, alt_log = float(larg) / dpr, float(alt) / dpr
        cx, cy = larg_log * 0.5, alt_log * 0.5

        orig, direcao = c.raio(cx, cy)
        assert len(orig) == 3 and len(direcao) == 3, f"formato invalido de raio: {(orig, direcao)}"
        cam_atual = c.camera()
        pos_esperada = _pos_camera(cam_atual)
        assert np.allclose(orig, pos_esperada, atol=1e-5), f"origem {orig} != posicao da camera {pos_esperada}"
        assert np.isclose(np.linalg.norm(direcao), 1.0, atol=1e-6), f"direcao nao unitaria: {direcao}"

        alvo = np.array(cam_atual["alvo"], float)
        dir_alvo = (alvo - pos_esperada) / np.linalg.norm(alvo - pos_esperada)
        assert np.allclose(direcao, dir_alvo, atol=1e-5), f"raio do centro {direcao} != direcao ao alvo {dir_alvo}"

        # Ponto fora do centro tambem tem mesma origem e direcao unitaria, mas direcao distinta
        orig2, dir2 = c.raio(10.0, 10.0)
        assert np.allclose(orig2, pos_esperada, atol=1e-5)
        assert np.isclose(np.linalg.norm(dir2), 1.0, atol=1e-6)
        assert not np.allclose(dir2, direcao, atol=1e-3), "raio fora do centro nao mudou de direcao"

        # Raio nao depende do corte
        c.definir_corte([(1.0, 0.0, 0.0, -50.0)])
        orig_c, dir_c = c.raio(cx, cy)
        assert np.allclose(orig_c, orig, atol=1e-9) and np.allclose(dir_c, direcao, atol=1e-9)
        c.definir_corte([])

    # Erros fora da janela e nao finitos
    larg, alt, _ = c.capturar()
    dpr = float(w.devicePixelRatio())
    larg_log, alt_log = float(larg) / dpr, float(alt) / dpr
    invalidos = [
        ("x<0", (-1.0, 10.0)),
        ("y<0", (10.0, -1.0)),
        ("x>=larg", (larg_log + 1.0, 10.0)),
        ("y>=alt", (10.0, alt_log + 1.0)),
        ("nan x", (float("nan"), 10.0)),
        ("inf y", (10.0, float("inf"))),
        ("-inf x", (float("-inf"), 10.0)),
    ]
    for nome_caso, xy in invalidos:
        _recusa(lambda p=xy: c.raio(*p), f"raio({nome_caso})")

    res["ok"] = True
    c.parar()


def c_ponto_em(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    dpr = float(w.devicePixelRatio())

    # Antes do 1o quadro apresentado: ValueError
    _recusa(lambda: c.ponto_em(10.0, 10.0), "ponto_em antes do 1o quadro")

    # GA [0..2, 0..2, 0..2] na frente de GB [0..2, 3..5, 0..2]; camera olha de -Y para +Y no centro (1, 0, 1)
    cores = dict(zip((GA, GB), _paleta()[:2]))
    pecas = {GA: ((0.0, 0.0, 0.0), (2.0, 2.0, 2.0)), GB: ((0.0, 3.0, 0.0), (2.0, 5.0, 2.0))}
    yield from _cena(c, [_lote(pecas, cores, 0)])
    cam_face = ((1.0, 0.0, 1.0), 6.0, -90.0, 0.0)
    img = yield from _imagem(c, cam_face)

    larg, alt, _ = c.capturar()
    cx, cy = (float(larg) / dpr) * 0.5, (float(alt) / dpr) * 0.5

    # Centro acerta a face frontal de GA em y = 0.0 (erro < 1e-4)
    pt = c.ponto_em(cx, cy)
    assert pt is not None and len(pt) == 3, f"ponto_em no centro deveria acertar GA, deu {pt!r}"
    assert abs(pt[0] - 1.0) < 1e-4 and abs(pt[1] - 0.0) < 1e-4 and abs(pt[2] - 1.0) < 1e-4, (
        f"ponto_em no centro fora da face conhecida: {pt}"
    )

    # Demais pixels da face frontal de GA tambem caem sobre y = 0.0
    ms = _mascaras(img, cores)
    ys_a, xs_a = np.nonzero(_erodir(ms[GA], 3))
    assert len(ys_a) >= 20, "regua: mascara de GA insuficiente"
    for x, y in zip(xs_a[::8], ys_a[::8]):
        p = c.ponto_em((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr)
        assert p is not None and abs(p[1] - 0.0) < 1e-4, f"ponto sobre face de GA com y errado: {p}"
        assert -1e-4 <= p[0] <= 2.0 + 1e-4 and -1e-4 <= p[2] <= 2.0 + 1e-4, f"ponto fora dos limites de GA: {p}"

    # Fundo devolve None
    fundo = _erodir(np.abs(img.astype(int) - img[0, 0].astype(int)).max(axis=2) <= 6, 3)
    ys_f, xs_f = np.nonzero(fundo)
    assert len(ys_f) >= 20, "regua: fundo insuficiente"
    for x, y in zip(xs_f[::12], ys_f[::12]):
        assert c.ponto_em((float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr) is None, "ponto_em no fundo deve ser None"

    # Respeita ocultos: ocultar GA faz ponto_em no centro acertar a face frontal de GB (y = 3.0)
    c.definir_ocultos([GA])
    pt_b = c.ponto_em(cx, cy)
    assert pt_b is not None and abs(pt_b[1] - 3.0) < 1e-4, f"com GA oculta, ponto_em deveria acertar GB em y=3: {pt_b}"
    c.definir_ocultos([GA, GB])
    assert c.ponto_em(cx, cy) is None, "com GA e GB ocultas, ponto_em deveria devolver None"
    c.definir_ocultos([])

    # Respeita corte: cortar a face frontal de GA em y >= 1.0 revela a face interna traseira de GA em y = 2.0
    c.definir_corte([(0.0, 1.0, 0.0, -1.0)])
    pt_int = c.ponto_em(cx, cy)
    assert pt_int is not None and abs(pt_int[1] - 2.0) < 1e-4, (
        f"cortando y >= 1.0, ponto_em deveria acertar face interna de GA em y=2: {pt_int}"
    )

    # Cortar toda GA (y >= 2.5) faz ponto_em acertar GB em y = 3.0
    c.definir_corte([(0.0, 1.0, 0.0, -2.5)])
    pt_tras = c.ponto_em(cx, cy)
    assert pt_tras is not None and abs(pt_tras[1] - 3.0) < 1e-4, (
        f"cortando GA inteira, ponto_em deveria acertar GB em y=3: {pt_tras}"
    )

    # Fora da janela -> ValueError
    _recusa(lambda: c.ponto_em(-1.0, 10.0), "ponto_em x<0")
    _recusa(lambda: c.ponto_em(float("nan"), 10.0), "ponto_em nan")

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
