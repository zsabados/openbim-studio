# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo grafico F1-S06b-C2 (parte B: casos 6 a 10): tampa do corte 3D na placa em `obimcore.Cena`.

ESTADO ATUAL: a API nova entra no cartao C3a; ate la o teste sem tela falha por AttributeError/KeyError
(prova de contrato) e os graficos sao pulados pela guarda sem tela virtual (xvfb-run / CI Windows).

CONTRATO DA API NOVA (`obimcore.Cena`):
- `definir_tampa_corte(ativa: bool)` e `tampa_corte() -> bool`; nasce `False`; `limpar()` mantem o valor.
- `estatisticas()` inclui `triangulos_tampa`, `cascas_tampa_descartadas`, `ultimo_tempo_tampa_ms`,
  `tampa_versao`, `versao_corte` (alem de `triangulos`, `triangulos_na_placa`). Nao existe `tampa_pronta`.
- Espera antes de `capturar()`: `tampa_versao == versao_corte` e `triangulos_na_placa == triangulos`.
- Debounce de 200 ms apos mover o corte; nunca desenha tampa de chave velha (some de imediato ao mover).
- Cor da tampa na tela: `cor_vertice * 0.68 * (0.35 + 0.65 * abs(dot(-n, luz)))`, tol +-4 em u8.
  Fundo (30, 30, 40). Tampa nao entra em pick/snap/medicao (fora de `lotes()` de `DadosCena`).
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso: nativo antes do Qt
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
    import ifcopenshell, obimcore  # noqa: E401,F401

import sys
import time
from pathlib import Path

import numpy as np
import pytest
from apoio_tampa_geometria import COR_PADRAO, _caixa
from test_f1_s06_tampa_oraculo_a import (
    COR_VERDE,
    FUNDO,
    GA,
    _api_offscreen,
    _bloco_px,
    _captura_tampa_raw,
    _caso,
    _cena_lotes,
    _checar_bloco_cor,
    _cor_tampa,
    _esperar_tampa,
    _imagem_tampa,
    _lote_malhas,
    nativo,  # noqa: F401
    nativo_modulo,  # noqa: F401
)

ESTE = Path(__file__).resolve()


# ---------- testes (processo do pytest) ----------
def test_06_oculta(nativo):
    """Caso 6: definir_ocultos([GA]) -> fundo puro, zero pixels de tampa."""
    assert _caso("oculta", alvo=ESTE)["ok"]


@pytest.mark.parametrize("alfa", ["1.0", "0.5"])
def test_07_destaque(nativo, alfa):
    """Caso 7: definir_selecao([GA]) opaco e alfa=0.5 -> tampa em COR_DESTAQUE, contorno branco, sem pontos internos."""
    assert _caso("destaque", alfa, alvo=ESTE)["ok"]


def test_08_pick_snap_e_medicao(nativo):
    """Caso 8: clique na tampa seleciona GA; ponto_em retorna x=2.0 (face interna); acertos/visiveis iguais a sem tampa."""
    assert _caso("pick_snap", alvo=ESTE)["ok"]


def test_09_caixa_seis_planos_isometrica(nativo):
    """Caso 9: caixa de 6 planos -> 3 faces cortadas com cor pela formula e zero pixel fora de [1,3]^3."""
    assert _caso("caixa_seis", alvo=ESTE)["ok"]


def test_10_api_limpar_mantem_tampa_corte(nativo_modulo):
    """Caso 10 (API): limpar() mantem tampa_corte() e estatisticas() segue o contrato; falha ate C3a."""
    _api_offscreen(
        "import ifcopenshell, obimcore\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([]); c = obimcore.Cena(True)\n"
        "try:\n"
        "    c.definir_tampa_corte(True); c.limpar()\n"
        "    assert c.tampa_corte() is True\n"
        "    st = c.estatisticas()\n"
        "    assert 'tampa_pronta' not in st\n"
        "    for k in ('triangulos_tampa','cascas_tampa_descartadas','ultimo_tempo_tampa_ms','tampa_versao','versao_corte'):\n"
        "        _ = st[k]\n"
        "finally:\n"
        "    c.parar(); del c\n"
    )


