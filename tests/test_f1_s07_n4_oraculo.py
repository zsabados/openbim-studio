# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N4: modulo puro `openbim_app.viewport.medicao` (sem Qt). Nao editar na implementacao.

API fixada aqui (spec 3.1; o que o spec nao nomeia foi escolhido o mais natural):
- Constantes de estado `OCIOSO, UM_PONTO, CONCLUIDA, CAMINHO, CAMINHO_CONCLUIDO` (distintas entre si).
- `Medicao(modo="dois_pontos")`: atributos `modo`, `estado`, `pontos` (lista de pontos x, y, z em metros).
  `definir_modo("dois_pontos"|"soma")` (modo novo diferente limpa; modo invalido: ValueError),
  `clicar(ponto) -> bool` (False se ignorado: ponto repetido ou limite), `duplo_clique(ponto)`, `enter()`,
  `esc() -> bool` (True so quando OCIOSO: sai da ferramenta; nos outros estados limpa e devolve False).
- `resultado(pontos, ponto_em_curso=None, modo="dois_pontos")` -> `None` sem trecho, ou objeto com `.modo`,
  `.distancia`, `.delta` (dx, dy, dz = ponto 2 menos ponto 1), `.total`, `.trecho` (soma), `.n_pontos`.
- `formatar_comprimento(metros, simbolo, metros_por_unidade) -> str` (regra 1.5: arredonda a 1 mm na unidade).
- `texto_barra(resultado, simbolo, metros_por_unidade) -> str`.
- `linhas(pontos, ponto_em_curso, eixo_travado) -> (segmentos (N, 2, 3), cores (N, 3))` (cores float 0..1;
  eixo_travado 0, 1, 2 ou None). Limite: com a previa, no maximo 1024 segmentos.
- `marcador(tipo, ponto, tamanho_m, direcao=(0, 0, 1)) -> (segmentos (N, 2, 3), cores (N, 3))`; tipos
  "quadrado", "x", "triangulo", "circulo", "losango", "cruz"; plano perpendicular a `direcao`.

Mutantes que este oraculo mata:
- celula da tabela errada (Enter/duplo/Esc/clique em algum estado) -> test_tabela_*
- Esc em OCIOSO nao sai, ou Esc fora de OCIOSO sai -> test_tabela_esc
- duplo clique repete o ponto ou conclui com 1 ponto -> test_tabela_duplo_clique
- delta sem sinal ou invertido, distancia sem raiz -> test_resultado_dois_pontos
- soma so do ultimo trecho / sem previa -> test_resultado_soma
- ponto repetido aceito, limiar errado -> test_ponto_repetido
- trocar de modo nao limpa -> test_troca_de_modo
- sem limite, ou limite sem contar a previa -> test_limite_1024
- 2,7999999999995 m sai `2,8 m` com zeros, `-0`, 0,0004999 m fora de `0 mm`, unidade desconhecida sem metro,
  casas erradas (cm) -> test_formatar_*
- cores trocadas (X, Y, Z), previa sem cor do eixo, contagem de segmentos -> test_linhas_*
- tipo com numero de segmentos errado, fora do plano, fora de escala, centro deslocado -> test_marcador_*
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from openbim_app.viewport import medicao as M

A, B, C = (0.0, 0.0, 0.0), (3.0, 4.0, 0.0), (3.0, 4.0, 12.0)
AZUL = np.array([0x0D, 0x99, 0xFF]) / 255.0
ESTADOS = ["OCIOSO", "UM_PONTO", "CONCLUIDA", "CAMINHO", "CAMINHO_CONCLUIDO"]


def _pt(i):
    return (float(i), float(i % 7), 0.5 * (i % 3))


def _med(modo, n):
    m = M.Medicao(modo)
    for i in range(n):
        assert m.clicar(_pt(i + 1))
    return m


def _pts(m):
    return np.array(m.pontos, dtype=float)


def _estado(m, nome, n):
    assert m.estado == getattr(M, nome)
    assert len(m.pontos) == n


def test_estados_distintos():
    assert len({getattr(M, e) for e in ESTADOS}) == 5


def test_tabela_clique():
    # OCIOSO
    m = M.Medicao("dois_pontos"); assert m.estado == M.OCIOSO and m.pontos == []
    assert m.clicar(A); _estado(m, "UM_PONTO", 1)
    assert m.clicar(B); _estado(m, "CONCLUIDA", 2)
    assert m.clicar(C); _estado(m, "UM_PONTO", 1)  # CONCLUIDA: limpa e recomeca
    assert np.allclose(_pts(m), [C])
    m = M.Medicao("soma"); assert m.clicar(A); _estado(m, "CAMINHO", 1)
    assert m.clicar(B) and m.clicar(C); _estado(m, "CAMINHO", 3)  # CAMINHO: soma
    m.enter(); _estado(m, "CAMINHO_CONCLUIDO", 3)
    assert m.clicar(A); _estado(m, "CAMINHO", 1)  # CAMINHO_CONCLUIDO: novo caminho
    assert np.allclose(_pts(m), [A])


