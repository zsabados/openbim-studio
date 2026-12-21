# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S09: rastreamento a distancia (guias H/V) na planta e Medir somando trechos."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from openbim_app.planta2d import ferramentas, leve, snaps2d
from test_f2_s08_oraculo import _lig_fake
from test_f2_v2d_c3_oraculo import _seg
from test_f2_v2d_c11_oraculo import abrir, janela11, pos  # noqa: F401
from test_f2_v2d_c7_oraculo import _pastas_isoladas, erros  # noqa: F401
from s05_conteudo_aux import _limpa  # noqa: F401

ATIVOS = {"final", "meio", "intersecao", "paralelo", "alinhamento"}
# a: final em (0,0); b: meio em (5,3)
PECAS = lambda: _seg((0.0, 0.0, 0.0, -2.0), (4.0, 3.0, 6.0, 3.0))  # noqa: E731
MPP = 0.01


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _r(cursor, ativos=ATIVOS, **kw):
    return snaps2d.SnapsPlanta(PECAS(), ativos=ativos).resolver(cursor, MPP, **kw)


@pytest.mark.parametrize("cursor,ponto", [
    ((0.04, 1.5), (0.0, 1.5)),   # guia V pelo final (0,0)
    ((2.0, 3.04), (2.0, 3.0)),   # guia H pela ponta (4,3)
    ((5.04, 1.5), (5.0, 1.5)),   # guia V pelo meio (5,3)
    ((0.04, 2.96), (0.0, 3.0)),  # intersecao das duas guias
])
def test_rastreamento(cursor, ponto):
    r = _r(cursor)
    assert r.snap.tipo == "alinhamento" and r.ponto == pytest.approx(ponto)


def test_rastreamento_respeita_prioridade_letra_e_opcao():
    assert _r((0.04, 0.04)).snap.tipo == "final"
    assert _r((0.04, 1.5), ativos={"final"}).snap is None
    assert _r((5.04, 1.5), ativos={"final", "alinhamento"}).snap is None  # meio desligado
    s = snaps2d.SnapsPlanta(PECAS(), ativos=ATIVOS)
    s.definir_letra("E")
    assert s.resolver((0.04, 1.5), MPP).bloqueado


def test_paralelo_cruza_guia_medir_tambem_e_guia_passa_pelo_ponto():
    for classe in (snaps2d.SnapsPlanta, ferramentas.SnapsMedir2D):
        r = classe(PECAS(), ativos=ATIVOS).resolver((5.04, 1.04), MPP, inicio=(1.0, 1.0))
        assert r.snap.tipo == "paralelo" and r.ponto == pytest.approx((5.0, 1.0))
    r = _r((0.04, 2.96))
    fins = [s[2:] for _t, s in snaps2d.guias_alinhamento(PECAS(), (0.04, 2.96), MPP, snap=r.snap)]
    assert fins == [pytest.approx(r.ponto)] * 2


def _medir(modo="soma"):
    cam = leve.CamadaLeve("N0", 1.2, (0.0, 3.0))
    return ferramentas.FerramentaMedir2D(_lig_fake(cam), "m", 1.0, 2, modo=modo)


def test_medir_soma_trechos(app):
    f = _medir()
    d = f.desenho
    for p in ((0.0, 0.0), (3.0, 0.0), (3.0, 4.0)):
        f.mouse_clicar(*p)
    assert d.texto_rodape() == "Total 7,00 m  Trecho 4,00 m  (3 pontos)"
    f.mouse_mover(5.0, 4.0)
    assert "Total 9,00 m" in d.texto_rodape() and f.rotulos()[0][0] == "Total 9,00 m"
    for ch in "1+1":  # trecho digitado continua a cadeia
        assert f.tecla(Qt.Key_0, ch)
    assert f.tecla(Qt.Key_Return) and d.med.estado == "CAMINHO" and "Total 9,00 m" in d.texto_rodape()
    assert f.tecla(Qt.Key_Return) and d.med.estado == "CAMINHO_CONCLUIDO"
    f.mouse_mover(9.0, 9.0)
    assert "Total 9,00 m" in d.texto_rodape() and d.fantasma() is None
    f.mouse_clicar(0.0, 0.0)
    assert len(d.med.pontos) == 1
    f.mouse_clicar(1.0, 0.0)
    f.mouse_clicar(1.0, 0.0)
    f.mouse_duplo(1.0, 0.0)
    assert d.med.estado == "CAMINHO_CONCLUIDO" and len(d.med.pontos) == 2
    assert f.tecla(Qt.Key_Escape) and d.texto_rodape() == "" and f.ativa()


def test_medir_dois_pontos_segue_padrao(app):
    f = _medir("dois_pontos")
    f.mouse_clicar(0.0, 0.0)
    f.mouse_clicar(3.0, 0.0)
    assert f.desenho.texto_rodape().startswith("Distância 3,00 m")


def test_janela_passa_o_modo_somar_para_a_planta(janela11):
    lig = abrir(janela11)
    col = janela11.w.coluna_ferramentas
    col._modo = "somar"
    janela11.w._ferramenta_escolhida("medir")
    assert lig.ferramenta.desenho.med.modo == "soma"
    assert "alinhamento" in lig.ferramenta.snaps.ativos
