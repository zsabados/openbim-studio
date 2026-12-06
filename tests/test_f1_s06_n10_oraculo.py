# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S06-N10: lacunas apontadas pela revisao Opus 92 (itens 1 a 4) no motor nativo `obimcore`.

Nao editar `native/` nem `app/` nesta tarefa.

Casos cobertos:
1. N2 (`selecionar` e `ponto_em`): caixa da peca cruza o plano de saida do corte e o primeiro triangulo
   acertado fica alem de `tmax`; deve devolver `None` (ou o que esta atras dentro do corte), nunca a peca
   ou ponto alem de `tmax`.
2. N1a/N1b (`estatisticas()["quadros_com_corte"]`): inteiro contando quadros desenhados com a variante de
   corte ativa (corte que realmente corta algo). Nao sobe sem corte, apos `definir_corte([])` ou com caixa
   envolvendo toda a cena com folga; sobe a cada quadro desenhado quando um plano corta a cena; para de
   subir ao desligar o corte; `limpar()` nao zera o historico.
3. N3 (`definir_linhas`): contrato observavel da validacao sobre a copia — array com NaN, infinito ou cor
   fora de `[0, 1]` em qualquer posicao (incluindo a ultima, views nao contiguas e float64 com overflow
   para float32) e recusado atomicamente com `ValueError` e nada muda na cena.
4. N1a (`definir_corte`): plano com `d` enorme (ex: `1e300`) ou normal minuscula com `d` grande, que viraria
   infinito ao converter para `float32`, e recusado atomicamente com `ValueError` e a cena fica intacta.