def test_10_dinamica_e_ciclo_vida(nativo):
    """Caso 10: mover plano (debounce/chave velha), limpar(), atualizar(), perder_contexto(), rente, parar()/iniciar()."""
    assert _caso("dinamica_ciclo", alvo=ESTE)["ok"]


# ---------- casos graficos (subprocesso) ----------
def c_oculta(res):
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    cam = ((1.0, 1.0, 1.0), 6.0, 180.0, 0.0)
    yield from _cena_lotes(c, [_lote_malhas([(GA, _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO))])])
    c.definir_tampa_corte(True)
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])

    img_vis = yield from _imagem_tampa(c, cam)
    assert not np.all(img_vis == FUNDO), "regua: peca visivel com tampa nao apareceu"

    c.definir_ocultos([GA])
    img_oc = yield from _imagem_tampa(c, cam)
    assert np.all(img_oc == FUNDO), "peca oculta deixou pixels de tampa ou geometria na tela"

    res["ok"] = True
    c.parar()


def c_destaque(res, alfa_str):
    from test_f1_s02_n9b_oraculo import _borda, _cobertura, _contorno, _cos, _destaque, _erodir
    from test_s04_viewport import novo
    alfa = float(alfa_str)
    c, _w, _ = novo(0)
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))
    cam = ((1.0, 1.0, 1.0), 6.5, 165.0, 12.0)
    yield from _cena_lotes(c, [_lote_malhas([(GA, _caixa((0, 0, 0), (2, 2, 2), cor=COR_VERDE))])])
    c.definir_tampa_corte(True)
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])

    img_base = yield from _imagem_tampa(c, cam)
    vis = np.abs(img_base.astype(int) - FUNDO.astype(int)).max(axis=2) > 6
    dentro = _erodir(vis, esp + 4)
    assert dentro.sum() >= 50, f"regua: interior pequeno ({int(dentro.sum())} px)"

    # Referencia opaca selecionada
    c.definir_selecao([GA])
    img_sel_op = yield from _imagem_tampa(c, cam)
    px_op = _bloco_px(c, img_sel_op, (1.0, 1.0, 1.0))
    assert float(np.mean(_cos(px_op, cd * 255) >= 0.98)) >= 0.95, "tampa destacada opaca sem COR_DESTAQUE"

    if alfa < 1.0:
        c.definir_selecao([])
        c.definir_transparencias({GA: alfa})
        base_ref = yield from _imagem_tampa(c, cam)
        c.definir_selecao([GA])
        img_sel = yield from _imagem_tampa(c, cam)
        px_t = _bloco_px(c, img_sel, (1.0, 1.0, 1.0))
        esp_mix = alfa * px_op + (1.0 - alfa) * FUNDO.astype(float)[None, :]
        erro = float(np.abs(px_t - esp_mix).max())
        assert erro <= 6.0, f"tampa destacada alfa={alfa} fora da mistura (max={erro:.2f})"
    else:
        base_ref = img_base
        img_sel = img_sel_op

    # Contorno branco ao redor da borda, zero pontos brancos internos na tampa
    contorno = _contorno(base_ref, img_sel, cc)
    cob = _cobertura(contorno, _borda(vis), esp)
    assert cob >= 0.80, f"contorno branco insuficiente na borda (cobertura={cob:.0%})"
    branco_int = np.abs(img_sel[dentro].astype(float) - cc * 255).max(axis=1) <= 8
    assert not np.any(branco_int), f"{int(branco_int.sum())} pontos brancos internos na tampa"

    res["ok"] = True
    c.parar()


