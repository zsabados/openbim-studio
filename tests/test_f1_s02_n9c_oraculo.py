# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N9c: destaque (cor + contorno) das pecas selecionadas no motor nativo `obimcore`. Nao editar na
implementacao (so a guarda).

API exigida (nomes fixados aqui; T3, ponte C++/Python):
- `Cena.definir_selecao(guids: list[str])`: TROCA o conjunto destacado; lista vazia limpa. GUID que nao esta em
  nenhum lote da cena (desconhecido, ou sumido com `limpar`) levanta ValueError e NADA muda (valida tudo antes,
  como `atualizar`). Aplica no proximo quadro (defasagem de 1 quadro aceita; os testes esperam 3).
- `Cena.definir_estilo_destaque(cor_destaque, cor_contorno, espessura_px)`: cores = 3 floats RGB em [0, 1],
  espessura = int de 1 a 8; fora disso ValueError. O C++ NAO tem copia das constantes: o painel chama com
  `viewport_qrhi.destaque` (COR_DESTAQUE, COR_CONTORNO, ESPESSURA_CONTORNO_PX) ao criar a cena; trocar o estilo
  muda a imagem (teste com outras constantes).
- `Cena.limpar()` esvazia a selecao (sem vazar entre cenas). `estatisticas()["quadros_destaque"]`: quadros
  apresentados que rodaram o desenho do destaque; NAO cresce sem selecao (custo extra zero, por contagem).
- `PainelViewport3D` com motor obimcore liga `selecao_mudou` a `definir_selecao`: clique, Ctrl+clique,
  `limpar_selecao()` e `limpar()` refletem no destaque. Ao criar a cena o painel chama `definir_estilo_destaque`
  com `destaque.COR_DESTAQUE` etc. lidos do MODULO na hora (nao `from destaque import X` no topo): o teste troca.
- GUID em varios lotes (peca partida) = uma peca: todas as partes destacadas. GUID repetido na lista: aceito.
Desenho: a MESMA regua do N9b (`_falhas` de test_f1_s02_n9b_oraculo): preenchimento com a cor de destaque nas partes
visiveis, contorno chapado na silhueta inteira (por cima da vizinha da frente; o preenchimento nao atravessa), nada
muda fora da faixa; largura do contorno = espessura em pixel FISICO (regua do test_f1_s02_n9b_espessura_oraculo),
tambem com QT_SCALE_FACTOR=2. Sem selecao: bytes da captura IGUAIS aos de antes da API nova.
Guarda: pula so sem o modulo obimcore (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1 vira
falha. Metodo novo ausente = FALHA (nao pula). Cada caso roda em subprocesso xvfb (como test_s04_selecao_c).
CI: incluir este arquivo nos passos com obimcore (Linux parte 4 do ci.yml e a lista do windows-viewport-*).
Mutantes: so validacao, sem desenho -> todos os de pixel; constantes copiadas no C++ -> test_outro_estilo;
contorno com profundidade / preenchimento atravessando -> test_vizinha; passe sempre ligado ou imagem base mudada ->
test_api_*; limpar sem esvaziar -> test_api_* (limpar); painel solto -> test_painel; espessura fixa ou * dpr ->
test_largura[2]; painel sem estilo -> test_painel; so a 1a ocorrencia do GUID -> test_api.
Local sem xvfb-run: kwin_wayland --virtual --xwayland com um xvfb-run de mentira que so poe DISPLAY.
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
import tempfile
from pathlib import Path

import numpy as np
import pytest
from obrigatorio import pular
from test_f1_s02_n9b_espessura_oraculo import _cobertura_camadas, _largura
from test_f1_s02_n9b_oraculo import (CAM_COLADA, CAM_FRENTE, CAM_SEP, CAM_SEP2, COLADA, FRENTE, GA, GB, GC,
                                     SEPARADAS, _angulo, _borda, _cobertura, _contorno, _destaque, _dilatar,
                                     _falhas, _lote, _mascaras, _paleta, _sombreamento_ok)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: destaque no motor nativo (N9c) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N9c NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_api_selecao_limpar_e_custo(nativo):
    """Criterios 1, 2, 3 e 5: troca, limpa, rejeita, varias pecas em lotes diferentes, camera, limpar sem vazar."""
    assert _caso("api")["ok"]


@pytest.mark.parametrize("nome", ["frente", "colada"])
def test_vizinha_contorno_por_cima_preenchimento_sem_atravessar(nativo, nome):
    assert _caso("vizinha", nome)["ok"]


@pytest.mark.parametrize("escala", ["1", "2"])
def test_largura_do_contorno_em_pixel_fisico(nativo, escala):
    r = _caso("largura", extra=[("QT_SCALE_FACTOR", escala)])
    assert abs(r["dpr"] - float(escala)) < 1e-6, f"regua: escala {r['dpr']} != {escala}"
    assert r["ok"]


def test_outro_estilo_muda_a_imagem(nativo):
    """As constantes vem do Python: com outras cores e outra espessura a imagem segue (sem copia no C++)."""
    assert _caso("estilo")["ok"]


def test_painel_liga_selecao_ao_nativo(nativo):
    assert _caso("painel")["ok"]


# ---------- casos (rodam no subprocesso, sob tela virtual) ----------
def _apresentar(c, n=3):  # defasagem de 1 quadro: espera n quadros apresentados depois do pedido
    from test_s04_viewport import agora, esperar, quadros
    t0 = agora()
    ok = yield from esperar(lambda: len(quadros(c, t0)) >= n, 6000)
    assert ok, "regua: a cena parou de apresentar quadros"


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


def _preparar(c, pecas, grupos, cams, sozinhas=(GA,)):
    """Como `_preparar` do N9b, no nativo: silhueta de cada peca sozinha e base sem destaque, ANTES da API nova."""
    cores, so, bases = dict(zip(pecas, _paleta())), {}, []
    for g in sozinhas:
        yield from _cena(c, [_lote({g: pecas[g]}, {g: cores[g]})])
        so[g] = []
        for cam in cams:
            so[g].append(_mascaras((yield from _imagem(c, cam)), {g: cores[g]})[g])
    yield from _cena(c, [_lote({g: pecas[g] for g in grupo}, cores, i) for i, grupo in enumerate(grupos)])
    for k, cam in enumerate(cams):
        img = yield from _imagem(c, cam)
        assert np.array_equal(img, (yield from _imagem(c, cam))), "regua: duas capturas da mesma cena diferem"
        ms = _mascaras(img, cores)
        assert ms["resto"].sum() <= 0.02 * sum(int(ms[g].sum()) for g in pecas), "regua: base com pixels sem dono"
        for g in pecas:
            assert ms[g].sum() >= 150, f"regua: peca {g[0]} quase invisivel ({int(ms[g].sum())} px)"
        for g in sozinhas:
            assert (ms[g] & ~so[g][k]).sum() == 0 and so[g][k].sum() >= 150, "regua: silhueta sozinha nao bate"
        bases.append((img, ms))
    return cores, so, bases


def _estilo(c, cd=None, cc=None, esp=None):
    d = _destaque()
    cd, cc, esp = (d[0] if cd is None else cd), (d[1] if cc is None else cc), (d[2] if esp is None else esp)
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))
    return np.array(cd, float), np.array(cc, float), int(esp)


