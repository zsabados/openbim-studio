# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes da viewport, casos novos. Reaproveita os auxiliares de
`test_s04_viewport.py` (importados) e roda os casos em subprocesso sob `xvfb-run`, como ele. Os casos (g) tamanho da captura e (h) escala
1,25 estão em `test_s04_viewport.py` (caso `trocar`). Aqui:
 * `info()` -> str "<desenho> | <placa>" (ex. "OpenGL | llvmpipe", "D3D11 | ..."); começa por "ERRO" se a QRhi não subiu. Existe desde a versão anterior.
 * contadores (guarda: pula enquanto `estatisticas()` não trouxer as chaves; FALHA com OBIM_S04_T07B_OBRIGATORIO=1):
   estatisticas()["superficies_soltas"] (int, quantas superfícies a thread de desenho soltou; >= 1 no caso `recriar_superficie`, que destrói a janela nativa) e
   estatisticas()["solturas_atrasadas"] (int, soltas que estouraram os 3 s; == 0 em todos os casos).
 * fatias (guarda: pula enquanto `estatisticas()` não trouxer a chave marcadora "fatias_enviadas" (int, fatias de envio à placa); FALHA com
   OBIM_S04_T08_OBRIGATORIO=1): orçamento por quadro (lote de ~1 milhão de triângulos em UM adicionar_lote: nenhum
   intervalo entre quadros apresentados > 50 ms até tudo estar na placa); sequência: o relogio() mostra, depois de perder_contexto() e depois
   de limpar()+novo lote, quadros cuja sequência volta a alcançar a devolvida por adicionar_lote (maior prefixo contínuo na placa);
   adicionar_lote com dtype/índices errados (vértices com itemsize != 28, índices não-uint32 ou não contíguos, índice >= nº de vértices,
   objeto que não é LoteMalha) levanta TypeError ou ValueError do Python (nunca derruba o processo) e não altera estatisticas()."""
import os
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from test_s04_viewport import (RAIZ, agora, caso as _caso, captura, esperar, lote, novo, quadros, rodar, soltas,  # noqa: F401
                               um, viewport)

ESTE = Path(__file__).resolve()
caso = lambda nome, *a, **k: _caso(nome, *a, alvo=ESTE, **k)  # noqa: E731
ESC = lambda x: [("QT_SCALE_FACTOR", x)]  # noqa: E731  (as mesmas chaves do teste de `trocar` no outro arquivo: o resultado é reaproveitado)
CASOS_T07B = [("imagem", (), (), 400), ("relogio", (), (), 400), ("intervalo", (), (), 900), ("trocar", (), ESC("1"), 400),
              ("trocar", (), ESC("1.25"), 400), ("recriar_superficie", (), (), 400), ("contexto", (), (), 600), ("destruir", ("janela",), (), 400),
              ("destruir", ("conteiner",), (), 400), ("destruir", ("sair",), (), 400)]

def guarda(var):  # pula; com OBIM_S04_OBRIGATORIO=1 e a variável da etapa = 1, falha
    obrigatorio = os.environ.get("OBIM_S04_OBRIGATORIO") == "1" and os.environ.get(var) == "1"
    return pytest.fail if obrigatorio else pytest.skip

def test_info_diz_qual_desenho_foi_usado(viewport):
    r = _caso("imagem")  # o resultado do caso da imagem (cacheado) traz info()
    if r.get("info") is None:
        guarda("OBIM_S04_OBRIGATORIO")("\n!!! obimcore.Cena.info() ausente (R de qual desenho foi usado NÃO FOI EXECUTADO) !!!\n")
    desenho, _, placa = r["info"].partition("|")
    quer = ("d3d11", "direct3d 11") if os.environ.get("RHI", "d3d11" if sys.platform == "win32" else "gl") != "gl" else ("opengl",)
    assert not r["info"].startswith("ERRO") and placa.strip(), f"QRhi sem placa: {r['info']!r}"
    assert desenho.strip().lower() in quer, f"desenho usado {desenho!r}, esperado um de {quer}"

@pytest.mark.parametrize("nome,args,extra,limite", CASOS_T07B, ids=[f"{n}{'-' + a[0] if a else ''}{'-' + e[0][1] if e else ''}" for n, a, e, _ in CASOS_T07B])
def test_contadores_de_soltura_t07b(viewport, nome, args, extra, limite):  # a confirmação vem depois dos casos (resultado em cache)
    s = _caso(nome, *args, limite=limite, extra=extra).get("solt") or {}
    if s.get("superficies_soltas") is None or s.get("solturas_atrasadas") is None:
        guarda("OBIM_S04_T07B_OBRIGATORIO")("\n!!! aguarda contadores: estatisticas() sem superficies_soltas/solturas_atrasadas !!!\n")
    assert s["solturas_atrasadas"] == 0, f"{nome}: soltura passou dos 3 s ({s})"
    # `trocar` NÃO exige superficies_soltas >= 1: o Qt reparenta o contêiner sem destruir a janela nativa (no CI o contador ficou em 0).
    assert nome != "recriar_superficie" or s["superficies_soltas"] >= 1, f"recriar_superficie: nenhuma superfície solta ({s})"

# ---- fatias (guardados) ----
def grade(n):  # ~2*n*n triângulos num só lote, na frente da câmera (plano z=0, cor verde)
    from viewport_qrhi.carregador import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
    ij = np.stack(np.meshgrid(np.arange(n + 1), np.arange(n + 1)), -1).reshape(-1, 2).astype(np.float32)
    v = np.zeros((n + 1) ** 2, DTYPE_VERTICE)
    v["pos"][:, :2], v["normal"][:, 2], v["cor"] = (ij - n / 2) * (8.0 / n), 1, (30, 220, 30, 255)
    a = (np.arange(n)[:, None] * (n + 1) + np.arange(n)[None, :]).ravel().astype(np.uint32)
    ind = np.stack([a, a + 1, a + n + 2, a, a + n + 2, a + n + 1], -1).ravel().astype(np.uint32)
    o = np.zeros(1, DTYPE_OBJETO)
    o[0] = (1, b"G" * 22, 0, len(ind), 0, len(v), v["pos"].min(0), v["pos"].max(0))
    return LoteMalha(0, v, ind, o, np.zeros(3), 1, 1)

def t08_presente(c):
    return "fatias_enviadas" in c.estatisticas()

def c_orcamento(res):
    c, w, _ = novo(0)
    res["t08"] = t08_presente(c)
    if not res["t08"]:
        return c.parar()
    yield 1000
    g, t0 = grade(707), agora()  # 2*707² = 999 698 triângulos
    res["tri"] = len(g.indices) // 3
    c.adicionar_lote(g)
    t_ant, limite, cheio = t0, agora() + 90000.0, lambda: c.estatisticas()["triangulos_na_placa"] == res["tri"]
    while not cheio() and agora() < limite:  # sonda a cada 10 ms; t_ant = última sonda ainda SEM o lote completo
        t_ant = agora()
        yield 10
    t_fim = agora()  # primeira sonda com o lote completo na placa
    res["ok"] = cheio()
    res["fatias"] = c.estatisticas()["fatias_enviadas"]
    yield 1500
    ts = [t for t, _ in quadros(c, t0)]
    iv = [(a, b, b - a) for a, b in zip(ts, ts[1:])]  # (início, fim, duração ms)
    env = [d for a, b, d in iv if b <= t_ant]  # intervalos inteiros durante o envio
    ini = [t for t in ts if t >= t0]
    env = [(ini[0] - t0) if ini else 1e9] + env  # inclui o intervalo entre a chamada de adicionar_lote e o 1º quadro
    janela = lambda est: dict(est_n=len(est), est_max=max(est or [1e9]), est_med=float(np.median(est)) if est else 1e9)  # noqa: E731
    jan = [janela([d for a, b, d in iv if a >= t_fim])]  # intervalos inteiros com o lote completo, cena estável
    res.update(env_n=len(env), env_max=max(env or [1e9]), envio_ms=t_ant - t0)
    # F1-CI-TEMPO: até 4 janelas estáveis de 1,5 s; vale a primeira que cumpre as duas regras (cada janela inteira, sem misturar)
    passa = lambda j: j["est_n"] >= 5 and j["est_max"] <= 3 * j["est_med"] and j["est_max"] < 200  # noqa: E731
    while not passa(jan[-1]) and len(jan) < 4:
        t_w = agora()
        yield 1500
        tw = [t for t, _ in quadros(c, t_w)]
        jan.append(janela([b - a for a, b in zip(tw, tw[1:])]))
    res.update(next((j for j in jan if passa(j)), jan[0]), est_janelas=jan)
    c.parar()

def c_sequencia(res):
    c, w, _ = novo(0)
    res["t08"] = t08_presente(c)
    if not res["t08"]:
        return c.parar()
    s1 = c.adicionar_lote(lote())
    yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == 7200)
    yield 500
    res["antes"] = max(s for _, s in quadros(c))
    t0, n0 = agora(), c.estatisticas()["contextos"]
    c.perder_contexto()
    yield from esperar(lambda: c.estatisticas()["contextos"] > n0 and c.estatisticas()["triangulos_na_placa"] == 7200, 12000)
    yield 800
    res.update(s1=s1, depois_perda=max([s for _, s in quadros(c, t0)] or [-1]))
    c.limpar()
    yield from esperar(lambda: c.estatisticas()["triangulos"] == 0)
    t1, s2 = agora(), c.adicionar_lote(um(0))
    res["ok2"] = yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == 12)
    yield 500
    res.update(s2=s2, depois_limpar=max([s for _, s in quadros(c, t1)] or [-1]), viva=c.viva())
    c.parar()

def c_tipos_errados(res):
    c, w, _ = novo(0)
    res["t08"] = t08_presente(c)
    if not res["t08"]:
        return c.parar()
    c.adicionar_lote(um(0))
    yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == 12)
    b, e0 = um(1), c.estatisticas()
    ruins = {"vertices float32": replace(b, vertices=np.zeros((24, 7), np.float32)), "vertices itemsize": replace(b, vertices=b.vertices.view(np.uint8)),
             "indices int64": replace(b, indices=b.indices.astype(np.int64)), "indices int16": replace(b, indices=b.indices.astype(np.int16)),
             "indices nao contiguos": replace(b, indices=np.repeat(b.indices, 2)[::2]),
             "indice fora": replace(b, indices=np.where(np.arange(len(b.indices)) == 3, np.uint32(10 ** 6), b.indices).astype(np.uint32)),
             "None": None, "dict": {"vertices": b.vertices}, "lista": [1, 2, 3]}
    res["erros"], res["silencio"] = {}, []
    for k, x in ruins.items():
        try:
            c.adicionar_lote(x)
            res["silencio"].append(k)
        except (TypeError, ValueError) as ex:
            res["erros"][k] = type(ex).__name__
        except BaseException as ex:  # noqa: BLE001  (RuntimeError, SystemError... não são "erro limpo")
            res["erros"][k] = "SUJO " + type(ex).__name__
    yield 500
    res.update(viva=c.viva(), igual=c.estatisticas()["triangulos"] == e0["triangulos"] and c.estatisticas()["lotes"] == e0["lotes"])
    c.adicionar_lote(um(2))  # e um lote bom continua entrando
    res["bom"] = yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == 24)
    c.parar()

def exige_t08(r):
    r["t08"] or guarda("OBIM_S04_T08_OBRIGATORIO")(
        "\n!!! aguarda fatias: estatisticas() sem 'fatias_enviadas' (orçamento/sequência/tipos NÃO FORAM EXECUTADOS) !!!\n")

def test_orcamento_por_quadro_lote_de_um_milhao_de_triangulos(viewport):
    """Régua: o que o caso prova é que o ENVIO em fatias não congela a thread de desenho.
    (1) durante o envio (triangulos_na_placa < total; ~200 ms no llvmpipe, no máx. ~12 quadros a 60 Hz, então o piso é de 8 quadros e não 20): >= 8 quadros e nenhum intervalo > 50 ms;
    (2) com o lote completo e a cena estável: maior intervalo <= 3 x a mediana dos intervalos (regra da razão do lote 11) e nenhum >= 200 ms.
    Por que não "50 ms com o lote completo": no desenho por software do CI (llvmpipe) desenhar 1 milhão de triângulos subpixel custa
    ~52 ms por quadro, limite do renderizador e não do envio. A meta absoluta de 50 ms por quadro vale na máquina de referência,
    com placa real; o número oficial é medido lá."""
    r = caso("orcamento", limite=300)
    exige_t08(r)
    assert r["ok"] and r["fatias"] >= 2, r
    assert r["env_n"] >= 8, f"poucos quadros durante o envio ({r['env_n']} em {r['envio_ms']:.0f} ms, {r['fatias']} fatias): {r}"
    assert r["env_max"] <= 50, f"intervalo de {r['env_max']:.0f} ms > 50 durante o envio de {r['tri']} triângulos: {r}"
    assert r["est_n"] >= 5, r
    assert r["est_max"] <= 3 * r["est_med"], f"cena estável: maior {r['est_max']:.0f} ms > 3 x mediana {r['est_med']:.0f} ms: {r}"
    assert r["est_max"] < 200, f"cena estável: intervalo de {r['est_max']:.0f} ms >= 200: {r}"

def test_sequencia_volta_depois_da_perda_e_depois_de_limpar(viewport):
    r = caso("sequencia", limite=300)
    exige_t08(r)
    assert r["antes"] >= r["s1"] and r["depois_perda"] >= r["s1"], f"sequência não voltou depois da perda: {r}"
    assert r["s2"] > r["s1"] and r["ok2"] and r["depois_limpar"] >= r["s2"] and r["viva"], f"sequência não voltou depois de limpar: {r}"

def test_tipos_de_dado_errados_dao_erro_python_limpo(viewport):
    r = caso("tipos_errados", limite=300)
    exige_t08(r)
    assert not r["silencio"], f"aceitou dado errado: {r['silencio']}"
    assert all(not v.startswith("SUJO") for v in r["erros"].values()), f"erro que não é TypeError/ValueError: {r['erros']}"
    assert r["viva"] and r["igual"] and r["bom"], r

if __name__ == "__main__":
    sys.path.insert(0, str(RAIZ / "viewport"))
    import importlib
    nome, *resto = sys.argv[1:]
    assert not {"obimcore", "PySide6.QtCore"} & sys.modules.keys(), "o teste importou Qt ou obimcore antes da ordem pedida"
    [importlib.import_module(m) for m in ("ifcopenshell", "obimcore")]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
