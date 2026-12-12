# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S02-C5c (sonnet; so o autor edita): primeiro Salvar e saidas do projeto sem nome.
Spec F2-S02 §4.3, §4.4, §4.7; criterios 1 a 7 (8 = prints, fora).
Contrato (nomes exatos, mesmo padrao do oraculo F2-S01-C4):
  Dialogo de arquivo: QFileDialog.getSaveFileName trocado por funcao. Num projeto sem nome, Ctrl+S (action_save),
    Ctrl+Shift+S (action_save_as) e o "Salvar" da pergunta de saida chamam-no 1 vez por tentativa, com a pasta
    pasta_projetos() e o nome "Projeto novo" num so argumento string (pasta_projetos()/Projeto novo) e QFileDialog.Option.DontConfirmOverwrite
    nas opcoes (qualquer argumento posicional ou nomeado). A conferencia "sem nome" vem antes do "Nenhuma alteracao".
  Aviso de nome ocupado (ProjetoJaExiste): MainWindow._registrar_erro_abertura(texto com "Já existe um projeto"),
    ou seja `w.last_error` (com show_error_dialogs False, sem QMessageBox); em seguida o dialogo de arquivo abre de novo.
    Dialogo cancelado ("", ""): desiste, nada gravado, projeto continua sem nome e funcionando.
  Certo: trava antiga solta, depois novo_projeto.descartar_sem_nome(caminho antigo); titulo "Casa", sem "*";
    "Casa" nos recentes (preferencias.carregar_preferencias().recentes); proximo Ctrl+S = "Nenhuma alteração".
  Ctrl+N num sem nome tambem e saida (spec §4.4): o provisorio anterior some depois que o novo abriu; nada acumula.
  Destino do 1o Salvar dentro da pasta provisoria (o proprio .ifc ou outro): mesma recusa do nome ocupado, nada gravado.
  Saidas (closeEvent, abrir_projeto_ui): a pasta provisoria e a de recuperacao so somem no _encerrar_projeto normal.
    Alterado: confirmar_alteracoes_nao_salvas (botao "Descartar" = nao salvar); sem alteracao: nenhuma pergunta e some;
    "Salvar" + dialogo de arquivo cancelado: saida cancelada, nada some. Abrir outro que falha: volta ao sem nome,
    cria nada, copia fica, fechar pergunta de novo. Aberto so para leitura (trava presa) e erro: nunca apaga.
