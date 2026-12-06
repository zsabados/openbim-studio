# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo grafico F1-S06b-C2 (parte A: casos 1 a 5): tampa do corte 3D na placa em `obimcore.Cena`.

ESTADO ATUAL: a API nova entra no cartao C3a; ate la os testes sem tela falham por AttributeError/KeyError
(prova de contrato) e os graficos sao pulados pela guarda sem tela virtual (xvfb-run / CI Windows).

CONTRATO DA API NOVA (`obimcore.Cena`):
- `definir_tampa_corte(ativa: bool)` e `tampa_corte() -> bool`; nasce `False`.
- `estatisticas()` inclui `triangulos_tampa`, `cascas_tampa_descartadas`, `ultimo_tempo_tampa_ms`,
  `tampa_versao`, `versao_corte` (alem de `triangulos`, `triangulos_na_placa`). Nao existe `tampa_pronta`.
- Espera antes de `capturar()`: `tampa_versao == versao_corte` e `triangulos_na_placa == triangulos`;
  sobe tambem com tampa desligada ou resultado de 0 triangulos.
- Debounce de 200 ms apos mover o corte; nunca desenha tampa de chave velha.
- Cor da tampa na tela: `cor_vertice * 0.68 * (0.35 + 0.65 * abs(dot(-n, luz)))`, tol +-4 em u8.
  Fundo (30, 30, 40). Tampa nao entra em pick/snap/medicao (fora de `lotes()` de `DadosCena`).
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso: nativo antes do Qt
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
    import ifcopenshell, obimcore  # noqa: E401,F401

import importlib.util
import math
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
from apoio_tampa_geometria import COR_PADRAO, FATOR_TAMPA, _caixa, _parede_com_furo, _tubo_oco
from obrigatorio import pular
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, LoteMalha

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"
GA, GB = "A" * 22, "B" * 22
FUNDO = np.array([30, 30, 40], dtype=np.uint8)
COR_VERM = (220, 40, 40)
COR_AZUL = (40, 80, 220)
COR_VERDE = (40, 200, 60)
CHAVES_TAMPA = ("triangulos_tampa", "cascas_tampa_descartadas", "ultimo_tempo_tampa_ms", "tampa_versao", "versao_corte")


@pytest.fixture(scope="module")
def nativo_modulo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: oraculo tampa (F1-S06b-C2) NAO FOI EXECUTADO !!!\n", CHAVE)
    import ifcopenshell, obimcore  # noqa: E401,F401
    return obimcore


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: oraculo tampa (F1-S06b-C2) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): tampa C2 NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, alvo=ESTE):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=alvo)


# ---------- helpers compartilhados com parte B ----------
def _lote_malhas(itens: list[tuple[str, tuple[np.ndarray, np.ndarray]]], indice: int = 0) -> LoteMalha:
    """Monta LoteMalha de [(guid, (verts, idxs)), ...] com faixa propria por objeto."""
    vs, idxs = [], []
    objs = np.zeros(len(itens), dtype=DTYPE_OBJETO)
    v_off = i_off = 0
    for j, (g, (v, i)) in enumerate(itens):
        pos = v["pos"]
        vs.append(v)
        idxs.append(i.astype(np.uint32) + np.uint32(v_off))
        objs[j] = (100 + j, g.encode("ascii"), i_off, len(i), v_off, len(v), pos.min(axis=0), pos.max(axis=0))
        v_off += len(v)
        i_off += len(i)
    return LoteMalha(
        indice,
        np.ascontiguousarray(np.concatenate(vs)),
        np.ascontiguousarray(np.concatenate(idxs)),
        objs,
        np.zeros(3),
        len(itens),
        len(itens),
    )


def _esperar_tampa(c, timeout_ms: int = 10000):
    """Espera tampa sincronizada com corte e placa, e apresenta quadros."""
    from test_f1_s06_n1a_oraculo import _apresentar
    from test_s04_viewport import esperar
    def pronto():
        st = c.estatisticas()
        assert "tampa_pronta" not in st, "chave tampa_pronta nao existe no contrato"
        return st["tampa_versao"] == st["versao_corte"] and st["triangulos_na_placa"] == st["triangulos"]
    assert (yield from esperar(pronto, timeout_ms)), f"timeout esperando tampa: {c.estatisticas()}"
    yield from _apresentar(c)


def _cena_lotes(c, lotes):
    from test_f1_s06_n1a_oraculo import _cena
    yield from _cena(c, lotes)


def _captura_tampa_raw(c, cam):
    c.definir_camera(alvo=cam[0], distancia=cam[1], azimute=cam[2], elevacao=cam[3])
    yield from _esperar_tampa(c)
    w, h, b = c.capturar()
    return (int(w), int(h), bytes(b))