def test_tabela_enter():
    for modo, n, est in [("dois_pontos", 0, "OCIOSO"), ("dois_pontos", 1, "UM_PONTO"),
                         ("dois_pontos", 2, "CONCLUIDA")]:
        m = _med(modo, n); m.enter(); _estado(m, est, n)
    m = _med("soma", 0); m.enter(); _estado(m, "OCIOSO", 0)
    m = _med("soma", 1); m.enter(); _estado(m, "CAMINHO", 1)  # 1 ponto nao conclui
    m = _med("soma", 2); m.enter(); _estado(m, "CAMINHO_CONCLUIDO", 2)
    m.enter(); _estado(m, "CAMINHO_CONCLUIDO", 2)  # Enter em CAMINHO_CONCLUIDO: nada


def test_tabela_duplo_clique():
    m = M.Medicao("dois_pontos")  # OCIOSO: igual ao clique
    m.duplo_clique(A); _estado(m, "UM_PONTO", 1)
    m = M.Medicao("dois_pontos"); m.clicar(A); m.duplo_clique(A); _estado(m, "UM_PONTO", 1)  # nao repete
    m = _med("dois_pontos", 1); m.duplo_clique(C); _estado(m, "UM_PONTO", 1)  # UM_PONTO: nada
    m = _med("dois_pontos", 2); m.duplo_clique(C); _estado(m, "CONCLUIDA", 2)
    m = M.Medicao("soma"); m.clicar(A); m.clicar(B); m.clicar(C)
    m.duplo_clique(C); _estado(m, "CAMINHO_CONCLUIDO", 3)  # conclui sem repetir o ultimo
    assert np.allclose(_pts(m), [A, B, C])
    m.duplo_clique(A); _estado(m, "CAMINHO_CONCLUIDO", 3)
    m = M.Medicao("soma"); m.clicar(A); m.duplo_clique(A); _estado(m, "CAMINHO", 1)  # 1 ponto nao conclui
    m = M.Medicao("soma"); m.duplo_clique(A); _estado(m, "CAMINHO", 1)  # OCIOSO no modo soma


def test_tabela_esc():
    for modo, n, est in [("dois_pontos", 1, "UM_PONTO"), ("dois_pontos", 2, "CONCLUIDA"),
                         ("soma", 1, "CAMINHO"), ("soma", 3, "CAMINHO")]:
        m = _med(modo, n)
        assert m.estado == getattr(M, est)
        assert m.esc() is False; _estado(m, "OCIOSO", 0)
        assert m.esc() is True; _estado(m, "OCIOSO", 0)  # agora sai da ferramenta
    m = _med("soma", 3); m.enter()
    assert m.estado == M.CAMINHO_CONCLUIDO and m.esc() is False; _estado(m, "OCIOSO", 0)
    assert M.Medicao("soma").esc() is True


def test_ponto_repetido():
    m = M.Medicao("soma"); m.clicar(A)
    assert m.clicar((5e-7, 0.0, 0.0)) is False  # < 1e-6 m
    assert m.clicar(A) is False
    _estado(m, "CAMINHO", 1)
    assert m.clicar((1e-3, 0.0, 0.0)) is True; _estado(m, "CAMINHO", 2)
    m = M.Medicao("dois_pontos"); m.clicar(A)
    assert m.clicar(A) is False; _estado(m, "UM_PONTO", 1)


def test_troca_de_modo():
    m = _med("dois_pontos", 2); m.definir_modo("soma")
    assert m.modo == "soma"; _estado(m, "OCIOSO", 0)
    m.clicar(A); m.clicar(B); m.definir_modo("dois_pontos")
    assert m.modo == "dois_pontos"; _estado(m, "OCIOSO", 0)
    with pytest.raises(ValueError):
        m.definir_modo("outro")


def test_limite_1024():
    m = M.Medicao("soma"); aceitos = 0
    for i in range(2000):
        if m.clicar((float(i + 1), 0.0, 0.0)):
            aceitos += 1
    assert m.estado == M.CAMINHO and len(m.pontos) == aceitos
    assert 1000 < aceitos < 2000  # tem limite, mas aceita caminhos longos
    seg, cor = M.linhas(m.pontos, (1e6, 0.0, 0.0), None)
    assert len(seg) <= 1024 and len(seg) == len(cor)  # com a previa
    assert m.clicar((9e6, 0.0, 0.0)) is False and len(m.pontos) == aceitos  # nao aceita ponto novo
    m.enter(); assert m.estado == M.CAMINHO_CONCLUIDO  # ainda conclui


