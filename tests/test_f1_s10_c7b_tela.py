# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S10-C7b: aviso "N peças sem desenho" na barra de baixo e lista (spec, cartão C7b)."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from openbim_app.pecas_sem_desenho import motivo_amigavel
from openbim_app.viewport.viewport_qrhi.carregador import MOTIVO_SEM_GEOMETRIA, ResumoCarga
from test_f1_s08_c6a2_oraculo_a import _aguardar, _esperar_fechamento, _janela_isolada, _patch_abrir_projeto
from test_f1_s10_c3_oraculo_a import _drenar
from test_f1_s10_c6_oraculo_a import _abrir_em_tmp, _criar_ifc


def _resumo(g, *sem, caixas=()):
    return ResumoCarga(
        "concluido", None,
        sem_malha=[(i, g[c], "IfcWall", MOTIVO_SEM_GEOMETRIA) for i, c in enumerate(sem)],
        simplificadas=[(9, g[c], "IfcSlab", "", "limite", 21.0) for c in caixas],
    )


def _abrir(w, tmp_path: Path, monkeypatch):
    caminho, produtos, g = _criar_ifc(tmp_path / "m")
    _patch_abrir_projeto(monkeypatch, lambda c, *a, **k: _abrir_em_tmp(tmp_path, c, *a, **k))
    w.abrir_projeto_ui(str(caminho))
    _esperar_fechamento(w)
    _aguardar(lambda: w.painel_modelo._raiz_original is not None)
    w.viewport_3d.carga_produtos.emit(produtos)
    return caminho, g


def _marcados(w):
    linhas = w.painel_modelo.arvore_view.selectionModel().selectedRows()
    return [i.internalPointer().guid for i in linhas]


def test_aviso_singular_plural_lista_e_limpeza(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=True) as (w, _):
        _, g = _abrir(w, tmp_path, monkeypatch)
        botao = w.barra_estado._btn_sem_desenho
        w.show()
        w.viewport_3d.carga_terminou.emit(_resumo(g))
        assert botao.isHidden()
        w.viewport_3d.carga_terminou.emit(_resumo(g, "W1"))
        assert botao.text() == "1 peça sem desenho" and not botao.isHidden()
        w.viewport_3d.carga_terminou.emit(_resumo(g, "W1", caixas=("S1",)))
        assert botao.text() == "2 peças sem desenho"

        QTest.keyClick(botao, Qt.Key.Key_Return)
        d = w._dialogo_sem_desenho
        assert d.isVisible() and not d.isModal()
        linha = [d.tabela.item(0, c).text() for c in range(3)]
        assert linha == ["Parede A", "Paredes", "O programa não encontrou forma 3D nesta peça."]
        assert "caixa laranja" in d.tabela.item(1, 2).text()
        botao.click()
        assert w._dialogo_sem_desenho is d

        # nova carga (outro projeto) e interface limpa (cancelar) tiram aviso e lista
        for limpar in (lambda: w._preparar_carga_3d(tmp_path / "x.ifc", iniciar_viewport=False), w._limpar_interface_projeto):
            w.viewport_3d.carga_terminou.emit(_resumo(g, "W1"))
            botao.click()
            limpar()
            assert botao.isHidden() and d.isHidden()


def test_linha_seleciona_na_arvore_e_propriedades(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=True) as (w, _):
        _, g = _abrir(w, tmp_path, monkeypatch)
        w.viewport_3d._caixas[g["S1"]] = ((0, 0, 0), (1, 1, 1))  # peça em caixa existe no 3D
        w.viewport_3d.carga_terminou.emit(_resumo(g, "W1", caixas=("S1",)))
        fichas = []
        monkeypatch.setattr(w.painel_propriedades, "definir_ficha", fichas.append)
        w.barra_estado._btn_sem_desenho.click()
        tabela = w._dialogo_sem_desenho.tabela
        for linha, chave in ((1, "S1"), (0, "W1"), (1, "S1")):  # caixa, sem desenho, caixa
            fichas.clear()
            tabela.cellClicked.emit(linha, 0)
            assert _marcados(w) == [g[chave]]
            assert len(fichas) == 1
            assert w.viewport_3d._guids_sel == ((g[chave],) if chave == "S1" else ())


def test_motivo_sem_forma_do_conversor():
    texto = "o conversor não devolveu geometria para esta peça"
    assert motivo_amigavel(texto, False) == "O programa não encontrou forma 3D nesta peça."


def test_barra_indeterminada_ao_montar_a_arvore(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        caminho, _, _ = _criar_ifc(tmp_path / "m")
        _patch_abrir_projeto(monkeypatch, lambda c, *a, **k: _abrir_em_tmp(tmp_path, c, *a, **k))
        monkeypatch.setattr(w.painel_modelo, "carregar_arquivo", lambda _c: None)  # árvore nunca chega
        w.abrir_projeto_ui(str(caminho))
        w.viewport_3d.carga_progresso.emit(3, 4)
        assert w.barra_estado._progresso_barra.maximum() == 4
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        assert w.barra_estado._progresso_barra.maximum() == 0


def test_aviso_some_na_troca_e_volta_se_o_anterior_fica(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=True) as (w, _):
        _, g = _abrir(w, tmp_path, monkeypatch)
        w.viewport_3d.carga_terminou.emit(_resumo(g, "W1"))
        botao = w.barra_estado._btn_sem_desenho
        outro, _, _ = _criar_ifc(tmp_path / "n", "Outro.ifc")
        solta = threading.Event()
        _patch_abrir_projeto(monkeypatch, lambda c, *a, **k: solta.wait(10) and _abrir_em_tmp(tmp_path, c, *a, **k))
        try:
            w.abrir_projeto_ui(str(outro))
            assert botao.isHidden()
            assert w.cancelar_abertura()
            assert not botao.isHidden() and botao.text() == "1 peça sem desenho"
        finally:
            solta.set()
        _drenar(0.5)
