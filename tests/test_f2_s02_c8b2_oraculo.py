# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C8b2: a tela aplica as unidades do projeto e tem a pagina "Unidades" (oraculo).

Contrato novo (nomes exatos):
- `JanelaConfiguracoes`: secao "Unidades" (`abrir_configuracoes("Unidades")`); QComboBox `unidade_comprimento`
  (mm, cm, m) e QSpinBox `casas_comprimento`, `casas_area`, `casas_volume` (0..6), achados por objectName.
  Cada mudanca grava na hora (bloco v2, via `estado_projeto.definir_unidades`) e reaplica na tela.
- `BarraEstadoStudio._unidade` clicavel: clique abre a pagina "Unidades".
- Projeto somente leitura: os 4 campos ficam desligados.
- Bloco de unidades que o programa nao aceita: `last_error` diz "versao incompativel", sem texto tecnico.
"""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QSpinBox

from openbim_app import autosave as A, estado_projeto as ep, unidades
from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede, _esperar_fechamento, _janela_isolada

PREF_CM = {"unidade_comprimento": "cm", "unidade_area": None, "unidade_volume": None,
           "casas": {"comprimento": 3, "area": None, "volume": None}}


def _criar_obim(tmp_path, bloco=None, unidades_=None):
    """Cria Casa.ifc + Casa.obim; `bloco` grava o bloco cru, `unidades_` usa definir_unidades."""
    casa, _meta, _g = _criar_ifc_com_parede(tmp_path / "obra")
    pr = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=tmp_path / "rec")
    try:
        with pr.sessao.escrever() as esc:
            if unidades_ is not None:
                ep.definir_unidades(pr.historico, esc, pr.lateral, unidades_)
            if bloco is not None:
                with pr.historico.transacao(esc, desfazivel=False) as t:
                    t.lado.criar("preferencias_projeto", "atual", bloco)
        pr.autosave.gravar_normal_somente_obim()
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()
    return casa


def _abrir(w, casa):
    w.show_error_dialogs = False
    w.abrir_projeto_ui(str(casa))
    _esperar_fechamento(w)


def _pagina(w):
    d = w.abrir_configuracoes("Unidades")
    assert d._categorias.currentItem().text() == "Unidades"
    return d, d.findChild(QComboBox, "unidade_comprimento"), {
        g: d.findChild(QSpinBox, f"casas_{g}") for g in ("comprimento", "area", "volume")}


def _tela(w):
    m = w.viewport_3d._medicao_ctrl
    return (w.barra_estado._unidade.text(), m._unidade_simbolo, m._metros_por_unidade, m._casas,
            w._ctrl_propriedades._unidade["comprimento"])


def test_abrir_projeto_aplica_unidade_e_casas(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path, unidades_=PREF_CM)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        assert _aguardar(lambda: w.barra_estado._unidade.text() == "Unidade: cm")
        assert _tela(w) == ("Unidade: cm", "cm", 0.01, 3, ("cm", 0.01, 3))


def test_pagina_grava_e_reaplica_sem_reabrir(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        _, combo, spins = _pagina(w)
        assert [combo.itemText(i) for i in range(combo.count())] == ["mm", "cm", "m"]
        assert (spins["comprimento"].minimum(), spins["comprimento"].maximum()) == (0, 6)
        combo.setCurrentText("cm")
        spins["comprimento"].setValue(3)
        spins["area"].setValue(4)
        assert ep.ler_unidades(w.projeto.lateral) == {
            "unidade_comprimento": "cm", "unidade_area": None, "unidade_volume": None,
            "casas": {"comprimento": 3, "area": 4, "volume": None}}
        assert w.projeto.lateral.obter("preferencias_projeto", "atual")["versao"] == 2
        assert _tela(w) == ("Unidade: cm", "cm", 0.01, 3, ("cm", 0.01, 3))
        esc = unidades.escolhas(ep.ler_unidades(w.projeto.lateral), w.projeto.arquivo)
        assert w._ctrl_propriedades._unidade == esc and esc["area"][2] == 4


@pytest.mark.parametrize("invalido", [-1, 7])
def test_casas_invalidas_nao_sao_aceitas(tmp_path, monkeypatch, invalido):
    casa = _criar_obim(tmp_path, unidades_=PREF_CM)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        _, _combo, spins = _pagina(w)
        spins["volume"].setValue(invalido)
        c = ep.ler_unidades(w.projeto.lateral)["casas"]["volume"]
        assert c in (None, 0, 6) and c != invalido
        assert w._ctrl_propriedades._unidade["volume"][2] in range(0, 7)


def test_somente_leitura_desliga_a_pagina(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path, unidades_=PREF_CM)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        w.projeto.somente_leitura = True
        _, combo, spins = _pagina(w)
        assert not combo.isEnabled() and not any(s.isEnabled() for s in spins.values())
        antes = ep.ler_unidades(w.projeto.lateral)
        w.projeto.somente_leitura = False
        _, combo, spins = _pagina(w)
        assert combo.isEnabled() and all(s.isEnabled() for s in spins.values())
        assert ep.ler_unidades(w.projeto.lateral) == antes


def test_clique_na_barra_abre_a_pagina(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        assert w._janela_cfg is None or not w._janela_cfg.isVisible()
        QTest.mouseClick(w.barra_estado._unidade, Qt.MouseButton.LeftButton)
        d = w._janela_cfg
        assert d is not None and d.isVisible() and d._categorias.currentItem().text() == "Unidades"


def test_versao_incompativel_tem_mensagem_amigavel(tmp_path, monkeypatch):
    ruim = {"versao": 2, "unidade_comprimento": "cm", "unidade_area": None, "unidade_volume": None,
            "casas": {"comprimento": -1, "area": None, "volume": None}, "atalhos": {}}
    casa = _criar_obim(tmp_path, bloco=ruim)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        texto = (w.last_error or "").casefold()
        assert "incompat" in texto and "casas" not in texto and "preferencias" not in texto, texto
