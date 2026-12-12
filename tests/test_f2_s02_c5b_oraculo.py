# SPDX-License-Identifier: AGPL-3.0-or-later
# Ajuste 2026-12-12 (lider, revisao do C5c): test_02/04/05 supunham que o provisorio anterior fica apos Ctrl+N,
# contra a spec §4.4 (Ctrl+N e saida: sem alteracao ou "Nao salvar" descarta, so depois que o novo abriu).
# Mudou so a contagem de pastas e o primeiro.is_file(); nenhum outro caso afrouxado.
"""Oraculo F2-S02-C5b (sonnet; so o autor edita): tela do Novo projeto. Spec F2-S02 §4.6, criterios 1 a 5.
Contrato (nomes exatos):
  MainWindow.action_new: QAction "Novo projeto…", atalho QKeySequence.StandardKey.New (Ctrl+N), 1o item de Arquivo.
  MainWindow._regiao_sistema() -> str | None: pais do sistema ("BR"), injetavel (atribuir no teste).
  MainWindow._modelos_novo_projeto() -> list[Modelo]: padrao novo_projeto.listar_modelos(), injetavel.
  dialogos_projeto.DialogoNovoProjeto(modelos, regiao, idioma, parent=None) (QDialog):
    .lista (QListWidget, uma linha por modelo, texto = novo_projeto.texto(m.name, idioma)),
    .botao_criar ("Criar") e .botao_cancelar ("Cancelar") (QPushButton),
    .modelo_escolhido() -> Modelo da linha marcada (marcado de saida: region == regiao, senao region None).
  Fluxo de action_new.trigger(): 1) saida do projeto aberto (confirmar_alteracoes_nao_salvas, so se alterado);
    2) modelos = _modelos_novo_projeto(); com 2+ abre DialogoNovoProjeto(...).exec() (Accepted = Criar), com 1 pula;
    3) criar_sem_nome(modelo, "pt_BR", self.tr("Sem nome")) e abrir_projeto_ui(caminho, ja_confirmado=True);
    4) erro ao gravar: mensagem (last_error, barra ou caixa) e nada abre. Titulo "Sem nome" (+ "*" se alterado), sem caminho.
Os testes trocam o exec do dialogo por funcao; so escrevem em tmp_path; nada de ~/.local/share."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QDialog, QPushButton

from openbim_app import caminhos, dialogos_projeto as DP, novo_projeto as NP, preferencias
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _janela_isolada, _responder_dialogo


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_PROJETOS", str(tmp_path / "projetos"))


def _modelos():
    return NP.listar_modelos()


def _dialogo_aceita(monkeypatch, escolhidos: list):
    def _exec(self):
        escolhidos.append(self.modelo_escolhido())
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(DP.DialogoNovoProjeto, "exec", _exec)


def _dialogo_cancela(monkeypatch, chamadas: list):
    def _exec(self):
        chamadas.append(1)
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(DP.DialogoNovoProjeto, "exec", _exec)


def _pastas():
    raiz = caminhos.pasta_sem_nome()
    return sorted(raiz.iterdir()) if raiz.exists() else []


def _novo_e_esperar(w, antes=0):
    w.action_new.trigger()
    assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso() and len(_pastas()) == antes + 1, 15.0)


def _linhas(modelo, idx=QModelIndex(), nivel=0):
    saida = []
    for r in range(modelo.rowCount(idx)):
        i = modelo.index(r, 0, idx)
        saida.append((nivel, str(modelo.data(i, Qt.ItemDataRole.DisplayRole))))
        if modelo.canFetchMore(i):
            modelo.fetchMore(i)
        saida += _linhas(modelo, i, nivel + 1)
    return saida


def _espiar_descarte(monkeypatch, w):
    """Registra (caminho descartado, caminho do projeto aberto naquele momento)."""
    feitos: list = []
    original = NP.descartar_sem_nome

    def espia(caminho, *a, **k):
        feitos.append((Path(caminho), Path(w.projeto.caminho) if w.projeto is not None else None))
        return original(caminho, *a, **k)
    monkeypatch.setattr(NP, "descartar_sem_nome", espia)
    return feitos


def _trocou(w, anterior):
    return w.projeto is not None and Path(w.projeto.caminho) != anterior and not w.abertura_em_curso()


def _pergunta_saida(escolha):
    """Responde a pergunta de saida com o botao `escolha` e conta quantas vezes ela abriu."""
    return _responder_dialogo(lambda _b, btns: _botao_contendo(btns, *escolha))


def test_01_ctrl_n_abre_projeto_sem_nome_vazio(tmp_path, monkeypatch):
    escolhidos: list = []
    _dialogo_aceita(monkeypatch, escolhidos)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w._regiao_sistema = lambda: "BR"
        menu = next(a.menu() for a in w.menuBar().actions() if a.text().replace("&", "") == "Arquivo")
        primeiro = [a for a in menu.actions() if not a.isSeparator()][0]
        assert primeiro is w.action_new and w.action_new.text() == "Novo projeto…"
        assert w.action_new.shortcut() == QKeySequence(QKeySequence.StandardKey.New)
        recentes_antes = list(preferencias.carregar_preferencias().recentes)
        with _responder_dialogo(lambda _b, btns: btns[0]) as vistos:
            _novo_e_esperar(w)
        assert vistos == [] and [m.region for m in escolhidos] == ["BR"]
        pasta = _pastas()[0]
        ifc = Path(w.projeto.caminho)
        assert ifc.parent == pasta and ifc.is_file() and ifc.with_suffix(".obim").is_file() and NP.e_sem_nome(ifc)
        titulo = w.windowTitle()
        assert titulo.startswith("Sem nome") and "*" not in titulo and str(tmp_path) not in titulo and ".ifc" not in titulo
        assert _aguardar(lambda: not w.painel_modelo.esta_vazio(), 10.0)
        linhas = _linhas(w.painel_modelo.modelo_arvore())
        pos = [next(i for i, (n, t) in enumerate(linhas) if n == nv and t.startswith(nome)) for nv, nome in enumerate(("Sem nome", "Terreno", "Edifica"))]
        assert pos == sorted(pos)
        assert {t.split(" (")[0] for n, t in linhas if n == 3} == {"Térreo", "Cobertura"}
        assert w.barra_estado._btn_sem_desenho.isHidden() and not getattr(w, "last_error", None)
        assert preferencias.carregar_preferencias().recentes == recentes_antes


def test_02_saida_do_projeto_alterado_cancelar_descartar_salvar(tmp_path, monkeypatch):
    chamadas: list = []
    _dialogo_aceita(monkeypatch, [])
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w._regiao_sistema = lambda: "BR"
        _novo_e_esperar(w)
        anterior = Path(w.projeto.caminho)
        w._projeto_modificado = lambda pr=None: True
        salvos: list = []
        w.salvar_projeto = lambda *a, **k: salvos.append(len(_pastas())) or True
        _dialogo_cancela(monkeypatch, chamadas)
        with _pergunta_saida(("cancelar", "cancel")) as vistos:
            w.action_new.trigger()
            _app().processEvents()
        assert len(vistos) == 1 and chamadas == [] and salvos == [] and len(_pastas()) == 1
        assert Path(w.projeto.caminho) == anterior
        _dialogo_aceita(monkeypatch, [])
        descartes = _espiar_descarte(monkeypatch, w)
        with _pergunta_saida(("descartar", "não salvar", "nao salvar")) as vistos:
            w.action_new.trigger()
            assert _aguardar(lambda: _trocou(w, anterior) and len(_pastas()) == 1, 15.0)
        assert len(vistos) == 1 and salvos == [] and not anterior.parent.exists()
        segundo = Path(w.projeto.caminho)
        assert descartes == [(anterior, segundo)]  # "Nao salvar": descarta so depois que o novo abriu
        w._projeto_modificado = lambda pr=None: True
        with _pergunta_saida(("salvar",)) as vistos:
            w.action_new.trigger()
            assert _aguardar(lambda: _trocou(w, segundo), 15.0)
        assert len(vistos) == 1 and salvos == [1]  # gravou o anterior antes de criar o novo


def test_03_cancelar_escolha_do_modelo_nao_cria_nada(tmp_path, monkeypatch):
    chamadas: list = []
    _dialogo_cancela(monkeypatch, chamadas)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.action_new.trigger()
        _app().processEvents()
        assert chamadas == [1] and w.projeto is None and _pastas() == []
        assert not w.abertura_em_curso()


def test_04_modelo_marcado_pelo_pais_e_um_modelo_so(tmp_path, monkeypatch):
    modelos = _modelos()
    assert len(modelos) >= 2
    for regiao, esperado in (("BR", "BR"), ("US", None), (None, None)):
        d = DP.DialogoNovoProjeto(modelos, regiao, "pt_BR")
        assert d.lista.count() == len(modelos)
        assert (d.botao_criar.text(), d.botao_cancelar.text()) == ("Criar", "Cancelar")
        assert d.modelo_escolhido().region == esperado
    escolhidos: list = []
    _dialogo_aceita(monkeypatch, escolhidos)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w._regiao_sistema = lambda: "US"
        _novo_e_esperar(w)
        assert [m.region for m in escolhidos] == [None]
        w._modelos_novo_projeto = lambda: [m for m in modelos if m.region == "BR"]
        anterior = Path(w.projeto.caminho)
        w.action_new.trigger()  # com 1 modelo so, o dialogo nao abre
        assert _aguardar(lambda: _trocou(w, anterior) and len(_pastas()) == 1, 15.0)
        assert len(escolhidos) == 1


def test_05_ctrl_n_duas_vezes_gera_pastas_diferentes(tmp_path, monkeypatch):
    _dialogo_aceita(monkeypatch, [])
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w._regiao_sistema = lambda: "BR"
        _novo_e_esperar(w)
        primeiro = Path(w.projeto.caminho)
        with _responder_dialogo(lambda _b, btns: btns[0]) as vistos:
            w.action_new.trigger()
            assert _aguardar(lambda: _trocou(w, primeiro) and len(_pastas()) == 1, 15.0)
        segundo = Path(w.projeto.caminho)
        assert vistos == [] and segundo.parent != primeiro.parent and segundo.is_file()
        assert not primeiro.parent.exists() and _pastas() == [segundo.parent]  # sem alteracao: o anterior some (spec §4.4)


def test_06_erro_ao_gravar_mostra_mensagem_e_nao_abre(tmp_path, monkeypatch):
    _dialogo_aceita(monkeypatch, [])
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        w._regiao_sistema = lambda: "BR"
        caminhos.pasta_sem_nome().parent.mkdir(parents=True, exist_ok=True)
        caminhos.pasta_sem_nome().write_text("arquivo no lugar da pasta")  # mkdir falha de verdade
        abertos: list = []
        monkeypatch.setattr(w, "abrir_projeto_ui", lambda *a, **k: abertos.append(a))
        with _responder_dialogo(lambda _b, btns: btns[0]) as vistos:
            w.action_new.trigger()
            _app().processEvents()
        assert abertos == [] and w.projeto is None
        assert vistos or getattr(w, "last_error", None) or w.statusBar().currentMessage().strip()
