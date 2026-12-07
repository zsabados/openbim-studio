# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S06b-C0b parte 2 (casos 10 a 18): orientacao invertida, coordenada grande, multi-cor, caixas encostadas, coerencia N=1 e N=6, entrada vazia, validacao dos planos e determinismo. Contrato, regras e mutantes: ver a parte 1 (`test_f1_s06_tampa_geometria_oraculo.py`)."""
import numpy as np  # noqa: F401
import pytest  # noqa: F401
from openbim_app.viewport.formato_malha import DTYPE_VERTICE  # noqa: F401
from apoio_tampa_geometria import (  # noqa: F401
    CHAVE,
    COR_PADRAO,
    FATOR_TAMPA,
    TOL_AREA,
    _area_total,
    _base_plano,
    _bloco_em_l,
    _caixa,
    _caixa_com_juncao_t,
    _centroide,
    _chamar_secao,
    _checar_cor,
    _checar_orientacao_e_normal,
    _contar_triangulos_cobrindo_ponto,
    _inverter_malha,
    _juntar_compartilhando_vertices,
    _juntar_malhas,
    _normalizar_planos,
    _parede_com_furo,
    _quad,
    _triangulos,
    _tubo_oco,
    nativo,
)




def test_10_orientacao_invertida(nativo):
    """Caso 10: triângulos com orientação invertida (todos ou metade) -> ainda gera tampa orientada para -n."""
    v0, i0 = _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO)
    planos = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    for metade in (False, True):
        v_inv, i_inv = _inverter_malha(v0, i0, metade=metade)
        vt, it, desc = _chamar_secao(nativo, v_inv, i_inv, planos)
        assert desc == 0
        assert abs(_area_total(vt, it) - 4.0) <= TOL_AREA
        _checar_orientacao_e_normal(vt, it, planos)


def test_11_coordenada_grande(nativo):
    """Caso 11: peça em x ~ 1e5 com folga de 1 ULP float32 entre faces -> tolerância relativa fecha com área exata."""
    base = 100000.0
    v, i = _caixa((base, base, base), (base + 2.0, base + 2.0, base + 2.0), cor=COR_PADRAO)
    # Desloca em 1 ULP float32 (~0.0078125 >> 1e-5) no eixo x todos os vértices da face y=base:
    # tolerância absoluta 1e-5 separa essa face em casca aberta; tolerância relativa (4 * ulp) funde e fecha.
    ulp_x = float(np.spacing(np.float32(base)))
    masc = np.isclose(v["normal"][:, 1], -1.0)
    assert masc.sum() == 4
    v["pos"][masc, 0] = (v["pos"][masc, 0].astype(np.float64) + ulp_x).astype(np.float32)

    planos = np.array([[1.0, 0.0, 0.0, -(base + 1.0)]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - 4.0) <= TOL_AREA
    _checar_orientacao_e_normal(vt, it, planos, tol_plano=max(1e-3, 4.0 * ulp_x))


def test_12_duas_cascas_multi_cor(nativo):
    """Caso 12: duas cascas com cores distintas (uma fechada, uma aberta) -> só a aberta é descartada; fechada tem cor * 0.68."""
    cor_fechada = (200, 100, 50)
    cor_aberta = (50, 150, 250)
    fechada = _caixa((0, 0, 0), (2, 2, 2), cor=cor_fechada)
    aberta = _caixa((0, 4, 0), (2, 6, 2), cor=cor_aberta, omitir_faces=("+y",))
    v, i = _juntar_malhas(fechada, aberta)
    planos = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 1
    assert abs(_area_total(vt, it) - 4.0) <= TOL_AREA
    assert np.allclose(_centroide(vt, it), (1.0, 1.0, 1.0), atol=1e-4)
    assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 5.0, 1.0), (1.0, 0.0, 0.0)) == 0
    _checar_orientacao_e_normal(vt, it, planos)
    _checar_cor(vt, cor_fechada)


def test_13_caixas_face_a_face(nativo):
    """Caso 13: duas caixas do mesmo objeto encostadas face a face compartilhando vértices -> área da união (8.0)."""
    cx_a = _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO)
    cx_b = _caixa((0, 2, 0), (2, 4, 2), cor=COR_PADRAO)
    v, i = _juntar_compartilhando_vertices(cx_a, cx_b)
    planos = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - 8.0) <= TOL_AREA
    assert np.allclose(_centroide(vt, it), (1.0, 2.0, 1.0), atol=1e-4)
    assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 1.0, 1.0), (1.0, 0.0, 0.0)) >= 1
    assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 3.0, 1.0), (1.0, 0.0, 0.0)) >= 1
    _checar_orientacao_e_normal(vt, it, planos)


