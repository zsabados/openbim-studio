# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-S13 correção: atalhos Alt dos menus, Inverter lado, Selecionar no Ctrl+K e datas traduzíveis."""
import pytest
from types import SimpleNamespace

from PySide6.QtCore import QTranslator
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, tela_inicial, tema
from openbim_app.localidade import criar_aplicacao
from openbim_app.planta2d.esquadria_ferramenta import FerramentaEsquadria2D
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar


def test_menus_alt_e_selecionar_do_comando(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        textos = [a.text() for a in w.menuBar().actions()]
        assert {"&Arquivo", "&Editar", "&Modelo", "&Vista", "A&juda"} <= set(textos)
        w.coluna_ferramentas.definir_ferramenta("parede")
        w._acionar_comando("selecionar")
        assert w.coluna_ferramentas.ferramenta() == "selecionar"


def test_inverter_lado_vale_depois_de_fixar_porta():
    QApplication.instance() or QApplication([])
    lig = SimpleNamespace(widget=SimpleNamespace(update=lambda: None))
    f = FerramentaEsquadria2D(lig, None, None, SimpleNamespace())
    f._fixo = ({"ox": 0.0, "oy": 0.0, "ux": 1.0, "uy": 0.0, "nx": 0.0, "ny": 1.0}, 1.0)
    f.mouse_mover(1.5, 1.0)
    assert f._ab_esq
    f._inverter_lado()
    f.mouse_mover(1.5, 1.0)
    assert not f._ab_esq


def test_datas_da_tela_inicial_traduziveis(tmp_path):
    class Ingles(QTranslator):
        def translate(self, ctx, texto, *_):
            return "today" if texto == "hoje" else ""

    app = QApplication.instance() or QApplication([])
    arq = tmp_path / "a.ifc"
    arq.write_text("x")
    t = Ingles()
    app.installTranslator(t)
    try:
        assert tela_inicial._data_relativa(str(arq)) == "today"
    finally:
        app.removeTranslator(t)


@pytest.mark.parametrize("furo", [False, True])
def test_barra_de_opcoes_nao_alarga_janela_de_1024(tmp_path, monkeypatch, furo):
    tema.aplicar_tema(criar_aplicacao([]))  # como main.py: sem o tema a barra sai mais estreita que a real
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), tmp_path / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(1024, 700)
        w.show()
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), 10.0)
        w._atualizar_menu_plantas()
        next(a for a in w.menu_plantas.actions() if a.text() and a.isEnabled()).trigger()
        assert _aguardar(lambda: w.ligacao_ativa() is not None, 20.0)
        w._acionar_comando("piso")
        barra = w.barra_piso
        botoes = (barra._btn_confirmar, barra._btn_cancelar)
        barra.definir_furo(furo)
        for b in botoes:
            b.setVisible(True)
        for _ in range(3):
            QApplication.processEvents()
            w.resize(1024, 700)
        QApplication.processEvents()
        assert barra.isVisible() and w.width() == 1024
        for b in botoes:
            assert b.mapTo(w, b.rect().topRight()).x() < 1024 and b.visibleRegion().boundingRect().width() == b.width()
