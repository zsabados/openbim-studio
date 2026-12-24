# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-B2 (Opus; só o autor do oráculo edita): motor puro do corte. Contrato: reports/F2-V2D/spec-b2.md.
`openbim_app.planta2d.corte2d` (sem Qt; obim_geometria e shapely só importados dentro das funções):
  preparar_corte(malhas, quadro, materiais=None, *, escala_denominador=100., max_triangulos=MAX_TRIANGULOS_CAPTURA) -> dict
     malhas {guid: leve.Malha}; quadro = vistas_ifc.QuadroCorte (B1), na mesma origem das malhas; materiais como em
     CamadaLeve.preparar. Saída {guid: dados ou None} para CamadaLeve.aplicar, com TODA guid da entrada; None = não aparece.
`openbim_app.planta2d.leve.hachura_com_teto(aneis, material, escala_denominador)` -> (n, 4) ou None (a conta de hoje, separada).
Casos à mão. Sem dizer outra coisa: olhando para +y, u = x, v = z, w = -y; janela u -10..10, v -5..8; profundidade 6."""
import math
import pickle
import os
import subprocess
import sys

import numpy as np
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

C30, S30 = math.cos(math.radians(30)), 0.5
JANELA = (-10., 10., -5., 8.)
PAREDE = (1, 1.15, -1, 3, 0, 2.8)  # atravessa o plano: 0,15 x 2,80


def quadro(origem=(0., 0., 0.), u=(1., 0., 0.), w=(0., -1., 0.), janela=JANELA, prof=6.):
    from openbim_app.vistas_ifc import QuadroCorte
    return QuadroCorte(origem, u, (0., 0., 1.), w, janela, prof, True)


def solido(xs, ys, zs, vazios=()):
    """Casca fechada e soldada da grade xs x ys x zs sem as células `vazios`; só faces de fora, sem emenda por dentro."""
    n = (len(xs) - 1, len(ys) - 1, len(zs) - 1)
    cheias = {c for c in np.ndindex(*n)} - set(vazios)
    ids, tris = {}, []
    for c in sorted(cheias):
        for e in range(3):
            for s in (0, 1):
                viz = tuple(c[k] + (2 * s - 1) * (k == e) for k in range(3))
                if viz in cheias:
                    continue
                a, b = (e + 1) % 3, (e + 2) % 3
                q = [ids.setdefault(tuple(c[k] + s * (k == e) + da * (k == a) + db * (k == b) for k in range(3)), len(ids))
                     for da, db in ((0, 0), (1, 0), (1, 1), (0, 1))][::1 if s else -1]
                tris += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
    return np.array([(xs[i], ys[j], zs[k]) for i, j, k in ids], float), np.array(tris, int)


def cx(x0, x1, y0, y1, z0, z1):
    return solido((x0, x1), (y0, y1), (z0, z1))


def malha(vt, nivel="N", **k):
    from openbim_app.planta2d.leve import Malha
    return Malha(vt[0], vt[1], nivel, **k)


def rodar(pecas, q=None, mats=None, **k):
    from openbim_app.planta2d import corte2d
    r = corte2d.preparar_corte({g: m if hasattr(m, "nivel") else malha(m) for g, m in pecas.items()}, q or quadro(), mats, **k)
    assert set(r) == set(pecas), "toda guid da entrada tem de sair, com None se não aparece"
    return r


def camada(pecas, *a, **k):
    from openbim_app.planta2d.leve import CamadaLeve
    c = CamadaLeve(None, 0., (0., 0.))
    c.aplicar(rodar(pecas, *a, **k))
    return c


def ret(u0, v0, u1, v1):
    return [(u0, v0, u1, v0), (u1, v0, u1, v1), (u1, v1, u0, v1), (u0, v1, u0, v0)]


def iguais(segs, esperado, tol=1e-4):
    """Mesmo traço, sem ligar para ordem, sentido nem divisão."""
    from shapely.geometry import MultiLineString
    a, b = (MultiLineString([((s[0], s[1]), (s[2], s[3])) for s in np.asarray(x, float).reshape(-1, 4)]) for x in (segs, esperado))
    assert a.difference(b.buffer(tol)).length <= tol, f"linha sobrando: {np.round(segs, 4).tolist()}"
    assert b.difference(a.buffer(tol)).length <= tol, f"linha faltando: {np.round(segs, 4).tolist()}"


def anel(a, *cantos):
    assert len(a) == len(cantos), f"{len(a)} vértices, esperado {len(cantos)} (sem colineares)"
    for c in cantos:
        assert np.hypot(*(np.asarray(a) - c).T).min() <= 1e-5, f"falta o canto {c}"


def cantos(u0, v0, u1, v1):
    return (u0, v0), (u1, v0), (u1, v1), (u0, v1)


def cortada(p, *rets):
    """Peça só cortada, com uma região retangular por item de `rets`."""
    assert len(p.aneis) == len(rets) and not p.provisoria and not p.outro_nivel and p.z_topo == pytest.approx(0, abs=1e-9)
    for a, r in zip(sorted(p.aneis, key=lambda a: tuple(a.min(axis=0))), sorted(rets)):
        anel(a, *cantos(*r))
    iguais(p.segmentos, [s for r in rets for s in ret(*r)])


def test_parede_laje_forro_e_rodape_na_cota():
    c = camada({"P": cx(*PAREDE), "L": cx(0, 5, -1, 3, -.2, 0), "F": cx(1.15, 5, -1, 3, 2.5, 2.52), "R": cx(1.15, 1.165, -1, 3, 0, .07)})
    for g, r in {"P": (1, 0, 1.15, 2.8), "L": (0, -.2, 5, 0), "F": (1.15, 2.5, 5, 2.52), "R": (1.15, 0, 1.165, .07)}.items():
        cortada(c.peca(g), r)
        assert not len(c.peca(g).arestas), "o contorno do corte não se repete como linha de vista"
    v, t = cx(*PAREDE)  # como o 3D entrega: float32, tris em fila e sem solda
    cortada(camada({"P": malha((v[t].reshape(-1, 3).astype(np.float32), np.arange(t.size, dtype=np.uint32)))}).peca("P"), (1, 0, 1.15, 2.8))


def test_janela_atravessada_da_duas_partes_e_porta_deixa_so_a_verga():
    p = camada({"P": solido((1, 1.15), (-1, -.5, .5, 3), (0, 1, 2.1, 2.8), {(0, 1, 1)})}).peca("P")
    cortada(p, (1, 0, 1.15, 1), (1, 2.1, 1.15, 2.8))
    iguais(p.arestas, [(1, 1, 1, 2.1), (1.15, 1, 1.15, 2.1)])  # o lado do vão que continua atrás do plano
    # porta até o piso: sobra só a verga
    cortada(camada({"P": solido((1, 1.15), (-1, -.5, .5, 3), (0, 2.1, 2.8), {(0, 1, 0)})}).peca("P"), (1, 2.1, 1.15, 2.8))


def test_parede_ao_comprido_com_porta_e_o_que_se_ve_pelo_vao():
    parede = solido((0, 1, 1.9, 4), (-.1, .1), (0, 2.1, 2.8), {(1, 0, 0)})
    c = camada({"P": parede, "armario": cx(.5, 3, 2, 3, .3, 1), "tubo": cx(2.5, 2.6, .02, .05, 1, 1.1), "atras": cx(2.2, 3.5, 1, 2, 1, 2)})
    anel(*c.peca("P").aneis, (0, 0), (1, 0), (1, 2.1), (1.9, 2.1), (1.9, 0), (4, 0), (4, 2.8), (0, 2.8))
    a = c.peca("armario")
    iguais(a.arestas, [(1, .3, 1.9, .3), (1, 1, 1.9, 1)])  # só o trecho dentro do vão
    assert a.caixa == pytest.approx((1, .3, 1.9, 1), abs=1e-4)
    assert c.peca("tubo") is None, "peça dentro do miolo cortado não aparece"
    assert c.peca("atras") is None


def test_corte_a_30_graus():
    q = quadro(u=(C30, S30, 0.), w=(S30, -C30, 0.))
    p = camada({"P": cx(1, 1.15, -5, 5, 0, 2.8)}, q).peca("P")
    a, b = 1 / C30, 1.15 / C30  # largura 0,15 / cos 30
    cortada(p, (a, 0, b, 2.8))
    fim = 1.15 * C30 + 5 * S30  # canto (1,15; 5), a 3,76 m do plano
    iguais(p.arestas, [(b, 0, fim, 0), (b, 2.8, fim, 2.8), (fim, 0, fim, 2.8)])


def test_malha_aberta_vira_linha():
    v = np.array([(2, -1, 0), (2, 1, 0), (2, 1, 2), (2, -1, 2)], float)
    c = camada({"S": (v, np.array([(0, 1, 2), (0, 2, 3)]))})
    p = c.peca("S")
    iguais(p.segmentos, [(2, 0, 2, 2)])
    assert p.aneis == () and not p.provisoria and p.hachura is None
    iguais(c.segmentos(), [(2, 0, 2, 2)])  # atrai o ímã, como na planta


def test_face_exatamente_no_plano():
    r = rodar({"atras": cx(0, 1, 0, 1, 0, 1), "frente": cx(3, 4, -1, 0, 0, 1)})
    assert not len(r["atras"]["segs"]) and r["frente"] is None
    iguais(r["atras"]["ar"], ret(0, 0, 1, 1))
    assert r["atras"]["z_topo"] == pytest.approx(0, abs=1e-9)


def test_escondida_meia_tapada_e_altura_de_quem_esta_na_frente():
    c = camada({"perto": cx(0, 2, 1, 2, 0, 2), "tapada": cx(.5, 1.5, 3, 4, .5, 1.5), "meia": cx(1, 3, 3, 4, .5, 1.5)})
    iguais(c.peca("perto").arestas, ret(0, 0, 2, 2))
    iguais(c.peca("meia").arestas, [(2, .5, 3, .5), (3, .5, 3, 1.5), (2, 1.5, 3, 1.5)])
    assert c.peca("meia").caixa == pytest.approx((2, .5, 3, 1.5), abs=1e-4)
    assert c.peca("tapada") is None
    assert (c.peca("perto").z_topo, c.peca("meia").z_topo) == pytest.approx((-1, -3))


def test_fora_do_bloco_nao_entra_e_nao_esconde():
    alvo = cx(0, 2, 1, 2, 0, 2)
    r = rodar({"alvo": alvo, "costas": cx(0, 2, -3, -1, 0, 2), "fundo": cx(0, 2, 7, 8, 0, 9), "lado": cx(10.02, 12, 1, 2, 0, 1),
               "cima": cx(0, 1, 1, 2, 8.02, 9), "atravessa o fundo": cx(4, 5, 5, 9, 0, 1), "corte fora": cx(11, 12, -1, 1, 0, 1)})
    assert {g for g, d in r.items() if d is not None} == {"alvo", "atravessa o fundo"}
    iguais(r["alvo"]["ar"], ret(0, 0, 2, 2))
    iguais(r["atravessa o fundo"]["ar"], ret(4, 0, 5, 1))


def test_metade_fora_da_janela_e_aparada_no_limite():
    c = camada({"V": cx(8, 12, 1, 2, 0, 1), "C": cx(8, 12, -1, 1, 3, 3.2)})
    iguais(c.peca("V").arestas, [(8, 0, 10, 0), (8, 1, 10, 1), (8, 0, 8, 1)])  # sem risco falso em u = 10
    assert c.peca("V").caixa == pytest.approx((8, 0, 10, 1), abs=1e-6)
    anel(*c.peca("C").aneis, *cantos(8, 3, 10, 3.2))  # a região cortada fecha no limite
    assert max(a[:, 0].max() for a in c.peca("V").aneis_vista) == pytest.approx(10, abs=1e-6)


def test_olhando_para_menos_y_espelha_e_a_origem_desloca():
    q = quadro(origem=(100., 50., 3.), u=(-1., 0., 0.), w=(0., 1., 0.))
    d = rodar({"A": cx(97, 99, 47, 48, 4, 5)}, q)["A"]  # u = 100 - x, v = z - 3, w = y - 50
    iguais(d["ar"], ret(1, 1, 3, 2))
    assert d["z_topo"] == pytest.approx(-2)


def test_clique_perto_ganha_e_tapada_nao_entra():
    from openbim_app.planta2d import selecao2d as S
    c = camada({"longe": cx(0, 3, 3, 4, 0, 3), "perto": cx(.5, 2.5, 1, 2, .5, 2.5), "tapada": cx(1, 2, 2.2, 2.4, 1, 2)})
    assert [k.guid for k in S.candidatos(c, 1.5, 1.5, .01)] == ["perto", "longe"]
    assert [k.guid for k in S.candidatos(c, .2, .2, .01)] == ["longe"]
    assert S.caixa(c, (-1, -1), (4, 4)) == S.caixa(c, (4, 4), (-1, -1)) == ("longe", "perto")


def test_clique_no_vao_pega_o_vidro_e_nao_a_parede():
    from openbim_app.planta2d import selecao2d as S
    c = camada({"P": solido((0, 1, 2, 4), (2, 2.2), (0, 1, 2.1, 2.8), {(1, 0, 1)}), "V": cx(1.05, 1.95, 2.08, 2.12, 1.05, 2.05)})
    assert [k.guid for k in S.candidatos(c, 1.5, 1.5, .01)] == ["V"]
    assert [k.guid for k in S.candidatos(c, 3, 1.5, .01)] == ["P"]


def test_silhueta_em_l_e_acima_do_teto_vira_caixa():
    from openbim_app.planta2d import selecao2d as S
    ele = solido((0, 1, 3), (1, 2), (0, 1, 3), {(1, 0, 1)})  # falta o canto x 1..3, z 1..3
    linhas = [(0, 0, 3, 0), (3, 0, 3, 1), (3, 1, 1, 1), (1, 1, 1, 3), (1, 3, 0, 3), (0, 3, 0, 0)]
    for teto, pega in ((200_000, []), (4, ["L"])):
        c = camada({"L": ele}, max_triangulos=teto)
        iguais(c.peca("L").arestas, linhas)  # as linhas são as de verdade nos dois casos
        assert not c.peca("L").provisoria
        assert [k.guid for k in S.candidatos(c, 2, 2, .01)] == pega


def test_marcas_da_peca():
    c = camada({"viga": malha(cx(0, 1, 1, 2, 2, 3), None, eh_viga=True), "rodape": malha(cx(3, 4, 1, 2, 0, .1), "OUTRO", eh_rodape=True)})
    v, r = c.peca("viga"), c.peca("rodape")
    assert (v.nivel, v.outro_nivel, v.eh_viga) == (None, False, False), "sem nível entra; viga não fica tracejada no corte"
    assert (r.nivel, r.outro_nivel, r.eh_rodape) == ("OUTRO", False, True)


def test_hachura_por_material_com_o_teto_da_planta(monkeypatch):
    from openbim_app.planta2d import hachura as H
    from openbim_app.planta2d import leve
    concreto, pecas = ("Concreto", None), {"P": cx(*PAREDE), "V": cx(3, 4, 1, 2, 0, 1)}
    r = rodar(pecas, mats={"P": concreto, "V": concreto}, escala_denominador=50.)
    aneis = r["P"]["aneis"]
    esperado = H.linhas_hachura(aneis, H.PADROES["concreto"], 50.)
    assert len(esperado) and r["V"]["hachura"] is None
    np.testing.assert_allclose(r["P"]["hachura"], esperado)
    np.testing.assert_allclose(leve.hachura_com_teto(aneis, concreto, 50.), esperado)
    np.testing.assert_allclose(leve.hachura_com_teto(aneis, None, 50.), H.linhas_hachura(aneis, H.PADROES["generica"], 50.))
    monkeypatch.setattr(leve, "MAX_SEGMENTOS_HACHURA", 0)
    assert leve.hachura_com_teto(aneis, concreto, 50.) is None and rodar(pecas)["P"]["hachura"] is None


def test_peca_ruim_nao_derruba_as_outras_nem_muda_a_entrada():
    boas = {"P": cx(*PAREDE), "A": cx(3, 4, 1, 2, 0, 1)}
    v, t = cx(6, 7, 1, 2, 0, 1)
    ruins = {"indice": (v, t + 99), "nan": (v * np.nan, t), "vazia": (np.zeros((0, 3)), np.zeros((0, 3), int)), "sem malha": (None, None)}
    copia = pickle.dumps(boas)
    com, sem = rodar({**ruins, **boas}), rodar(boas)
    assert pickle.dumps(boas) == copia
    for g in boas:
        iguais(com[g]["ar"] if g == "A" else com[g]["segs"], sem[g]["ar"] if g == "A" else sem[g]["segs"])
    assert com["vazia"] is None and com["sem malha"] is None
    assert all(com[g] is None or com[g]["prov"] for g in ("indice", "nan"))
    assert rodar({}) == {}
    assert set(pickle.loads(pickle.dumps(com))) == set(com)  # pode ir e voltar de um processo filho (B0)


def test_corte_do_b1_num_ifc_em_milimetros():
    import test_f2_v2d_b1_oraculo as B1
    import openbim_app.vistas_ifc as V
    f, _ = B1.arquivo()
    desl = (100., 50., 3.)
    q = V.ler_quadro(f, B1.criar(f), desl)  # linha de (1, 2) a (5, 2), olha para +y, z de -5 a 8, profundidade 2,5
    v, t = cx(2, 2.15, 1, 3, 0, 2.8)
    (v2, t2), (v3, t3) = cx(3, 4, 4, 5, 0, 1), cx(3, 4, 4.6, 5, 2, 3)
    c = camada({"P": (v - desl, t), "dentro": (v2 - desl, t2), "alem": (v3 - desl, t3)}, q)
    cortada(c.peca("P"), (1, 5, 1.15, 7.8))  # u = x - 1, v = z + 5
    iguais(c.peca("dentro").arestas, ret(2, 5, 3, 6))
    assert c.peca("alem") is None


def test_importa_sem_qt_e_sem_o_motor():
    cod = ("import sys, openbim_app.planta2d.corte2d as c; assert c.preparar_corte; "
           "print([m for m in sys.modules if m.split('.')[0] in ('PySide6', 'obim_geometria', 'shapely')])")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}  # o conftest so muda o sys.path deste processo
    r = subprocess.run([sys.executable, "-c", cod], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr[-400:]
    assert r.stdout.strip() == "[]"
