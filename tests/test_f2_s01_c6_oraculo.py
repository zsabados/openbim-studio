# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C6 (sonnet, sessão própria; o implementador não edita): menu Editar, Ctrl+Z global, Delete e F2.
Regras: spec F2-S01 §4.5 e §4.6, cartão F2-S01-C6 (+ criterio extra da revisao Opus do C4). Modelo: o sintético do C1.
Contrato fixado (MainWindow; testes só tocam estes nomes):
  w.menu_editar (QMenu) entre "Arquivo" e "Vista" na barra; `aboutToShow` chama w._atualizar_menu_editar() (os testes também a chamam).
  w.action_desfazer: texto "Desfazer" ou "Desfazer: <historico.rotulo_desfazer>"; atalho Ctrl+Z; ligada = historico.pode_desfazer.
  w.action_refazer: texto começa com "Refazer"; atalhos Ctrl+Y e Ctrl+Shift+Z; ligada = historico.pode_refazer.
  w.action_apagar: "Apagar", Delete; w.action_renomear: "Renomear", F2. Ligadas só com projeto, sem carga (w.abertura_em_curso()),
      sem somente_leitura, com autosave (pasta de recuperação; senão Ctrl+S gravaria o par) e seleção (Renomear: exatamente 1).
  w.apagar_selecao() / w.renomear_selecao(): os slots das ações; sozinhos já recusam (não fazem nada) nos casos desligados
      e com foco num QLineEdit (QApplication.focusWidget()). Seleção = w.viewport_3d.guids_selecionados().
  Renomear: QInputDialog.getText (classe, trocado por função) com o nome atual; NomeInvalido sai em pt-BR (QMessageBox ou barra).
  Apagar: motor C1 (edicao.apagar); barra de estado "Apagado: 1 parede e 2 portas." + w.barra_estado.botao_desfazer (QPushButton
      "Desfazer", visível enquanto a mensagem vale, clicar desfaz e esconde). Item não apagável: "Este item não pode ser apagado.".
  w.controle_visibilidade.menu(guids) tem as entradas "Apagar" e "Renomear" (Renomear só com 1 guid); acioná-las age sobre os guids.
  pastas_painel sem QShortcut local; SessaoPastas (ouvintes) é avisada quando o desfazer global muda as pastas.
