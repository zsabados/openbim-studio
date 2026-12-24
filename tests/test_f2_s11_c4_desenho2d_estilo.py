# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C4: tipos e pintura do desenho 2D, pela tela (pixels)."""
import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from openbim_app.planta2d import desenho2d_estilo as estilo
from openbim_app.planta2d import leve
from openbim_app.planta2d.cotas_temp import CotaTemp
from openbim_app.planta2d.vista import COR_REALCE, VistaPlanta
from test_f2_desemp_pintura import _caixa

L = ((0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4))  # o quadrante de cima/direita fica fora
Q = ((0, 0), (4, 0), (4, 4), (0, 4))
MPP = 0.02  # 5 m = 250 px


@pytest.fixture
def vista():
    QApplication.instance() or QApplication([])
    v = VistaPlanta(leve.CamadaLeve("t", 1.2, (0.0, 3.0)))
    v.resize(300, 300)
    v.definir_vista((2.0, 2.0), MPP)
    yield v
    v.deleteLater()


def _img(v, desenhos=None):
    if desenhos is not None:
        v.definir_desenhos(desenhos)
    im = v.grab().toImage().convertToFormat(QImage.Format_RGB32)
    return np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.width(), 4)[..., :3].astype(int)


def _cinza(img, v, x, y):
    px, py = v.mundo_para_tela(x, y)
    return int(img[int(py), int(px), 0])


def _area(fill, contorno=None, pontos=Q, guid="a"):
    return estilo.Desenho(guid, "area", pontos, contorno, fill)


def test_solido_preenche_contorno_em_l_ate_a_borda(vista):
    im = _img(vista, [_area("solido", pontos=L)])
    for x, y in ((0.05, 0.05), (3.95, 1.95), (1.95, 3.95)):
        assert _cinza(im, vista, x, y) == int(estilo.COR_SOLIDO[1:3], 16)
    assert _cinza(im, vista, 3.0, 3.0) == 255


def test_ordem_mascara_cobre_o_mais_antigo_e_linha_fica_por_cima(vista):
    linha = estilo.Desenho("l", "linha", ((0, 2), (4, 2)), "grossa")
    im = _img(vista, [linha, _area("solido"), _area("mascara", guid="m")])  # linha primeiro na lista
    assert _cinza(im, vista, 1.0, 1.0) == 255
    assert _cinza(im, vista, 1.0, 2.0) < 100


def test_hachuras_distintas_e_dentro_do_contorno(vista):
    vazio = _img(vista, [])
    vistas = []
    for chave, v in estilo.PREENCHIMENTOS.items():
        if not isinstance(v, tuple):
            continue
        h = estilo.hachura_area(L, chave, 100.0)
        assert h.min() >= -1e-9 and h.max() <= 4 + 1e-9
        assert not ((h[:, 0] > 2 + 1e-9) & (h[:, 1] > 2 + 1e-9)).any()
        vistas.append(_img(vista, [_area(chave)]))
        assert not np.array_equal(vistas[-1], vazio)
    assert all(not np.array_equal(a, b) for i, a in enumerate(vistas) for b in vistas[i + 1:])


def test_dobrar_a_escala_dobra_o_espacamento():
    def passo(esc):
        h = estilo.hachura_area(Q, "madeira", esc)  # retas horizontais
        return np.diff(np.unique(h[:, 1].round(9)))[0]

    assert passo(100.0) == pytest.approx(2 * passo(50.0))


def test_teto_e_chave_desconhecida_caem_para_contorno(vista):
    grande = ((0, 0), (1e5, 0), (1e5, 1e5), (0, 1e5))
    assert estilo.hachura_area(grande, "45", 50.0) is None
    for d in (_area("45", pontos=grande), _area("nao-existe")):
        im = _img(vista, [d])  # sem contorno pedido, ainda assim o objeto aparece
        assert _cinza(im, vista, 0.0, 1.0) < 255 and _cinza(im, vista, 1.0, 1.0) == 255


def test_tracejada_tem_vao_e_tipo_desconhecido_vira_media(vista):
    def coluna(tipo):
        im = _img(vista, [estilo.Desenho("l", "linha", ((0, 2), (4, 2)), tipo)])
        x0, y = vista.mundo_para_tela(0.1, 2)
        x1, _ = vista.mundo_para_tela(3.9, 2)
        return im[int(y) - 2:int(y) + 3, int(x0):int(x1), 0].min(axis=0)

    assert (coluna("tracejada") == 255).any() and (coluna("tracejada") < 255).any()
    assert np.array_equal(coluna("nao-existe"), coluna("media"))


def test_sem_desenho_a_tela_nao_muda_e_solido_nao_vaza_para_os_realces(vista):
    antes = _img(vista)
    vista._caixa = (10.0, 10.0, 60.0, 60.0)
    caixa = _img(vista, [_area("solido")])
    assert (caixa[30, 30] == 255).all()  # caixa de selecao continua vazada
    vista._caixa = None
    assert np.array_equal(_img(vista, []), antes)


def test_solido_continua_preenchido_com_zoom_muito_perto(vista):
    vista.definir_vista((2.0, 2.0), 1e-4)  # vertices a 20 mil px; no canto, 40 mil
    vista.definir_desenhos([_area("solido")])
    assert _img(vista)[150, 150, 0] < 255
    vista.definir_vista((0.01, 0.01), 1e-4)
    assert _img(vista)[100, 200, 0] < 255


def test_mascara_sem_contorno_esconde_parede_mas_nao_selecao_nem_cota(vista):
    vista.camada.adicionar({"p": _caixa(1, 1, 2, 0.4, 0.0, 3.0)})
    assert _cinza(_img(vista), vista, 2.0, 1.0) < 255  # face da parede
    mascara = [_area("mascara", "sem")]
    assert (_img(vista, mascara) == 255).all()  # parede coberta e nenhum contorno
    vista.definir_selecao(("p",))
    px, py = map(int, vista.mundo_para_tela(2.0, 1.0))
    azul = [int(COR_REALCE[i:i + 2], 16) for i in (5, 3, 1)]  # BGR
    assert np.abs(_img(vista)[py - 1:py + 2, px] - azul).sum(axis=1).min() < 40
    vista._prover_cotas = lambda g: [CotaTemp("k", g, (0.5, 3.0), (3.5, 3.0), (0.5, 3.0), (3.5, 3.0), 3.0)]
    vista.invalidar_cotas()
    assert _cinza(_img(vista), vista, 0.8, 3.0) < 200
