# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C8b3: correcoes da pagina "Unidades" apontadas na revisao do C8b2 (oraculo).

Contrato:
- A pagina mostra a unidade EFETIVA (preferencia, senao a do IFC, senao m) e as casas efetivas (`unidades.escolhas`).
- So grava `unidade_comprimento` quando o usuario escolhe a unidade (mexer so numa casa nao a grava).
- Escolher no combo grava sempre, mesmo que o texto ja fosse o escolhido por padrao.
- Qualquer unidade valida do bloco (dm, km) aparece no combo.
- Bloco invalido na lateral = tratado como sem preferencia (sem excecao).
- `ModeloOcupado` ao gravar: aviso "Modelo ocupado" e o dialogo volta ao valor anterior.
"""
from __future__ import annotations

import ifcopenshell
import ifcopenshell.api as api
import pytest
from PySide6.QtWidgets import QComboBox, QSpinBox

from openbim_app import autosave as A, estado_projeto as ep, unidades
from openbim_app import main_window as mw_mod
from openbim_app.sessao_modelo import ModeloOcupado
from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede, _esperar_fechamento, _janela_isolada

PREF_CM = {"unidade_comprimento": "cm", "unidade_area": None, "unidade_volume": None,
           "casas": {"comprimento": 3, "area": None, "volume": None}}
BLOCO_RUIM = {"versao": 2, "unidade_comprimento": "cm", "unidade_area": None, "unidade_volume": None,
              "casas": {"comprimento": -1, "area": None, "volume": None}, "atalhos": {}}


def _criar_obim(tmp_path, bloco=None, unidades_=None, mm=False):
    """Casa.ifc (opcionalmente em mm) + Casa.obim; `bloco` grava o bloco cru, `unidades_` usa definir_unidades."""
    casa, _meta, _g = _criar_ifc_com_parede(tmp_path / "obra")
    if mm:
        f = ifcopenshell.open(str(casa))
        api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "MILLIMETERS"})
        f.write(str(casa))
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
    return d, d.findChild(QComboBox, "unidade_comprimento"), {
        g: d.findChild(QSpinBox, f"casas_{g}") for g in ("comprimento", "area", "volume")}


def _comp_gravado(w):
    return ep.ler_unidades(w.projeto.lateral)["unidade_comprimento"]


def test_pagina_mostra_efetivas_e_casa_nao_grava_unidade(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path, mm=True)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        assert _aguardar(lambda: w.barra_estado._unidade.text() == "Unidade: mm")
        _, combo, spins = _pagina(w)
        esc = unidades.escolhas(ep.ler_unidades(w.projeto.lateral), w.projeto.arquivo)
        assert combo.currentText() == "mm"
        assert {g: s.value() for g, s in spins.items()} == {g: esc[g][2] for g in spins}
        spins["area"].setValue((spins["area"].value() + 3) % 7)
        assert _comp_gravado(w) is None
        assert w.barra_estado._unidade.text() == "Unidade: mm"
        assert w.viewport_3d._medicao_ctrl._unidade_simbolo == "mm"


def test_escolher_m_com_ifc_mm_grava_m(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path, mm=True)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        _, combo, _spins = _pagina(w)
        combo.setCurrentText("m")
        assert _comp_gravado(w) == "m"
        assert w.barra_estado._unidade.text() == "Unidade: m"


@pytest.mark.parametrize("un", ["dm", "km"])
def test_unidade_dm_km_aparece_e_casa_nao_troca(tmp_path, monkeypatch, un):
    pref = {**PREF_CM, "unidade_comprimento": un}
    casa = _criar_obim(tmp_path, unidades_=pref, mm=True)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        _, combo, spins = _pagina(w)
        assert combo.currentText() == un
        spins["area"].setValue((spins["area"].value() + 3) % 7)
        assert _comp_gravado(w) == un
        assert w.barra_estado._unidade.text() == f"Unidade: {un}"


def test_bloco_invalido_e_tratado_como_sem_preferencia(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        pr = w.projeto
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc, desfazivel=False) as t:  # corrompe depois de aberto
            t.lado.criar("preferencias_projeto", "atual", BLOCO_RUIM)
        with pytest.raises(ep.EstadoProjetoInvalido):
            ep.ler_unidades(pr.lateral)
        w._aplicar_unidade(w._modelo_ifc, w.painel_modelo.sessao_modelo)  # nao levanta
        d = w.abrir_configuracoes("Unidades")  # nao levanta
        assert d.findChild(QComboBox, "unidade_comprimento").currentText() == "m"


def test_modelo_ocupado_avisa_e_ressincroniza(tmp_path, monkeypatch):
    casa = _criar_obim(tmp_path, unidades_=PREF_CM)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        d, combo, spins = _pagina(w)
        avisos = []
        w.viewport_3d.aviso_estado.connect(lambda t, _ms=0: avisos.append(t))

        def ocupado(*_a, **_k):
            raise ModeloOcupado("ocupado")
        monkeypatch.setattr(mw_mod.ep, "definir_unidades", ocupado)
        antes = (combo.currentText(), spins["comprimento"].value(), spins["area"].value())
        combo.setCurrentText("mm")
        spins["area"].setValue((antes[2] + 3) % 7)
        assert any("Modelo ocupado" in a for a in avisos), avisos
        assert (combo.currentText(), spins["comprimento"].value(), spins["area"].value()) == antes
        assert _comp_gravado(w) == "cm"