def c_pick_snap(res):
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    cam = ((1.0, 1.0, 1.0), 6.0, 180.0, 0.0)
    yield from _cena_lotes(c, [_lote_malhas([(GA, _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO))])])
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    yield from _imagem_tampa(c, cam)  # tampa desligada

    px, py = c.projetar(np.array([[1.0, 1.0, 1.0]], dtype=float))[0]
    pixs = np.array([[px, py], [px + 12.0, py], [2.0, 2.0]], dtype=float)
    pts3d = np.array([[1.0, 1.0, 1.0], [1.5, 1.0, 1.0], [2.0, 1.0, 1.0], [0.5, 1.0, 1.0]], dtype=float)

    sel_sem = c.selecionar(px, py)
    pt_sem = c.ponto_em(px, py)
    ac_sem = c.acertos(pixs)
    vis_sem = c.visiveis(pts3d)

    c.definir_tampa_corte(True)
    yield from _imagem_tampa(c, cam)
    assert c.estatisticas()["triangulos_tampa"] > 0, "regua: tampa nao gerada"

    sel_com = c.selecionar(px, py)
    pt_com = c.ponto_em(px, py)
    assert sel_com == GA and sel_com == sel_sem, f"selecionar na tampa: {sel_com} != {GA}"
    assert pt_com is not None and abs(pt_com[0] - 2.0) < 1e-3, f"ponto_em acertou tampa em vez de x=2.0: {pt_com}"
    assert np.allclose(pt_com, pt_sem, atol=1e-6), f"ponto_em mudou com tampa: {pt_com} vs {pt_sem}"
    assert c.acertos(pixs) == ac_sem, "acertos mudou com tampa ligada"
    assert c.visiveis(pts3d) == vis_sem, "visiveis mudou com tampa ligada"

    res["ok"] = True
    c.parar()


def c_caixa_seis(res):
    from test_f1_s02_n9b_oraculo import _dilatar
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    cam = ((2.0, 2.0, 2.0), 9.0, -45.0, 35.0)

    # Referencia exata da silhueta de [1,3]^3
    yield from _cena_lotes(c, [_lote_malhas([(GA, _caixa((1, 1, 1), (3, 3, 3), cor=COR_PADRAO))])])
    img_ref = yield from _imagem_tampa(c, cam)
    dentro_13 = np.abs(img_ref.astype(int) - FUNDO.astype(int)).max(axis=2) > 6
    fora_13 = ~_dilatar(dentro_13, 1)

    # Cubo [0,4]^3 inteiro: regua comprova pixels fora de [1,3]^3 antes do corte
    yield from _cena_lotes(c, [_lote_malhas([(GA, _caixa((0, 0, 0), (4, 4, 4), cor=COR_PADRAO))])])
    img_cheio = yield from _imagem_tampa(c, cam)
    assert np.any(img_cheio[fora_13] != FUNDO), "regua: cubo [0,4]^3 nao excedeu [1,3]^3"

    caixa = [
        (1.0, 0.0, 0.0, -1.0), (-1.0, 0.0, 0.0, 3.0),
        (0.0, 1.0, 0.0, -1.0), (0.0, -1.0, 0.0, 3.0),
        (0.0, 0.0, 1.0, -1.0), (0.0, 0.0, -1.0, 3.0),
    ]
    c.definir_tampa_corte(True)
    c.definir_corte(caixa)
    img = yield from _imagem_tampa(c, cam)

    # 3 faces cortadas visiveis na isometrica (+X=3, -Y=1, +Z=3)
    for pt, n_pl in (((3.0, 2.0, 2.0), (-1, 0, 0)), ((2.0, 1.0, 2.0), (0, 1, 0)), ((2.0, 2.0, 3.0), (0, 0, -1))):
        _checar_bloco_cor(c, img, pt, _cor_tampa(COR_PADRAO, n_pl, cam), tol=4.0, ctx=f"face {pt}")
    assert np.all(img[fora_13] == FUNDO), "pixels vazaram fora da caixa [1,3]^3"

    res["ok"] = True
    c.parar()


