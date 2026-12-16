# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C7, parte a (Opus; so o autor do oraculo edita): ligacao da aba de planta com o 3D, selecao unica,
Delete/Ctrl+Z (b: parcial e threads; c: corridas e faixa; d: puras, teclas E/M/I/P, ocultar e imports).
Contrato em docs/state/reports/F2-V2D/C7-api-oraculo.md.
  w.abrir_planta(vista) cria uma LigacaoPlanta por vista; w.ligacao_planta(gid), w.ligacao_ativa().
  lig.widget (VistaPlanta do C6, a propria pagina da aba), lig.camada (CamadaLeve do C2, a mesma a vida toda),
  lig.pronta(), lig.calcular(malhas, remover=()), lig.aplicar(calculo) (so na tela), lig.passo(resumo), lig.ocupada(),
  lig.aguardar(s), lig.aberta(), lig.fechar(), lig.definir_ferramenta(f), lig.tecla_para_ferramenta(tecla, mods).
  painel_3d: pecas_mudaram(lote, remover), cena_limpa, escondidos_mudaram, geometria_peca(guid, max). Cena falsa: guarda as
malhas dos lotes e devolve por geometria (registra chamada fora da tela). Hoje: falha em w.ligacao_planta (AttributeError)."""
import sys
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s01_c7a_oraculo import _Cena as _CenaC7a

DESL = (10.0, -20.0, 3.0)  # deslocamento da cena != 0 (z tambem): z_c local = 1,2 - 3,0
TOL = 1e-4  # malha do lote em float32


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


@pytest.fixture(autouse=True)
def erros(monkeypatch):  # excecao em slot do Qt ou em thread so e impressa: aqui vira lista
    lista = []
    monkeypatch.setattr(sys, "excepthook", lambda _t, e, _tb: lista.append(e))
    monkeypatch.setattr(threading, "excepthook", lambda a: lista.append(a.exc_value))
    return lista


def malhas_de(lote):  # leitura propria do teste (nao a da ligacao)
    saida = {}
    for o in lote.objetos:
        pv, nv, pi, ni = (int(o[k]) for k in ("primeiro_vertice", "n_vertices", "primeiro_indice", "n_indices"))
        v = np.asarray(lote.vertices["pos"][pv:pv + nv], np.float32).copy()
        t = (np.asarray(lote.indices[pi:pi + ni], np.int64) - pv).reshape(-1, 3)
        saida[bytes(o["guid"]).rstrip(b"\0").decode("ascii")] = (v, t)
    return saida


class CenaFalsa(_CenaC7a):
    """obimcore falso: guarda a malha de cada lote; geometria() devolve como a cena real; registra chamada fora da tela."""

    def __init__(self):
        super().__init__()
        self.malhas, self.pedidos, self.fora_da_tela, self.trocar = {}, [], [], {}

    def _tela(self, nome):
        if threading.current_thread() is not threading.main_thread():
            self.fora_da_tela.append(nome)

    def adicionar_lote(self, lote):
        self._tela("adicionar_lote")
        self.malhas.update(malhas_de(lote))

    def atualizar(self, lote, remover):
        self._tela("atualizar")
        for g in remover:
            self.malhas.pop(g, None)
        if lote is not None:
            self.malhas.update(malhas_de(lote))
        return 1

    def geometria(self, guid, maximo):
        self._tela("geometria")
        self.pedidos.append(guid)
        return self.trocar[guid] if guid in self.trocar else self.malhas.get(guid)

    def limpar(self):
        self.malhas.clear()


@pytest.fixture
def janela7(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        v = w.viewport_3d
        v._adaptador.deslocamento = np.array(DESL)
        with w.projeto.sessao.ler() as a:
            vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
            niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
        assert set(vistas) == {"Planta Térreo", "Planta Cobertura"} and {"Térreo", "Cobertura"} <= set(niveis)
        yield SimpleNamespace(w=w, v=v, vistas=vistas, niveis=niveis)


def parede(t, p1, p2, *, base=0.0, altura=2.8, nivel="Térreo"):
    """Passo real (paredes.criar) e o Resumo dele pela janela, como a ferramenta WA faz."""
    from openbim_app import paredes as P
    pr = t.w.projeto
    geo = P.Geo(t.niveis[nivel], tuple(p1), tuple(p2), base, altura, 0.15, "eixo", None)
    g = P.criar(pr.sessao, pr.historico, geo, fabrica=("Parede 15 cm", "Bloco cerâmico"))
    t.w._parede_criada(g)
    return g


def mover(t, guids, dx):
    from openbim_app import paredes as P
    pr = t.w.projeto
    r = P.mover(pr.sessao, pr.historico, list(guids), [dx, 0.0, 0.0])
    t.w._aplicar_resumo(r)
    return r


def abrir(t, nome="Planta Térreo", nivel=None):
    vista = t.vistas[nome]
    i = t.w.abrir_planta(vista)
    lig = t.w.ligacao_planta(vista["gid"])
    assert lig is not None and lig.gid == vista["gid"] and lig.aberta()
    assert t.w.abas.indice_ativo() == i and t.w.ligacao_ativa() is lig
    assert lig.widget is t.w.abas.pilha.widget(i) and lig.widget.camada is lig.camada
    assert lig.aguardar(15.0) and lig.pronta()
    assert lig.camada.nivel == t.niveis[nivel or nome.removeprefix("Planta ")]
    return lig


def ligar_cena(t, monkeypatch):
    t.cena = CenaFalsa()
    monkeypatch.setattr(t.v, "_cena", t.cena)
    monkeypatch.setattr(t.v, "amostras_relogio_ms", lambda: ([], 0.0))  # relogio do obimcore falso (timer de FPS)


@pytest.fixture
def com_cena(janela7, monkeypatch):
    t = janela7
    ligar_cena(t, monkeypatch)
    t.A = parede(t, (0.0, 0.0), (4.0, 0.0))
    t.B = parede(t, (0.0, 3.0), (4.0, 3.0))
    assert t.w.aguardar_3d(15.0) and {t.A, t.B} <= set(t.v._caixas) and {t.A, t.B} <= set(t.cena.malhas)
    t.lig = abrir(t)
    return t


def desenhados(lig, tipo=None):
    return {c.guid for c in lig.widget.comandos_desenho() if c.guid and (tipo is None or c.tipo == tipo)}


def ponto(lig, g):
    x0, y0, x1, y1 = lig.camada.peca(g).caixa
    px, py = lig.widget.mundo_para_tela((x0 + x1) / 2, (y0 + y1) / 2)
    return QPoint(round(px), round(py))


def clicar(lig, pos, mods=Qt.KeyboardModifier.NoModifier):
    QTest.mouseClick(lig.widget, Qt.MouseButton.LeftButton, mods, pos)
    QApplication.processEvents()


def test_01_clique_na_planta_seleciona_no_3d_arvore_e_propriedades(com_cena, erros):
    t, lig = com_cena, com_cena.lig
    assert {t.A, t.B} <= set(lig.camada.guids()) and len(lig.camada.peca(t.A).aneis) == 1
    lig.widget.enquadrar()
    clicar(lig, ponto(lig, t.A))
    assert t.v.guids_selecionados() == (t.A,), "clique na planta e pedido ao 3D (dono da selecao)"
    assert t.w.painel_modelo._guids_selecionados == (t.A,) and t.w._ctrl_propriedades._guids == (t.A,)
    assert lig.widget.selecionados() == (t.A,)
    clicar(lig, ponto(lig, t.B), Qt.KeyboardModifier.ControlModifier)
    assert t.v.guids_selecionados() == (t.A, t.B) == lig.widget.selecionados()
    assert t.w._ctrl_propriedades._guids == (t.A, t.B)
    (ax0, ay0, ax1, ay1), (_, by0, _, by1) = lig.camada.peca(t.A).caixa, lig.camada.peca(t.B).caixa
    vazio = lig.widget.mundo_para_tela((ax0 + ax1) / 2, (ay1 + by0) / 2)  # entre as duas paredes
    clicar(lig, QPoint(round(vazio[0]), round(vazio[1])))
    assert t.v.guids_selecionados() == () == lig.widget.selecionados() and t.w._ctrl_propriedades._guids == ()
    assert erros == []


def test_02_selecionar_na_arvore_realca_na_planta(com_cena):
    t, lig = com_cena, com_cena.lig
    t.w.painel_modelo.selecao_pedida.emit((t.B,))
    QApplication.processEvents()
    assert t.v.guids_selecionados() == (t.B,) and lig.widget.selecionados() == (t.B,)
    assert desenhados(lig, "selecao") == {t.B}
    t.v.limpar_selecao()
    assert lig.widget.selecionados() == () and desenhados(lig, "selecao") == set()


def test_03_peca_sem_desenho_no_3d_nao_desalinha_a_selecao(com_cena):
    from openbim_app.planta2d import leve
    from test_f2_v2d_c2_oraculo import _caixa
    t, lig = com_cena, com_cena.lig
    t.v.definir_selecao((t.A,))
    x0, y0, x1, y1 = lig.camada.peca(t.B).caixa
    so_planta = "0" * 21 + "X"  # so na planta (fora de _caixas): o 3D recusa
    assert lig.aplicar(lig.calcular({so_planta: leve.Malha(*_caixa(x1 + 2, y0, -4.0, x1 + 3, y0 + 1, 0.0), lig.camada.nivel)}))
    assert so_planta in lig.camada.guids() and so_planta not in t.v._caixas
    lig.widget.enquadrar()
    clicar(lig, ponto(lig, so_planta))
    assert t.v.guids_selecionados() == (t.A,), "3D recusa guid sem desenho e fica como estava"
    assert lig.widget.selecionados() == t.v.guids_selecionados(), "planta nunca fica com selecao diferente do 3D"


def test_04_delete_com_a_planta_na_frente_some_nos_dois_e_ctrl_z_volta(com_cena, erros):
    t, lig, w = com_cena, com_cena.lig, com_cena.w
    t.v.definir_selecao((t.A,))
    lig.widget.setFocus()
    assert w.ligacao_ativa() is lig and not w.abas.aba_3d_ativa()
    w._atualizar_menu_editar()
    assert w.action_apagar.isEnabled()
    w.action_apagar.trigger()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert t.A not in desenhados(lig) and t.B in desenhados(lig, "corte"), "some da planta, a outra fica"
    assert t.A not in lig.camada.guids(), "sai da camada pelo remover do lote (nao so escondida)"
    assert t.A not in t.cena.malhas and t.A in t.v.escondidos() and t.v.guids_selecionados() == ()
    assert w.projeto.historico.rotulo_desfazer.startswith("Apagar")
    w.desfazer_global()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert w.projeto.historico.rotulo_desfazer == "Criar parede", "o Delete foi 1 passo"
    assert t.A in t.cena.malhas and t.A not in t.v.escondidos()
    assert t.A in desenhados(lig, "corte") and t.A not in lig.widget.escondidos(), "Ctrl+Z volta na planta"
    assert len(lig.camada.peca(t.A).aneis) == 1 and not lig.camada.peca(t.A).provisoria
    assert erros == []