Guarda: pula so sem o modulo `obimcore` (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1
vira falha. Metodo ou chave ausente = FALHA (nao pula). Cada caso grafico roda em subprocesso xvfb.

Mutantes que este oraculo mata:
- triangulo sem filtro t<=tmax -> test_n2_caixa_cruza_saida_primeiro_triangulo_alem_tmax
- caixa intacta usa a variante com corte (ou quadros_com_corte ausente/errado) -> test_n1_quadros_com_corte
- definir_linhas nao valida ultima posicao da copia / nao atomico -> test_n3_definir_linhas_validacao_copia_ultima_posicao
- definir_corte valida so em double e aceita infinito apos conversao para float32 -> test_n1a_definir_corte_overflow_float32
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
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from test_f1_s02_n9b_oraculo import (CAM_SEP, GA, SEPARADAS, _FACES, _lote, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"

CAM_ORTO = ((2.0, 1.0, 2.0), 10.0, -90.0, 0.0)
PECA_UNICA = {GA: ((0.0, 0.0, 0.0), (4.0, 2.0, 4.0))}


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: oraculo F1-S06-N10 NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N10 NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_n2_caixa_cruza_saida_primeiro_triangulo_alem_tmax(nativo):
    """Caixa de GA cruza o plano de saida do corte, mas o 1o triangulo acertado fica alem de tmax."""
    assert _caso("n2_tmax_triangulo")["ok"]


def test_n1_quadros_com_corte(nativo):
    """estatisticas()['quadros_com_corte'] conta apenas quadros desenhados com corte que realmente corta algo."""
    assert _caso("n1_quadros_com_corte")["ok"]


def test_n3_definir_linhas_validacao_copia_ultima_posicao(nativo):
    """definir_linhas recusa atomicamente NaN/inf/cor invalida na ultima posicao, views e overflow float32."""
    assert _caso("n3_linhas_copia")["ok"]


def test_n1a_definir_corte_overflow_float32(nativo):
    """definir_corte recusa atomicamente plano que vira infinito ao converter para float32."""
    assert _caso("n1a_corte_overflow")["ok"]


# ---------- auxiliares (rodam no subprocesso, sob tela virtual) ----------
def _apresentar(c, n=3):
    from test_s04_viewport import agora, esperar, quadros
    t0 = agora()
    ok = yield from esperar(lambda: len(quadros(c, t0)) >= n, 6000)
    assert ok, "regua: a cena parou de apresentar quadros"


def _captura_raw(c, cam):
    c.definir_camera(alvo=cam[0], distancia=cam[1], azimute=cam[2], elevacao=cam[3])
    yield from _apresentar(c)
    w, h, b = c.capturar()
    return (int(w), int(h), bytes(b))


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


def _lote_duas_caixas_um_objeto(guid: str, caixas: tuple, cor: tuple[int, int, int]) -> LoteMalha:
    """Cria um unico objeto contendo duas caixas disjuntas; a AABB engloba ambas."""
    n_caixas = len(caixas)
    v = np.zeros(24 * n_caixas, DTYPE_VERTICE)
    ids = []
    mn_geral = np.array([min(c[0][a] for c in caixas) for a in range(3)], float)
    mx_geral = np.array([max(c[1][a] for c in caixas) for a in range(3)], float)
    for j, (mn, mx) in enumerate(caixas):
        mn_a, mx_a = np.array(mn, float), np.array(mx, float)
        centro, meio = (mn_a + mx_a) / 2.0, (mx_a - mn_a) / 2.0
        for f, (n, u, w) in enumerate(np.array(_FACES, float)):
            b = 24 * j + 4 * f
            for k, (su, sw) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
                v[b + k] = (centro + meio * (n + su * u + sw * w), n, (*cor, 255))
            ids += [b, b + 1, b + 2, b, b + 2, b + 3]
    objs = np.zeros(1, DTYPE_OBJETO)
    objs[0] = (100, guid.encode("ascii"), 0, len(ids), 0, len(v), mn_geral, mx_geral)
    return LoteMalha(0, v, np.array(ids, np.uint32), objs, np.zeros(3), 1, 1)


def _segs(lista):
    return np.array(lista, dtype=np.float32).reshape((-1, 2, 3))


def _cors(lista):
    return np.array(lista, dtype=np.float32).reshape((-1, 3))


# ---------- casos (rodam no subprocesso, sob tela virtual) ----------
def c_n2_tmax_triangulo(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    dpr = float(w.devicePixelRatio())
    cor_a = _paleta()[0]

    # GA tem AABB [0..2, 0..4, 0..2]:
    # - base fina [0..2, 0..4, 0..0.2] puxa y_min da AABB para 0.0 (cruza o plano de corte y = 2.0)
    # - bloco principal [0..2, 3..4, 0..2] fica todo em y >= 3.0 (alem de tmax em y = 2.0)
    lote = _lote_duas_caixas_um_objeto(
        GA,
        (((0.0, 0.0, 0.0), (2.0, 4.0, 0.2)), ((0.0, 3.0, 0.0), (2.0, 4.0, 2.0))),
        cor_a,
    )
    yield from _cena(c, [lote])

    # Camera em (1.0, -6.0, 1.2) olhando horizontalmente em +Y para (1.0, 1.0, 1.2)
    cam = ((1.0, 1.0, 1.2), 7.0, -90.0, 0.0)
    yield from _imagem(c, cam)
    larg, alt, _ = c.capturar()
    cx, cy = (float(larg) / dpr) * 0.5, (float(alt) / dpr) * 0.5

    # Regua sem corte: raio central passa acima da base (z=1.2 > 0.2) e acerta o bloco em y=3.0
    assert c.selecionar(cx, cy) == GA, "regua: sem corte o centro deveria selecionar GA"
    pt_sem = c.ponto_em(cx, cy)
    assert pt_sem is not None and abs(pt_sem[1] - 3.0) < 1e-4, f"regua: ponto_em sem corte deveria ser y=3, deu {pt_sem}"

    # Corte mantem y <= 2.0: camera (y=-6) esta dentro; raio sai em y=2.0 (tmax).
    # AABB [0..2, 0..4, 0..2] cruza y=2.0, mas o 1o triangulo acertado fica em y=3.0 > tmax.
    c.definir_corte([(0.0, -1.0, 0.0, 2.0)])
    yield from _apresentar(c)

    for dx in (-2.0, 0.0, 2.0):
        for dy in (-2.0, 0.0, 2.0):
            got_sel = c.selecionar(cx + dx, cy + dy)
            assert got_sel is None, (
                f"mutante triangulo sem filtro t<=tmax: selecionar({cx+dx}, {cy+dy}) devolveu {got_sel!r}"
            )
            got_pt = c.ponto_em(cx + dx, cy + dy)
            assert got_pt is None, (
                f"mutante triangulo sem filtro t<=tmax: ponto_em({cx+dx}, {cy+dy}) devolveu {got_pt!r}"
            )

    res["ok"] = True
    c.parar()


def c_n1_quadros_com_corte(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    c.definir_camera(alvo=CAM_SEP[0], distancia=CAM_SEP[1], azimute=CAM_SEP[2], elevacao=CAM_SEP[3])

    st0 = c.estatisticas()
    assert "quadros_com_corte" in st0, "estatisticas() deve expor a chave 'quadros_com_corte'"
    assert isinstance(st0["quadros_com_corte"], int) and not isinstance(st0["quadros_com_corte"], bool), (
        f"quadros_com_corte deve ser inteiro, veio {type(st0['quadros_com_corte'])}"
    )
    q0 = st0["quadros_com_corte"]

    # 1) Sem corte: nao sobe
    yield from _apresentar(c, 3)
    assert c.estatisticas()["quadros_com_corte"] == q0, "quadros_com_corte subiu sem corte ativo"

    # 2) Apos definir_corte([]): nao sobe
    c.definir_corte([])
    yield from _apresentar(c, 3)
    assert c.estatisticas()["quadros_com_corte"] == q0, "quadros_com_corte subiu apos definir_corte([])"

    # 3) Caixa envolvendo toda a cena SEPARADAS ([0..12, 0..2, 0..2]) com folga: nao sobe
    caixa_folga = [
        (1.0, 0.0, 0.0, 1.0),
        (-1.0, 0.0, 0.0, 13.0),
        (0.0, 1.0, 0.0, 1.0),
        (0.0, -1.0, 0.0, 3.0),
        (0.0, 0.0, 1.0, 1.0),
        (0.0, 0.0, -1.0, 3.0),
    ]
    c.definir_corte(caixa_folga)
    yield from _apresentar(c, 4)
    assert c.estatisticas()["quadros_com_corte"] == q0, (
        "mutante caixa intacta usa variante com corte: quadros_com_corte subiu com caixa que envolve tudo"
    )

    # 4) Plano que corta GA ao meio (x >= 1.0): sobe a cada quadro desenhado
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    yield from _apresentar(c, 2)
    q1 = c.estatisticas()["quadros_com_corte"]
    assert q1 > q0, f"quadros_com_corte deveria subir com corte ativo cortando GA (q0={q0}, q1={q1})"
    yield from _apresentar(c, 3)
    q2 = c.estatisticas()["quadros_com_corte"]
    assert q2 - q1 >= 3, f"quadros_com_corte deveria subir a cada quadro desenhado (q1={q1}, q2={q2})"

    # 5) Parar de cortar: estabiliza apos defasagem de 1 quadro e nao sobe mais
    c.definir_corte([])
    yield from _apresentar(c, 2)
    q_parou = c.estatisticas()["quadros_com_corte"]
    yield from _apresentar(c, 3)
    assert c.estatisticas()["quadros_com_corte"] == q_parou, (
        "quadros_com_corte continuou subindo apos desligar o corte"
    )

    # 6) limpar() nao zera o historico
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    yield from _apresentar(c, 3)
    q_antes_limpar = c.estatisticas()["quadros_com_corte"]
    assert q_antes_limpar > q_parou, "regua: corte antes de limpar nao subiu contador"
    c.limpar()
    yield from _apresentar(c, 2)
    q_apos_limpar = c.estatisticas()["quadros_com_corte"]
    assert q_apos_limpar >= q_antes_limpar, (
        f"limpar() zerou ou diminuiu quadros_com_corte ({q_antes_limpar} -> {q_apos_limpar})"
    )
    yield from _apresentar(c, 3)
    assert c.estatisticas()["quadros_com_corte"] == q_apos_limpar, (
        "quadros_com_corte subiu com cena limpa"
    )

    res["ok"] = True
    c.parar()


def c_n3_linhas_copia(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = {GA: _paleta()[0]}
    yield from _cena(c, [_lote(PECA_UNICA, cores, 0)])

    # Estado conhecido: 1 linha verde valida
    c.definir_linhas(_segs([[[-3.0, -1.0, 2.0], [7.0, -1.0, 2.0]]]), _cors([[0.0, 1.0, 0.0]]))
    raw_a = yield from _captura_raw(c, CAM_ORTO)

    n = 8
    segs_base = np.zeros((n, 2, 3), dtype=np.float32)
    segs_base[:, 0, :] = (-2.0, -1.0, 1.0)
    segs_base[:, 1, :] = (6.0, -1.0, 1.0)
    cors_base = np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (n, 1))

    # 1) NaN na ultima posicao de segmentos
    s_nan_ult = segs_base.copy()
    s_nan_ult[-1, 1, 2] = np.nan
    # 2) Infinito na ultima posicao de segmentos
    s_inf_ult = segs_base.copy()
    s_inf_ult[-1, 1, 2] = np.inf
    # 3) NaN na ultima posicao de cores
    c_nan_ult = cors_base.copy()
    c_nan_ult[-1, 2] = np.nan
    # 4) Cor > 1.0 na ultima posicao de cores
    c_maior_ult = cors_base.copy()
    c_maior_ult[-1, 2] = 1.01
    # 5) Cor < 0.0 na ultima posicao de cores
    c_menor_ult = cors_base.copy()
    c_menor_ult[-1, 2] = -0.01
    # 6) View nao contigua (exige copia em ascontiguousarray) com NaN na ultima posicao
    s_view = segs_base.copy()
    s_view[-1, 0, 2] = np.nan
    s_nao_contiguo = s_view[:, ::-1, :]  # agora a ultima posicao da view contigua e [n-1, 1, 2] -> NaN
    # 7) float64 finito que estoura para inf ao converter para float32
    s_f64_overflow = segs_base.astype(np.float64)
    s_f64_overflow[-1, 1, 2] = 1e40

    casos = [
        ("NaN ultima pos segmento", s_nan_ult, cors_base),
        ("inf ultima pos segmento", s_inf_ult, cors_base),
        ("NaN ultima pos cor", segs_base, c_nan_ult),
        ("cor > 1 ultima pos", segs_base, c_maior_ult),
        ("cor < 0 ultima pos", segs_base, c_menor_ult),
        ("view nao contigua com NaN na ultima pos", s_nao_contiguo, cors_base),
        ("float64 overflow para float32 na ultima pos", s_f64_overflow, cors_base),
    ]
    for nome_caso, s_inv, c_inv in casos:
        _recusa(lambda s=s_inv, cr=c_inv: c.definir_linhas(s, cr), nome_caso)
        assert (yield from _captura_raw(c, CAM_ORTO)) == raw_a, f"{nome_caso} alterou a cena"

    res["ok"] = True
    c.parar()


def c_n1a_corte_overflow(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])

    # Estado conhecido com 1 plano valido
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    corte_antes = list(c.corte())
    raw_antes = yield from _captura_raw(c, CAM_SEP)

    invalidos_overflow = [
        ("d enorme positivo (1e300)", [(1.0, 0.0, 0.0, 1e300)]),
        ("d enorme negativo (-1e300)", [(1.0, 0.0, 0.0, -1e300)]),
        ("d grande apos float32 (1e39)", [(1.0, 0.0, 0.0, 1e39)]),
        ("normal minuscula com d grande (estoura float32)", [(1e-8, 0.0, 0.0, 1e35)]),
        ("plano valido seguido de overflow (atomicidade)", [(0.0, 1.0, 0.0, -0.5), (1.0, 0.0, 0.0, 1e300)]),
    ]
    for nome_caso, planos in invalidos_overflow:
        _recusa(lambda p=planos: c.definir_corte(p), nome_caso)
        assert c.corte() == corte_antes, f"{nome_caso} recusado alterou corte()"
        assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, f"{nome_caso} recusado alterou a captura"

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
