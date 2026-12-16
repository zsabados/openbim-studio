# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo C (emenda) do F2-V2D-A-C1: abas de vista e menu Vista > Plantas.

Casos que falham no código da revisão reprovada e fixam a emenda descrita no fim de
docs/state/reports/F2-V2D/C1-api-oraculo.md:

  C1  fechar aba de planta inativa não muda a aba ativa; fechar a ativa escolhe uma vizinha
      (ou a 3D só quando não sobra planta).
  C2  `_atualizar_menu_plantas` não bloqueia a GUI com escrita em voo: mantém as ações
      antigas, não chama `clear()` antes de ler e volta em menos de 1 s.
  C3  depois de `_fechar_projeto_atual` o menu Plantas fica vazio sem `aboutToShow`.
  C4  exceção ao montar o menu não aborta a abertura do projeto.
  C5  vista PLANTA com `nome=None` usa o gid como reserva na aba e no menu.
  C7  Ctrl+Tab cicla para frente e Ctrl+Shift+Tab volta.

Mutantes que estes casos matam: ativar sempre `min(indice, count-1)` ao fechar; limpar o
menu antes de ler; `ler(espera=None)`; atualizar o menu antes de `self.projeto = None`;
deixar a exceção do menu cair no `try` da abertura; usar o nome cru (`None`); ignorar
`Key_Backtab` com Ctrl.
"""
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar

CTRL = Qt.KeyboardModifier.ControlModifier
CTRL_SHIFT = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


@pytest.fixture
def janela(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        with w.projeto.sessao.ler() as arq:
            vistas = [v for v in V.listar_vistas(arq) if v["tipo"] == "PLANTA"]
        assert [v["nome"] for v in vistas] == ["Planta Térreo", "Planta Cobertura"]
        w.show()
        QApplication.processEvents()
        yield w, vistas


def _projeto_com_vista_sem_nome(tmp_path):
    obra = tmp_path / "obra_sem_nome"
    obra.mkdir()
    ifc = NP.construir(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), "Casa", "pt_BR")
    gid = V.criar_vista(ifc, "Planta Provisoria", "PLANTA")
    ifc.by_guid(gid).Name = None
    casa = obra / "Casa.ifc"
    ifc.write(str(casa))
    return casa, gid


@pytest.fixture
def janela_sem_nome(tmp_path, monkeypatch):
    casa, gid = _projeto_com_vista_sem_nome(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        # A abertura também monta o menu; o nome None é o caso sob teste, não a abertura.
        with monkeypatch.context() as mp:
            mp.setattr(V, "listar_vistas", lambda _arq: [])
            _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        try:
            yield w, gid
        finally:
            # O fechamento da janela também atualiza o menu; isola esse caminho do caso.
            monkeypatch.setattr(V, "listar_vistas", lambda _arq: [])


def _titulos(a):
    return [a.titulo_aba(i) for i in range(a.barra.count())]


def _consistente(a):
    return a.pilha.currentIndex() == a.barra.currentIndex() == a.indice_ativo()


def _teclar(alvo, tecla, modificadores):
    QTest.keyClick(alvo, tecla, modificadores)
    QApplication.processEvents()


def test_01_fechar_aba_inativa_nao_muda_ativa(janela):
    w, vistas = janela
    a = w.abas

    # 3D na frente: o × de uma planta inativa não pode pular para ela.
    a.fechar_plantas()
    assert w.abrir_planta(vistas[0]) == 1
    assert w.abrir_planta(vistas[1]) == 2
    a._ativar(0)
    assert w.fechar_aba(1) is True
    assert a.indice_ativo() == 0 and a.aba_3d_ativa()
    assert a.pilha.currentWidget() is w.viewport_3d
    assert _titulos(a) == ["3D", "Planta: Planta Cobertura"] and _consistente(a)

    # Planta B ativa: fechar a planta A inativa mantém B ativa.
    a.fechar_plantas()
    assert w.abrir_planta(vistas[0]) == 1 and w.abrir_planta(vistas[1]) == 2
    a._ativar(2)
    assert a.titulo_aba(2) == "Planta: Planta Cobertura"
    assert w.fechar_aba(1) is True
    assert a.indice_ativo() == 1 and a.titulo_aba(1) == "Planta: Planta Cobertura"
    assert _consistente(a)

    # Planta A ativa: fechar a planta B inativa mantém A ativa.
    a.fechar_plantas()
    assert w.abrir_planta(vistas[0]) == 1 and w.abrir_planta(vistas[1]) == 2
    a._ativar(1)
    assert w.fechar_aba(2) is True
    assert a.indice_ativo() == 1 and a.titulo_aba(1) == "Planta: Planta Térreo"
    assert _consistente(a)

    # Fechar a ativa com planta restante ativa uma vizinha, nunca a 3D.
    a.fechar_plantas()
    assert w.abrir_planta(vistas[0]) == 1 and w.abrir_planta(vistas[1]) == 2
    a._ativar(1)
    assert w.fechar_aba(1) is True
    assert a.indice_ativo() == 1 and a.titulo_aba(1) == "Planta: Planta Cobertura"
    assert _consistente(a)

    # Fechar a ativa do meio: vizinha à esquerda ou à direita, nunca a 3D.
    a.fechar_plantas()
    extra = {"gid": "extra-c1", "nome": "Planta Extra"}
    for vista in (vistas[0], vistas[1], extra):
        w.abrir_planta(vista)
    a._ativar(2)
    assert w.fechar_aba(2) is True
    assert a.indice_ativo() in (1, 2) and a.indice_ativo() != 0
    assert a.titulo_aba(a.indice_ativo()) in ("Planta: Planta Térreo", "Planta: Planta Extra")
    assert _consistente(a)

    # Fechar a ativa que é a última: sobra só a vizinha anterior.
    a._ativar(a.barra.count() - 1)
    assert w.fechar_aba(a.indice_ativo()) is True
    assert a.indice_ativo() == 1 and a.titulo_aba(1) == "Planta: Planta Térreo"
    assert _consistente(a)

    # A 3D continua fixa.
    antes = (a.barra.count(), a.pilha.count(), a.indice_ativo())
    assert w.fechar_aba(0) is False
    assert (a.barra.count(), a.pilha.count(), a.indice_ativo()) == antes


def test_02_menu_nao_bloqueia_com_escrita_em_voo(janela):
    w, vistas = janela
    pr = w.projeto
    if pr.autosave is not None:
        pr.autosave.parar()
    w.menu_plantas.aboutToShow.emit()
    antes = [x.text() for x in w.menu_plantas.actions() if not x.isSeparator()]
    assert antes == [v["nome"] for v in vistas]

    limpezas = []
    clear_original = w.menu_plantas.clear

    def clear_espiao():
        limpezas.append(time.monotonic())
        clear_original()

    w.menu_plantas.clear = clear_espiao

    pronto, soltar = threading.Event(), threading.Event()

    def escritor():
        with pr.sessao.escrever():
            pronto.set()
            soltar.wait(3.0)

    t = threading.Thread(target=escritor, daemon=True)
    t.start()
    assert pronto.wait(5.0), "a thread escritora não pegou a trava de escrita"
    erro = None
    inicio = time.monotonic()
    try:
        w._atualizar_menu_plantas()
    except Exception as exc:  # o menu não pode propagar ModeloOcupado para a GUI
        erro = exc
    finally:
        decorrido = time.monotonic() - inicio
        soltar.set()
        t.join(5.0)

    assert not t.is_alive()
    assert erro is None, f"_atualizar_menu_plantas levantou {type(erro).__name__}: {erro}"
    assert decorrido < 1.0, f"menu bloqueou a GUI por {decorrido:.2f}s durante escrita"
    assert limpezas == [], "menu foi limpo antes de conseguir ler a sessão"
    depois = [x.text() for x in w.menu_plantas.actions() if not x.isSeparator()]
    assert depois == antes, "menu perdeu as entradas antigas quando a sessão estava ocupada"


def test_03_fechar_projeto_esvazia_menu_sem_about_to_show(janela):
    w, vistas = janela
    w.menu_plantas.aboutToShow.emit()
    assert [x.text() for x in w.menu_plantas.actions() if not x.isSeparator()] == [v["nome"] for v in vistas]
    w._fechar_projeto_atual()
    assert w.projeto is None
    acoes = [x.text() for x in w.menu_plantas.actions() if not x.isSeparator()]
    assert acoes == [], f"menu ficou com ações do projeto fechado: {acoes}"
    assert w.abas.barra.count() == 1 and w.abas.aba_3d_ativa()


def test_04_excecao_no_menu_nao_aborta_abertura(janela, tmp_path, monkeypatch):
    w, _ = janela
    obra2 = tmp_path / "obra2"
    obra2.mkdir()
    casa2 = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra2 / "Casa2.ifc", "pt_BR")

    def listar_quebrado(_arq):
        raise RuntimeError("falha proposital ao montar o menu")

    with monkeypatch.context() as mp:
        mp.setattr(V, "listar_vistas", listar_quebrado)
        w.abrir_projeto_ui(str(casa2))
        assert _aguardar(lambda: not w.abertura_em_curso(), 10.0), "abertura não terminou"

    assert w.projeto is not None, "exceção no menu abortou um projeto já aberto"
    assert Path(w.projeto.caminho).resolve() == casa2.resolve()


def test_05_aba_planta_sem_nome_usa_gid(janela_sem_nome):
    w, gid = janela_sem_nome
    assert isinstance(gid, str) and gid
    assert w.abrir_planta({"gid": gid, "nome": None}) == 1
    titulo = w.abas.titulo_aba(1)
    assert titulo == f"Planta: {gid}", f"aba sem nome de reserva: {titulo!r}"
    assert "None" not in titulo


def test_05b_menu_planta_sem_nome_usa_gid(janela_sem_nome):
    w, gid = janela_sem_nome
    with w.projeto.sessao.ler() as arq:
        vistas = [v for v in V.listar_vistas(arq) if v.get("tipo") == "PLANTA"]
    esperados = [v["nome"] if v["nome"] else v["gid"] for v in vistas]
    assert gid in esperados
    try:
        w.menu_plantas.aboutToShow.emit()
    except Exception as exc:
        pytest.fail(f"menu com nome None levantou {type(exc).__name__}: {exc}")
    acoes = [x for x in w.menu_plantas.actions() if not x.isSeparator()]
    textos = [x.text() for x in acoes]
    assert textos == esperados, f"menu sem nome de reserva: {textos}"
    assert all(x.isEnabled() for x in acoes)
    acao = next(x for x in acoes if x.text() == gid)
    acao.trigger()
    indice = w.abas.indice_da_vista(gid)
    assert indice is not None
    assert w.abas.titulo_aba(indice) == f"Planta: {gid}"


def test_07_ctrl_tab_e_ctrl_shift_tab_ciclam(janela):
    w, vistas = janela
    a = w.abas
    assert w.abrir_planta(vistas[0]) == 1
    assert w.abrir_planta(vistas[1]) == 2
    a._ativar(0)

    _teclar(w.viewport_3d, Qt.Key.Key_Tab, CTRL)
    assert a.indice_ativo() == 1
    _teclar(a.pilha.currentWidget(), Qt.Key.Key_Tab, CTRL)
    assert a.indice_ativo() == 2
    _teclar(a.pilha.currentWidget(), Qt.Key.Key_Tab, CTRL)
    assert a.indice_ativo() == 0 and a.aba_3d_ativa()

    _teclar(w.viewport_3d, Qt.Key.Key_Backtab, CTRL_SHIFT)
    assert a.indice_ativo() == 2, "Ctrl+Shift+Tab não voltou para a aba anterior"
    _teclar(a.pilha.currentWidget(), Qt.Key.Key_Backtab, CTRL_SHIFT)
    assert a.indice_ativo() == 1
    _teclar(a.pilha.currentWidget(), Qt.Key.Key_Backtab, CTRL_SHIFT)
    assert a.indice_ativo() == 0 and a.aba_3d_ativa()
    assert _consistente(a)
