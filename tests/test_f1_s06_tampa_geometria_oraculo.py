# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F1-S06b-C0b: núcleo geométrico puro da tampa do corte (`obimcore.secao_malha`).

Não editar na implementação. Sem GPU e sem janela: exercita somente `numpy` e `obimcore`.

Contrato exigido na ponte Python/C++:
- `obimcore.secao_malha(vertices, indices, planos) -> (vertices_tampa, indices_tampa, cascas_descartadas)`
- `vertices`: array numpy 1D contíguo com `DTYPE_VERTICE` (pos float32[3], normal float32[3], cor uint8[4], 28 bytes).
- `indices`: array numpy 1D contíguo `uint32` (3 índices por triângulo).
- `planos`: sequência ou array (N, 4) float `(a, b, c, d)` com `1 <= N <= 6`, normalizados como em `definir_corte`
  (mantém o semi-espaço `a*x + b*y + c*z + d >= 0`; o restante é removido pelo corte).
- Retorno:
  - `vertices_tampa`: array numpy 1D com `DTYPE_VERTICE`, normal igual a `-n` do plano que gerou o triângulo,
    cor igual à cor do vértice da peça multiplicada por `0.68` (clamp `[0, 255]`, alfa `255`).
  - `indices_tampa`: array numpy 1D `uint32` (triângulos orientados para `-n`: `dot(cross(b - a, c - a), -n) > 0`).
  - `cascas_descartadas`: inteiro com a contagem de cascas descartadas (anel aberto, nó com grau != 2 ou erro de área).
- Guarda: pula somente se `obimcore` não puder ser importado e `OBIM_S04_OBRIGATORIO` não estiver ligada (`tests/obrigatorio.py`).
  Função `obimcore.secao_malha` ausente é FALHA (não pula).

