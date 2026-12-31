# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP com o programa como ele vai ao usuario: hibrido de moveis e cache 3D LIGADOS (so o autor do oraculo edita).
Os oraculos antigos fixam os dois desligados; aqui os mesmos passos deles rodam ligados, com a mesma regua:
- depois de cada passo (e de cada desfazer/refazer) nenhuma peca some nem sobra na planta, as que nao sao movel sao IGUAIS ao
  inteiro do zero, e cada movel e o retangulo calculado da posicao dele no IFC (conta independente do motor);
- a tela ligada pinta o mesmo que a desligada; reabrir pelo cache 3D da as mesmas malhas da conversao.
O `xfail(strict=True)` que resta e DEFEITO conhecido (D4 da revisao de 28/12); corrigido o produto, tirar a marca."""
import hashlib
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import shapely

import s06_t07_aux as S7
import test_f2_desemp_mover_oraculo_b as M
from openbim_app import niveis as N, paredes as PA
from openbim_app.planta2d import ligacao
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_desemp_mover_oraculo_b import casa, do_zero, na_tela  # noqa: F401
from test_f2_s03_c6_oraculo import t as niveis_3d  # noqa: F401
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, abrir, erros, janela7  # noqa: F401
from test_s04_t29b_reinicio_oraculo import _rodar, conferir_igual, modelo  # noqa: F401

MOVEIS = {"Mesa": (0.8, 0.6, 0.7), "Armario": (0.8, 0.6, 2.0), "Banco": (0.8, 0.6, 0.7), "Novo": (0.5, 0.4, 0.4)}  # m
CORTE = 1.2


@pytest.fixture(autouse=True)
def _ligado(monkeypatch):
    monkeypatch.delenv("OBIM_HIBRIDO_MOVEIS", raising=False)
    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)


# --- regua ---
def _uniao(polis):
    """Desenho como conjunto de pontos: nao importa em quantos pedacos a linha vem."""
    linhas = [np.asarray(p, float) for p in polis if len(p) >= 2]
    return shapely.unary_union([shapely.LineString(p) for p in linhas]) if linhas else shapely.LineString()


def _mesmo_traco(a, b, tol=1e-3):
    return not a.is_empty and not b.is_empty and shapely.hausdorff_distance(a, b, densify=0.05) <= tol


def _parado(t):
    lig = t.lig

    def quieto():
        return (not lig._timer.isActive() and not lig._timer_des.isActive() and lig._chave is None and not lig.ocupada()
                and lig._hibrido_em_voo == 0)
    for _ in range(2):  # a leitura do passo pode armar o relogio do completo depois da 1a volta
        assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
        assert _aguardar(quieto, 30.0), f"a planta nao assentou; falhas: {t.falhas}"
    assert not lig.simplificada() and t.falhas == []


def _do_ifc(t):
    """(guids do nivel, {guid do movel: (retangulo na cena, cortado)}) direto do arquivo."""
    vivos, moveis = set(), {}
    with t.pr.sessao.ler() as f:
        k, nivel = PA._k(f), f.by_guid(t.niveis["Térreo"])
        for r in nivel.ContainsElements:
            for e in r.RelatedElements:
                if not e.is_a("IfcElement") or not e.Representation:
                    continue
                vivos.add(e.GlobalId)
                if e.is_a("IfcFurniture"):
                    lx, ly, lz = MOVEIS[e.Name]
                    x, y = (v / k - d for v, d in zip(e.ObjectPlacement.RelativePlacement.Location.Coordinates[:2], DESL[:2]))
                    moveis[e.GlobalId] = shapely.box(x, y, x + lx, y + ly).exterior, lz > CORTE
    return vivos, moveis


def _pintados(t):
    return {c.guid for c in t.lig.widget.comandos_desenho() if c.guid and c.tipo in ("corte", "vista")}


def _linhas_do_movel(t, g):
    """(corte, vista, tem hachura) de quem pinta o movel: o completo (hibrido) ou, se ele nao o tem, a camada leve."""
    w = t.lig.widget
    if g in w._completo:
        x = w._completo[g]
        return x.corte, x.vista, bool(x.hachura) or w._hach_comp.get(g) is not None
    p = w.camada.peca(g)
    corte, vista = (np.asarray(a, float).reshape(-1, 2, 2) for a in (p.segmentos, p.arestas))
    return corte, vista, p.hachura is not None and len(p.hachura) > 0


def conferir(t):
    vivos, moveis = _do_ifc(t)
    assert _pintados(t) == vivos, "toda peca do nivel aparece pintada, e nada alem delas"
    tela, zero = na_tela(t), do_zero(t)
    difere = [t.nome(g) for g in (set(tela) | set(zero)) - set(moveis) if tela.get(g) != zero.get(g)]
    assert not difere, f"pecas diferentes do completo do zero: {difere}"
    linhas = {}
    for g, (contorno, cortado) in moveis.items():
        corte, vista, hachura = _linhas_do_movel(t, g)
        assert bool(len(corte)) == cortado, f"{t.nome(g)}: cortado so se passa da altura do corte"
        assert _mesmo_traco(_uniao(corte if cortado else vista), contorno), f"{t.nome(g)}: fora do lugar"
        linhas[g] = _uniao([*corte, *vista])
        assert _mesmo_traco(linhas[g], contorno), f"{t.nome(g)}: linha fora do contorno"
        assert hachura or not cortado, f"{t.nome(g)}: cortado tem hachura"
    return {**{g: v for g, v in tela.items() if g not in moveis},
            **{g: shapely.normalize(shapely.set_precision(x, 1e-3)).wkt for g, x in linhas.items()}}


def _comandos(t):
    """O que a tela pinta, por peca e tipo, sem depender de como a linha foi partida."""
    por = {}
    for c in t.lig.widget.comandos_desenho():
        if c.guid and c.tipo in ("corte", "vista"):
            por.setdefault((c.guid, c.tipo, c.cor, c.largura), []).append(c.pontos)
    return {k: _uniao(v) for k, v in por.items()}


def _conferir_comandos(a, b, tol=0.1):
    assert set(a) == set(b), "mesmas pecas, mesmos tipos de linha"
    assert not [k for k in a if not _mesmo_traco(a[k], b[k], tol)]


# --- passos ---
def _criar_movel(t):
    def fn(f):
        k = PA._k(f)
        e = S7.caixa(f, "IfcFurniture", "Novo", 15.0 * k, 10.0 * k, 0.0, *(v * k for v in MOVEIS["Novo"]))
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), e)
    t.bruto(fn)


def _varios(t):
    """Seguidos, sem esperar desenho nenhum."""
    M._andar_movel(t, t.M, 0.2, 0.0)
    M._mover(t, [t.X], (0.5, 0.0, 0.0))
    M._andar_movel(t, t.K, 0.3, 0.1)
    M._apagar(t, [t.M])
    t.w.desfazer_global()


DESFAZ, REFAZ = M.DESFAZ, M.REFAZ
PASSOS = {
    **{n: p for n, (_m, p) in M.PARCIAIS.items()},
    "movel desencosta da parede": [lambda t: M._andar_movel(t, t.M, 8.0, 0.0), DESFAZ, REFAZ],
    "apagar a parede encostada no movel": [lambda t: M._apagar(t, [t.X]), DESFAZ, REFAZ],
    "mover a parede encostada no movel": [lambda t: M._mover(t, [t.X], (0.5, 0.0, 0.0)), DESFAZ, REFAZ],
    "apagar o movel encostado": [lambda t: M._apagar(t, [t.M]), DESFAZ, REFAZ],
    "apagar o movel cortado": [lambda t: M._apagar(t, [t.K]), DESFAZ, REFAZ],
    "apagar movel e parede juntos": [lambda t: M._apagar(t, [t.M, t.X]), DESFAZ, REFAZ],
    "criar movel": pytest.param([_criar_movel, DESFAZ, REFAZ], marks=pytest.mark.xfail(strict=True, reason=(
        "defeito: criar movel mexe no nivel, a leve rele tudo e o completo nao e pedido; as paredes caem no desenho simples"))),
    "movel vai para outro nivel": [lambda t: M._trocar_de_nivel(t, t.M, "Cobertura"), DESFAZ, REFAZ],
    "varios seguidos": [_varios],
}


@pytest.mark.parametrize("passos", PASSOS.values(), ids=PASSOS)
def test_1_depois_de_cada_passo_nada_some_e_tudo_esta_no_lugar(casa, passos):  # noqa: F811
    t = casa
    antes = conferir(t)
    for passo in passos:
        t.calculadas.clear()
        passo(t)
        _parado(t)
        calculadas = set(t.calculadas)
        agora = conferir(t)
        assert t.Z not in calculadas, "a parede longe foi recalculada (pedido do pavimento inteiro)"
        if passo is DESFAZ:
            assert agora == antes, "desfazer devolve o desenho do comeco"


@pytest.mark.parametrize("passo", ["mover", "apagar"])
def test_2_movel_preso_na_corrente_de_paredes(casa, passo):  # noqa: F811
    """O caso test_6 do oraculo antigo: la o movel so entrava no completo com a corrente aberta; ligado, esta sempre."""
    t = casa
    t.parede((13.4, -0.9), (20.0, -0.9))
    w2 = t.parede((20.0, -0.9), (20.0, 6.0))
    t.parede((20.0, 6.0), (14.0, 4.0))

    def banco(f):
        k = PA._k(f)
        m = S7.caixa(f, "IfcFurniture", "Banco", 13.0 * k, 0.3 * k, 0.0, 0.8 * k, 0.6 * k, 0.7 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), m)
    t.bruto(banco)
    _parado(t)
    antes = conferir(t)
    {"mover": lambda: M._mover(t, [w2], (3.0, 0.0, 0.0), desconectar=True), "apagar": lambda: M._apagar(t, [w2])}[passo]()
    _parado(t)
    conferir(t)
    t.w.desfazer_global()
    _parado(t)
    assert conferir(t) == antes


def _aereo(t):
    def fn(f):
        k = PA._k(f)
        e = S7.caixa(f, "IfcFurniture", "Aereo", 3.0 * k, 5.0 * k, 1.6 * k, 1.0 * k, 0.5 * k, 0.5 * k)
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), e)
        return e.GlobalId
    return t.bruto(fn)


def _tela_ligada_e_desligada(t, monkeypatch):
    saida = []
    for valor in (None, "0"):
        if valor is not None:
            monkeypatch.setenv("OBIM_HIBRIDO_MOVEIS", valor)
            assert t.w.fechar_aba(t.w.abas.indice_da_vista(t.lig.gid))
            t.lig._j._cache_completo.clear()  # senao a aba volta com o desenho guardado do hibrido
            t.lig = abrir(t)
            _parado(t)
            assert not t.lig._hibrido, "pre-condicao: desligado"
        else:
            assert {t.M, t.K} <= set(t.lig._hibrido), "pre-condicao: ligado"
        saida.append(_comandos(t))
    return saida


def test_3_tela_ligada_pinta_o_mesmo_que_desligada(casa, monkeypatch):  # noqa: F811
    """Movel encostado e paredes: identicos. O contorno do movel cortado tambem; o traco a mais sobre ele e o test_4.
    Diferenca aceita: o movel todo acima do corte, que a tela desligada pinta, some (PO, F2-VISTAS: acima do corte nada
    aparece)."""
    t = casa
    aereo = _aereo(t)
    _parado(t)
    ligada, desligada = _tela_ligada_e_desligada(t, monkeypatch)
    assert aereo not in {k[0] for k in ligada}, "acima do corte nao aparece"
    desligada = {k: v for k, v in desligada.items() if k[0] != aereo}
    a_mais = {k for k in ligada if k[0] == t.K and k[1] == "vista"}
    _conferir_comandos({k: v for k, v in ligada.items() if k not in a_mais}, desligada)


def test_4_movel_cortado_nao_ganha_linha_de_vista_sobre_o_contorno(casa):  # noqa: F811
    t = casa
    x = t.lig.widget._completo[t.K]
    sobre = _uniao(x.vista).intersection(_uniao(x.corte).buffer(1e-3))
    assert sobre.length < 1e-2, f"{sobre.length:.2f} m de vista sobre o corte"


def test_5_reabrir_a_aba_mostra_a_mesma_planta(casa):  # noqa: F811
    t = casa
    M._andar_movel(t, t.M, 0.3, 0.0)
    _parado(t)
    antes, tela = conferir(t), _comandos(t)
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(t.lig.gid))
    t.lig = abrir(t)
    _parado(t)
    assert conferir(t) == antes
    _conferir_comandos(_comandos(t), tela)


# --- cache 3D ---
def test_6_reabrir_pelo_cache_da_as_mesmas_malhas_da_conversao(modelo, monkeypatch):  # noqa: F811
    """O controle do reinicio (T29b) com o cache: desligado, primeira abertura (grava) e segunda (le)."""
    with monkeypatch.context() as m:
        m.setenv("OBIM_CACHE_3D", "0")
        ref = _rodar(modelo, m)
    grava, le = _rodar(modelo, monkeypatch), _rodar(modelo, monkeypatch)
    for (lotes, r, esp), conversoes in ((ref, 1), (grava, 1), (le, 0)):
        assert r.estado == "concluido" and r.produtos_com_malha == 12 and not r.sem_malha and lotes
        assert len(esp.conversao) == conversoes and r.cache_hit is (conversoes == 0) and esp.dois_vivos == 0
    conferir_igual(ref[:2], grava[:2], "sem cache contra a que grava")
    conferir_igual(ref[:2], le[:2], "sem cache contra a que le")


def _subir_terreo(x):
    antes = x.mundo("A")
    assert abs(antes[0][2]) < 1e-3, "controle: A nasce no chao"
    x.plano(N.MudarCota(x.g["Terreo"], 1.0, False))
    x.ocioso(2)
    return antes


def test_7_mudar_a_cota_recarrega_certo_e_desfaz(niveis_3d):  # noqa: F811
    x = niveis_3d
    antes = _subir_terreo(x)
    subiu = x.mundo("A")
    assert all(np.allclose(b, a + (0, 0, 1), atol=1e-3) for a, b in zip(antes, subiu)), "nao pode vir a malha velha do cache"
    x.w.action_desfazer.trigger()
    x.ocioso(3)
    assert all(np.allclose(b, a, atol=1e-3) for a, b in zip(antes, x.mundo("A")))
    assert _aguardar(lambda: not any(Path(c).exists() for c in x.copias()), 5)


def test_8_copia_temporaria_nao_vai_ao_cache(niveis_3d):  # noqa: F811
    x = niveis_3d
    cache0 = sorted(x.cache.rglob("*"))
    assert any(p.suffix == ".obim3d" for p in cache0), "pre-condicao: cache ligado"
    _subir_terreo(x)
    assert sorted(x.cache.rglob("*")) == cache0


def _soma_lenta(monkeypatch, leitura):
    """Disco lento: a n-esima leitura inteira do arquivo leva 0,1 s por MB. Devolve o aviso de que ela comecou."""
    from viewport_qrhi import foto_arquivo
    comecou, vezes = threading.Event(), []

    def blake2b(**k):
        h = hashlib.blake2b(**k)
        vezes.append(1)
        n = len(vezes)

        def update(b):
            h.update(b)
            if n == leitura:
                comecou.set()
                time.sleep(0.1)
        return SimpleNamespace(update=update, hexdigest=h.hexdigest)
    monkeypatch.setattr(foto_arquivo, "hashlib", SimpleNamespace(blake2b=blake2b))
    return comecou


@pytest.mark.parametrize("leitura, manter, cache", [
    pytest.param(1, False, True, id="antes da carga"),
    pytest.param(2, False, True, id="depois da carga"),
    pytest.param(1, True, False, id="mantendo o arquivo, antes"),
    pytest.param(2, True, False, id="mantendo o arquivo, depois"),
])
def test_9_cancelar_durante_a_soma_solta_logo(modelo, monkeypatch, tmp_path, leitura, manter, cache):  # noqa: F811
    """Arquivo de 40 MB em disco lento: cancelar nao espera o resto da leitura, sai como cancelada e nao deixa cache."""
    from viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga
    grande = tmp_path / "grande.ifc"
    grande.write_bytes(Path(modelo.caminho).read_bytes() + (b" " * 1023 + b"\n") * (40 * 1024))
    comecou = _soma_lenta(monkeypatch, leitura)
    car = CarregadorMalhas(str(grande), threads=1, manter_arquivo=manter, usar_cache=cache)
    car.iniciar()
    try:
        fim = time.perf_counter() + 60.0
        while not comecou.is_set() and time.perf_counter() < fim:
            car.obter(timeout=0.02)
        assert comecou.is_set(), "pre-condicao: a leitura da soma aconteceu"
        car.cancelar()
        assert car.aguardar(1.0), "a thread segue lendo depois de cancelada"
        r = car.obter(timeout=1.0)
        assert isinstance(r, ResumoCarga) and r.estado == "cancelado" and r.erro is None and car.arquivo is None
        assert not [p for p in (tmp_path / "cache-openbim").rglob("*") if p.is_file()], "cancelada nao deixa cache nem .tmp"
    finally:
        car.cancelar()
        assert car.aguardar(60.0)


def test_10_quantas_vezes_a_carga_le_o_arquivo_para_a_soma(modelo, monkeypatch):  # noqa: F811
    """Par ligado de test_viewport_carregador::test_soma_so_com_manter_arquivo: a soma e a chave do cache, entao a que grava le
    antes e depois, a que acerta le 1 vez, e quem nao usa o cache (copia temporaria) nao le."""
    from viewport_qrhi import foto_arquivo
    pedidos, original = [], foto_arquivo.tirar
    monkeypatch.setattr(foto_arquivo, "tirar", lambda c, com_soma=True: pedidos.append(com_soma) or original(c, com_soma))
    for opcoes, somas, acertou in (({"usar_cache": False}, 0, False), ({}, 2, False), ({}, 1, True), ({"usar_cache": False}, 0, False)):
        pedidos.clear()
        _l, r, _e = _rodar(modelo, monkeypatch, **opcoes)
        assert r.estado == "concluido" and r.cache_hit is acertou
        assert pedidos.count(True) == somas, (opcoes, pedidos)


# --- D1: o recorte so tira o que cai sobre o contorno ---
def test_11_vista_abaixo_do_corte_continua_fora_do_contorno():
    """Torre cortada com um degrau baixo encostado: o contorno da torre e so corte; os 3 lados livres do degrau seguem inteiros."""
    from obim_geometria import planta_cache
    from test_f2_desemp_o2_3_hibrido_moveis_oraculo import _malha_caixa
    (va, ta), (vb, tb) = _malha_caixa(0, 0, 0, 1, 1, 2), _malha_caixa(1, 0.2, 0, 2, 0.8, 0.7)
    corte, vista = planta_cache.desenhar_peca_malha(np.vstack([va, vb]), np.vstack([ta, tb + len(va)]), CORTE)
    assert _mesmo_traco(_uniao(corte), shapely.box(0, 0, 1, 1).exterior)
    assert _mesmo_traco(_uniao(vista), shapely.LineString([(1, 0.2), (2, 0.2), (2, 0.8), (1, 0.8)]))