def _qd(c):
    return int(c.estatisticas()["quadros_destaque"])


def _recusa(acao, nome):
    try:
        acao()
    except ValueError:
        return
    raise AssertionError(f"{nome}: esperado ValueError")


def c_api(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cams = (CAM_SEP, CAM_SEP2)
    cores, so, bases = yield from _preparar(c, SEPARADAS, [(GA,), (GB, GC)], cams, sozinhas=(GA, GB))
    (base, ms), (base2, ms2) = bases
    _sombreamento_ok(base, ms, cores, CAM_SEP)  # regua: o nativo desenha hoje o sombreamento do malha.vert
    lotes = [_lote({GA: SEPARADAS[GA]}, cores, 0), _lote({GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)]
    c.definir_selecao([])  # 1a chamada nova: hoje falha aqui (AttributeError)
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), base), "definir_selecao([]) mudou a imagem de hoje"
    q0 = _qd(c)
    yield from _apresentar(c, 6)
    assert q0 == 0 and _qd(c) == 0, f"sem selecao o destaque roda mesmo assim ({_qd(c)} quadros): custo extra"
    cd, cc, esp = _estilo(c)
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), base), "so definir o estilo mudou a imagem"
    sel = {g: (g[0], so[g][0], ms[g], cores[g]) for g in (GA, GB)}
    c.definir_selecao([GA])
    img = yield from _imagem(c, CAM_SEP)
    assert (f := _falhas(base, img, [sel[GA]], cd, cc, esp)) == [], f"so A: {f}"
    for g in (GB, GC):
        m = _dilatar(ms[g], 2)
        assert np.array_equal(img[m], base[m]), f"peca {g[0]} mudou sem estar selecionada"
    assert _qd(c) > 0, "quadros_destaque nao conta os quadros com destaque"
    c.definir_selecao([GA, GA])  # GUID repetido: aceito, sem efeito a mais
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), img), "[GA, GA] desenha diferente de [GA]"
    f2 = _falhas(base2, (yield from _imagem(c, CAM_SEP2)), [("A", so[GA][1], ms2[GA], cores[GA])], cd, cc, esp)
    assert f2 == [], f"destaque nao acompanha a camera: {f2}"
    c.definir_selecao([GA, GB])  # A no lote 0, B no lote 1
    assert (f := _falhas(base, (yield from _imagem(c, CAM_SEP)), [sel[GA], sel[GB]], cd, cc, esp)) == [], f"A+B: {f}"
    c.definir_selecao([GB])  # troca, nao soma
    so_b = yield from _imagem(c, CAM_SEP)
    assert (f := _falhas(base, so_b, [sel[GB]], cd, cc, esp)) == [], f"tirar A deixou rastro: {f}"
    _recusa(lambda: c.definir_selecao([GA, "Z" * 22]), "GUID desconhecido")
    _recusa(lambda: c.definir_selecao(["curto"]), "GUID invalido")
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), so_b), "definir_selecao recusada mudou a selecao"
    c.definir_selecao([])
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), base), "limpar a selecao nao voltou a imagem de hoje"
    q1 = _qd(c)
    yield from _apresentar(c, 6)
    assert _qd(c) == q1, "selecao vazia continua rodando o destaque (custo extra)"
    c.definir_selecao([GA, GC])
    yield from _apresentar(c)
    yield from _cena(c, lotes)  # criterio 5: limpar() esvazia; a mesma cena de volta vem sem destaque
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), base), "selecao vazou pelo limpar() (mesma cena de novo)"
    yield from _cena(c, lotes[1:])
    _recusa(lambda: c.definir_selecao([GA]), "GUID de cena anterior (sumiu com limpar)")
    for k, v in (("esp", 0), ("esp", 9), ("cd", (1.5, 0, 0)), ("cc", (0, -0.1, 0))):
        _recusa(lambda: _estilo(c, **{k: v}), f"estilo {k}={v}")
    a1, a2 = ((0, 0, 0), (1, 2, 2)), ((1, 0, 0), (2, 2, 2))  # A partida em 2 lotes (processo_malhas._dividir)
    yield from _cena(c, [_lote({GA: a1}, cores, 0), _lote({GA: a2, GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)])
    c.definir_selecao([])
    _estilo(c)
    base_p = yield from _imagem(c, CAM_SEP)
    c.definir_selecao([GA])
    f = _falhas(base_p, (yield from _imagem(c, CAM_SEP)), [("A", so[GA][0], _mascaras(base_p, cores)[GA], cores[GA])],
                cd, cc, esp)
    assert f == [], f"peca em 2 lotes: as duas partes tem de ser destacadas: {f}"
    res["ok"] = True
    c.parar()


def c_vizinha(res, nome):
    from test_s04_viewport import novo
    pecas, cam, folga = {"frente": (FRENTE, CAM_FRENTE, 0), "colada": (COLADA, CAM_COLADA, 2)}[nome]
    c, w, _ = novo(0)
    cores, so, [(base, ms)] = yield from _preparar(c, pecas, [tuple(pecas)], [cam])
    trecho = _borda(so[GA][0]) & _dilatar(ms[GB], folga)  # silhueta de A atras de B (frente) ou encostada (colada)
    assert trecho.sum() >= 20, f"regua: cena sem trecho junto da vizinha ({int(trecho.sum())} px)"
    cd, cc, esp = _estilo(c)
    c.definir_selecao([GA])
    img = yield from _imagem(c, cam)
    assert (f := _falhas(base, img, [("A", so[GA][0], ms[GA], cores[GA])], cd, cc, esp)) == [], f"{nome}: {f}"
    cob = _cobertura(_contorno(base, img, cc), trecho, esp)
    assert cob >= 0.60, f"{nome}: contorno some junto da vizinha, cobre {cob:.0%} do trecho (exige 60%)"
    res["ok"] = True
    c.parar()


def _medir_largura(c, base, so, cc, esp, cam, rotulo):
    contorno = _contorno(base, (yield from _imagem(c, cam)), cc)
    fora, dentro = _cobertura_camadas(contorno, so, 2 * esp + 3)
    medidas = (_largura(fora), _largura(dentro))
    assert esp in medidas, (f"{rotulo}: contorno com largura (fora, dentro) = {medidas} px fisicos, exige {esp}; "
                            f"fora={[round(x, 2) for x in fora]} dentro={[round(x, 2) for x in dentro]}")


def c_largura(res):
    from test_s04_viewport import novo
    c, w, cont = novo(0)
    cams = (CAM_SEP, CAM_SEP2)
    _, so, bases = yield from _preparar(c, SEPARADAS, [tuple(SEPARADAS)], cams)
    cd, cc, esp = _estilo(c)
    c.definir_selecao([GA])
    for k, cam in enumerate(cams):
        yield from _medir_largura(c, bases[k][0], so[GA][k], cc, esp, cam, f"camera {k}")
    res.update(ok=True, dpr=cont.devicePixelRatioF())
    c.parar()


def _outro(cores):
    """Outro estilo (cores e espessura diferentes de destaque.py), longe das cores da cena."""
    d_cd, d_cc, d_esp = _destaque()
    alt_cc = (1.0, 1.0, 0.0) if _angulo(d_cc, (1, 1, 0)) > 10 else (0.0, 1.0, 1.0)
    cand = [x for x in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1), (0.5, 0, 1))
            if _angulo(x, alt_cc) > 30 and _angulo(x, d_cd) > 30]
    alt_cd = max(cand, key=lambda x: min(_angulo(x, k) for k in cores.values()))
    return alt_cd, alt_cc, d_esp + 2 if d_esp <= 6 else d_esp - 2


