# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S06b-C4: preferencia da tampa do corte (`tampa_corte`). Nao editar na implementacao (so a guarda).

Contrato:
1. `Preferencias.tampa_corte: bool = True`; `_validar` aceita so `type(v) is bool`; salvo/carregado no JSON
   (ida e volta); JSON antigo sem o campo = True; valor nao-bool no JSON cai no padrao True.
2. `JanelaConfiguracoes`: QCheckBox "Preencher secao de corte (tampa)" na secao "Mouse e 3D"; sinal
   `tampa_corte_alterada(bool)` ao marcar/desmarcar; `sincronizar_preferencias` reflete sem emitir.
3. `PainelViewport3D`: `_tampa_corte = True`, `definir_tampa_corte(bool)` (bool estrito), `tampa_corte()`;
   repassa a `_cena.definir_tampa_corte` se existir; ao criar a Cena aplica o valor (so se a Cena tem o metodo).
   Nenhuma chamada durante o arrasto da alca do corte.
4. `MainWindow`: aplica a preferencia ao iniciar; ao mudar na janela aplica na hora e salva.

Mutantes que este oraculo mata: padrao False; validar com isinstance (aceita int 0/1); campo nao salvo ou nao
lido; checkbox sem sinal ou sem sincronizar (ou emitindo ao sincronizar); painel sem aplicar na criacao da cena;
quebrar com Cena sem o metodo; nao repassar a cena existente; main_window sem aplicar no inicio, sem aplicar ou
sem salvar ao mudar; chamar a cena durante o arrasto da alca.
"""
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QCheckBox, QWidget

import openbim_app.preferencias as mod_prefs
from openbim_app.dialogo_preferencias import SECAO_MOUSE, JanelaConfiguracoes
from openbim_app.localidade import criar_aplicacao
from openbim_app.main_window import MainWindow
from openbim_app.preferencias import Preferencias, carregar_preferencias, salvar_preferencias
from openbim_app.viewport import painel_3d

TEXTO = "Preencher secao de corte (tampa)"


@pytest.fixture
def qapp():
    return criar_aplicacao([])


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    return tmp_path / "cfg"


def _escrever_json(cfg, dados):
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "preferencias.json").write_text(json.dumps(dados), "utf-8")


# ---------- 1. preferencias ----------
def test_padrao_e_true():
    assert Preferencias().tampa_corte is True


def test_ida_e_volta_json(cfg):
    for valor in (False, True):
        salvar_preferencias(Preferencias(tampa_corte=valor))
        assert json.loads((cfg / "preferencias.json").read_text("utf-8"))["tampa_corte"] is valor
        assert carregar_preferencias().tampa_corte is valor


def test_json_antigo_sem_o_campo_vira_true(cfg):
    _escrever_json(cfg, {"modo_mouse": "B", "velocidade_voo": 7.0})
    p = carregar_preferencias()
    assert p.tampa_corte is True
    assert p.modo_mouse == "B" and p.velocidade_voo == 7.0


def test_validar_aceita_so_bool():
    assert mod_prefs._validar("tampa_corte", True) is True
    assert mod_prefs._validar("tampa_corte", False) is False
    for ruim in (0, 1, 0.0, "false", "true", None, [], {}):
        with pytest.raises(ValueError):
            mod_prefs._validar("tampa_corte", ruim)


@pytest.mark.parametrize("ruim", [0, 1, "false", None, [False]])
def test_json_com_nao_bool_cai_no_padrao_sem_perder_o_resto(cfg, ruim):
    _escrever_json(cfg, {"tampa_corte": ruim, "velocidade_voo": 9.0})
    p = carregar_preferencias()
    assert p.tampa_corte is True  # 0 nao pode virar False
    assert p.velocidade_voo == 9.0


def test_json_com_false_e_carregado(cfg):
    _escrever_json(cfg, {"tampa_corte": False})
    assert carregar_preferencias().tampa_corte is False


# ---------- 2. janela de configuracoes ----------
def _caixa(janela):
    achados = [c for c in janela.findChildren(QCheckBox) if c.text() == TEXTO]
    assert len(achados) == 1, "checkbox da tampa ausente ou duplicado"
    return achados[0]


def test_checkbox_na_secao_mouse_e_reflete_preferencia(qapp):
    for valor in (True, False):
        j = JanelaConfiguracoes(Preferencias(tampa_corte=valor))
        c = _caixa(j)
        assert c.isChecked() is valor
        j.selecionar_secao(SECAO_MOUSE)
        j.show()
        qapp.processEvents()
        assert c.isVisibleTo(j)
        j.close()


def test_checkbox_emite_ao_marcar_e_desmarcar(qapp):
    j = JanelaConfiguracoes(Preferencias(tampa_corte=True))
    recebidos = []
    j.tampa_corte_alterada.connect(recebidos.append)
    c = _caixa(j)
    c.click()
    c.click()
    assert recebidos == [False, True]


def test_sincronizar_reflete_sem_emitir(qapp):
    j = JanelaConfiguracoes(Preferencias(tampa_corte=True))
    recebidos = []
    j.tampa_corte_alterada.connect(recebidos.append)
    j.sincronizar_preferencias(Preferencias(tampa_corte=False))
    assert _caixa(j).isChecked() is False
    j.sincronizar_preferencias(Preferencias(tampa_corte=True))
    assert _caixa(j).isChecked() is True
    assert recebidos == []


# ---------- 3. painel 3D ----------
_NOPS = {"iniciar", "parar", "limpar", "enquadrar", "parar_animacao", "definir_camera", "definir_corte",
         "definir_linhas", "definir_estilo_destaque"}


class _CenaBase:
    """Cena falsa SEM `definir_tampa_corte` (modulo antigo): hasattr deve ser falso."""

    def __init__(self, gl=True):
        self.w = QWidget()
        self.chamadas = []

    def viewport_ptr(self):
        import shiboken6
        return shiboken6.getCppPointer(self.w)[0]

    def relogio(self):
        return []

    def raio(self, x, y):
        return (np.array([x, 0.0, 5.0]), np.array([0.0, 0.0, -1.0]))

    def __getattr__(self, nome):
        if nome not in _NOPS:
            raise AttributeError(nome)
        return lambda *a, **k: None


class _CenaNova(_CenaBase):
    def definir_tampa_corte(self, ativa):
        self.chamadas.append(ativa)


def _simular(monkeypatch, classe):
    criadas = []

    def fabrica(gl=True):
        c = classe(gl)
        criadas.append(c)
        return c

    monkeypatch.setattr(painel_3d, "_nome_plataforma", lambda: "xcb")
    monkeypatch.setattr(painel_3d, "_carregar_obimcore", lambda: SimpleNamespace(Cena=fabrica, agora=lambda: 0.0))
    return criadas


def _abrir(qapp):
    j = MainWindow()
    j.show_error_dialogs = False
    j.resize(600, 400)
    j.show()
    qapp.processEvents()
    return j


@pytest.fixture
def fechar(qapp):
    abertas = []
    yield abertas
    for j in abertas:
        j.close()
    qapp.processEvents()


def test_painel_padrao_e_validacao_bool(qapp, cfg, fechar):
    j = _abrir(qapp)
    fechar.append(j)
    p = j.viewport_3d
    assert p._tampa_corte is True and p.tampa_corte() is True
    p.definir_tampa_corte(False)
    assert p.tampa_corte() is False and p._tampa_corte is False
    for ruim in (1, 0, "x", None):
        with pytest.raises((ValueError, TypeError)):
            p.definir_tampa_corte(ruim)
        assert p.tampa_corte() is False  # estado intacto apos recusa


def test_painel_aplica_na_criacao_da_cena(qapp, cfg, monkeypatch, fechar):
    criadas = _simular(monkeypatch, _CenaNova)
    j = _abrir(qapp)
    fechar.append(j)
    assert criadas and j.viewport_3d.motor_ativo() == "obimcore"
    assert criadas[0].chamadas and criadas[0].chamadas[0] is True  # padrao aplicado na criacao


def test_painel_cena_sem_o_metodo_nao_quebra(qapp, cfg, monkeypatch, fechar):
    _simular(monkeypatch, _CenaBase)
    j = _abrir(qapp)
    fechar.append(j)
    p = j.viewport_3d
    assert p.motor_ativo() == "obimcore"
    p.definir_tampa_corte(False)  # nao levanta
    assert p.tampa_corte() is False


def test_definir_repassa_para_a_cena(qapp, cfg, monkeypatch, fechar):
    criadas = _simular(monkeypatch, _CenaNova)
    j = _abrir(qapp)
    fechar.append(j)
    criadas[0].chamadas.clear()
    j.viewport_3d.definir_tampa_corte(False)
    j.viewport_3d.definir_tampa_corte(True)
    assert criadas[0].chamadas == [False, True]


def test_sem_cena_so_guarda_o_valor(qapp, cfg, fechar):
    j = _abrir(qapp)
    fechar.append(j)
    assert j.viewport_3d.motor_ativo() == "qrhi"
    j.viewport_3d.definir_tampa_corte(False)
    assert j.viewport_3d.tampa_corte() is False


def _mov(x, y):
    return QMouseEvent(QEvent.MouseMove, QPointF(x, y), QPointF(x, y), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)


def test_arrasto_da_alca_nao_chama_definir_tampa_corte(qapp, cfg, monkeypatch, fechar):
    criadas = _simular(monkeypatch, _CenaNova)
    j = _abrir(qapp)
    fechar.append(j)
    p, cena = j.viewport_3d, criadas[0]
    cena.chamadas.clear()
    chamou_corte = []
    cena.definir_corte = lambda planos: chamou_corte.append(planos)
    caixa = (np.array([0.0, 0.0, 0.0]), np.array([2.0, 2.0, 2.0]))
    p._corte_ativo, p._corte_modo, p._corte_caixa = True, "caixa", caixa
    raio0 = (np.array([2.0, 1.0, 5.0]), np.array([0.0, 0.0, -1.0]))
    p._corte_arrasto = (1, raio0, caixa)  # face +X em arrasto
    for x in (2.2, 2.4, 2.6, 2.8):
        p._processar_evento_alca(_mov(x, 1.0))
    assert chamou_corte, "o arrasto nao exercitou o corte (teste invalido)"
    assert cena.chamadas == []  # nenhuma chamada da tampa durante o arrasto


# ---------- 4. janela principal ----------
@pytest.mark.parametrize("valor", [True, False])
def test_mainwindow_aplica_ao_iniciar(qapp, cfg, monkeypatch, fechar, valor):
    salvar_preferencias(Preferencias(tampa_corte=valor))
    criadas = _simular(monkeypatch, _CenaNova)
    j = _abrir(qapp)
    fechar.append(j)
    assert j.viewport_3d.tampa_corte() is valor
    assert criadas[0].chamadas and criadas[0].chamadas[-1] is valor


def test_mainwindow_aplica_e_salva_ao_mudar(qapp, cfg, monkeypatch, fechar):
    criadas = _simular(monkeypatch, _CenaNova)
    j = _abrir(qapp)
    fechar.append(j)
    d = j.abrir_configuracoes()
    qapp.processEvents()
    _caixa(d).click()  # True -> False
    assert j.viewport_3d.tampa_corte() is False
    assert criadas[0].chamadas[-1] is False
    assert carregar_preferencias().tampa_corte is False  # salvo no disco
    assert j.preferencias.tampa_corte is False
    _caixa(d).click()  # False -> True
    assert j.viewport_3d.tampa_corte() is True
    assert carregar_preferencias().tampa_corte is True
    d.close()