def _imagem_tampa(c, cam):
    from test_s04_viewport import captura
    c.definir_camera(alvo=cam[0], distancia=cam[1], azimute=cam[2], elevacao=cam[3])
    yield from _esperar_tampa(c)
    return captura(c)[..., :3].copy()


def _luz_cam(cam) -> np.ndarray:
    """Mesmo vetor `luz = frente` de motor.h (do olho para o alvo)."""
    _, _, az_deg, el_deg = cam
    az, el = math.radians(az_deg), math.radians(el_deg)
    return np.array([-math.cos(el) * math.cos(az), -math.cos(el) * math.sin(az), -math.sin(el)], dtype=float)


def _cor_tampa(cor_rgb, normal_plano, cam) -> np.ndarray:
    """Formula do contrato: cor_vertice * 0.68 * (0.35 + 0.65 * abs(dot(-n, luz)))."""
    n = np.asarray(normal_plano, dtype=float)
    n = n / np.linalg.norm(n)
    k = 0.35 + 0.65 * abs(float(np.dot(-n, _luz_cam(cam))))
    return np.asarray(cor_rgb, dtype=float) * FATOR_TAMPA * k


def _cor_face(cor_rgb, normal_face, cam) -> np.ndarray:
    """Cor sombreada normal (malha.vert) sem fator da tampa."""
    n = np.asarray(normal_face, dtype=float)
    n = n / np.linalg.norm(n)
    k = 0.35 + 0.65 * abs(float(np.dot(n, _luz_cam(cam))))
    return np.asarray(cor_rgb, dtype=float) * k


def _bloco_px(c, img, ponto3d, raio: int = 2) -> np.ndarray:
    """Recorta bloco (2r+1)x(2r+1) ao redor da projecao de `ponto3d`."""
    px, py = c.projetar(np.array([ponto3d], dtype=float))[0]
    assert np.isfinite(px) and np.isfinite(py), f"ponto {ponto3d} fora da camera"
    x, y = int(round(px)), int(round(py))
    h, w = img.shape[:2]
    assert raio <= x < w - raio and raio <= y < h - raio, f"ponto {(x, y)} perto demais da borda {(w, h)}"
    return img[y - raio:y + raio + 1, x - raio:x + raio + 1].reshape(-1, 3).astype(float)


def _checar_bloco_cor(c, img, ponto3d, cor_esp, tol: float = 4.0, ctx: str = ""):
    pxs = _bloco_px(c, img, ponto3d)
    erro = float(np.abs(pxs - np.asarray(cor_esp, float)[None, :]).max())
    assert erro <= tol, f"{ctx}: cor em {ponto3d} difere (max={erro:.2f}, tol={tol}, esp={np.round(cor_esp, 1)}, obt={pxs[0]})"