def test_resultado_dois_pontos():
    r = M.resultado([A, B])
    assert r.distancia == pytest.approx(5.0, abs=1e-9)
    assert np.allclose(r.delta, (3, 4, 0), atol=1e-9)
    r = M.resultado([B, A])  # invertido: delta negativo, distancia igual
    assert r.distancia == pytest.approx(5.0, abs=1e-9)
    assert np.allclose(r.delta, (-3, -4, 0), atol=1e-9)
    r = M.resultado([A], B)  # previa com o cursor
    assert r.distancia == pytest.approx(5.0, abs=1e-9) and np.allclose(r.delta, (3, 4, 0))
    r = M.resultado([(1, 2, 3), (1, 2, 5)])
    assert np.allclose(r.delta, (0, 0, 2)) and r.distancia == pytest.approx(2.0)
    assert M.resultado([]) is None and M.resultado([A]) is None


def test_resultado_soma():
    r = M.resultado([A, B, C], modo="soma")  # trechos 5 e 12
    assert r.total == pytest.approx(17.0, abs=1e-9) and r.trecho == pytest.approx(12.0, abs=1e-9)
    assert np.allclose(r.delta, (0, 0, 12)) and r.n_pontos == 3
    r = M.resultado([A, B], (3.0, 4.0, 5.0), modo="soma")  # previa: 5 + 5
    assert r.total == pytest.approx(10.0, abs=1e-9) and r.trecho == pytest.approx(5.0, abs=1e-9)
    assert np.allclose(r.delta, (0, 0, 5))
    r = M.resultado([A, B, C, (0.0, 0.0, 12.0)], modo="soma")  # 5 + 12 + 5 (3 trechos)
    assert r.total == pytest.approx(22.0, abs=1e-9) and np.allclose(r.delta, (-3, -4, 0))
    r = M.resultado([A], B, modo="soma")
    assert r.total == pytest.approx(5.0) and r.trecho == pytest.approx(5.0)
    assert M.resultado([A], modo="soma") is None


def test_formatar_unidades():
    f = M.formatar_comprimento
    assert f(6.0, "mm", 0.001) == "6000 mm"
    assert f(2.7999999999995, "m", 1.0) == "2,8 m"
    assert f(5.0, "cm", 0.01) == "500 cm"
    assert f(2.8, "m", 1.0) == "2,8 m" and f(3.0, "m", 1.0) == "3 m"
    assert f(1.2345678, "m", 1.0) == "1,235 m"  # 1 mm na unidade, sem zeros a direita
    assert f(0.1234, "cm", 0.01) == "12,3 cm"
    assert f(-3.0, "mm", 0.001) == "-3000 mm"
    assert f(2.5, "dm", 0.1) == "25 dm"


def test_formatar_zero_e_menos_zero():
    f = M.formatar_comprimento
    assert f(0.0004999, "mm", 0.001) == "0 mm"
    assert f(-0.0004999, "mm", 0.001) == "0 mm"  # nunca "-0"
    assert f(-0.0, "m", 1.0) == "0 m" and f(0.0, "mm", 0.001) == "0 mm"
    assert f(-0.0004, "m", 1.0) == "0 m"
    assert f(0.0006, "mm", 0.001) == "1 mm"


@pytest.mark.parametrize("simbolo,mpu", [(None, None), ("", 0.0), ("ft", 0.3048), ("xyz", None), ("m", float("nan"))])
def test_formatar_unidade_desconhecida_cai_em_metro(simbolo, mpu):
    assert M.formatar_comprimento(2.8, simbolo, mpu) == "2,8 m"


def test_texto_barra():
    r = M.resultado([A, (6.0, 0.0, 0.0)])
    assert M.texto_barra(r, "mm", 0.001) == "Distância 6000 mm  ΔX 6000  ΔY 0  ΔZ 0"
    assert M.texto_barra(M.resultado([A, B]), "m", 1.0) == "Distância 5 m  ΔX 3  ΔY 4  ΔZ 0"
    assert M.texto_barra(M.resultado([B, A]), "m", 1.0) == "Distância 5 m  ΔX -3  ΔY -4  ΔZ 0"
    pts = [A, (4.0, 0.0, 0.0), (4.0, 4.0, 0.0), (8.0, 4.0, 0.0), (8.0, 8.0, 0.0)]
    r = M.resultado(pts, modo="soma")
    assert M.texto_barra(r, "mm", 0.001) == "Total 16000 mm  Trecho 4000 mm  (5 pontos)"
    pts = [A, (4.0, 0.0, 0.0), (4.0, 4.0, 0.0), (8.0, 4.0, 0.0), (8.0, 8.0, 0.0), (12.0, 8.0, 0.0)]
    r = M.resultado(pts, modo="soma")
    assert M.texto_barra(r, "mm", 0.001) == "Total 20000 mm  Trecho 4000 mm  (6 pontos)"