Mutantes que este oráculo mata:
- cálculo de área errado, normal não invertida (`+n` em vez de `-n`) ou triângulos fora do plano -> `test_01_cubo_simples`, `test_05_caixa_seis_planos`
- furo preenchido por erro na hierarquia de anéis (regra par-ímpar ignorada) -> `test_02_parede_com_furo`, `test_03_tubo_oco`
- casca aberta gerando tampa falsa ou sem incrementar `cascas_descartadas` -> `test_04_peca_aberta_e_cubo_sem_tampo`, `test_12_duas_cascas_multi_cor`
- recorte pelos demais `N - 1` planos ausente ou impreciso na caixa de corte -> `test_05_caixa_seis_planos`, `test_15_coerencia_n1_e_n6`
- regra par-ímpar aplicada globalmente entre cascas sobrepostas (criando furo falso na interseção) -> `test_06_cascas_sobrepostas_escada`
- encadeamento por índice de vértice em vez de posição quantizada (falha em normal chapada) -> `test_07_vertices_duplicados_por_face`
- falta de reparo de junção em T -> `test_08_juncao_em_t`
- crash, duplicação de triângulos ou não-determinismo em face coplanar ao plano -> `test_09_triangulo_coplanar_e_plano_rente`
- dependência da orientação dos triângulos da malha de entrada ou winding final invertido -> `test_10_orientacao_invertida`
- tolerância absoluta fixa (ex.: `1e-5`) falhando em coordenadas grandes (`x ~ 1e5`) -> `test_11_coordenada_grande`
- cor sem o fator `0.68`, alfa != 255 ou descarte global do objeto quando apenas uma casca falha -> `test_12_duas_cascas_multi_cor`
- aresta compartilhada entre duas caixas coladas face a face virando erro de grau != 2 ou furo -> `test_13_caixas_face_a_face`
- vértice compartilhado (grau 4) entre duas caixas encostadas por uma aresta descartando a casca -> `test_14_caixas_aresta_a_aresta`
- falha ou exceção em malha vazia / zero triângulos -> `test_16_entrada_vazia_ou_sem_triangulos`
- validação frouxa de `planos` (N=0, N>6, forma inválida, NaN, infinito, normal nula) -> `test_17_validacao_planos`
- resultado não determinístico (ex.: ordem dependente de ponteiro ou hash aleatório) -> `test_18_determinismo_bytes`
"""
import math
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




# ---------- 18 casos do oráculo ----------

def test_01_cubo_simples(nativo):
    """Caso 1: cubo [0,2]^3 cortado em x=1 -> área 4.0, centroide (1,1,1), normal (-1,0,0), 0 descartadas."""
    v, i = _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO)
    planos = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - 4.0) <= TOL_AREA
    assert np.allclose(_centroide(vt, it), (1.0, 1.0, 1.0), atol=1e-4)
    _checar_orientacao_e_normal(vt, it, planos)
    _checar_cor(vt, COR_PADRAO)


def test_02_parede_com_furo(nativo):
    """Caso 2: parede [0,4]x[0,1]x[0,4] com furo [1,3]x[0,1]x[1,3] em y=0.5 -> área 12.0 e centro vazio."""
    v, i = _parede_com_furo(cor=COR_PADRAO)
    planos = np.array([[0.0, 1.0, 0.0, -0.5]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - 12.0) <= TOL_AREA
    assert np.allclose(_centroide(vt, it), (2.0, 0.5, 2.0), atol=1e-4)
    assert _contar_triangulos_cobrindo_ponto(vt, it, (2.0, 0.5, 2.0), (0.0, 1.0, 0.0)) == 0
    assert _contar_triangulos_cobrindo_ponto(vt, it, (0.5, 0.5, 2.0), (0.0, 1.0, 0.0)) >= 1
    _checar_orientacao_e_normal(vt, it, planos)
    _checar_cor(vt, COR_PADRAO)


def test_03_tubo_oco(nativo):
    """Caso 3: tubo oco R=1.0, r=0.6 em z=2 -> área do anel poligonal esperado e centro sem triângulos."""
    r_ext, r_int, n_lados = 1.0, 0.6, 16
    area_esperada = 0.5 * n_lados * (r_ext**2 - r_int**2) * math.sin(2.0 * math.pi / n_lados)
    v, i = _tubo_oco(r_ext=r_ext, r_int=r_int, z0=0.0, z1=4.0, n_lados=n_lados, cor=COR_PADRAO)
    planos = np.array([[0.0, 0.0, 1.0, -2.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - area_esperada) <= TOL_AREA
    assert np.allclose(_centroide(vt, it), (0.0, 0.0, 2.0), atol=1e-4)
    assert _contar_triangulos_cobrindo_ponto(vt, it, (0.0, 0.0, 2.0), (0.0, 0.0, 1.0)) == 0
    _checar_orientacao_e_normal(vt, it, planos)
    _checar_cor(vt, COR_PADRAO)


def test_04_peca_aberta_e_cubo_sem_tampo(nativo):
    """Caso 4: corte cruzando face faltante descarta (1 casca, 0 triângulos); cubo sem tampo cortado na horizontal fecha."""
    # Subcaso A: plano x=1 cruza a face faltante y=2 -> anel aberto
    v_ab, i_ab = _caixa((0, 0, 0), (2, 2, 2), omitir_faces=("+y",))
    vt_ab, it_ab, desc_ab = _chamar_secao(nativo, v_ab, i_ab, np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64))
    assert desc_ab == 1
    assert it_ab.size == 0
    assert vt_ab.size == 0

    # Subcaso B: cubo sem tampo z=2 cortado em z=1 -> anel fechado, ganha tampa normalmente
    v_st, i_st = _caixa((0, 0, 0), (2, 2, 2), omitir_faces=("+z",))
    pl_z = np.array([[0.0, 0.0, 1.0, -1.0]], dtype=np.float64)
    vt_st, it_st, desc_st = _chamar_secao(nativo, v_st, i_st, pl_z)
    assert desc_st == 0
    assert abs(_area_total(vt_st, it_st) - 4.0) <= TOL_AREA
    _checar_orientacao_e_normal(vt_st, it_st, pl_z)


def test_05_caixa_seis_planos(nativo):
    """Caso 5: caixa de 6 planos [1,3]^3 em cubo [0,4]^3 -> 6 faces recortadas em [1,3]^3, área total 24.0."""
    v, i = _caixa((0, 0, 0), (4, 4, 4), cor=COR_PADRAO)
    planos = np.array([
        [1.0, 0.0, 0.0, -1.0],
        [-1.0, 0.0, 0.0, 3.0],
        [0.0, 1.0, 0.0, -1.0],
        [0.0, -1.0, 0.0, 3.0],
        [0.0, 0.0, 1.0, -1.0],
        [0.0, 0.0, -1.0, 3.0],
    ], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - 24.0) <= TOL_AREA
    assert np.allclose(_centroide(vt, it), (2.0, 2.0, 2.0), atol=1e-4)
    assert np.all(vt["pos"] >= 1.0 - 1e-4) and np.all(vt["pos"] <= 3.0 + 1e-4)
    _checar_orientacao_e_normal(vt, it, planos)
    _checar_cor(vt, COR_PADRAO)

    # Cada uma das 6 faces deve ter área 4.0
    tris = _triangulos(vt, it)
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    areas = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    for j in range(6):
        dists = np.abs(planos[j, :3] @ tris.transpose(0, 2, 1) + planos[j, 3]).max(axis=1)
        assert abs(float(areas[dists <= 1e-3].sum()) - 4.0) <= TOL_AREA


def test_06_cascas_sobrepostas_escada(nativo):
    """Caso 6: escada sintética (laje + degrau sobrepostos no mesmo objeto) -> cada casca preenchida sem virar furo."""
    laje = _caixa((0.0, 0.0, 0.0), (4.0, 2.0, 1.0), cor=COR_PADRAO)
    degrau = _caixa((0.5, 0.0, 0.5), (3.5, 2.0, 1.5), cor=COR_PADRAO)
    v, i = _juntar_malhas(laje, degrau)
    planos = np.array([[0.0, 1.0, 0.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    # Laje em y=1: 4*1 = 4.0; degrau em y=1: 3*1 = 3.0; total = 7.0 (sem subtrair sobreposição)
    assert abs(_area_total(vt, it) - 7.0) <= TOL_AREA
    # Ponto na região de sobreposição (x=2.0, y=1.0, z=0.75) deve estar preenchido (não virou furo)
    assert _contar_triangulos_cobrindo_ponto(vt, it, (2.0, 1.0, 0.75), (0.0, 1.0, 0.0)) >= 1
    _checar_orientacao_e_normal(vt, it, planos)


def test_07_vertices_duplicados_por_face(nativo):
    """Caso 7: vértices totalmente duplicados por triângulo (normal chapada) -> fecha e gera área exata."""
    v, i = _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO, duplicar_por_triangulo=True)
    assert len(v) == 36 and len(i) == 36
    planos = np.array([[1.0, 0.0, 0.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)

    assert desc == 0
    assert abs(_area_total(vt, it) - 4.0) <= TOL_AREA
    _checar_orientacao_e_normal(vt, it, planos)


def test_08_juncao_em_t(nativo):
    """Caso 8: junção em T na malha (vértice T sobre aresta adjacente) -> fecha e gera tampa exata."""
    v, i = _caixa_com_juncao_t(cor=COR_PADRAO)
    for x_corte in (0.7, 1.0):
        planos = np.array([[1.0, 0.0, 0.0, -x_corte]], dtype=np.float64)
        vt, it, desc = _chamar_secao(nativo, v, i, planos)
        assert desc == 0
        assert abs(_area_total(vt, it) - 4.0) <= TOL_AREA
        _checar_orientacao_e_normal(vt, it, planos)


def test_09_triangulo_coplanar_e_plano_rente(nativo):
    """Caso 9: triângulo coplanar ao plano (degrau em L em z=1) e plano rente à face -> determinístico, sem duplicata nem crash."""
    # Plano rente à face externa x=0 do cubo [0,2]^3
    v_cubo, i_cubo = _caixa((0, 0, 0), (2, 2, 2))
    for pl in (np.array([[1.0, 0.0, 0.0, 0.0]]), np.array([[-1.0, 0.0, 0.0, 0.0]])):
        vt1, it1, d1 = _chamar_secao(nativo, v_cubo, i_cubo, pl)
        vt2, it2, d2 = _chamar_secao(nativo, v_cubo, i_cubo, pl)
        assert d1 == 0 and d2 == 0
        assert vt1.tobytes() == vt2.tobytes() and it1.tobytes() == it2.tobytes()
        area = _area_total(vt1, it1)
        assert area <= 4.0 + TOL_AREA  # nunca duplicado (ex.: 8.0)

    # Degrau em L com face horizontal exatamente coplanar a z=1
    v_l, i_l = _bloco_em_l()
    pl_l = np.array([[0.0, 0.0, 1.0, -1.0]], dtype=np.float64)
    vt1, it1, d1 = _chamar_secao(nativo, v_l, i_l, pl_l)
    vt2, it2, d2 = _chamar_secao(nativo, v_l, i_l, pl_l)
    assert d1 == 0 and d2 == 0
    assert vt1.tobytes() == vt2.tobytes() and it1.tobytes() == it2.tobytes()
    area_l = _area_total(vt1, it1)
    assert abs(area_l - 2.0) <= TOL_AREA or abs(area_l - 4.0) <= TOL_AREA, f"área inesperada/duplicada: {area_l}"
    if it1.size:
        _checar_orientacao_e_normal(vt1, it1, pl_l)