def _api_offscreen(codigo: str):
    """Roda checagem de API da Cena em subprocesso offscreen (evita teardown Qt+obimcore no pytest)."""
    import subprocess
    env = os.environ | {"QT_QPA_PLATFORM": "offscreen"}
    p = subprocess.run([sys.executable, "-c", codigo], env=env, capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        msg = (p.stderr or p.stdout).strip()
        if "AttributeError" in msg:
            raise AttributeError(msg.splitlines()[-1])
        if "KeyError" in msg:
            raise KeyError(msg.splitlines()[-1])
        raise AssertionError(f"api offscreen falhou ({p.returncode}):\n{msg}")


# ---------- testes (processo do pytest) ----------
def test_01_padrao_api_e_estatisticas(nativo_modulo):
    """Caso 1 (API): Cena nasce com tampa_corte() False e chaves de estatisticas existem; falha ate C3a."""
    _api_offscreen(
        "import ifcopenshell, obimcore\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([]); c = obimcore.Cena(True)\n"
        "try:\n"
        "    assert c.tampa_corte() is False\n"
        "    st = c.estatisticas()\n"
        "    assert 'tampa_pronta' not in st\n"
        "    for k in ('triangulos_tampa','cascas_tampa_descartadas','ultimo_tempo_tampa_ms','tampa_versao','versao_corte'):\n"
        "        _ = st[k]\n"
        "    assert st['triangulos_tampa'] == 0 and st['tampa_versao'] == st['versao_corte']\n"
        "    c.definir_tampa_corte(True); assert c.tampa_corte() is True\n"
        "    c.definir_tampa_corte(False); assert c.tampa_corte() is False\n"
        "finally:\n"
        "    c.parar(); del c\n"
    )


def test_01_padrao_e_custo_zero(nativo):
    """Caso 1: tampa_corte() nasce False; desligada da captura igual byte a byte e triangulos_tampa == 0."""
    assert _caso("padrao")["ok"]


def test_02_cubo_plano_solto_e_caixa(nativo):
    """Caso 2: cubo [0,2]^3 cortado por plano solto em x=1 e por caixa -> mesmos pixels e cor pela formula."""
    assert _caso("cubo_plano_caixa")["ok"]


@pytest.mark.parametrize("forma", ["parede_furo", "tubo_oco"])
def test_03_parede_furo_e_tubo_oco(nativo, forma):
    """Caso 3: miolo com cor da tampa; centro do furo ou tubo mostra fundo."""
    assert _caso("furo_tubo", forma)["ok"]


@pytest.mark.parametrize("modo", ["4a_so_aberta", "4b_aberta_e_fechada"])
def test_04_peca_aberta(nativo, modo):
    """Caso 4: (4a) so aberta -> descartada, 0 tri, igual a sem tampa; (4b) ao lado de fechada -> fechada tampada."""
    assert _caso("peca_aberta", modo)["ok"]


def test_05_transparente(nativo):
    """Caso 5: cubo vermelho alfa=0.4 sobre cubo azul -> mistura 0.4*cor_tampa + 0.6*cor_azul."""
    assert _caso("transparente")["ok"]


# ---------- casos graficos (subprocesso) ----------
def c_padrao(res):
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    assert c.tampa_corte() is False, "Cena deve nascer com tampa_corte() == False"
    cam = ((1.0, 1.0, 1.0), 6.0, 180.0, 0.0)
    yield from _cena_lotes(c, [_lote_malhas([(GA, _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO))])])
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])

    raw_ref = yield from _captura_tampa_raw(c, cam)
    st0 = c.estatisticas()
    assert st0["triangulos_tampa"] == 0 and st0["tampa_versao"] == st0["versao_corte"]

    # Regua: ligar tampa muda a imagem e sobe triangulos_tampa
    c.definir_tampa_corte(True)
    raw_com = yield from _captura_tampa_raw(c, cam)
    assert c.estatisticas()["triangulos_tampa"] > 0 and raw_com != raw_ref, "regua: tampa ligada nao mudou quadro"

    # Desligar volta byte a byte e zera triangulos_tampa
    c.definir_tampa_corte(False)
    raw_off = yield from _captura_tampa_raw(c, cam)
    assert c.estatisticas()["triangulos_tampa"] == 0 and raw_off == raw_ref, "desligar nao voltou byte a byte"

    res["ok"] = True
    c.parar()


def c_cubo_plano_caixa(res):
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    cam = ((1.0, 1.0, 1.0), 6.0, 160.0, 15.0)
    yield from _cena_lotes(c, [_lote_malhas([(GA, _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO))])])
    c.definir_tampa_corte(True)

    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    img_plano = yield from _imagem_tampa(c, cam)
    st = c.estatisticas()
    assert st["triangulos_tampa"] > 0 and st["ultimo_tempo_tampa_ms"] >= 0.0
    cor_esp = _cor_tampa(COR_PADRAO, (1.0, 0.0, 0.0), cam)
    _checar_bloco_cor(c, img_plano, (1.0, 1.0, 1.0), cor_esp, tol=4.0, ctx="plano solto")

    caixa = [(1, 0, 0, -1), (-1, 0, 0, 3), (0, 1, 0, 1), (0, -1, 0, 3), (0, 0, 1, 1), (0, 0, -1, 3)]
    c.definir_corte(caixa)
    img_caixa = yield from _imagem_tampa(c, cam)
    assert np.array_equal(img_plano, img_caixa), "tampa por plano solto e por caixa divergem nos pixels"

    res["ok"] = True
    c.parar()