Os testes so escrevem em tmp_path (OBIM_PASTA_LOCAL/CONFIG/RECUPERACAO/PROJETOS); nada de ~/.local/share."""
from __future__ import annotations

from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtWidgets import QFileDialog

from openbim_app import caminhos, novo_projeto as NP, preferencias
from openbim_app.trava import TravaProjeto
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _janela_isolada, _responder_dialogo
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s01_c3a_oraculo import PA, _casa, _renomear


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_PROJETOS", str(tmp_path / "projetos"))
    (tmp_path / "projetos").mkdir()


def _seletor(monkeypatch, *respostas):
    """getSaveFileName falso: devolve as respostas em ordem, depois cancela. Guarda os argumentos."""
    chamadas = []

    def falso(*a, **kw):
        chamadas.append((a, kw))
        return respostas[len(chamadas) - 1] if len(chamadas) <= len(respostas) else ("", "")

    monkeypatch.setattr(QFileDialog, "getSaveFileName", falso)
    return chamadas


def _args(chamada):
    a, kw = chamada
    return [*a, *kw.values()]


def _sem_nome_aberto(w, monkeypatch):
    w._modelos_novo_projeto = lambda: [m for m in NP.listar_modelos() if m.region == "BR"]  # 1 modelo: sem dialogo
    w.show_error_dialogs = False
    w.action_new.trigger()
    assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), 15.0)
    ifc = Path(w.projeto.caminho)
    assert NP.e_sem_nome(ifc)
    return ifc, NP._recuperacao_de(ifc)


def _editar(w):
    guid = ifcopenshell.open(str(w.projeto.caminho)).by_type("IfcBuildingStorey")[0].GlobalId
    _renomear(w.projeto, guid, "Editado")
    assert _aguardar(lambda: w.windowTitle().startswith("*"), 5.0)


def _restos():
    raiz = caminhos.pasta_sem_nome()
    return sorted(raiz.iterdir()) if raiz.exists() else []


def _sumiu(ifc, rec):
    return not ifc.parent.exists() and not rec.exists() and _restos() == []


def _barra(w):
    avisos: list = []
    w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
    return avisos


def _fechar_respondendo(w, *trechos):
    with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, *trechos)) as vistos:
        w.close()
        _app().processEvents()
    return vistos


@pytest.mark.parametrize("acao", ["action_save", "action_save_as"])
def test_01_primeiro_salvar_sem_edicao_vai_ao_dialogo_e_limpa_o_provisorio(tmp_path, monkeypatch, acao):
    destino = tmp_path / "projetos" / "Casa.ifc"
    seletor = _seletor(monkeypatch, (str(destino), ""), ("", ""))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _sem_nome_aberto(w, monkeypatch)
        avisos = _barra(w)
        assert rec.exists()
        with _responder_dialogo(lambda _b, btns: btns[0]) as vistos:
            getattr(w, acao).trigger()
            assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == destino.resolve(), 10.0)
        assert vistos == [] and len(seletor) == 1
        valores = _args(seletor[0])
        assert any(isinstance(v, str) and v.startswith(str(caminhos.pasta_projetos())) and "Projeto novo" in v for v in valores)
        assert any(isinstance(v, QFileDialog.Option) and QFileDialog.Option.DontConfirmOverwrite in v for v in valores)
        assert w.windowTitle().startswith("Casa") and "*" not in w.windowTitle()
        assert destino.is_file() and destino.with_suffix(".obim").is_file()
        assert _sumiu(ifc, rec)
        assert any(Path(r).resolve() == destino.resolve() for r in preferencias.carregar_preferencias().recentes)
        avisos.clear()
        w.action_save.trigger()
        _app().processEvents()
        assert len(seletor) == 1 and any("Nenhuma alteração" in a for a in avisos + [w.statusBar().currentMessage()])


def test_02_nome_existente_avisa_reabre_e_cancelar_desiste(tmp_path, monkeypatch):
    ocupado = tmp_path / "projetos" / "Casa.ifc"
    ocupado.write_bytes(b"outro projeto")
    outro = tmp_path / "projetos" / "Outro.ifc"
    seletor = _seletor(monkeypatch, (str(ocupado), ""), ("", ""), (str(outro), ""))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _sem_nome_aberto(w, monkeypatch)
        w.action_save.trigger()
        _app().processEvents()
        assert len(seletor) == 2  # recusou, abriu de novo, cancelou
        assert "já existe um projeto" in (w.last_error or "").casefold()
        assert ocupado.read_bytes() == b"outro projeto" and not ocupado.with_suffix(".obim").exists()
        assert sorted(p.name for p in (tmp_path / "projetos").iterdir()) == ["Casa.ifc"]
        assert Path(w.projeto.caminho) == ifc and w.windowTitle().startswith("Sem nome") and ifc.is_file() and rec.exists()
        w.action_save.trigger()  # continua funcionando
        assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == outro.resolve(), 10.0)
        assert _sumiu(ifc, rec)


def test_03_fechar_com_alteracao_descartar_cancelar_e_salvar_cancelado(tmp_path, monkeypatch):
    seletor = _seletor(monkeypatch)  # tudo cancelado
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _sem_nome_aberto(w, monkeypatch)
        _editar(w)
        assert len(_fechar_respondendo(w, "cancelar")) == 1
        assert w.projeto is not None and ifc.is_file() and rec.exists() and seletor == []
        assert len(_fechar_respondendo(w, "salvar")) == 1  # Salvar, e o dialogo de arquivo e cancelado
        assert len(seletor) == 1 and w.projeto is not None and ifc.is_file() and rec.exists() and w.windowTitle().startswith("*")
        assert len(_fechar_respondendo(w, "descartar", "não salvar")) == 1
        assert w.projeto is None and _sumiu(ifc, rec) and len(seletor) == 1


def test_04_fechar_sem_alteracao_nao_pergunta_e_apaga(tmp_path, monkeypatch):
    seletor = _seletor(monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _sem_nome_aberto(w, monkeypatch)
        assert _fechar_respondendo(w, "cancelar") == []
        assert w.projeto is None and _sumiu(ifc, rec) and seletor == []


def test_05_abrir_outro_apaga_so_quando_o_outro_abre(tmp_path, monkeypatch):
    _seletor(monkeypatch)
    casa, _base, _gid = _casa(tmp_path)
    lixo = tmp_path / "lixo.ifc"
    lixo.write_text("isto nao e um IFC")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _sem_nome_aberto(w, monkeypatch)
        _editar(w)
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "não salvar")) as vistos:
            w.abrir_projeto_ui(lixo)
            assert _aguardar(lambda: not w.abertura_em_curso(), 15.0)
        assert len(vistos) == 1  # a pergunta de saida
        assert w.projeto is not None and Path(w.projeto.caminho) == ifc and ifc.is_file() and rec.exists()
        assert len(_fechar_respondendo(w, "cancelar")) == 1 and w.projeto is not None  # fechar pergunta de novo
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "não salvar")) as vistos:
            w.abrir_projeto_ui(casa)
            assert _aguardar(lambda: w.projeto is not None and Path(w.projeto.caminho).resolve() == casa.resolve(), 15.0)
            assert _aguardar(lambda: not w.abertura_em_curso(), 15.0)
        assert len(vistos) == 1 and _sumiu(ifc, rec)


def test_06_sem_nome_so_leitura_nunca_apaga(tmp_path, monkeypatch):
    _seletor(monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):  # ele ajusta OBIM_PASTA_RECUPERACAO
        w.show_error_dialogs = False
        modelo = next(m for m in NP.listar_modelos() if m.region == "BR")
        ifc = NP.criar_sem_nome(modelo, "pt_BR", "Sem nome")
        rec = NP._recuperacao_de(ifc)
        rec.mkdir(parents=True, exist_ok=True)
        externa = TravaProjeto.adquirir(rec)  # outro "processo" segura o projeto
        try:
            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "leitura")):
                w.abrir_projeto_ui(ifc)
                assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), 15.0)
            assert w.projeto.somente_leitura
            assert _fechar_respondendo(w, "cancelar") == []
            assert w.projeto is None and ifc.is_file() and rec.exists()
        finally:
            externa.soltar()


def test_07_ctrl_n_repetido_nao_acumula_provisorios(tmp_path, monkeypatch):
    seletor = _seletor(monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _sem_nome_aberto(w, monkeypatch)
        velhos = [(ifc, rec)]
        for _ in range(3):
            anterior = Path(w.projeto.caminho)
            with _responder_dialogo(lambda _b, btns: btns[0]) as vistos:
                w.action_new.trigger()
                assert _aguardar(lambda: w.projeto is not None and Path(w.projeto.caminho) != anterior
                                 and not w.abertura_em_curso(), 15.0)
            assert vistos == []  # sem alteracao: nenhuma pergunta
            atual = Path(w.projeto.caminho)
            assert NP.e_sem_nome(atual) and _restos() == [atual.parent]
            velhos.append((atual, NP._recuperacao_de(atual)))
        assert all(not i.parent.exists() and not r.exists() for i, r in velhos[:-1]) and velhos[-1][1].exists()
        assert seletor == []


@pytest.mark.parametrize("editado", [False, True])
@pytest.mark.parametrize("alvo", ["proprio", "outro"])
def test_08_destino_dentro_da_pasta_provisoria_e_recusado(tmp_path, monkeypatch, alvo, editado):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        ifc, rec = _sem_nome_aberto(w, monkeypatch)
        if editado:
            _editar(w)
        destino = ifc if alvo == "proprio" else ifc.parent / "Outro.ifc"
        seletor = _seletor(monkeypatch, (str(destino), ""), ("", ""))  # 1a: o caminho; 2a: cancela (sem laco)
        bytes_ifc, nomes = ifc.read_bytes(), sorted(p.name for p in ifc.parent.iterdir())
        w.action_save_as.trigger()
        _app().processEvents()
        assert len(seletor) == 2  # recusou, abriu de novo uma vez, cancelou
        assert "já existe um projeto" in (w.last_error or "").casefold()
        assert ifc.read_bytes() == bytes_ifc and sorted(p.name for p in ifc.parent.iterdir()) == nomes
        assert Path(w.projeto.caminho) == ifc and NP.e_sem_nome(w.projeto.caminho) and "Sem nome" in w.windowTitle()
        assert rec.exists() and _restos() == [ifc.parent]
