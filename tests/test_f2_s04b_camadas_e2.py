# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de parede com camadas (F2-S04b-E)."""
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from openbim_app import paredes
from openbim_app.dialogo_tipo_parede import DialogoTipoParede
from openbim_app.viewport import parede_opcoes as PO
from test_f2_s04_c8b_oraculo import CM, FAB, _limpa, _parede, _pastas_isoladas, _tipo, m, novo, qapp  # noqa: F401


def _d(m, tipo):
    avisos = []
    return DialogoTipoParede(m.s, m.h, CM, tipo=tipo, avisar=avisos.append), avisos


def _cam(m, tipo):
    with m.s.ler() as f:
        return paredes.camadas_do_tipo(f, tipo)


def _ok(w):
    w.btn_ok.click()
    return w.result() == QDialog.DialogCode.Accepted


def test_simples_vira_camadas_grava_e_reabre(qapp, m):
    _parede(m)
    tp = _tipo(m)
    w, _ = _d(m, tp)
    assert not w.camadas.isHidden() and len(w._linhas) == 1
    w.btn_add.click()  # simples vira linha de estrutura + acabamento novo (por dentro)
    w._linhas[1][1].setCurrentText("Reboco")
    w._linhas[1][2].setText("1,5")
    n = len(m.h._lh)
    assert _ok(w) and len(m.h._lh) == n + 1
    assert [(c[0], round(c[1], 6), c[2]) for c in _cam(m, tp)] == [("Reboco", 0.015, "acabamento"), (FAB[1], 0.15, "estrutura")]
    [t] = [t for t in PO.ler_tipos(m.s) if t.guid == tp]
    assert t.espessura == pytest.approx(0.165)
    w, _ = _d(m, tp)  # reabrir e OK sem mexer: nada muda
    assert [x[0] for x in w.camadas_tela()] == [FAB[1], "Reboco"]
    n = len(m.h._lh)
    assert _ok(w) and len(m.h._lh) == n


def test_subir_na_linha_com_foco_e_tirar(qapp, m):
    w, _ = _d(m, None)
    w.edt_espessura.setText("14")
    w.cmb_material.setCurrentText("Bloco")
    w.btn_add.click()
    w.btn_add.click()
    w.show()
    w.activateWindow()
    w._linhas[1][2].setFocus()
    qapp.processEvents()
    w._linhas[1][1].setCurrentText("Meio")
    w.btn_subir.click()
    assert [x[0] for x in w.camadas_tela()] == ["Meio", "Bloco", ""]
    w.btn_rem.click()
    assert [x[0] for x in w.camadas_tela()] == ["Bloco", ""]
    w.edt_nome.setText("Novo")
    assert not _ok(w) and "material" in w.lbl_erro.text()
    w._linhas[1][1].setCurrentText("Gesso")
    assert _ok(w) and len(_cam(m, w.guid_tipo)) == 2


def test_alcance_e_salvar_como_novo(qapp, m):
    _parede(m)
    tp = _tipo(m)
    w, _ = _d(m, tp)
    assert "única parede" in w.lbl_alcance.text()
    w.btn_novo.click()
    assert w.result() != QDialog.DialogCode.Accepted and "nome novo" in w.lbl_erro.text()
    w.edt_nome.setText("Outra")
    w.btn_add.click()
    w._linhas[1][1].setCurrentText("Reboco")
    assert [fn for _, fn in w.previa.partes] == ["estrutura", "acabamento"]
    w.btn_novo.click()
    assert w.result() == QDialog.DialogCode.Accepted and w.guid_tipo != tp
    assert len(_cam(m, tp)) == 1 and len(_cam(m, w.guid_tipo)) == 2


def test_tirar_apos_adicionar_tira_a_nova(qapp, m):
    w, _ = _d(m, None)
    w.cmb_material.setCurrentText("Bloco")
    w.btn_add.click()
    w.show()
    w.activateWindow()
    w._linhas[0][2].setFocus()
    qapp.processEvents()
    w.btn_add.click()
    w.btn_rem.click()
    assert [x[0] for x in w.camadas_tela()] == ["Bloco", ""] and w._linhas[w._sel_idx][0].styleSheet()


def test_dialogos_v4_sem_moldura_sistema(qapp, m):
    from openbim_app.dialogo_eixos import DialogoEixos
    from openbim_app.dialogo_niveis import DialogoNiveis
    from openbim_app.dialogo_preferencias import JanelaConfiguracoes
    from openbim_app.dialogo_tipo_esquadria import DialogoTipoEsquadria
    from openbim_app.dialogo_tipo_estrutura import DialogoTipoEstrutura
    from openbim_app.dialogo_tipo_piso import DialogoTipoPiso
    from openbim_app.dialogo_tipo_rodape import DialogoTipoRodape
    from openbim_app.dialogo_tipos import DialogoTipos
    from openbim_app.preferencias import Preferencias

    dlgs = [
        JanelaConfiguracoes(Preferencias()),
        DialogoNiveis(m.s, m.h, *CM[:2]),
        DialogoEixos(m.s, m.h, *CM[:2]),
        DialogoTipos(m.s, m.h),
        DialogoTipoParede(m.s, m.h, CM),
        DialogoTipoPiso(m.s, m.h, CM),
        DialogoTipoEstrutura(m.s, m.h, "pilar", CM),
        DialogoTipoEsquadria(m.s, m.h, "porta", CM),
        DialogoTipoRodape(m.s, m.h, CM),
    ]
    for dlg in dlgs:
        assert bool(dlg.windowFlags() & Qt.WindowType.FramelessWindowHint) is True

    from openbim_app.tema import CabecalhoAscii
    for dlg in dlgs[1:]:
        assert dlg.width() == 580 and dlg.findChild(CabecalhoAscii).height() == 36
    assert dlgs[0].findChild(CabecalhoAscii).height() == 36

    for dlg in dlgs[4:]:
        assert dlg.cartao_previa.isHidden() is True
        assert dlg.btn_previa.text() == "▸ Prévia"
        dlg.btn_previa.click()
        assert dlg.cartao_previa.isHidden() is False and dlg.width() == 858
        assert dlg.btn_previa.text() == "◂ Prévia"
        dlg.btn_previa.click()
        assert dlg.cartao_previa.isHidden() is True and dlg.width() == 580

    cfg = dlgs[0]
    cfg.move(10, 10)
    cfg.show()
    qapp.processEvents()
    cab = cfg.findChild(CabecalhoAscii)
    pos0 = cfg.pos()
    for tipo, gpos in (
        (QMouseEvent.Type.MouseButtonPress, QPointF(50, 20)),
        (QMouseEvent.Type.MouseMove, QPointF(90, 60)),
        (QMouseEvent.Type.MouseButtonRelease, QPointF(90, 60)),
    ):
        cab.event(QMouseEvent(tipo, QPointF(20, 10), gpos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert cfg.pos() != pos0 and cab._arraste is None
    QTest.keyClick(cfg, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert not cfg.isVisible()