def test_linhas_contagem():
    seg, cor = M.linhas([], None, None)
    assert seg.shape == (0, 2, 3) and cor.shape == (0, 3)
    assert M.linhas([A], None, None)[0].shape == (0, 2, 3)
    assert M.linhas([], B, None)[0].shape == (0, 2, 3)  # sem ponto, previa nao desenha
    seg, cor = M.linhas([A, B, C], None, None)
    assert seg.shape == (2, 2, 3) and cor.shape == (2, 3)
    assert np.allclose(seg[0], [A, B]) and np.allclose(seg[1], [B, C])
    seg, cor = M.linhas([A, B, C], (9.0, 9.0, 9.0), None)
    assert seg.shape == (3, 2, 3) and np.allclose(seg[2], [C, (9.0, 9.0, 9.0)])
    seg, cor = M.linhas([A], B, None)
    assert seg.shape == (1, 2, 3) and np.allclose(seg[0], [A, B])
    assert np.asarray(seg).dtype.kind == "f" and np.asarray(cor).dtype.kind == "f"


def test_linhas_cores():
    seg, cor = M.linhas([A, B, C], (9.0, 9.0, 9.0), None)
    assert np.allclose(cor, AZUL, atol=1e-2)  # linha e previa em azul de comando
    seg, cor = M.linhas([A, B], (9.0, 9.0, 9.0), None)
    assert np.allclose(cor[0], AZUL, atol=1e-2) and np.allclose(cor[1], AZUL, atol=1e-2)
    dom = {}
    for eixo in (0, 1, 2):
        seg, cor = M.linhas([A, B], (9.0, 9.0, 9.0), eixo)
        assert seg.shape == (2, 2, 3)
        assert np.allclose(cor[0], AZUL, atol=1e-2)  # trecho ja marcado nao muda
        assert cor.min() >= 0 and cor.max() <= 1
        dom[eixo] = cor[1]
    assert dom[0][0] > 0.6 and dom[0][1] < 0.4 and dom[0][2] < 0.4  # X vermelho
    assert dom[1][1] > 0.6 and dom[1][0] < 0.4 and dom[1][2] < 0.4  # Y verde
    assert dom[2][2] > 0.6 and dom[2][0] < 0.4 and dom[2][1] < 0.5  # Z azul
    assert len({tuple(np.round(v, 2)) for v in dom.values()}) == 3


CONTAGEM = {"quadrado": 4, "x": 2, "triangulo": 3, "circulo": 12, "losango": 4, "cruz": 2}


@pytest.mark.parametrize("tipo,n", sorted(CONTAGEM.items()))
@pytest.mark.parametrize("direcao", [(0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 0.6, 0.8)])
def test_marcador_forma(tipo, n, direcao):
    centro, tam = np.array([10.0, -2.0, 3.0]), 0.2
    seg, cor = M.marcador(tipo, tuple(centro), tam, direcao=direcao)
    seg = np.asarray(seg, dtype=float)
    assert seg.shape == (n, 2, 3) and np.asarray(cor).shape == (n, 3)
    assert 0 <= np.min(cor) and np.max(cor) <= 1
    d = np.asarray(direcao) / np.linalg.norm(direcao)
    rel = seg.reshape(-1, 3) - centro
    assert np.abs(rel @ d).max() < 1e-9  # plano perpendicular a direcao
    raio = np.linalg.norm(rel, axis=1)
    assert 0.25 * tam <= raio.max() <= tam  # escala de ~tamanho_m
    assert np.allclose(rel.mean(axis=0), 0, atol=1e-9) or tipo == "triangulo"  # centrado
    assert np.all(np.linalg.norm(seg[:, 1] - seg[:, 0], axis=1) > 1e-6)  # sem segmento nulo
    if tipo in ("quadrado", "triangulo", "circulo", "losango"):  # contornos fechados: cada ponta aparece 2 vezes
        pontas = np.round(seg.reshape(-1, 3), 9)
        _, cont = np.unique(pontas, axis=0, return_counts=True)
        assert np.all(cont == 2)


def test_marcador_padrao_e_escala():
    s1, _ = M.marcador("quadrado", (0, 0, 0), 0.1)
    s2, _ = M.marcador("quadrado", (0, 0, 0), 0.2)
    assert np.allclose(np.asarray(s2), 2 * np.asarray(s1), atol=1e-9)
    assert np.abs(np.asarray(s1)[..., 2]).max() < 1e-9  # direcao padrao +Z: plano XY
    assert not np.allclose(M.marcador("quadrado", (0, 0, 0), 0.1)[0], M.marcador("losango", (0, 0, 0), 0.1)[0])
    with pytest.raises(ValueError):
        M.marcador("hexagono", (0, 0, 0), 0.1)
