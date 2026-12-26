# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-DESEMP-F4-4b: cache QPixmap de fundo em VistaPlanta durante hover/arraste e cache de hachura_vista."""
import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.planta2d import completo, desenho2d_estilo, hachura, leve, ligacao, lote, vista


def _caixa(x0, y0, x1, y1, z0=0.0, z1=3.0, nivel="N1", **extra):
    v = np.array([[x, y, z] for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], float)
    t = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return leve.Malha(v, t, nivel, **extra)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_hover_e_arraste_reutilizam_pixmap_fundo_e_invalidam_em_mudancas(qapp, monkeypatch):
    cam = leve.CamadaLeve("N1", 1.2, (0.0, 3.0))
    cam.adicionar({
        "p1": _caixa(0.0, 0.0, 4.0, 0.2),
        "p2": _caixa(0.0, 0.2, 0.2, 3.0),
        "piso": _caixa(0.2, 0.2, 4.0, 3.0, z0=-0.2, z1=0.0, eh_piso=True),
    }, materiais={"p1": ("Concreto", "IfcWall")})
    v = vista.VistaPlanta(cam)
    v.setFixedSize(480, 360)
    v.definir_unioes([frozenset({"p1", "p2"})])
    v.definir_vista((2.0, 1.5), 0.02)
    v.show()
    QApplication.processEvents()
    v.repaint()
    assert v._fundo_pixmap is not None

    fundo_calls = []
    orig_pintar = lote.pintar
    orig_unidos = v._tracos_unidos
    orig_sem = v._tracos_sem_escondida
    tracos_calls = [0]

    def spy_pintar(pt, montado, *a, **k):
        if montado is v._desenho_base()[2]:
            fundo_calls.append(1)
        return orig_pintar(pt, montado, *a, **k)

    def spy_unidos():
        tracos_calls[0] += 1
        return orig_unidos()

    def spy_sem():
        tracos_calls[0] += 1
        return orig_sem()

    monkeypatch.setattr(lote, "pintar", spy_pintar)
    monkeypatch.setattr(v, "_tracos_unidos", spy_unidos)
    monkeypatch.setattr(v, "_tracos_sem_escondida", spy_sem)

    # 20 movimentos de hover (alternando dentro e fora da parede para forcar repinturas de realce)
    for i in range(20):
        wx, wy = (2.0, 0.1) if i % 2 == 0 else (2.0, 1.5)
        px, py = v.mundo_para_tela(wx, wy)
        QTest.mouseMove(v, QPoint(round(px), round(py)))
        v.repaint()
    assert len(fundo_calls) == 0, f"hover repintou o fundo {len(fundo_calls)}x"
    assert tracos_calls[0] == 0, "hover rodou _tracos_unidos/_tracos_sem_escondida"

    # Arraste (_mv) com 20 movimentos de mouse
    v.definir_selecao(("p1",))
    v.repaint()
    fundo_calls.clear()
    px0, py0 = v.mundo_para_tela(2.0, 0.1)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, QPoint(round(px0), round(py0)))
    for i in range(1, 21):
        QTest.mouseMove(v, QPoint(round(px0 + i * 3), round(py0 + i * 2)))
        v.repaint()
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, QPoint(round(px0 + 60), round(py0 + 40)))
    v.repaint()
    assert len(fundo_calls) == 0, f"arraste repintou o fundo {len(fundo_calls)}x"
    assert tracos_calls[0] == 0, "arraste rodou _tracos_unidos/_tracos_sem_escondida"

    # Invalida ao dar pan, zoom, resize e mudar camada/desenhos/completo/camadas/unioes/escala
    linha_comp = np.array([(0.0, 0.0), (4.0, 0.2)])
    des = (desenho2d_estilo.Desenho("d1", "linha", ((0.0, 0.0), (2.0, 2.0)), "fina"),)
    for acao in (
        lambda: v.arrastar(15.0, 10.0),
        lambda: v.aplicar_zoom(1.2, QPointF(240, 180)),
        lambda: v.setFixedSize(520, 380),
        lambda: cam.transladar(["p2"], (0.1, 0.0)),
        lambda: v.definir_escondidos(("p2",)),
        lambda: v.definir_escondidos(()),
        lambda: v.definir_desenhos(des),
        lambda: v.definir_completo({"p1": completo.Grupo("p1", "IfcWall", (linha_comp,), (), (), (0, 0, 4, 0.2))}),
        lambda: v.definir_completo({}),
        lambda: v.definir_camadas({"p1": np.array([[0.0, 0.1, 4.0, 0.1]])}),
        lambda: v.definir_unioes(()),
        lambda: setattr(cam, "escala_denominador", 50.0),
    ):
        fundo_calls.clear()
        acao()
        v.repaint()
        assert len(fundo_calls) == 1, f"nao invalidou fundo apos acao ({len(fundo_calls)})"
    v.close()


def test_hachura_vista_cacheada_transladar_e_ligacao_calcula_fora_ui(qapp, monkeypatch):
    cam = leve.CamadaLeve("N1", 1.2, (0.0, 3.0))
    piso = _caixa(0.0, 0.0, 4.0, 3.0, z0=-0.2, z1=0.0, eh_piso=True)
    cam.adicionar({"piso": piso, "p1": _caixa(0.0, 0.0, 4.0, 0.2)})
    v = vista.VistaPlanta(cam)
    v.setFixedSize(400, 300)

    n = [0]
    orig = hachura.linhas_hachura

    def spy(*a, **k):
        n[0] += 1
        return orig(*a, **k)

    monkeypatch.setattr(hachura, "linhas_hachura", spy)
    v._desenho_base()
    assert n[0] == 1
    hv_antes = cam.hachura_vista("piso").copy()
    # reconstruir _blocos_leve da mesma peca reutiliza cache
    v.definir_escondidos(("p1",))
    v._blocos_de.clear()
    v._desenho_base()
    assert n[0] == 1
    # transladar desloca hachura_vista sem recalcular linhas_hachura
    cam.transladar(["piso"], (1.0, 2.0))
    hv_depois = cam.hachura_vista("piso")
    assert n[0] == 1
    assert np.allclose(hv_depois, hv_antes + (1.0, 2.0, 1.0, 2.0))
    v.close()

    # LigacaoPlanta._calcular() pre-calcula hachura_vista no calculo (fora da UI)
    lig = ligacao.LigacaoPlanta.__new__(ligacao.LigacaoPlanta)
    lig.gid, lig._tipo, lig._ligado, lig._escala = "planta", "PLANTA", False, 100.0
    calc = ligacao.LigacaoPlanta._calcular(lig, {"piso": piso}, (), ("N1", 1.2, (0.0, 3.0), (0.0, 0.0, 0.0)), 1, None)
    assert n[0] == 2
    assert "hachura_vista" in calc.preparado["piso"] and len(calc.preparado["piso"]["hachura_vista"])
    assert np.allclose(calc.preparado["piso"]["hachura_vista"], hv_antes)
