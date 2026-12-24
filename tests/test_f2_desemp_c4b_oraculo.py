# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP-C4b (Opus; so o autor do oraculo edita): a planta leve esconde as linhas que a propria peca tapa.
a) Peca vista de cima (toda abaixo do corte): some a linha que uma parte mais alta DA MESMA peca cobre; linha meio coberta e recortada.
b) Nada some a mais: contorno de forma curva aparece (e o que cobre o resto); falha do motor = linhas de hoje.
c) Nada aparece a mais: sem linha de faceta em curva, sem linha repetida, sem emenda de malha virando linha.
d) So vale para quem se ve de cima: forro e viga acima do corte seguem como hoje; piso continua com os aneis (hachura).
e) Uma peca esconde a outra (PO, 23/12: a mesa esconde a cadeira), em qualquer ordem de chegada, e a linha volta quando quem tapa sai.
Numeros calculados a mao; o motor completo so entra no ultimo teste, como conferencia do conjunto. Tudo sintetico."""
import ifcopenshell.geom
import ifcopenshell.guid
import numpy as np
import pytest

import s06_t07_aux as X
import s06_t07c_aux as C
from obim_geometria import visibilidade
from openbim_app.planta2d import completo, leve
from openbim_app.viewport.captura_geometria import arestas_de_malha
from test_f2_desemp_c4a_oraculo import NV, OUTRO, Z_C, _Lig, _caixa, _folhas, _junta


@pytest.fixture(params=["0", "1"], ids=["python", "nativo"], autouse=True)
def motor(request, monkeypatch):
    if request.param == "1":
        pytest.importorskip("obimvisib")
    monkeypatch.setenv("OBIM_VISIB_NATIVO", request.param)


def _camada(**malhas):
    c = leve.CamadaLeve(NV, Z_C, (0.0, 3.0))
    c.adicionar({g: m if isinstance(m, leve.Malha) else leve.Malha(*m, NV) for g, m in malhas.items()})
    return c


def _vista(malha):
    p = _camada(p=malha).peca("p")
    assert not p.provisoria and len(p.segmentos) == 0 and not p.aneis and p.hachura is None
    return p


def _trechos(s, casas=3):
    """Reta horizontal/vertical -> trechos cobertos, juntando os que se tocam. Linha repetida ou sobreposta reprova."""
    por = {}
    for a, b, c, d in np.asarray(s, float).reshape(-1, 4):
        assert abs(a - c) < 1e-5 or abs(b - d) < 1e-5, f"linha torta {(a, b, c, d)}"
        k, i, j = (("x", a), b, d) if abs(a - c) < 1e-5 else (("y", b), a, c)
        por.setdefault((k[0], round(k[1], casas) + 0.0), []).append((min(i, j), max(i, j)))
    saida = {}
    for k, xs in por.items():
        juntos = []
        for i, j in sorted(xs):
            if juntos and i <= juntos[-1][1] + 1e-3:
                assert i >= juntos[-1][1] - 1e-3, f"linha repetida em {k}"
                juntos[-1][1] = j
            else:
                juntos.append([i, j])
        saida[k] = [tuple(round(x, casas) + 0.0 for x in t) for t in juntos]
    return saida


def _ret(x0, y0, x1, y1):
    return {("x", x0): [(y0, y1)], ("x", x1): [(y0, y1)], ("y", y0): [(x0, x1)], ("y", y1): [(x0, x1)]}


def _mesa(folga=0.1, x=0.0):
    """Tampo 1,6 x 0,8 em cima de quatro pes de 5 cm, recuados `folga` da borda."""
    pes = [_caixa(a, b, 0, a + 0.05, b + 0.05, 0.72) for a in (x + folga, x + 1.55 - folga) for b in (folga, 0.75 - folga)]
    return _junta(_caixa(x, 0, 0.72, x + 1.6, 0.8, 0.75), *pes)


def _girado(malha, eixo):
    """Troca de eixos (rotacao de 90 graus): o eixo z da malha vira `eixo`."""
    v, t = malha
    return v[:, {"x": (2, 0, 1), "y": (1, 2, 0)}[eixo]], t


def _cilindro(raio, compr, n, fase):
    """Cilindro em z, fechado, n lados; fase 0,5 deixa uma faceta exatamente de pe quando ele deita."""
    a = 2 * np.pi * (np.arange(n) + fase) / n
    aro = np.c_[raio * np.cos(a), raio * np.sin(a)]
    v = np.vstack([np.c_[aro, np.zeros(n)], np.c_[aro, np.full(n, compr)], [(0, 0, 0), (0, 0, compr)]])
    i = np.arange(n)
    j = (i + 1) % n
    return v, np.vstack([np.c_[i, j, j + n], np.c_[i, j + n, i + n], np.c_[j, i, np.full(n, 2 * n)], np.c_[i + n, j + n, np.full(n, 2 * n + 1)]])


def _esfera(cx, cy, cz, r, n):
    """n faixas de polo a polo e 48 gomos."""
    th, ph = np.linspace(0, np.pi, n + 1), 2 * np.pi * np.arange(48) / 48
    v = np.array([(cx + r * np.sin(a) * np.cos(b), cy + r * np.sin(a) * np.sin(b), cz + r * np.cos(a)) for a in th for b in ph])
    i, k = (m.ravel() for m in np.meshgrid(np.arange(n), np.arange(48), indexing="ij"))
    a, b = 48 * i + k, 48 * i + (k + 1) % 48
    t = np.vstack([np.c_[a, a + 48, b + 48], np.c_[a, b + 48, b]])
    return v, t[np.concatenate([i < n, i < n])]


CADEIRA, INTEIRA = _caixa(0.5, 0.2, 0, 0.9, 0.6, 0.45), _ret(0.5, 0.2, 0.9, 0.6)  # cabe toda embaixo de _mesa()


# ---------- a) esconder ----------

@pytest.mark.parametrize("folga", [0.1, 0.0], ids=["pes_recuados", "pes_rentes"])
def test_mesa_mostra_so_o_tampo(folga):
    p = _vista(_mesa(folga))
    assert _trechos(p.arestas) == _ret(0.0, 0.0, 1.6, 0.8)
    assert len(p.arestas) <= 8 and np.allclose(p.caixa, (0, 0, 1.6, 0.8), atol=1e-3)


def test_linha_meio_coberta_e_recortada_na_borda_de_quem_cobre():
    # prateleira alta (x 0..1, y 0..1) sobre gaveta baixa (x 0,6..1,5, y 0,2..0,7): da gaveta sobra o que passa de x = 1
    p = _vista(_junta(_caixa(0, 0, 0.7, 1, 1, 0.75), _caixa(0.6, 0.2, 0, 1.5, 0.7, 0.4)))
    assert _trechos(p.arestas) == {**_ret(0.0, 0.0, 1.0, 1.0), ("y", 0.2): [(1.0, 1.5)], ("y", 0.7): [(1.0, 1.5)], ("x", 1.5): [(0.2, 0.7)]}


def test_o_que_esta_por_cima_continua_desenhado():
    # vaso em cima da base: os dois contornos aparecem inteiros
    p = _vista(_junta(_caixa(0, 0, 0, 1, 1, 0.5), _caixa(0.3, 0.4, 0.5, 0.6, 0.6, 0.9)))
    assert _trechos(p.arestas) == {**_ret(0.0, 0.0, 1.0, 1.0), **_ret(0.3, 0.4, 0.6, 0.6)}


def test_so_a_parte_abaixo_do_corte_esconde():
    # tampa solta acima do corte (1,2 m), nenhum triangulo no plano: ela nao aparece, nao esconde a mesa e a mesa esconde os pes
    p = _vista(_junta(_mesa(), _caixa(-1, -1, 2.0, 3, 3, 2.1)))
    assert _trechos(p.arestas) == _ret(0.0, 0.0, 1.6, 0.8)


def test_linha_escondida_nao_atrai_o_ima_nem_depois_de_mover():
    c = _camada(m=_mesa())
    assert _trechos(c.segmentos()) == _ret(0.0, 0.0, 1.6, 0.8)
    c.transladar(["m"], (10.0, 0.0))
    assert _trechos(c.segmentos()) == _ret(10.0, 0.0, 11.6, 0.8)


# ---------- b) nada some a mais ----------

@pytest.mark.parametrize("n", [24, 25], ids=["aresta_no_equador", "faceta_de_pe_no_equador"])
@pytest.mark.parametrize("base", [True, False], ids=["sobre_base", "solta"])
def test_bola_tem_contorno_redondo(n, base):
    # raio 0,4 sobre base de 0,4 x 0,4 (canto a 0,283 do centro): a bola tapa a base inteira e so o circulo aparece
    bola = _esfera(0, 0, 0.7, 0.4, n)
    p = _vista(_junta(_caixa(-0.2, -0.2, 0, 0.2, 0.2, 0.3), bola) if base else bola)
    ar = p.arestas
    assert np.abs(np.hypot(ar[:, [0, 2]], ar[:, [1, 3]]) - 0.4).max() < 0.002
    assert np.hypot(ar[:, 2] - ar[:, 0], ar[:, 3] - ar[:, 1]).sum() == pytest.approx(2 * np.pi * 0.4, rel=0.01)


@pytest.mark.parametrize("eixo", ["x", "y"])
@pytest.mark.parametrize("fase", [0.0, 0.5], ids=["aresta_no_extremo", "faceta_de_pe_no_extremo"])
def test_rolo_deitado_tem_os_quatro_lados_e_nenhuma_faceta(eixo, fase):
    r = 0.2 if fase == 0.0 else 0.2 * np.cos(np.pi / 32)
    v, t = _girado(_cilindro(0.2, 1.5, 32, fase), eixo)
    p = _vista((v + (0, 0, 0.3), t))
    ret = _ret(0.0, -r, 1.5, r) if eixo == "x" else _ret(-r, 0.0, r, 1.5)
    assert _trechos(p.arestas) == {(k, round(c, 3) + 0.0): [tuple(round(x, 3) + 0.0 for x in xs) for xs in ts] for (k, c), ts in ret.items()}


def test_pecas_iguais_em_lugares_diferentes_saem_cada_uma_no_seu():
    c = _camada(a=_mesa(), b=_mesa(x=5.0))
    assert _trechos(c.peca("a").arestas) == _ret(0.0, 0.0, 1.6, 0.8)
    assert _trechos(c.peca("b").arestas) == _ret(5.0, 0.0, 6.6, 0.8)


def test_superficie_vertical_sem_tampa_nao_some():
    p = _vista(_folhas([(0.0, 0.0), (0.0, 2.0), (3.0, 2.0)], 0.0, 0.8))
    assert _trechos(p.arestas) == {("x", 0.0): [(0.0, 2.0)], ("y", 2.0): [(0.0, 3.0)]}


@pytest.mark.parametrize("como", ["erro", "vazio"])
def test_se_o_motor_falha_a_peca_sai_com_as_linhas_de_hoje(monkeypatch, como):
    def quebrado(pecas, *a, **k):
        if como == "erro":
            raise MemoryError("sem memoria")
        return [[] for _ in pecas]
    monkeypatch.setattr(visibilidade, "linhas_visiveis_multi", quebrado)
    monkeypatch.setattr(visibilidade, "linhas_visiveis", lambda *a, **k: quebrado([0])[0])
    ar = _vista(_mesa()).arestas
    assert np.hypot(ar[:, 2] - ar[:, 0], ar[:, 3] - ar[:, 1]).sum() >= 4.8 - 1e-6
    assert set(_ret(0.0, 0.0, 1.6, 0.8)) <= set(_trechos(ar))
    if como == "erro":  # sem saber o que a mesa tapa, a cadeira fica inteira
        assert _trechos(_camada(mesa=_mesa(), cadeira=CADEIRA).peca("cadeira").arestas) == INTEIRA


# ---------- c) nada aparece a mais ----------

def test_emenda_de_malha_com_folga_minima_nao_vira_linha():
    # tampo em duas metades com vertices 4 milesimos de mm fora do lugar: hoje a solda junta e a emenda nao aparece
    def metade(x0, x1, dentro):
        v, t = _caixa(x0, 0, 0, x1, 1, 0.5)
        return v, t[~(v[t][:, :, 0] == dentro).all(axis=1)]
    p = _vista(_junta(metade(0.0, 0.5, 0.5), metade(0.500004, 1.0, 0.500004)))
    assert _trechos(p.arestas) == _ret(0.0, 0.0, 1.0, 1.0)


# ---------- d) quem nao se ve de cima, e o piso ----------

def _hoje(malha):
    """Todas as arestas vivas em planta, como a leve faz hoje (sem esconder)."""
    a = arestas_de_malha(np.asarray(malha[0], float), malha[1])[:, :, :2].reshape(-1, 4)
    a = a[np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1]) > 1e-9]
    return {tuple(sorted(((x0, y0), (x1, y1)))) for x0, y0, x1, y1 in (np.round(a, 6) + 0.0).tolist()}


def _conjunto(ar):
    return {tuple(sorted(((x0, y0), (x1, y1)))) for x0, y0, x1, y1 in (np.round(ar, 6) + 0.0).tolist()}


def _placa_com_caixa_embaixo(z):
    return _junta(_caixa(0, 0, z, 2, 1, z + 0.1), _caixa(0.5, 0.3, z - 0.2, 1.0, 0.6, z))


def test_forro_visto_de_baixo_mantem_o_que_pende_dele(monkeypatch):
    m = _placa_com_caixa_embaixo(2.6)
    lig = _Lig(monkeypatch, {"f": (m, NV, "IfcCovering")}, 3.0, "FORRO")
    d = lig._calcular({"f": leve.Malha(*m, NV, eh_forro=True)}, (), lig._params, 0, None).preparado["f"]
    assert _conjunto(d["ar"]) == _hoje(m) and len(d["ar"]) == 8 and not d["prov"]


def test_viga_acima_do_corte_mantem_a_alma():
    m = _junta(_caixa(0, 0, 2.7, 3, 0.2, 2.72), _caixa(0, 0.09, 2.52, 3, 0.11, 2.7), _caixa(0, 0, 2.5, 3, 0.2, 2.52))
    p = _vista(leve.Malha(*m, OUTRO, eh_viga=True))
    assert _conjunto(p.arestas) == _hoje(m) and ((0.0, 0.09), (3.0, 0.09)) in _conjunto(p.arestas)


def _moldura(z0, z1):
    """Laje 3 x 3 com furo 1 x 1 no meio: malha fechada, sem face interna."""
    xy = [(0, 0), (3, 0), (3, 3), (0, 3), (1, 1), (2, 1), (2, 2), (1, 2)]
    v = np.array([(x, y, z) for z in (z0, z1) for x, y in xy], float)
    t = []
    for i in range(4):
        j = (i + 1) % 4
        for a, b, c, d in ((i + 8, j + 8, j + 12, i + 12), (j, i, i + 4, j + 4), (i, j, j + 8, i + 8), (j + 4, i + 4, i + 12, j + 12)):
            t += [(a, b, c), (a, c, d)]
    return v, np.array(t)


def test_piso_com_furo_mantem_os_dois_aneis():
    p = _vista(leve.Malha(*_moldura(-0.2, 0.0), NV, eh_piso=True))
    assert _trechos(p.arestas) == {**_ret(0.0, 0.0, 3.0, 3.0), **_ret(1.0, 1.0, 2.0, 2.0)}
    assert sorted(len(a) for a in p.aneis_vista) == [4, 4]
    assert sorted(round(float(np.ptp(a[:, 0])), 3) for a in p.aneis_vista) == [1.0, 3.0]


# ---------- fora do esquadro (30 graus, a 80 m da origem) ----------

COS, SEN, LONGE = np.cos(np.pi / 6), np.sin(np.pi / 6), (80.0, -65.0)


def _torta(malha):
    v, t = malha
    return np.c_[v[:, :2] @ np.array([(COS, SEN), (-SEN, COS)]) + LONGE, v[:, 2]], t


def _endireita(ar):
    return ((np.asarray(ar, float).reshape(-1, 2) - LONGE) @ np.array([(COS, -SEN), (SEN, COS)])).reshape(-1, 4)


@pytest.mark.parametrize("folga", [0.1, 0.0], ids=["pes_recuados", "pes_rentes"])
def test_mesa_fora_do_esquadro(folga):
    p = _vista(_torta(_mesa(folga)))
    assert _trechos(_endireita(p.arestas)) == _ret(0.0, 0.0, 1.6, 0.8) and len(p.arestas) <= 8


def test_superficie_vertical_fora_do_esquadro_sai_sem_linha_repetida():
    p = _vista(_torta(_folhas([(0.0, 0.0), (0.0, 2.0), (3.0, 2.0)], 0.0, 0.8)))
    assert _trechos(_endireita(p.arestas)) == {("x", 0.0): [(0.0, 2.0)], ("y", 2.0): [(0.0, 3.0)]} and len(p.arestas) == 2


def test_piso_fora_do_esquadro_mantem_os_dois_aneis():
    p = _vista(leve.Malha(*_torta(_moldura(-0.2, 0.0)), NV, eh_piso=True))
    assert _trechos(_endireita(p.arestas)) == {**_ret(0.0, 0.0, 3.0, 3.0), **_ret(1.0, 1.0, 2.0, 2.0)}
    assert sorted(len(a) for a in p.aneis_vista) == [4, 4]
    assert sorted(leve._area_anel(a) for a in p.aneis_vista) == [pytest.approx(1.0, abs=1e-3), pytest.approx(9.0, abs=1e-3)]


# ---------- e) uma peca esconde a outra ----------

@pytest.mark.parametrize("ordem", [("mesa", "cadeira"), ("cadeira", "mesa")], ids="-".join)
def test_cadeira_toda_embaixo_da_mesa_some_mas_continua_na_planta(ordem):
    c = _camada(**{g: {"mesa": _mesa(), "cadeira": CADEIRA}[g] for g in ordem})
    p = c.peca("cadeira")
    assert len(p.arestas) == 0 and len(p.segmentos) == 0 and not p.provisoria
    assert np.allclose(p.caixa, (0.5, 0.2, 0.9, 0.6), atol=1e-6)
    assert _trechos(c.segmentos()) == _trechos(c.peca("mesa").arestas) == _ret(0.0, 0.0, 1.6, 0.8)


def test_cadeira_meio_coberta_e_recortada_mesmo_com_encosto_mais_alto_que_a_mesa():
    # assento ate 0,45 entra 0,2 m embaixo da mesa; encosto ate 0,9 fica fora: quem ordena a peca toda pelo topo erra
    cad = _junta(_caixa(1.4, 0.2, 0, 1.8, 0.6, 0.45), _caixa(1.75, 0.2, 0.45, 1.8, 0.6, 0.9))
    c = _camada(mesa=_mesa(), cadeira=cad)
    assert _trechos(c.peca("cadeira").arestas) == {("y", 0.2): [(1.6, 1.8)], ("y", 0.6): [(1.6, 1.8)], ("x", 1.75): [(0.2, 0.6)], ("x", 1.8): [(0.2, 0.6)]}
    assert _trechos(c.peca("mesa").arestas) == _ret(0.0, 0.0, 1.6, 0.8)


def test_mesa_recorta_a_linha_do_piso_mas_nao_a_hachura():
    c = _camada(piso=leve.Malha(*_moldura(-0.2, 0.0), NV, eh_piso=True), mesa=_mesa(x=2.5))
    p = c.peca("piso")
    assert _trechos(p.arestas) == {**_ret(0.0, 0.0, 3.0, 3.0), **_ret(1.0, 1.0, 2.0, 2.0), ("y", 0.0): [(0.0, 2.5)], ("x", 3.0): [(0.8, 3.0)]}
    assert sorted(leve._area_anel(a) for a in p.aneis_vista) == [pytest.approx(1.0, abs=1e-3), pytest.approx(9.0, abs=1e-3)]


@pytest.mark.parametrize("quem", ["armario_acima_do_corte", "peca_cortada", "piso", "mesa_sobre_nivel_de_baixo"])
def test_quem_nao_esconde_a_vizinha(quem):
    placa = {"armario_acima_do_corte": leve.Malha(*_caixa(0, 0, 1.5, 2, 1, 2.1), NV), "peca_cortada": leve.Malha(*_caixa(0, 0, 0.5, 2, 1, 3), NV),
             "piso": leve.Malha(*_caixa(0, 0, 0.5, 2, 1, 0.6), NV, eh_piso=True), "mesa_sobre_nivel_de_baixo": leve.Malha(*_mesa(), NV)}[quem]
    c = leve.CamadaLeve(NV, Z_C, (0.0, 3.0), niveis_referencia=(OUTRO,))
    c.adicionar({"placa": placa, "cadeira": leve.Malha(*CADEIRA, OUTRO if quem.startswith("mesa") else NV)})
    assert c.peca("placa") is not None and _trechos(c.peca("cadeira").arestas) == INTEIRA


def test_planta_viva_refaz_a_vizinha_no_fundo(monkeypatch):
    """Cada peca chega num calculo separado, como na tela. O motor so pode rodar no calculo: ao aplicar (thread da tela) ele esta quebrado."""
    lig = _Lig(monkeypatch, {g: (CADEIRA, NV, "IfcFurniture") for g in ("mesa", "cadeira")}, 3.0)
    lig.camada = leve.CamadaLeve(NV, Z_C, (0.0, 3.0))

    def quebrado(*a, **k):
        raise AssertionError("motor chamado ao aplicar")

    def passo(itens, remover=()):
        calc = lig._trabalho(lambda a: (itens, remover), 0, None, (0.0, 0.0, 0.0))
        with monkeypatch.context() as mp:
            mp.setattr(visibilidade, "linhas_visiveis", quebrado)
            mp.setattr(visibilidade, "linhas_visiveis_multi", quebrado)
            lig.camada.remover(calc.remover)
            lig.camada.aplicar(calc.preparado)
            return _trechos(lig.camada.peca("cadeira").arestas)
    meia = {("y", 0.2): [(0.6, 0.9)], ("y", 0.6): [(0.6, 0.9)], ("x", 0.9): [(0.2, 0.6)]}
    assert passo({"cadeira": CADEIRA}) == INTEIRA
    assert passo({"mesa": _mesa()}) == {}
    assert passo({"mesa": _mesa(x=-1.0)}) == meia  # mesa andou: refaz a vizinha
    assert passo({"mesa": _mesa(x=5.0)}) == INTEIRA  # vizinha do lugar antigo
    assert passo({"mesa": _mesa()}) == {}
    assert passo({"cadeira": CADEIRA}) == {}  # so a cadeira foi refeita: a mesa ja estava la
    assert passo({}, ("mesa",)) == INTEIRA


def test_mesa_escondida_pelo_usuario_mostra_a_cadeira():
    from openbim_app.planta2d.vista import VistaPlanta
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    c = _camada(mesa=_mesa(), cadeira=CADEIRA)
    w = VistaPlanta(c)

    def desenhadas():
        return {k.guid for k in w.comandos_desenho() if k.tipo == "vista"}
    assert desenhadas() == {"mesa"}
    w.definir_escondidos(("mesa",))
    assert desenhadas() == {"cadeira"} and _trechos(c.segmentos(ocultos=("mesa",))) == INTEIRA
    w.definir_escondidos(())
    assert desenhadas() == {"mesa"} and app is not None
    w.definir_selecao(("cadeira",))  # escolhida por outra janela: o realce mostra a peca inteira
    assert any(k.tipo == "selecao" and k.guid == "cadeira" for k in w.comandos_desenho())


# ---------- conferencia com o desenho completo ----------

def test_movel_isolado_sai_igual_ao_desenho_completo():
    from openbim_app.desenho.planta import gerar_planta
    from openbim_app.vistas_ifc import criar_vista
    f, _ = C.modelo("IFC4")
    pav = f.by_type("IfcBuildingStorey")[0]
    partes = [(20, 20, 0.7, 1.6, 0.8, 0.05), (20.1, 20.1, 0, 0.05, 0.05, 0.7), (21.4, 20.3, 0.2, 0.6, 0.3, 0.1), (20.5, 20.2, 0.75, 0.3, 0.3, 0.2)]
    ents = [X.caixa(f, "IfcFurniture", f"m{i}", 0, 0, 0, *p[3:]) for i, p in enumerate(partes)]
    itens = []
    for e, p in zip(ents, partes):
        s = e.Representation.Representations[0].Items[0]
        s.Position.Location.Coordinates = tuple(float(x) for x in p[:3])
        itens.append(s)
    movel = ents[0]
    movel.Representation.Representations[0].Items = itens
    X.conter(f, pav, movel)
    gid = criar_vista(f, "P", "PLANTA", origem=(0, 0, 1.2))
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatingStructure=pav, RelatedElements=[f.by_guid(gid)])
    r = gerar_planta(f, gid, componentes=True, motor_visivel=True, pesados="silhueta", sem_projecao=True)  # como a tela pede
    g = completo.ler(r.svg).grupos[movel.GlobalId]
    do_motor = np.vstack([np.hstack([a[:-1], a[1:]]) for a in g.vista])
    cfg = ifcopenshell.geom.settings()
    cfg.set(cfg.USE_WORLD_COORDS, True)
    geo = ifcopenshell.geom.create_shape(cfg, movel).geometry
    malha = np.asarray(geo.verts, float).reshape(-1, 3), np.asarray(geo.faces, int).reshape(-1, 3)
    assert _trechos(_vista(malha).arestas) == _trechos(do_motor)
    assert ("x", 20.1) not in _trechos(do_motor) and _trechos(do_motor)[("x", 22.0)] == [(20.3, 20.6)]