Fora (avisar o líder): prints, atalho real por teclado (QShortcut offscreen não é confiável), choque com DespachanteAtalhos,
  _aplicar_resumo/C7a."""
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu

from openbim_app import autosave as A
from openbim_app.caminhos import ErroCaminho
from test_f1_s08_c6a2_oraculo_a import _aguardar, _responder_dialogo
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _janela_c6b, _texto_barra
from test_f2_s01_c1_oraculo import montar, nomes


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


class _Tela:
    def __init__(self, w, avisos):
        self.w, self.avisos = w, avisos
        with w.projeto.sessao.ler() as a:
            self.g = nomes(a)

    def nome(self, guid):
        with self.w.projeto.sessao.ler() as a:
            try:
                return a.by_guid(guid).Name
            except RuntimeError:
                return None

    def sel(self, *ns):  # a 3D falsa não tem caixas: semeia para definir_selecao aceitar
        v = self.w.viewport_3d
        v._caixas.update({self.g[n]: ((0, 0, 0), (1, 1, 1)) for n in ns})
        v.definir_selecao(tuple(self.g[n] for n in ns))
        assert v.guids_selecionados() == tuple(self.g[n] for n in ns)

    def estado(self):  # (Desfazer, Refazer, Apagar, Renomear) ligadas
        self.w._atualizar_menu_editar()
        w = self.w
        return tuple(x.isEnabled() for x in (w.action_desfazer, w.action_refazer, w.action_apagar, w.action_renomear))

    def barra(self):
        return _texto_barra(self.w, self.avisos)


@pytest.fixture
def tela(tmp_path, monkeypatch):
    casa = tmp_path / "obra" / "Casa.ifc"
    casa.parent.mkdir()
    montar(casa)
    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos):
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
        yield _Tela(w, avisos)


def _renomear_texto(monkeypatch, *respostas):
    chamadas = []

    def falso(*a, **kw):
        chamadas.append([x for x in (*a, *kw.values()) if isinstance(x, str)])
        return respostas[len(chamadas) - 1] if len(chamadas) <= len(respostas) else ("", False)

    monkeypatch.setattr(QInputDialog, "getText", falso)
    return chamadas


def test_01_menu_editar_entre_arquivo_e_vista_com_atalhos(tela):
    w = tela.w
    titulos = [a.text().replace("&", "") for a in w.menuBar().actions()]
    assert titulos.index("Arquivo") < titulos.index("Editar") < titulos.index("Vista"), titulos
    assert [a for a in w.menu_editar.actions() if a.text().startswith("Desfazer")] == [w.action_desfazer]
    for ac, teclas in ((w.action_desfazer, ["Ctrl+Z"]), (w.action_refazer, ["Ctrl+Y", "Ctrl+Shift+Z"]),
                       (w.action_apagar, ["Delete"]), (w.action_renomear, ["F2"])):
        assert {k.toString() for k in ac.shortcuts()} == {QKeySequence(t).toString() for t in teclas}, ac.text()
        assert ac in w.menu_editar.actions()
    assert w.action_apagar.text().replace("&", "") == "Apagar" and w.action_renomear.text().replace("&", "") == "Renomear"


def test_02_itens_ligados_pelo_estado(tela, monkeypatch):
    w = tela.w
    assert tela.estado() == (False, False, False, False) and w.action_desfazer.text() == "Desfazer"
    tela.sel("B")
    assert tela.estado() == (False, False, True, True)
    tela.sel("B", "C")
    assert tela.estado() == (False, False, True, False), "Renomear só com 1"
    with monkeypatch.context() as mc:  # carga em curso: tudo desligado
        mc.setattr(w, "abertura_em_curso", lambda: True)
        assert tela.estado() == (False, False, False, False)
    tela.sel("B")
    w.projeto.somente_leitura = True  # só leitura: Apagar e Renomear desligados
    assert tela.estado()[2:] == (False, False)
    w.apagar_selecao(), w.renomear_selecao()
    assert tela.nome(tela.g["B"]) == "B"


def test_03_delete_apaga_ctrl_z_volta_ctrl_y_refaz_com_rotulo(tela):
    w, g = tela.w, tela.g
    tela.sel("A")
    w.action_apagar.trigger()
    assert tela.nome(g["A"]) is None and tela.nome(g["Porta1"]) is None and tela.nome(g["Porta2"]) is None
    ligadas = tela.estado()
    assert ligadas[0] and not ligadas[1] and w.action_desfazer.text().startswith("Desfazer")
    w.action_desfazer.trigger()
    assert tela.nome(g["A"]) == "A" and tela.nome(g["Porta2"]) == "Porta2" and tela.estado()[:2] == (False, True)
    w.action_refazer.trigger()
    assert tela.nome(g["A"]) is None and tela.estado()[:2] == (True, False)
    # rótulo do passo aparece no menu (rotulo vem da transação; o motor C1 não tem como o teste forçar)
    w.action_desfazer.trigger()
    with w.projeto.sessao.escrever() as esc, w.projeto.historico.transacao(esc, rotulo="Ajuste X") as t:
        t.ifc.by_guid(g["B"]).Name = "B2"
    tela.estado()
    assert w.action_desfazer.text() == "Desfazer: Ajuste X"


def test_04_ctrl_z_nao_desfaz_ocultar_nem_corte(tela):
    w, g = tela.w, tela.g
    tela.sel("B")
    w.action_apagar.trigger()  # passo desfazível de baixo
    with w.projeto.sessao.escrever() as esc, w.projeto.historico.transacao(esc, desfazivel=False) as t:
        t.lado.criar("visibilidade", "elem_" + g["C"], {"guid": g["C"], "oculto": True})  # o que Ocultar grava
    assert tela.estado()[0], "o Apagar segue no topo"
    w.action_desfazer.trigger()
    assert tela.nome(g["B"]) == "B"
    with w.projeto.sessao.ler():
        assert w.projeto.lateral.obter("visibilidade", "elem_" + g["C"]) is not None, "ocultar não foi desfeito"
    assert tela.estado()[0] is False, "só ocultar sobrou: nada a desfazer"


def test_05_f2_renomeia_e_nome_invalido_em_pt_br(tela, monkeypatch):
    w, g = tela.w, tela.g
    tela.sel("B")
    chamadas = _renomear_texto(monkeypatch, ("  Nova  ", True))
    w.action_renomear.trigger()
    assert len(chamadas) == 1 and "B" in chamadas[0], "a caixa mostra o nome atual"
    assert tela.nome(g["B"]) == "Nova" and tela.estado()[0]
    w.action_desfazer.trigger()
    assert tela.nome(g["B"]) == "B"
    _renomear_texto(monkeypatch, ("", True))
    with _responder_dialogo(lambda _b, btns: btns[0] if btns else None) as vistos:
        w.renomear_selecao()
        QApplication.processEvents()
    texto = " ".join(f"{v['titulo']} {v['texto']} {v['detalhe']}" for v in vistos) + " " + tela.barra()
    assert "255" in texto and "caracteres" in texto and tela.nome(g["B"]) == "B", texto
    tela.sel("B", "C")  # 2 itens: F2 não faz nada
    chamadas = _renomear_texto(monkeypatch, ("X", True))
    w.renomear_selecao()
    assert chamadas == []


def test_06_barra_apagado_com_botao_desfazer(tela):
    w, g = tela.w, tela.g
    tela.sel("A")
    w.apagar_selecao()
    assert "Apagado: 1 parede e 2 portas." in tela.barra()
    b = w.barra_estado.botao_desfazer
    assert b.text() == "Desfazer" and b.isVisibleTo(w)
    b.click()
    assert tela.nome(g["A"]) == "A" and not b.isVisibleTo(w)
    tela.sel("Sala")  # IfcSpace não se apaga (spec §4.5)
    w.apagar_selecao()
    assert "Este item não pode ser apagado." in tela.barra() and tela.nome(g["Sala"]) == "Sala" and not tela.estado()[0]


def test_07_foco_na_busca_nao_apaga_nem_renomeia(tela, monkeypatch):
    w = tela.w
    tela.sel("B")
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: w.painel_modelo.campo_busca))
    chamadas = _renomear_texto(monkeypatch, ("Y", True))
    w.apagar_selecao(), w.renomear_selecao()
    assert tela.nome(tela.g["B"]) == "B" and chamadas == [] and not tela.estado()[0]


def _capturar_menu(monkeypatch):
    achados = []
    monkeypatch.setattr(QMenu, "popup", lambda self, *a, **k: achados.append(self))
    return achados


def test_08_menu_de_contexto_arvore_e_3d_com_apagar_e_renomear(tela, monkeypatch):
    w, g = tela.w, tela.g
    tela.sel("B")
    achados = _capturar_menu(monkeypatch)
    w._pedir_menu_arvore((g["B"],), QPoint(5, 5))
    w._pedir_menu_contexto((g["B"],), QPoint(5, 5))
    assert len(achados) == 2
    for m in achados:
        tx = {a.text().replace("&", ""): a for a in m.actions()}
        assert "Apagar" in tx and "Renomear" in tx, list(tx)
    m = w.controle_visibilidade.menu((g["B"], g["C"]))
    tx = {a.text().replace("&", ""): a for a in m.actions()}
    assert tx["Apagar"].isEnabled() and not tx["Renomear"].isEnabled(), "Renomear só com 1"
    tela.sel("B")
    m = w.controle_visibilidade.menu((g["B"],))
    next(a for a in m.actions() if a.text().replace("&", "") == "Apagar").trigger()
    assert tela.nome(g["B"]) is None


def test_09_ctrl_z_das_pastas_e_o_global(tela):
    w = tela.w
    pp = w.painel_modelo.painel_pastas
    assert pp.findChildren(QShortcut) == [] and not hasattr(pp, "_atalho_desfazer") and not hasattr(pp, "_atalho_refazer")
    sp, avisos = w.painel_modelo.sessao_pastas, []
    sp.ouvintes.append(lambda: avisos.append(1))
    sp.criar("Pasta nova")
    assert len(sp.pastas()) == 1 and tela.estado()[0]
    avisos.clear()
    w.action_desfazer.trigger()
    assert sp.pastas() == [] and avisos, "o desfazer global avisa as pastas (pelo Resumo)"
    w.action_refazer.trigger()
    assert len(sp.pastas()) == 1


def test_10_sem_pasta_de_recuperacao_edicao_do_modelo_desligada(tmp_path, monkeypatch):
    def sem_pasta():
        raise ErroCaminho("pasta indisponivel")

    monkeypatch.setattr(A, "_pasta_base_padrao", sem_pasta)
    casa = tmp_path / "obra" / "Casa.ifc"
    casa.parent.mkdir()
    montar(casa)
    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos):
        _abrir_e_esperar(w, casa)
        t = _Tela(w, avisos)
        assert w.projeto.autosave is None
        t.sel("B")
        assert t.estado()[2:] == (False, False)
        chamadas = _renomear_texto(monkeypatch, ("Y", True))
        w.apagar_selecao(), w.renomear_selecao()
        assert t.nome(t.g["B"]) == "B" and chamadas == [] and "*" not in w.windowTitle()
