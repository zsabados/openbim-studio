# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo do cartao F2-V2D de consertos, parte a: fechar a aba da planta desarma a ferramenta da planta.
REV-C9-particle-2 item 2: fechar pelo X (tabCloseRequested -> AbasVistas.fechar_aba, que silencia currentChanged
com QSignalBlocker), por MainWindow.fechar_aba ou por fechar_plantas com parede/medir armada tem de desarmar a
ferramenta da planta, esconder a barra de opcoes, voltar a coluna para Selecionar e tirar a ligacao de _ligacoes.
Fechar aba de planta nao pode desarmar a ferramenta do 3D."""
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, erros, ligar_cena  # noqa: F401  (fixtures)


@pytest.fixture
def janela_fix(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        t = SimpleNamespace(w=w, v=w.viewport_3d)
        t.v._adaptador.deslocamento = np.array(DESL)
        t.v._eixos_desl = np.array(DESL)
        with w.projeto.sessao.ler() as a:
            t.vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
            t.niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
        ligar_cena(t, monkeypatch)
        w.coluna_ferramentas.definir_medir_disponivel(True)
        yield t


def abrir(t, nome="Planta Térreo"):
    vista = t.vistas[nome]
    i = t.w.abrir_planta(vista)
    lig = t.w.ligacao_planta(vista["gid"])
    assert lig is not None and lig.widget is t.w.abas.pilha.widget(i)
    assert lig.aguardar(15.0) and lig.pronta()
    assert t.w.abas.indice_ativo() == i and t.w.ligacao_ativa() is lig
    return lig


def armar_parede(t, lig):
    assert t.w.ligacao_ativa() is lig and t.w._iniciar_parede() is True
    f = lig.ferramenta
    assert f is not None and f.ativa() and t.w.barra_parede_visivel()
    assert t.w.coluna_ferramentas.ferramenta() == "parede"
    return f


def armar_medir(t, lig):
    t.w.coluna_ferramentas.escolher_ferramenta("medir")
    QApplication.processEvents()
    f = lig.ferramenta
    assert f is not None and f.ativa() and not t.w.barra_parede_visivel()
    assert t.w.coluna_ferramentas.ferramenta() == "medir"
    return f


def conferir_desarmada(w, lig, gid, f):
    assert not f.ativa() and lig.ferramenta is None, "ferramenta da planta continua armada"
    assert not w.barra_parede_visivel(), "barra de opcoes continua visivel"
    assert w.coluna_ferramentas.ferramenta() == "selecionar", "coluna nao volta para Selecionar"
    assert gid not in w._ligacoes, "ligacao fechada continua em _ligacoes"
    assert not any(l.ferramenta for l in w._ligacoes.values()), "sobrou ferramenta de planta armada"
    assert w.abas.aba_3d_ativa(), "aba 3D deve ficar na frente"


def test_01_x_da_aba_com_parede_desarma(janela_fix):
    t = janela_fix
    lig = abrir(t)
    f = armar_parede(t, lig)
    t.w.abas.barra.tabCloseRequested.emit(t.w.abas.indice_da_vista(lig.gid))
    QApplication.processEvents()
    conferir_desarmada(t.w, lig, lig.gid, f)


def test_02_fechar_aba_da_janela_com_parede_desarma(janela_fix):
    t = janela_fix
    lig = abrir(t)
    f = armar_parede(t, lig)
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(lig.gid)) is True
    QApplication.processEvents()
    conferir_desarmada(t.w, lig, lig.gid, f)


def test_03_x_da_aba_com_medir_desarma(janela_fix):
    t = janela_fix
    lig = abrir(t)
    f = armar_medir(t, lig)
    t.w.abas.barra.tabCloseRequested.emit(t.w.abas.indice_da_vista(lig.gid))
    QApplication.processEvents()
    conferir_desarmada(t.w, lig, lig.gid, f)


def test_04_fechar_plantas_com_ferramenta_armada_desarma(janela_fix):
    t = janela_fix
    lig1 = abrir(t, "Planta Térreo")
    lig2 = abrir(t, "Planta Cobertura")
    assert t.w.abas.barra.count() == 3 and t.w.ligacao_ativa() is lig2
    f = armar_parede(t, lig2)
    t.w.abas.fechar_plantas()
    QApplication.processEvents()
    ferr = lig1.ferramenta
    assert ferr is None and not f.ativa()
    assert lig2.ferramenta is None
    assert t.w._ligacoes == {}, "fechar todas as plantas deixa ligacoes em _ligacoes"
    assert not t.w.barra_parede_visivel()
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar"
    assert t.w.abas.aba_3d_ativa() and t.w.abas.barra.count() == 1


def test_05_fechar_aba_da_planta_nao_desarma_o_3d(janela_fix):
    t = janela_fix
    for jeito in ("x", "fechar_aba"):
        lig = abrir(t)
        gid = lig.gid
        f = armar_parede(t, lig)
        t.w.abas.barra.setCurrentIndex(t.w.abas.indice_3d())
        QApplication.processEvents()
        assert not f.ativa() and lig.ferramenta is None
        assert t.v.parede_ativa() and t.w.barra_parede_visivel()
        assert t.w.coluna_ferramentas.ferramenta() == "parede"
        indice = t.w.abas.indice_da_vista(gid)
        if jeito == "x":
            t.w.abas.barra.tabCloseRequested.emit(indice)
        else:
            assert t.w.fechar_aba(indice) is True
        QApplication.processEvents()
        assert t.v.parede_ativa(), f"{jeito}: fechar aba da planta desarmou a ferramenta do 3D"
        assert t.w.barra_parede_visivel() and t.w.coluna_ferramentas.ferramenta() == "parede"
        assert gid not in t.w._ligacoes and lig.ferramenta is None and not f.ativa()
        assert t.w.abas.aba_3d_ativa()