def c_dinamica_ciclo(res):
    from test_f1_s06_n1a_oraculo import _apresentar
    from test_s04_viewport import captura, esperar, novo
    c, _w, _ = novo(0)
    cam = ((2.0, 2.0, 2.0), 10.0, 150.0, 15.0)
    lote_a = _lote_malhas([(GA, _caixa((0, 0, 0), (4, 4, 4), cor=COR_PADRAO))])
    lote_v = _lote_malhas([(GA, _caixa((0, 0, 0), (4, 4, 4), cor=COR_VERDE))])
    yield from _cena_lotes(c, [lote_a])
    c.definir_tampa_corte(True)

    # 1) Mover plano: tampa velha some de imediato, nova entra apos debounce ~200 ms
    # Ponto de prova na tampa x=1 cujo raio da camera sai abaixo de y=0 antes de x=3 (y(x=3) ~ -0.84):
    # mostra cor_a com corte em x=1 e FUNDO puro com corte em x=3 (fora do cubo restante [3,4]x[0,4]^2),
    # detectando qualquer tampa velha (cor_a ~ (121,61,30) vs FUNDO (30,30,40), tol=2) que fique ou volte.
    pt_velho = (1.0, 0.8, 2.0)
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    img1 = yield from _imagem_tampa(c, cam)
    cor_a = _cor_tampa(COR_PADRAO, (1, 0, 0), cam)
    _checar_bloco_cor(c, img1, (1.0, 2.0, 2.0), cor_a, tol=4.0, ctx="tampa inicial x=1")
    _checar_bloco_cor(c, img1, pt_velho, cor_a, tol=4.0, ctx="tampa inicial x=1 (ponto de prova)")

    t0 = time.perf_counter()
    c.definir_corte([(1.0, 0.0, 0.0, -3.0)])
    yield from _apresentar(c, n=2)
    img_meio = captura(c)[..., :3].copy()
    _checar_bloco_cor(c, img_meio, pt_velho, FUNDO, tol=2.0, ctx="tampa velha devia sumir de imediato")

    yield from _esperar_tampa(c)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    assert dt_ms >= 150.0, f"debounce curto demais ({dt_ms:.1f} ms; esperado ~200 ms)"
    img2 = captura(c)[..., :3].copy()
    _checar_bloco_cor(c, img2, (3.0, 2.0, 2.0), cor_a, tol=4.0, ctx="tampa nova x=3")
    _checar_bloco_cor(c, img2, pt_velho, FUNDO, tol=2.0, ctx="chave velha x=1 reapareceu")

    # 2) limpar() com calculo em andamento: sem tampa velha e mantem tampa_corte()
    c.definir_corte([(1.0, 0.0, 0.0, -1.5)])
    c.limpar()
    assert c.tampa_corte() is True, "limpar() desligou tampa_corte()"
    yield 300
    yield from _esperar_tampa(c)
    assert c.estatisticas()["triangulos_tampa"] == 0, "tampa velha sobrou apos limpar()"
    assert np.all(captura(c)[..., :3] == FUNDO), "pixels sobraram apos limpar()"

    # 3) atualizar() de peca cortada refaz a tampa com a cor nova
    yield from _cena_lotes(c, [lote_a])
    c.definir_corte([(1.0, 0.0, 0.0, -2.0)])
    img_antes_upd = yield from _imagem_tampa(c, cam)
    _checar_bloco_cor(c, img_antes_upd, (2.0, 2.0, 2.0), cor_a, tol=4.0, ctx="antes atualizar")

    c.atualizar(lote_v, [GA])
    img_upd = yield from _imagem_tampa(c, cam)
    cor_v = _cor_tampa(COR_VERDE, (1, 0, 0), cam)
    _checar_bloco_cor(c, img_upd, (2.0, 2.0, 2.0), cor_v, tol=4.0, ctx="apos atualizar")

    # 4) perder_contexto() preserva a tampa
    n0 = c.estatisticas()["contextos"]
    c.perder_contexto()
    assert (yield from esperar(lambda: c.estatisticas()["contextos"] > n0, 12000)), "regua: contexto nao voltou"
    img_ctx = yield from _imagem_tampa(c, cam)
    assert c.tampa_corte() is True and np.array_equal(img_ctx, img_upd), "perder_contexto() alterou a tampa"

    # 5) Plano rente a face: duas capturas seguidas identicas
    c.definir_corte([(1.0, 0.0, 0.0, 0.0)])
    raw1 = yield from _captura_tampa_raw(c, cam)
    raw2 = yield from _captura_tampa_raw(c, cam)
    assert raw1 == raw2, "plano rente a face gerou capturas diferentes"

    # 6) parar(), iniciar(), mover plano e tampa volta
    c.parar()
    c.iniciar()
    assert (yield from esperar(lambda: c.viva(), 5000)), "regua: cena nao reiniciou"
    c.definir_corte([(1.0, 0.0, 0.0, -2.5)])
    img_volta = yield from _imagem_tampa(c, cam)
    assert c.estatisticas()["triangulos_tampa"] > 0, "tampa nao voltou apos parar()/iniciar()"
    _checar_bloco_cor(c, img_volta, (2.5, 2.0, 2.0), cor_v, tol=4.0, ctx="apos parar/iniciar")

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