def test_14_caixas_aresta_a_aresta(nativo):
    """Caso 14: duas caixas encostadas apenas por uma aresta (como degraus) -> área igual à soma das duas (8.0)."""
    cx_a = _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO)
    cx_b = _caixa((0, 2, 2), (2, 4, 4), cor=COR_PADRAO)
    v, i = _juntar_compartilhando_vertices(cx_a, cx_b)
    planos = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - 8.0) <= TOL_AREA
    assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 1.0, 1.0), (1.0, 0.0, 0.0)) >= 1
    assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 3.0, 3.0), (1.0, 0.0, 0.0)) >= 1
    assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 3.0, 1.0), (1.0, 0.0, 0.0)) == 0
    assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 1.0, 3.0), (1.0, 0.0, 0.0)) == 0
    _checar_orientacao_e_normal(vt, it, planos)


def test_15_coerencia_n1_e_n6(nativo):
    """Caso 15: planos com N=1 e N=6 (caixa) coerentes sobre o mesmo sólido."""
    v, i = _caixa((0, 0, 0), (4, 4, 4), cor=COR_PADRAO)
    pl_1 = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    # Caixa de 6 planos onde só x >= 1 corta o cubo [0,4]^3; os outros 5 têm folga externa
    pl_6_folga = np.array([
        [1.0, 0.0, 0.0, -1.0],
        [-1.0, 0.0, 0.0, 10.0],
        [0.0, 1.0, 0.0, 10.0],
        [0.0, -1.0, 0.0, 10.0],
        [0.0, 0.0, 1.0, 10.0],
        [0.0, 0.0, -1.0, 10.0],
    ], dtype=np.float64)
    vt1, it1, d1 = _chamar_secao(nativo, v, i, pl_1)
    vt6, it6, d6 = _chamar_secao(nativo, v, i, pl_6_folga)

    assert d1 == 0 and d6 == 0
    assert abs(_area_total(vt1, it1) - 16.0) <= TOL_AREA
    assert abs(_area_total(vt6, it6) - 16.0) <= TOL_AREA
    assert np.allclose(_centroide(vt1, it1), _centroide(vt6, it6), atol=1e-4)
    _checar_orientacao_e_normal(vt1, it1, pl_1)
    _checar_orientacao_e_normal(vt6, it6, pl_6_folga)


def test_16_entrada_vazia_ou_sem_triangulos(nativo):
    """Caso 16: entrada vazia ou com 0 triângulos devolve 0 triângulos e 0 descartadas sem erro."""
    planos = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    # Vértices e índices vazios
    vt, it, desc = _chamar_secao(nativo, np.zeros(0, dtype=DTYPE_VERTICE), np.zeros(0, dtype=np.uint32), planos)
    assert vt.size == 0 and it.size == 0 and desc == 0

    # Vértices presentes, mas 0 triângulos
    v_so = np.zeros(4, dtype=DTYPE_VERTICE)
    vt2, it2, desc2 = _chamar_secao(nativo, v_so, np.zeros(0, dtype=np.uint32), planos)
    assert vt2.size == 0 and it2.size == 0 and desc2 == 0


@pytest.mark.parametrize(
    "planos_invalidos",
    [
        np.zeros((0, 4), dtype=np.float64),
        [],
        np.tile(np.array([[1.0, 0.0, 0.0, -1.0]]), (7, 1)),
        np.array([[1.0, 0.0, 0.0]], dtype=np.float64),
        np.array([[1.0, 0.0, 0.0, -1.0, 0.0]], dtype=np.float64),
        np.array([1.0, 0.0, 0.0, -1.0], dtype=np.float64),
        np.array([[float("nan"), 0.0, 0.0, -1.0]], dtype=np.float64),
        np.array([[1.0, 0.0, 0.0, float("nan")]], dtype=np.float64),
        np.array([[float("inf"), 0.0, 0.0, -1.0]], dtype=np.float64),
        np.array([[0.0, 0.0, 0.0, -1.0]], dtype=np.float64),
    ],
    ids=[
        "n0_array",
        "n0_lista",
        "n7",
        "cols_3",
        "cols_5",
        "ndim_1",
        "nan_normal",
        "nan_d",
        "inf_normal",
        "normal_nula",
    ],
)
def test_17_validacao_planos(nativo, planos_invalidos):
    """Caso 17: planos com N=0, N>6, forma errada, NaN, infinito ou normal nula levantam ValueError."""
    assert hasattr(nativo, "secao_malha"), "obimcore.secao_malha ausente"
    v, i = _caixa((0, 0, 0), (2, 2, 2))
    with pytest.raises(ValueError):
        nativo.secao_malha(v, i, planos_invalidos)


def test_18_determinismo_bytes(nativo):
    """Caso 18: mesma entrada executada duas vezes produz exatamente os mesmos bytes e contagem."""
    v, i = _parede_com_furo(cor=COR_PADRAO)
    planos = np.array([
        [0.0, 1.0, 0.0, -0.5],
        [1.0, 0.0, 0.0, -0.5],
        [-1.0, 0.0, 0.0, 3.5],
    ], dtype=np.float64)
    vt1, it1, d1 = _chamar_secao(nativo, v, i, planos)
    vt2, it2, d2 = _chamar_secao(nativo, v, i, planos)

    assert d1 == d2 == 0
    assert vt1.size > 0 and it1.size > 0
    assert vt1.tobytes() == vt2.tobytes()
    assert it1.tobytes() == it2.tobytes()
