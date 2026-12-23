# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de parede com camadas (F2-S04b-E)."""
import pytest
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
    assert w.camadas.isHidden() and not w.simples.isHidden()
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
