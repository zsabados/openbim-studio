# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N6a: preferencias atomicas, dialogo de 1a abertura (Modo A/B) e isolamento no conftest.

Premissas de interface (alem do cartao): o dialogo tem a MainWindow como pai (achado por findChildren e
isVisible); escolher um modo fecha o dialogo; a 1a abertura acontece no show (direto ou com evento adiado);
`.bak` e `preferencias.json.bak` (sufixo de gravacao_atomica).

Mutantes: gravar "A" ao cancelar; capturar so OSError (FalhaGravacao escapa); conftest sem isolar config;
botao padrao marcado; salvar nao atomico; nao restaurar velocidade/vista/modo; reabrir apos escolha;
carregar levantando em JSON ruim; `.bak` ausente; exec() no lugar de open(); gravar ao restaurar.
"""
import json
import logging
import os
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QDialog, QLabel, QPushButton

from openbim_app import caminhos
from openbim_app.caminhos import ErroCaminho
from openbim_app.gravacao_atomica import FalhaGravacao
from openbim_app.localidade import criar_aplicacao
from openbim_app.preferencias import (ATALHOS_FABRICA, DialogoEscolhaMouseInicial, Preferencias,
                                      arquivo_preferencias, carregar_preferencias, salvar_preferencias)

TABELA = {"enquadrar_tudo": "ZE", "enquadrar_selecao": "ZS", "voar": "VO", "parede": "WA", "mover": "MM",
          "espelhar": "MI", "girar": "RR", "copiar": "CC", "alinhar": "AL", "aparar_estender": "TR",
          "tag": "TG", "piso": "PI", "forro": "FO", "rodape": "RD", "medir": "ME",
          "pilar": "PL", "viga": "VG", "porta": "PO", "janela": "JA", "linha": "LI", "area": "HA"}
_ANTES = {}


@pytest.fixture(scope="module")
def qapp():
    return criar_aplicacao([])


@pytest.fixture(autouse=True)
def cfg(tmp_path, monkeypatch):
    """Guarda o que o conftest pos e, por seguranca, isola de novo: nada vai a pasta real do usuario."""
    _ANTES["cfg"] = os.environ.get("OBIM_PASTA_CONFIG")
    monkeypatch.delenv("OBIM_S05_FALHA_EM", raising=False)
    monkeypatch.delenv("OBIM_S05_MORRER_EM", raising=False)
    pasta = tmp_path / "cfg"
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(pasta))
    return pasta


@pytest.fixture
def excecoes(monkeypatch):
    vistas = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: vistas.append(a))
    return vistas


@pytest.fixture
def janelas(qapp, monkeypatch):
    def _exec_proibido(self, *a, **k):
        raise AssertionError("dialogo aberto com exec(): tem de ser open()")
    monkeypatch.setattr(QDialog, "exec", _exec_proibido)
    criadas = []

    def nova(dialogos=True):
        from openbim_app.main_window import MainWindow
        w = MainWindow()
        w.show_error_dialogs = dialogos
        w.avisos = []
        w.viewport_3d.aviso_estado.connect(lambda t, ms, w=w: w.avisos.append((t, ms)))
        w.show()
        for _ in range(3):
            qapp.processEvents()
        criadas.append(w)
        return w
    yield nova
    for w in criadas:
        for d in w.findChildren(DialogoEscolhaMouseInicial):
            d.close()
        w.close()
    qapp.processEvents()


def _dialogos(w):
    return [d for d in w.findChildren(DialogoEscolhaMouseInicial) if d.isVisible()]


def _botao(d, texto):
    (b,) = [b for b in d.findChildren(QAbstractButton) if b.text().replace("&", "") == texto]
    return b


# ---------- caso 1: conftest isola ----------

def test_conftest_isola_pasta_config_em_tmp(tmp_path_factory):
    antes = _ANTES["cfg"]
    assert antes, "tests/conftest.py deve definir OBIM_PASTA_CONFIG (autouse) para toda a suite"
    base = tmp_path_factory.getbasetemp().resolve()
    assert Path(antes).resolve().is_relative_to(base), f"{antes} fora da pasta temporaria {base}"


def test_pasta_e_arquivo_sob_tmp(cfg):
    assert caminhos.pasta_configuracao() == cfg.absolute()
    assert arquivo_preferencias() == cfg.absolute() / "preferencias.json"


# ---------- modulo puro ----------

def test_atalhos_fabrica_e_padroes():
    assert dict(ATALHOS_FABRICA) == TABELA and len(set(ATALHOS_FABRICA.values())) == 21
    p, q = Preferencias(), Preferencias()
    assert (p.modo_mouse, p.velocidade_voo, p.vista_inicial) == (None, 5.0, (-45.0, 30.0))
    assert p.atalhos == TABELA
    p.atalhos["voar"] = "XX"
    assert q.atalhos["voar"] == "VO" and ATALHOS_FABRICA["voar"] == "VO", "atalhos padrao deve ser copia"


def test_ausente_e_padrao_sem_criar_nada(cfg):
    assert carregar_preferencias() == Preferencias()
    assert not cfg.exists()


def test_round_trip_e_bak(cfg):
    p = Preferencias(modo_mouse="B", velocidade_voo=7.25, vista_inicial=(12.5, -8.0))
    p.atalhos = dict(TABELA, voar="VA", parede="PA")
    assert salvar_preferencias(p) == arquivo_preferencias()
    assert not (cfg / "preferencias.json.bak").exists()
    q = carregar_preferencias()
    assert q == p and isinstance(q.vista_inicial, tuple) and isinstance(q.velocidade_voo, float)
    primeiro = arquivo_preferencias().read_bytes()
    p.velocidade_voo = 9.0
    salvar_preferencias(p)
    assert (cfg / "preferencias.json.bak").read_bytes() == primeiro, ".bak da geracao anterior"
    assert carregar_preferencias().velocidade_voo == 9.0


def test_campos_desconhecidos_ignorados(cfg):
    cfg.mkdir()
    arquivo_preferencias().write_text(json.dumps({"modo_mouse": "A", "velocidade_voo": 3.0, "tema": "x"}), "utf-8")
    p = carregar_preferencias()
    assert (p.modo_mouse, p.velocidade_voo, p.vista_inicial) == ("A", 3.0, (-45.0, 30.0))


def test_modo_mouse_null_em_disco_carrega_sem_warnings(cfg, caplog):
    cfg.mkdir()
    arquivo_preferencias().write_text(json.dumps({"modo_mouse": None, "velocidade_voo": 5.0}), "utf-8")
    with caplog.at_level(logging.WARNING, logger="openbim"):
        p = carregar_preferencias()
    assert p.modo_mouse is None and p.velocidade_voo == 5.0 and caplog.records == []


@pytest.mark.parametrize("bruto", ["{nao e json", "[1, 2]", "\xff\xfe", ""])
def test_json_corrompido_cai_no_padrao_com_aviso(cfg, caplog, bruto):
    cfg.mkdir()
    arquivo_preferencias().write_bytes(bruto.encode("latin-1"))
    with caplog.at_level(logging.WARNING, logger="openbim"):
        assert carregar_preferencias() == Preferencias()
    assert any(r.levelno >= logging.WARNING and r.name.startswith("openbim") for r in caplog.records)


def test_pasta_no_lugar_do_arquivo_nao_levanta(cfg):
    arquivo_preferencias().mkdir(parents=True)
    assert carregar_preferencias() == Preferencias()


@pytest.mark.parametrize(("campo", "ruim"), [
    ("modo_mouse", "C"), ("modo_mouse", 1), ("velocidade_voo", "rapido"), ("vista_inicial", [1.0]),
    ("vista_inicial", "x"), ("atalhos", "ZE"), ("atalhos", ["ZE"]),
])
def test_campo_invalido_volta_ao_padrao(cfg, caplog, campo, ruim):
    cfg.mkdir()
    arquivo_preferencias().write_text(json.dumps({campo: ruim}), "utf-8")
    with caplog.at_level(logging.WARNING, logger="openbim"):
        p = carregar_preferencias()
    assert getattr(p, campo) == getattr(Preferencias(), campo)
    assert caplog.records, "campo invalido deve registrar warning"


@pytest.mark.parametrize("etapa", ["escrever", "conferir", "bak", "trocar"])
def test_salvar_atomico_falha_preserva_antigo(cfg, monkeypatch, etapa):
    salvar_preferencias(Preferencias(velocidade_voo=2.0))
    antigo = arquivo_preferencias().read_bytes()
    monkeypatch.setenv("OBIM_S05_FALHA_EM", etapa)
    with pytest.raises(FalhaGravacao):
        salvar_preferencias(Preferencias(velocidade_voo=8.0))
    assert arquivo_preferencias().read_bytes() == antigo
    monkeypatch.delenv("OBIM_S05_FALHA_EM")
    assert carregar_preferencias().velocidade_voo == 2.0


def test_salvar_em_pasta_impossivel_levanta_erro_caminho(tmp_path, monkeypatch):
    (tmp_path / "arquivo").write_text("x")
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "arquivo" / "cfg"))
    with pytest.raises(ErroCaminho):
        salvar_preferencias(Preferencias(modo_mouse="A"))
    assert carregar_preferencias() == Preferencias()


def test_config_json_intocado(cfg):
    cfg.mkdir()
    cfg_json = cfg / "config.json"
    cfg_json.write_text('{"pasta_projetos": "/x"}', "utf-8")
    antes = cfg_json.read_bytes()
    salvar_preferencias(Preferencias(modo_mouse="B"))
    salvar_preferencias(Preferencias(modo_mouse="A"))
    assert cfg_json.read_bytes() == antes
    assert {p.name for p in cfg.iterdir()} == {"config.json", "preferencias.json", "preferencias.json.bak"}


# ---------- dialogo ----------

def test_dialogo_sem_padrao_textos_e_sinal(qapp):
    d = DialogoEscolhaMouseInicial()
    vistos = []
    d.modo_escolhido.connect(vistos.append)
    d.open()
    qapp.processEvents()
    textos = " ".join(lb.text() for lb in d.findChildren(QLabel))
    assert "Modo A" in textos and "Modo B" in textos, "o texto deve explicar os dois modos"
    botoes = d.findChildren(QPushButton)
    assert {b.text().replace("&", "") for b in botoes} >= {"Usar Modo A", "Usar Modo B"}
    assert not [b for b in botoes if b.isDefault() or b.autoDefault()], "nenhum botao pre-marcado"
    QTest.keyClick(d, Qt.Key_Return)
    QTest.keyClick(d, Qt.Key_Enter)
    assert vistos == [] and d.isVisible(), "Enter nao pode escolher um modo"
    _botao(d, "Usar Modo A").click()
    assert vistos == ["A"] and not d.isVisible()
    d.deleteLater()


# ---------- casos 2 e 3: 1a abertura na MainWindow ----------

@pytest.mark.parametrize("modo", ["A", "B"])
def test_escolher_modo_grava_aplica_e_nao_reabre(janelas, cfg, modo):
    w = janelas()
    (d,) = _dialogos(w)
    assert d.windowModality() == Qt.WindowModal, "aberto com open() (nao show/exec)"
    assert not [b for b in d.findChildren(QPushButton) if b.isDefault() or b.autoDefault()]
    _botao(d, f"Usar Modo {modo}").click()
    assert w.viewport_3d.navegacao.modo() == modo
    assert carregar_preferencias().modo_mouse == modo and arquivo_preferencias().exists()
    assert _dialogos(w) == []
    w.viewport_3d.navegacao.definir_velocidade_voo(6.5)
    assert (cfg / "preferencias.json.bak").exists(), "2a gravacao deve criar .bak"
    w2 = janelas()
    assert _dialogos(w2) == [], "nao reabre depois da escolha"
    assert w2.viewport_3d.navegacao.modo() == modo


@pytest.mark.parametrize("como", ["reject", "close", "esc"])
def test_fechar_sem_escolher_nao_grava_e_pergunta_de_novo(janelas, como):
    w = janelas()
    (d,) = _dialogos(w)
    vistos = []
    d.modo_escolhido.connect(vistos.append)
    if como == "esc":
        QTest.keyClick(d, Qt.Key_Escape)
    else:
        getattr(d, como)()
    assert not d.isVisible() and vistos == []
    assert carregar_preferencias().modo_mouse is None
    assert w.viewport_3d.navegacao.modo() == "A"
    w2 = janelas()
    assert len(_dialogos(w2)) == 1, "volta a perguntar na proxima abertura"


def test_mostrar_de_novo_nao_duplica_dialogo(janelas, qapp):
    w = janelas()
    w.hide()
    w.show()
    for _ in range(3):
        qapp.processEvents()
    assert len(w.findChildren(DialogoEscolhaMouseInicial)) == 1


def test_sem_dialogos_de_erro_nao_abre_e_nao_grava(janelas, cfg):
    w = janelas(dialogos=False)
    assert _dialogos(w) == [] and w.viewport_3d.navegacao.modo() == "A"
    assert not arquivo_preferencias().exists(), "abrir a janela nao grava nada (restaurar e silencioso)"


# ---------- caso 4: persistir e restaurar ----------

def test_vista_e_velocidade_persistem_e_restauram(janelas):
    w = janelas(dialogos=False)
    w.viewport_3d.cubo_vistas.redefinir_vista_inicial(10.0, 20.0)
    w.viewport_3d.navegacao.definir_velocidade_voo(12.5)
    p = carregar_preferencias()
    assert (p.vista_inicial, p.velocidade_voo, p.modo_mouse) == ((10.0, 20.0), 12.5, None)
    w2 = janelas(dialogos=False)
    assert w2.viewport_3d.cubo_vistas.vista_inicial() == (10.0, 20.0)
    assert w2.viewport_3d.navegacao.velocidade_voo() == 12.5


def test_restaura_preferencias_gravadas_sem_dialogo(janelas, cfg):
    atalhos = dict(TABELA, enquadrar_tudo="ZT", voar="VA")
    salvar_preferencias(Preferencias(modo_mouse="B", atalhos=atalhos, velocidade_voo=3.5, vista_inicial=(30.0, 45.0)))
    arq = arquivo_preferencias()
    bak = cfg / "preferencias.json.bak"
    assert not bak.exists()
    antes = arq.read_bytes()
    inode_antes = arq.stat().st_ino
    w = janelas()
    assert _dialogos(w) == []
    v = w.viewport_3d
    assert (v.navegacao.modo(), v.navegacao.velocidade_voo(), v.cubo_vistas.vista_inicial()) == ("B", 3.5, (30.0, 45.0))
    assert w.despachante_atalhos.mapa() == atalhos
    assert not bak.exists()
    assert arq.stat().st_ino == inode_antes and arq.read_bytes() == antes


# ---------- caso 5: falha ao salvar na UI ----------

def _conferir_aviso(w, caplog, excecoes):
    assert excecoes == [], f"excecao escapou para a UI: {excecoes}"
    assert [ms for t, ms in w.avisos if t] and all(ms == 4000 for _, ms in w.avisos), w.avisos
    assert any(r.levelno == logging.WARNING for r in caplog.records), "falha deve ir ao registro (warning)"


def test_falha_gravacao_na_ui_avisa_e_mantem_memoria(janelas, monkeypatch, caplog, excecoes):
    w = janelas(dialogos=False)
    monkeypatch.setenv("OBIM_S05_FALHA_EM", "escrever")
    with caplog.at_level(logging.WARNING, logger="openbim"):
        w.viewport_3d.navegacao.definir_velocidade_voo(8.0)
    _conferir_aviso(w, caplog, excecoes)
    assert w.viewport_3d.navegacao.velocidade_voo() == 8.0
    assert carregar_preferencias().velocidade_voo == 5.0
    monkeypatch.delenv("OBIM_S05_FALHA_EM")
    w.viewport_3d.cubo_vistas.redefinir_vista_inicial(5.0, 6.0)
    p = carregar_preferencias()
    assert (p.velocidade_voo, p.vista_inicial) == (8.0, (5.0, 6.0)), "valor da falha ficou na memoria"


def test_erro_caminho_ao_escolher_modo_nao_levanta(janelas, tmp_path, monkeypatch, caplog, excecoes):
    (tmp_path / "arquivo").write_text("x")
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "arquivo" / "cfg"))
    w = janelas()
    (d,) = _dialogos(w)
    with caplog.at_level(logging.WARNING, logger="openbim"):
        _botao(d, "Usar Modo B").click()
    _conferir_aviso(w, caplog, excecoes)
    assert w.viewport_3d.navegacao.modo() == "B", "escolha vale na sessao mesmo sem gravar"
