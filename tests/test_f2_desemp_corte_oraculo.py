# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-DESEMP-corte (Opus; só o autor do oráculo edita). Contrato: reports/F2-DESEMP/spec-corte.md.
Cartão C1 (test_c1_*): `linhas_visiveis_vista` e `linhas_visiveis_multi` ganham `celula_min=0.002`; só o corte da tela passa 0.05.
  A silhueta sai das arestas de borda, sem mandar os triângulos para a união. O desenho não muda.
Cartão C2 (test_c2_*): `corte2d.preparar_corte(..., memo=None)`; memo = dicionário de quem chama, preenchido pela função.
  Com memo, a saída é igual à conta do zero e só se refaz o que mudou e quem a mudança pode tapar ou descobrir.
  Na ligação, só a fase 2 passa memo.
Olhando para +y: u = x, v = z, w = -y. Nenhum teste mede relógio."""
import math
import threading

import numpy as np
import pytest
import shapely
from obim_geometria import visibilidade as VIS
from openbim_app.planta2d import corte2d
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b2_oraculo import cx, iguais, malha, quadro, ret, rodar, solido
from test_f2_v2d_b2p_corte import cena, igual, quadros
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A_, A2_, B_ATRAS_DE_A2, B_LIVRE, _aguardar, _pastas_isoladas, base, carregar, completa, corte, erros, janela7, peca,
    trocar, vista)

MATS = {"a_cortada": ("Concreto", None), "b_cortada": ("Bloco cerâmico", None)}


# --- C1: grade ---
def espiar(monkeypatch, alvo, nome, anotar):
    real, fila = getattr(alvo, nome), []
    trava = threading.Lock()

    def fn(*a, **k):
        with trava:
            fila.append(anotar(*a, **k))
        return real(*a, **k)
    monkeypatch.setattr(alvo, nome, fn)
    return fila


def test_c1_so_o_corte_da_tela_usa_a_grade_de_5_cm(monkeypatch):
    celulas = espiar(monkeypatch, VIS, "_mapa_z_conservador", lambda *a: a[-1])
    pecas = {"a": cx(0, 1, 1, 2, 0, 1), "b": cx(.5, 2, 3, 4, 0, 2)}
    rodar(pecas)
    assert celulas and all(c == pytest.approx(.05) for c in celulas)
    celulas.clear()
    VIS.linhas_visiveis_multi(list(pecas.values()))  # planta e prancha
    VIS.linhas_visiveis_vista(list(pecas.values()), quadro(), profundidade=6.)
    assert len(celulas) == 2 and all(c == pytest.approx(.002) for c in celulas)


@pytest.mark.parametrize("semente", range(3))
def test_c1_linhas_iguais_bit_a_bit_nas_duas_grades(semente):
    for q in quadros():
        pecas = list(cena(semente).values())
        fina, grossa = (VIS.linhas_visiveis_vista(pecas, q, profundidade=q.profundidade, janela=q.janela, celula_min=c)
                        for c in (.002, .05))
        assert sum(map(len, fina)) > 50
        assert all(len(a) == len(b) and all(map(np.array_equal, a, b)) for a, b in zip(fina, grossa))


# --- C1: silhueta ---
def rosca(n=96, m=48, R=2., r=.5):
    """Rosca de eixo y, centro (0, 3, 1): de frente é um anel de n lados."""
    a, b = np.meshgrid(np.arange(n) * 2 * math.pi / n, np.arange(m) * 2 * math.pi / m, indexing="ij")
    k = R + r * np.cos(b)
    v = np.stack([k * np.cos(a), 3 + r * np.sin(b), 1 + k * np.sin(a)], -1).reshape(-1, 3)
    i, j = np.meshgrid(np.arange(n), np.arange(m), indexing="ij")
    p = lambda di, dj: (((i + di) % n) * m + (j + dj) % m).ravel()
    return v, np.concatenate([np.stack([p(0, 0), p(1, 0), p(1, 1)], 1), np.stack([p(0, 0), p(1, 1), p(0, 1)], 1)])


def folha(pontos, y=2., nx=20, nz=20, dobra=None):
    """Folha aberta (sem espessura) (x0, x1, z0, z1) em nx x nz quadrados; dobra(x) -> x."""
    x0, x1, z0, z1 = pontos
    x, z = np.meshgrid(np.linspace(x0, x1, nx + 1), np.linspace(z0, z1, nz + 1), indexing="ij")
    v = np.stack([x if dobra is None else dobra(x), y + .001 * x, z], -1).reshape(-1, 3)
    i, j = (k.ravel() for k in np.meshgrid(np.arange(nx), np.arange(nz), indexing="ij"))
    c = i * (nz + 1) + j
    return v, np.concatenate([np.stack([c, c + nz + 1, c + nz + 2], 1), np.stack([c, c + nz + 2, c + 1], 1)])


def junta(*pecas):
    v, t, n = [], [], 0
    for a, b in pecas:
        v.append(a), t.append(np.asarray(b) + n)
        n += len(a)
    return np.vstack(v), np.vstack(t)


def silhueta(d):
    p = [shapely.Polygon(a) for a in d["aneis_vista"]]
    assert p and all(x.is_valid for x in p)
    s = shapely.union_all(p)
    assert s.area == pytest.approx(sum(x.area for x in p), abs=1e-5), "partes não se sobrepõem"
    return s


def test_c1_silhueta_de_malha_pesada_com_furo_e_sem_unir_triangulos(monkeypatch):
    v, t = rosca()
    tamanhos = espiar(monkeypatch, shapely, "union_all", lambda g, *a, **k: np.size(g))
    s = silhueta(rodar({"R": (v, t)})["R"])
    assert max(tamanhos) < len(t) / 4, "triângulos foram para a união"
    assert s.area == pytest.approx(96 / 2 * math.sin(2 * math.pi / 96) * (2.5 ** 2 - 1.5 ** 2), rel=1e-6)
    assert not s.contains(shapely.Point(0, 1)) and s.contains(shapely.Point(2, 1))


@pytest.mark.parametrize("peca_,certo", [
    (folha((0, 2, 0, 1)), shapely.box(0, 0, 2, 1)),  # aberta
    (folha((0, 2, 0, 1), dobra=lambda x: np.where(x > 1.5, 3 - x, x)), shapely.box(0, 0, 1.5, 1)),  # dobrada sobre si: a dobra é borda
    (junta(cx(0, 2, 1, 2, 0, 1), cx(1, 3, 2.5, 3, .5, 2)), shapely.union_all([shapely.box(0, 0, 2, 1), shapely.box(1, .5, 3, 2)])),
    (junta(cx(0, 3, 1, 1.1, 0, 3), cx(1, 2, 2, 3, 1, 2)), shapely.box(0, 0, 3, 3)),  # contorno todo dentro da outra
    (junta(cx(0, 1, 1, 2, 0, 1), cx(1, 2, 1, 2, 0, 1), cx(5, 6, 1, 2, 0, 1)), shapely.union_all([shapely.box(0, 0, 2, 1), shapely.box(5, 0, 6, 1)])),
    (solido((0, 1, 2, 3), (1, 2), (0, 1, 2, 3), {(1, 0, 1)}), shapely.box(0, 0, 3, 3) - shapely.box(1, 1, 2, 2)),
], ids=["folha", "dobrada", "duas", "por_dentro", "encostadas_e_solta", "furo"])
def test_c1_silhueta_a_mao(peca_, certo):
    s = silhueta(rodar({"P": peca_})["P"])
    assert s.symmetric_difference(certo).area < 1e-5
    v, t = peca_  # como o 3D entrega: float32 sem solda
    s = silhueta(rodar({"P": (v[t].reshape(-1, 3).astype(np.float32), np.arange(t.size).reshape(-1, 3))})["P"])
    assert s.symmetric_difference(certo).area < 1e-5


@pytest.mark.parametrize("semente", range(3))
def test_c1_silhueta_igual_a_uniao_dos_triangulos(semente):
    """Triângulos soltos ao acaso, sem aresta comum: o pior caso para achar a borda."""
    p = np.random.default_rng(semente).uniform((-3, 1, 0), (3, 4, 5), (60, 3, 3))
    p = p[:, :1] + (p - p[:, :1]) * .3
    certo = shapely.union_all(shapely.polygons(p[..., [0, 2]]))
    s = silhueta(rodar({"P": (p.reshape(-1, 3), np.arange(180).reshape(-1, 3))})["P"])
    assert s.symmetric_difference(certo).area < 1e-4  # cerca de 100 m de borda x a solda da malha


def vao(*na_frente):
    """Janela recuada num vão justo de 1 x 1 m; `na_frente`: o que tapa."""
    pecas = {"parede": solido((-2, 0, 1, 3), (1.9, 2.2), (0, 1, 2, 2.8), {(1, 0, 1)}),
             "janela": malha(cx(0, 1, 2, 2.1, 1, 2), eh_esquadria=True)}
    return rodar({**pecas, **{f"f{i}": p for i, p in enumerate(na_frente)}})["janela"]


def tapada(esq, dir_, *cortes):
    """Janela à vista de esq a dir_. O lado em `cortes` é da peça da frente (PR 320, cartao-janela-corte.md, regra 2):
    recua 0,1 mm para dentro do que se vê e para a 0,2 mm do contorno próprio, que fica no lugar."""
    lados = [(x, 1, x, 2) if x not in cortes else (x + d, 1.0002, x + d, 1.9998) for x, d in ((esq, 1e-4), (dir_, -1e-4))]
    return [(esq, 1, dir_, 1), (esq, 2, dir_, 2), *lados]


def test_c1_contorno_da_janela_no_vao():
    iguais(vao()["ar"], ret(0, 1, 1, 2))
    for tampa in (cx(-.5, .5, 1, 1.1, .5, 2.5), folha((-.5, .5, .5, 2.5), y=1)):
        iguais(vao(tampa)["ar"], tapada(.5, 1, .5))
    # duas tampas, uma pesada, que só juntas deixam a faixa do meio
    iguais(vao(folha((-.5, .25, .5, 2.5), y=1), cx(.75, 1.5, 1.2, 1.3, .5, 2.5))["ar"], tapada(.25, .75, .25, .75))
    assert vao(cx(-.5, 1.5, 1, 1.1, .5, 2.5), folha((-.5, .5, .5, 2.5), y=1.5)) is None


# --- C2: motor com memo ---
def sala(n, x):
    """Cortada, tampa na frente, armário e janela atrás; tudo a menos de 4 m de x."""
    m = lambda vt, **k: malha((np.asarray(vt[0], float), vt[1]), **k)
    return {f"{n}_cortada": m(cx(x, x + .15, -1, 1, 0, 2.8)), f"{n}_tampa": m(cx(x + 1, x + 3, 1, 1.1, 0, 2)),
            f"{n}_armario": m(cx(x + 1.2, x + 2.8, 2, 2.5, 0, 1.8)), f"{n}_mesa": m(folha((x + .5, x + 1.5, 0, 1), y=1.5)),
            f"{n}_parede": m(solido((x + .5, x + 1.5, x + 2.5, x + 3.5), (4, 4.3), (0, 1, 2, 2.8), {(1, 0, 1)})),
            f"{n}_janela": m(cx(x + 1.5, x + 2.5, 4.1, 4.2, 1, 2), eh_esquadria=True)}


def salas():
    return {**sala("a", -9.), **sala("b", 3.)}


def andar(m, dx=0., dy=0., dz=0.):
    return m._replace(verts=m.verts + (dx, dy, dz))


EDICOES = {
    "tampa_anda": lambda s: s.update(a_tampa=andar(s["a_tampa"], .7)),
    "tampa_vai_para_tras": lambda s: s.update(a_tampa=andar(s["a_tampa"], 0, 2)),
    "apagar_revela_o_armario": lambda s: s.pop("a_tampa"),
    "cortada_sai_do_plano": lambda s: s.update(a_cortada=andar(s["a_cortada"], 1.5, 1.5)),
    "vista_vira_cortada": lambda s: s.update(a_tampa=andar(s["a_tampa"], 0, -1.05)),
    "some_da_vista": lambda s: s.update(a_mesa=andar(s["a_mesa"], 0, 20)),
    "peca_nova_tapa": lambda s: s.update(a_nova=malha(cx(-8.8, -5.7, .5, .6, 0, 2.5))),
    "janela_anda": lambda s: s.update(a_janela=andar(s["a_janela"], .2)),
    "malha_nova_no_lugar": lambda s: s.update(a_mesa=malha(cx(-8.5, -7.5, 1.5, 1.6, 0, 1.2))),
    "vira_esquadria": lambda s: s.update(a_armario=s["a_armario"]._replace(eh_esquadria=True)),
    "vira_rodape": lambda s: s.update(a_mesa=s["a_mesa"]._replace(eh_rodape=True)),
}


def contas(monkeypatch):
    return (espiar(monkeypatch, VIS, "_visibilidade_hibrida", lambda *a, **k: len(a[2])),
            espiar(monkeypatch, corte2d, "_silhueta", lambda *a, **k: len(a[0])))


@pytest.mark.parametrize("nome", EDICOES)
def test_c2_igual_a_conta_do_zero_e_a_outra_sala_nao_se_refaz(nome, monkeypatch):
    s, memo = salas(), {}
    igual(rodar(s, mats=MATS), rodar(s, mats=MATS, memo=memo))
    assert rodar(s)["a_armario"] is None and memo
    depois = dict(s)
    EDICOES[nome](depois)
    certo = rodar(depois, mats=MATS)
    motor, sil = contas(monkeypatch)
    igual(certo, rodar(depois, mats=MATS, memo=memo))
    assert len(motor) <= 7, "refez a outra sala"
    assert len(sil) <= 3, "silhueta é da peça: só a da mexida e a de quem estava tapado"
    if nome == "apagar_revela_o_armario":
        assert certo["a_armario"] is not None
    igual(rodar(s, mats=MATS), rodar(s, mats=MATS, memo=memo))  # desfazer


def test_c2_sem_mudanca_nao_refaz_nada(monkeypatch):
    s, memo = salas(), {}
    antes = rodar(s, mats=MATS, memo=memo)
    motor, sil = contas(monkeypatch)
    igual(antes, rodar({g: m._replace() for g, m in s.items()}, mats=MATS, memo=memo))  # Malha nova, mesmas matrizes
    assert motor == [] and sil == []


def test_c2_so_material_ou_escala(monkeypatch):
    s, memo = salas(), {}
    antes = rodar(s, mats=MATS, memo=memo)
    motor, sil = contas(monkeypatch)
    outro = {**MATS, "a_cortada": ("Madeira", None)}
    for mats, k in ((outro, {}), (outro, {"escala_denominador": 25.}), (None, {}), (MATS, {})):
        novo = rodar(s, mats=mats, memo=memo, **k)
        assert motor == [] and sil == []
        igual(rodar(s, mats=mats, **k), novo)
        motor.clear(), sil.clear()
    igual(antes, novo)
    mats = dict(MATS)  # o mesmo dicionário, mudado por quem chama
    rodar(s, mats=mats, memo=memo)
    mats["a_cortada"] = outro["a_cortada"]
    igual(rodar(s, mats=outro), rodar(s, mats=mats, memo=memo))


def test_c2_quadro_ou_teto_novo_refaz_tudo():
    s, memo = salas(), {}
    for q, k in ((quadro(), {}), (quadro(prof=3.), {}), (quadro(janela=(-9.5, 2., -1., 1.5)), {}), (quadro(origem=(0, 1.05, 0)), {}),
                 (quadro(), {"max_triangulos": 100}), (quadro(), {})):
        igual(rodar(s, q, **k), rodar(s, q, memo=memo, **k))


def test_c2_quem_chama_pode_mudar_a_saida():
    """A camada escreve no dicionário da peça (`eixo`): a conta seguinte não pode herdar."""
    s, memo = salas(), {}
    for d in rodar(s, memo=memo).values():
        if d:
            d.update(eixo="mexido", nivel="mexido")
    for d in (r := rodar(s, memo=memo)).values():
        if d:
            d.update(eixo="mexido")
    igual(rodar(s), rodar(s, memo=memo))
    assert r is not None


def test_c2_erro_no_meio_nao_estraga_a_conta_seguinte(monkeypatch):
    s, memo = salas(), {}
    rodar(s, memo=memo)
    s["a_tampa"] = andar(s["a_tampa"], .7)

    def quebra(*a, **k):
        raise RuntimeError("de propósito")
    with monkeypatch.context() as m:
        m.setattr(VIS, "linhas_visiveis_vista", quebra)
        with pytest.raises(RuntimeError):
            rodar(s, memo=memo)
    igual(rodar(s), rodar(s, memo=memo))


@pytest.mark.parametrize("semente", range(4))
def test_c2_vinte_passos_ao_acaso(semente):
    """Mover, apagar, pôr de volta: depois de cada passo, igual ao zero, bit a bit."""
    sorte, q = np.random.default_rng(semente), quadros()[semente % 2]
    todas = {g: malha((np.asarray(v, float), t), eh_esquadria=g.startswith(("porta", "janela", "c1"))) for g, (v, t) in cena(semente).items()}
    agora, memo = dict(todas), {}
    rodar(agora, q, memo=memo)
    for _ in range(20):
        for g in sorte.choice(list(todas), sorte.integers(1, 4), replace=False):
            if g in agora and sorte.random() < .3:
                del agora[g]
            else:
                agora[g] = andar(todas[g], *np.round(sorte.uniform(-2, 2, 3), 2))
        igual(rodar(agora, q), rodar(agora, q, memo=memo))


# --- C2: na aba ---
@pytest.fixture
def cheio(corte):
    """A, B e K do B3 mais dez peças longe deles, lado a lado."""
    t = corte
    t.longe = {peca(t): cx(6.5 + .1 * i, 6.55 + .1 * i, 1, 1.2, 0, 2.8) for i in range(10)}
    carregar(t, t.longe)
    completa(t.lig)
    return t


def test_c2_aba_mover_refaz_so_a_vizinhanca(cheio, erros, monkeypatch):
    t = cheio
    motor, _ = contas(monkeypatch)
    trocar(t, {t.A: A2_})
    completa(t.lig)
    vista(t.lig, t.B, B_ATRAS_DE_A2)
    vista(t.lig, t.A, ret(4, 5, 8, 7.8))
    assert 2 <= len(motor) <= 4, "fase 1: A; fase 2: A, B e no máximo K"
    motor.clear()
    t.v.definir_ocultos((t.A,))
    vista(completa(t.lig), t.B, B_LIVRE)
    assert len(motor) <= 2
    motor.clear()
    t.v.definir_ocultos(())
    vista(completa(t.lig), t.B, B_ATRAS_DE_A2)
    assert len(motor) <= 3
    assert set(t.lig.camada.guids()) == {t.A, t.B, t.K, *t.longe}, "quem não se refez continua na tela"
    assert erros == [] and t.s.ruins == []


def test_c2_aba_segundo_passo_com_a_fase_2_no_meio(cheio, erros):
    """O resultado do primeiro passo é jogado fora; o segundo não pode achar que ele já está na tela."""
    t = cheio
    t.s.prender = lambda g: len(g) > 1
    trocar(t, {t.A: A2_})
    assert _aguardar(t.s.presa.is_set, 15.0)
    trocar(t, {t.K: cx(-1.5, -1.35, -2, 2, 0, 2.8)})
    t.s.soltar.set()
    completa(t.lig)
    vista(t.lig, t.A, ret(4, 5, 8, 7.8))
    vista(t.lig, t.B, B_ATRAS_DE_A2)
    assert t.lig.camada.peca(t.K).caixa == pytest.approx((.5, 5, .65, 7.8), abs=1e-4)
    trocar(t, {}, [t.A])
    vista(completa(t.lig), t.B, B_LIVRE)
    assert erros == [] and t.s.ruins == []


def test_c2_aba_limpar_e_carregar_de_novo(cheio, erros):
    t = cheio
    t.v.limpar()
    assert _aguardar(lambda: t.lig.camada.guids() == [], 5.0)
    carregar(t, {t.A: A_, t.B: cx(1, 5, 3, 3.2, 0, 2.8)})
    completa(t.lig)
    assert set(t.lig.camada.guids()) == {t.A, t.B}
    trocar(t, {}, [t.A])
    vista(completa(t.lig), t.B, B_LIVRE)
    assert erros == []
