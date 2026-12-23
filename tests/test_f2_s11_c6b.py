# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C6b: botões, atalhos e barra de Linha e Área pela janela real."""
import json

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s11_c6a_ferramenta import cliques, gravados
from test_f2_v2d_c8c_oraculo import (  # noqa: F401  (fixtures)
    _limpa, _pastas_isoladas, abrir, erros, janela8)

from openbim_app.planta2d.desenho2d_opcoes import PREENCHIMENTOS
from openbim_app.preferencias import arquivo_preferencias, carregar_preferencias


def test_botao_e_atalho_armam_desenham_e_param(janela8, erros, monkeypatch):  # noqa: F811
    w = janela8.w
    lig = abrir(janela8)
    w.coluna_ferramentas.escolher_ferramenta("linha")
    f = lig.ferramenta
    assert f._classe == "linha" and w.barra_desenho2d_visivel()
    lig.widget.definir_vista((0.0, 0.0), 0.005)
    cliques(f, (0, 0), (1, 0), (1, 1))
    f.tecla(Qt.Key_Return)
    assert len(gravados(janela8, lig)) == 1 and lig.aguardar(15.0) and len(lig.widget._desenhos) == 1

    w._acionar_comando("area")  # atalho HA: troca a classe e para a anterior
    g = lig.ferramenta
    assert g is not f and not f.ativa() and g._classe == "area" and w.coluna_ferramentas.ferramenta() == "area"

    cliques(g, (0, 0), (1, 0))  # pontos pendentes: trocar de coluna não grava
    w.coluna_ferramentas.escolher_ferramenta("selecionar")
    assert lig.ferramenta is None and not w.barra_desenho2d_visivel() and len(gravados(janela8, lig)) == 1


def test_troca_de_aba_rearma_e_3d_e_edicao_desligada_recusam(janela8, monkeypatch):  # noqa: F811
    w = janela8.w
    avisos = []
    monkeypatch.setattr(w, "_avisar_edicao", avisos.append)
    lig = abrir(janela8)
    w.coluna_ferramentas.escolher_ferramenta("linha")
    antiga = lig.ferramenta
    cliques(antiga, (0, 0), (1, 0))
    outra = abrir(janela8, "Planta Cobertura")
    assert not antiga.ativa() and lig.ferramenta is None and outra.ferramenta is not None
    assert w.barra_desenho2d_visivel() and gravados(janela8, lig) == []

    w.abas.barra.setCurrentIndex(0)  # 3D
    assert outra.ferramenta is None and w.coluna_ferramentas.ferramenta() == "selecionar"
    assert not w.barra_desenho2d_visivel() and "planta" in avisos[-1]
    w.coluna_ferramentas.escolher_ferramenta("area")
    assert w.coluna_ferramentas.ferramenta() == "selecionar" and len(avisos) == 2

    abrir(janela8)
    monkeypatch.setattr(w, "_edicao_ligada", lambda: False)
    w.coluna_ferramentas.escolher_ferramenta("linha")
    assert lig.ferramenta is None and w.coluna_ferramentas.ferramenta() == "selecionar" and "edição" in avisos[-1]


def test_cada_preenchimento_da_barra_grava_e_pinta(janela8):  # noqa: F811
    w = janela8.w
    lig = abrir(janela8)
    w.coluna_ferramentas.escolher_ferramenta("area")
    barra = w.barra_desenho2d
    lig.widget.definir_vista((0.0, 0.0), 0.005)
    for i, (chave, _) in enumerate(PREENCHIMENTOS):
        barra.escolher("preenchimento", chave)
        cliques(lig.ferramenta, (i, 0), (i + .8, 0), (i + .8, .8), (i, 0))
    assert lig.aguardar(15.0)
    pintados = [d.preenchimento for d in lig.widget._desenhos]
    assert pintados == ["45" if c == "linhas_45" else c for c, _ in PREENCHIMENTOS]
    assert [d.tipo for d in lig.widget._desenhos] == ["fina"] * 7 + ["sem"]  # só a máscara começa sem contorno
    barra.escolher("preenchimento", "solido")
    assert barra.contorno() == "fina"


def test_atalho_novo_nao_apaga_o_que_o_usuario_trocou(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path))
    arquivo_preferencias().parent.mkdir(parents=True, exist_ok=True)
    arquivo_preferencias().write_text(json.dumps({"atalhos": {"voar": "LI", "medir": "MD"}}), "utf-8")
    a = carregar_preferencias().atalhos
    assert (a["voar"], a["medir"], a["area"]) == ("LI", "MD", "HA")
    assert a["linha"] != "LI" and len(set(a.values())) == len(a)


def test_teclas_reais_li_ha_e_enter_depois_do_combo(janela8):  # noqa: F811
    w = janela8.w
    lig = abrir(janela8)
    w.activateWindow()
    lig.widget.setFocus()
    QTest.keyClick(lig.widget, Qt.Key_L)
    QTest.keyClick(lig.widget, Qt.Key_I)
    assert lig.ferramenta is not None and lig.ferramenta._classe == "linha"
    QTest.keyClick(lig.widget, Qt.Key_H)
    QTest.keyClick(lig.widget, Qt.Key_A)
    assert lig.ferramenta._classe == "area"
    w.barra_desenho2d.escolher("preenchimento", "madeira")
    assert lig.widget.hasFocus()
    lig.widget.definir_vista((0.0, 0.0), 0.005)
    cliques(lig.ferramenta, (0, 0), (1, 0), (1, 1))
    QTest.keyClick(lig.widget, Qt.Key_Return)
    [d] = gravados(janela8, lig)
    assert d.tipo == "madeira"


def test_planta_de_forro_arma_linha(janela8):  # noqa: F811
    w = janela8.w
    abrir(janela8)
    w.coluna_ferramentas.escolher_ferramenta("forro")
    assert _aguardar(lambda: getattr(w.ligacao_ativa(), "_tipo", None) == "FORRO", 10.0)
    w.coluna_ferramentas.escolher_ferramenta("linha")
    assert w.ligacao_ativa().ferramenta._classe == "linha" and w.barra_desenho2d_visivel()