def c_estilo(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores, so, [(base, ms)] = yield from _preparar(c, SEPARADAS, [tuple(SEPARADAS)], [CAM_SEP])
    cd, cc, esp = _estilo(c, *_outro(cores))
    c.definir_selecao([GA])
    img = yield from _imagem(c, CAM_SEP)
    assert (f := _falhas(base, img, [("A", so[GA][0], ms[GA], cores[GA])], cd, cc, esp)) == [], f"outro estilo: {f}"
    yield from _medir_largura(c, base, so[GA][0], cc, esp, CAM_SEP, "outro estilo")
    res["ok"] = True
    c.parar()


def c_painel(res):
    from PySide6.QtWidgets import QApplication
    from test_s04_viewport import captura, esperar

    from openbim_app.camera_3d import EstadoCamera
    from openbim_app.viewport.painel_3d import PainelViewport3D
    from openbim_app.viewport.viewport_qrhi import destaque
    os.environ["OBIM_PASTA_CONFIG"] = tempfile.mkdtemp(prefix="n9c-cfg-")  # nunca a configuracao do PO
    cores = dict(zip(SEPARADAS, _paleta()))
    cd, cc, esp = _outro(cores)  # o painel le destaque.X ao criar a cena: sem copia dos numeros no C++
    destaque.COR_DESTAQUE, destaque.COR_CONTORNO, destaque.ESPESSURA_CONTORNO_PX = cd, cc, esp
    cd, cc = np.array(cd, float), np.array(cc, float)
    p = PainelViewport3D()
    p.mostrar_dialogos = False
    p.resize(480, 400)
    p.show()
    assert p.motor_ativo() == "obimcore", f"regua: painel sem o motor nativo ({p.motor_ativo()})"
    lote = _lote(SEPARADAS, cores)
    p.adicionar_lote(lote)
    al, dist, az, el = CAM_SEP
    p.aplicar_camera(EstadoCamera(alvo=al, distancia=dist, azimute=az, elevacao=el, proporcao=480 / 400))
    assert (yield from esperar(lambda: p._cena.estatisticas()["triangulos_na_placa"] == 36, 8000))
    yield from _apresentar(p._cena)

    def foto():
        yield from _apresentar(p._cena)
        return captura(p._cena)[..., :3].copy()
    base = yield from foto()
    ms = _mascaras(base, cores)
    dpr = p._superficies[0].devicePixelRatioF()
    centro = {g: ((np.nonzero(ms[g])[1].mean() + 0.5) / dpr, (np.nonzero(ms[g])[0].mean() + 0.5) / dpr) for g in cores}
    sel = {g: (g[0], ms[g], ms[g], cores[g]) for g in cores}  # pecas separadas: silhueta = parte visivel
    passos = (("clique em A", lambda: p.selecionar_em(*centro[GA]), (GA,)),
              ("Ctrl+clique em B", lambda: p.selecionar_em(*centro[GB], somar=True), (GA, GB)),
              ("Ctrl+clique tira A", lambda: p.selecionar_em(*centro[GA], somar=True), (GB,)),
              ("limpar_selecao", p.limpar_selecao, ()),
              ("clique em C", lambda: p.selecionar_em(*centro[GC]), (GC,)))
    for nome, acao, esperado in passos:
        acao()
        assert p.guids_selecionados() == esperado, f"regua: selecao do painel em {nome}: {p.guids_selecionados()}"
        img = yield from foto()
        if esperado:
            f = _falhas(base, img, [sel[g] for g in esperado], cd, cc, esp)
            assert f == [], f"painel, {nome}: destaque nativo errado (selecao_mudou ligado com o estilo?): {f}"
        else:
            assert np.array_equal(img, base), f"painel, {nome}: o destaque nao saiu da imagem"
    p.limpar()  # troca de modelo: esvazia; o mesmo modelo de volta vem sem destaque
    p.adicionar_lote(lote)
    assert (yield from esperar(lambda: p._cena.estatisticas()["triangulos_na_placa"] == 36, 8000))
    assert np.array_equal((yield from foto()), base), "painel: selecao vazou pelo limpar()"
    res["ok"] = True
    p.fechar()
    p.close()
    QApplication.processEvents()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