def c_furo_tubo(res, forma):
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    c.definir_tampa_corte(True)

    if forma == "parede_furo":
        yield from _cena_lotes(c, [_lote_malhas([(GA, _parede_com_furo(cor=COR_PADRAO))])])
        cam = ((2.0, 0.5, 2.0), 10.0, -90.0, 0.0)
        normal = (0.0, 1.0, 0.0)
        c.definir_corte([(0.0, 1.0, 0.0, -0.5)])
        miolos = [(0.5, 0.5, 2.0), (3.5, 0.5, 2.0), (2.0, 0.5, 0.5), (2.0, 0.5, 3.5)]
        centro = (2.0, 0.5, 2.0)
    else:
        yield from _cena_lotes(c, [_lote_malhas([(GA, _tubo_oco(r_ext=1.0, r_int=0.6, z0=0.0, z1=4.0, n_lados=24, cor=COR_PADRAO))])])
        cam = ((0.0, 0.0, 2.0), 6.0, -90.0, 89.0)
        normal = (0.0, 0.0, -1.0)
        c.definir_corte([(0.0, 0.0, -1.0, 2.0)])
        miolos = [(0.8, 0.0, 2.0), (-0.8, 0.0, 2.0), (0.0, 0.8, 2.0), (0.0, -0.8, 2.0)]
        centro = (0.0, 0.0, 2.0)

    img = yield from _imagem_tampa(c, cam)
    cor_esp = _cor_tampa(COR_PADRAO, normal, cam)
    for pt in miolos:
        _checar_bloco_cor(c, img, pt, cor_esp, tol=4.0, ctx=f"{forma} miolo")
    _checar_bloco_cor(c, img, centro, FUNDO, tol=2.0, ctx=f"{forma} furo")

    res["ok"] = True
    c.parar()


def c_peca_aberta(res, modo):
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    aberta = _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO, omitir_faces=("+z",))

    if modo == "4a_so_aberta":
        cam = ((1.0, 1.0, 1.0), 6.0, 180.0, 0.0)
        yield from _cena_lotes(c, [_lote_malhas([(GA, aberta)])])
        c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
        raw_sem = yield from _captura_tampa_raw(c, cam)

        c.definir_tampa_corte(True)
        raw_com = yield from _captura_tampa_raw(c, cam)  # versao sobe mesmo com 0 tri
        st = c.estatisticas()
        assert st["cascas_tampa_descartadas"] >= 1, f"esperada casca descartada: {st}"
        assert st["triangulos_tampa"] == 0, f"peca aberta gerou triangulos de tampa: {st}"
        assert raw_com == raw_sem, "peca aberta com tampa ligada diferiu de tampa_corte=False"
    else:
        cam = ((1.0, 3.0, 1.0), 11.0, 180.0, 0.0)
        fechada = _caixa((0, 4, 0), (2, 6, 2), cor=COR_PADRAO)
        yield from _cena_lotes(c, [_lote_malhas([(GA, aberta), (GB, fechada)])])
        c.definir_tampa_corte(True)
        c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
        img = yield from _imagem_tampa(c, cam)
        st = c.estatisticas()
        assert st["cascas_tampa_descartadas"] >= 1 and st["triangulos_tampa"] > 0

        cor_t = _cor_tampa(COR_PADRAO, (1.0, 0.0, 0.0), cam)
        cor_int = _cor_face(COR_PADRAO, (1.0, 0.0, 0.0), cam)
        _checar_bloco_cor(c, img, (1.0, 5.0, 1.0), cor_t, tol=4.0, ctx="fechada tampada")
        _checar_bloco_cor(c, img, (1.0, 1.0, 1.0), cor_int, tol=4.0, ctx="aberta face interna")

    res["ok"] = True
    c.parar()


def c_transparente(res):
    from test_s04_viewport import novo
    c, _w, _ = novo(0)
    cam = ((1.0, 1.0, 1.0), 7.0, 180.0, 0.0)
    lote = _lote_malhas([
        (GA, _caixa((0, 0, 0), (2, 2, 2), cor=COR_VERM)),
        (GB, _caixa((3, -1, -1), (5, 3, 3), cor=COR_AZUL)),
    ])
    yield from _cena_lotes(c, [lote])
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])

    # Referencia do cubo azul puro atras da tampa
    c.definir_ocultos([GA])
    img_azul = yield from _imagem_tampa(c, cam)
    cor_azul = _bloco_px(c, img_azul, (1.0, 1.0, 1.0)).mean(axis=0)
    c.definir_ocultos([])

    c.definir_transparencias({GA: 0.4})
    c.definir_tampa_corte(True)
    img_mix = yield from _imagem_tampa(c, cam)

    cor_t = _cor_tampa(COR_VERM, (1.0, 0.0, 0.0), cam)
    cor_esp = 0.4 * cor_t + 0.6 * cor_azul
    _checar_bloco_cor(c, img_mix, (1.0, 1.0, 1.0), cor_esp, tol=5.0, ctx="tampa transparente alfa=0.4")
    pxs = _bloco_px(c, img_mix, (1.0, 1.0, 1.0))
    assert float(np.abs(pxs - cor_t[None, :]).max()) > 15.0, "tampa saiu opaca em vez de misturada"
    assert float(np.abs(pxs - cor_azul[None, :]).max()) > 15.0, "tampa transparente sumiu"

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
