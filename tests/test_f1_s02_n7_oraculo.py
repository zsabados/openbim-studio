# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N7: atalhos de duas letras (ZE, ZS, VO), aba Atalhos e recarga em 2a MainWindow.

Premissas de interface (alem do cartao), que o implementador deve seguir:
- `validar_codigo_duas_letras` REJEITA minusculas (nao normaliza). A UI pode por maiusculas ao digitar.
- Tecla vem como codigo Qt (letras A..Z = ord('A')..ord('Z')); `alimentar_tecla` devolve True so se consumiu a tecla.
- Eco: `eco_mudou("Z")` ao armar a 1a letra e `eco_mudou("")` ao completar, errar ou cancelar (Esc).
- `bloqueado=True` (voo) e `foco_editavel=True` e Ctrl/Alt: devolve False e nao arma nada.
- MainWindow liga o despachante a todas as teclas da janela (inclusive as que chegam na superficie do viewport).
- Aba "Atalhos": `abrir_configuracoes("Atalhos")`; gravador = widget com objectName `gravador_<comando>` onde se digita
  o codigo e confirma com Return; aviso de conflito = QLabel objectName `aviso_conflito` (visivel so em conflito,
  texto traz o codigo); botoes QPushButton com texto "Trocar os dois" e "Restaurar padrão".
- Return no gravador nao pode acionar botao de dialogo (autoDefault desligado nos botoes da aba).
- Persistencia lida por `carregar_preferencias().atalhos`.
"""
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QLabel, QLineEdit, QPushButton, QWidget

from openbim_app.atalhos import (ConflitoAtalho, DespachanteAtalhos, atribuir_atalho,
                                 validar_codigo_duas_letras)
from openbim_app.localidade import criar_aplicacao

# 19 com pilar, viga, porta e janela (decisoes do PO na F2-S06b e F2-S07)
TABELA = {"enquadrar_tudo": "ZE", "enquadrar_selecao": "ZS", "voar": "VO", "parede": "WA", "mover": "MM",
          "espelhar": "MI", "girar": "RR", "copiar": "CC", "alinhar": "AL", "aparar_estender": "TR",
          "tag": "TG", "piso": "PI", "forro": "FO", "rodape": "RD", "medir": "ME", "pilar": "PL", "viga": "VG", "porta": "PO", "janela": "JA", "linha": "LI", "area": "HA"}
SEM = Qt.KeyboardModifier.NoModifier


def K(letra):
    return Qt.Key(ord(letra))


@pytest.fixture(scope="module")
def qapp():
    return criar_aplicacao([])


@pytest.fixture(autouse=True)
def _config_isolada(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))


# ---------- parte pura ----------

@pytest.mark.parametrize("ruim", ["", "Z", "ZEE", "z1", "1A", "zt", "Zt", "Z ", "Z-", "ÁB", "ZE\n", "٣٣"])
def test_validar_rejeita(ruim):
    with pytest.raises(ValueError):
        validar_codigo_duas_letras(ruim)


def test_validar_aceita():
    assert validar_codigo_duas_letras("ZE") == "ZE"
    assert validar_codigo_duas_letras("AA") == "AA"


def test_conflito_imutavel_e_igual():
    c = ConflitoAtalho("voar", "VO")
    assert (c.comando_existente, c.codigo) == ("voar", "VO")
    assert c == ConflitoAtalho("voar", "VO")
    with pytest.raises(Exception):
        c.codigo = "XX"


def test_tabela_fabrica_15_sem_duplicata():
    assert len(TABELA) == 21 and len(set(TABELA.values())) == 21
    assert all(validar_codigo_duas_letras(v) == v for v in TABELA.values())


def test_fabrica_real_igual_a_tabela():
    from openbim_app.preferencias import ATALHOS_FABRICA
    assert dict(ATALHOS_FABRICA) == TABELA


def test_atribuir_livre():
    m = dict(TABELA)
    novo, conf = atribuir_atalho(m, "enquadrar_tudo", "ZT")
    assert conf is None and novo["enquadrar_tudo"] == "ZT"
    assert {k: v for k, v in novo.items() if k != "enquadrar_tudo"} == {k: v for k, v in TABELA.items() if k != "enquadrar_tudo"}
    assert m == TABELA  # entrada nao e alterada


def test_atribuir_mesmo_codigo_no_mesmo_comando_nao_e_conflito():
    novo, conf = atribuir_atalho(dict(TABELA), "voar", "VO")
    assert conf is None and novo == TABELA


def test_atribuir_conflito_nao_sobrescreve():
    m = dict(TABELA)
    novo, conf = atribuir_atalho(m, "enquadrar_tudo", "ZS")
    assert conf == ConflitoAtalho("enquadrar_selecao", "ZS")
    assert novo == TABELA and m == TABELA
    assert list(novo.values()).count("ZS") == 1


def test_atribuir_trocar_permuta():
    m = dict(TABELA)
    novo, conf = atribuir_atalho(m, "enquadrar_tudo", "ZS", trocar_em_conflito=True)
    assert conf is None
    assert novo["enquadrar_tudo"] == "ZS" and novo["enquadrar_selecao"] == "ZE"
    assert len(set(novo.values())) == 21 and m == TABELA


@pytest.mark.parametrize("ruim", ["Z", "1A", "zt", "ZEE", ""])
def test_atribuir_codigo_invalido(ruim):
    with pytest.raises(ValueError):
        atribuir_atalho(dict(TABELA), "enquadrar_tudo", ruim)


def _desp(**kw):
    d = DespachanteAtalhos(dict(TABELA))
    d.ecos, d.cmds = [], []
    d.eco_mudou.connect(d.ecos.append)
    d.comando_acionado.connect(d.cmds.append)
    return d


def _digita(d, texto, mods=SEM, **kw):
    kw.setdefault("foco_editavel", False)
    return [d.alimentar_tecla(K(c), c, mods, **kw) for c in texto]


def test_despachante_sequencia_ze_zs_vo(qapp):
    d = _desp()
    assert _digita(d, "Z") == [True] and d.pendente() == "Z" and d.ecos == ["Z"]
    assert _digita(d, "E") == [True] and d.cmds == ["enquadrar_tudo"]
    assert d.pendente() == "" and d.ecos[-1] == ""
    _digita(d, "ZS")
    _digita(d, "VO")
    assert d.cmds == ["enquadrar_tudo", "enquadrar_selecao", "voar"]
    assert d.pendente() == ""


def test_despachante_tecla_sem_codigo_nao_consome(qapp):
    d = _desp()
    assert _digita(d, "K") == [False] and d.pendente() == "" and d.ecos == [] and d.cmds == []


def test_despachante_segunda_letra_errada_cancela(qapp):
    d = _desp()
    assert _digita(d, "ZK") == [True, True]
    assert d.pendente() == "" and d.cmds == [] and d.ecos[-1] == ""
    assert _digita(d, "ZE") == [True, True]  # recomeca limpo
    assert d.cmds == ["enquadrar_tudo"]
    assert _digita(d, "Z") == [True]
    assert d.alimentar_tecla(Qt.Key_1, "1", SEM, foco_editavel=False) is False  # nao-letra tambem cancela
    assert d.pendente() == "" and d.cmds == ["enquadrar_tudo"]


def test_despachante_esc_limpa(qapp):
    d = _desp()
    assert _digita(d, "Z") == [True]
    assert d.alimentar_tecla(Qt.Key_Escape, "", SEM, foco_editavel=False) is False
    assert d.pendente() == "" and d.ecos[-1] == "" and d.cmds == []
    assert _digita(d, "E") == [False]  # E sozinho nao dispara nada
    assert d.cmds == []


def test_despachante_nao_engole_tecla_depois_do_comando(qapp):
    d = _desp()
    _digita(d, "VO")
    assert d.pendente() == "" and d.cmds == ["voar"]
    # em voo a janela passa bloqueado=True: W/A/S/D nunca sao consumidos nem armam WA
    r = _digita(d, "WA", bloqueado=True)
    assert r == [False, False] and d.pendente() == "" and d.cmds == ["voar"]
    _digita(d, "ZE")  # fora do voo volta a funcionar
    assert d.cmds[-1] == "enquadrar_tudo"


@pytest.mark.parametrize("kw,mods", [
    ({"foco_editavel": True}, SEM),
    ({"bloqueado": True}, SEM),
    ({}, Qt.KeyboardModifier.ControlModifier),
    ({}, Qt.KeyboardModifier.AltModifier),
])
def test_despachante_ignora(qapp, kw, mods):
    d = _desp()
    assert _digita(d, "ZE", mods, **kw) == [False, False]
    assert d.pendente() == "" and d.ecos == [] and d.cmds == []


def test_despachante_mapa_e_copia_e_definir(qapp):
    d = _desp()
    d.mapa()["voar"] = "XX"
    assert d.mapa() == TABELA
    novo = dict(TABELA, enquadrar_tudo="ZT")
    d.definir_mapa(novo)
    novo["voar"] = "XX"  # o despachante guardou copia
    assert d.mapa()["voar"] == "VO" and d.mapa()["enquadrar_tudo"] == "ZT"
    _digita(d, "ZE")
    assert d.cmds == []
    _digita(d, "ZT")
    assert d.cmds == ["enquadrar_tudo"]


def test_despachante_padrao_e_restaurar_fabrica(qapp):
    d = DespachanteAtalhos()
    assert d.mapa() == TABELA
    d.definir_mapa(dict(TABELA, enquadrar_tudo="ZT"))
    r = d.restaurar_fabrica()
    assert r == TABELA and d.mapa() == TABELA


# ---------- MainWindow ----------

@pytest.fixture
def espioes(monkeypatch):
    from openbim_app.viewport.painel_3d import PainelViewport3D
    ch = {"tudo": 0, "sel": 0}
    monkeypatch.setattr(PainelViewport3D, "enquadrar_tudo", lambda self, *a, **k: ch.__setitem__("tudo", ch["tudo"] + 1))
    monkeypatch.setattr(PainelViewport3D, "enquadrar_selecao",
                        lambda self, *a, **k: ch.__setitem__("sel", ch["sel"] + 1) or True)
    return ch


@pytest.fixture
def nova(qapp, espioes):
    from openbim_app.main_window import MainWindow
    abertas = []

    def f():
        w = MainWindow()
        w.show_error_dialogs = False
        w.cmds = []
        w.despachante_atalhos.comando_acionado.connect(w.cmds.append)
        abertas.append(w)
        return w
    yield f
    for w in abertas:
        w.close()


def _alvo(w):
    s = w.viewport_3d._superficies
    assert s
    return s[0]


def _teclas(w, texto, mods=SEM, alvo=None):
    for c in texto:
        QTest.keyClick(alvo or _alvo(w), K(c), mods)
    QTest.qWait(1)


def test_mw_ze_zs_vo_ponta_a_ponta(nova, espioes):
    w = nova()
    d = w.despachante_atalhos
    ecos = []
    d.eco_mudou.connect(ecos.append)
    _teclas(w, "Z")
    assert ecos == ["Z"] and d.pendente() == "Z"
    _teclas(w, "E")
    assert espioes == {"tudo": 1, "sel": 0} and d.pendente() == ""
    _teclas(w, "ZS")
    assert espioes == {"tudo": 1, "sel": 1}
    assert not w.viewport_3d.navegacao.em_voo()
    _teclas(w, "VO")
    assert w.viewport_3d.navegacao.em_voo() and w.cmds[-1] == "voar" and d.pendente() == ""
    assert espioes == {"tudo": 1, "sel": 1}


def test_mw_esc_limpa_pendente(nova, espioes):
    w = nova()
    _teclas(w, "Z")
    assert w.despachante_atalhos.pendente() == "Z"
    QTest.keyClick(_alvo(w), Qt.Key_Escape)
    assert w.despachante_atalhos.pendente() == ""
    _teclas(w, "E")
    assert espioes["tudo"] == 0


def test_mw_voo_bloqueia_atalhos_e_wasd_chegam_a_navegacao(nova, espioes):
    w = nova()
    nav = w.viewport_3d.navegacao
    _teclas(w, "VO")
    assert nav.em_voo()
    # a tecla seguinte ao VO nao e engolida: chega a navegacao e anda
    QTest.keyPress(_alvo(w), Qt.Key_W)
    assert nav.teclas_voo_ativas()
    QTest.keyRelease(_alvo(w), Qt.Key_W)
    _teclas(w, "A")
    _teclas(w, "WA")  # nunca vira o atalho WA em voo
    _teclas(w, "ZE")
    _teclas(w, "ZS")
    assert w.cmds == ["voar"] and w.despachante_atalhos.pendente() == ""
    assert espioes == {"tudo": 0, "sel": 0}
    QTest.keyClick(_alvo(w), Qt.Key_Escape)  # Esc sai do voo (navegacao) e libera os atalhos
    assert not nav.em_voo()
    _teclas(w, "ZE")
    assert espioes["tudo"] == 1


@pytest.mark.parametrize("mod", [Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier])
def test_mw_ctrl_alt_ignorados(nova, espioes, mod):
    w = nova()
    _teclas(w, "Z", mod)
    assert w.despachante_atalhos.pendente() == ""
    _teclas(w, "E", mod)
    _teclas(w, "ZE", mod)
    assert espioes == {"tudo": 0, "sel": 0} and w.cmds == []


def test_mw_ignora_key_press_autorepeat(nova, espioes):
    w = nova()
    alvo = _alvo(w)
    for ch in ("Z", "E"):
        QApplication.sendEvent(alvo, QKeyEvent(QEvent.Type.KeyPress, K(ch), SEM, ch.lower(), True))
    assert w.despachante_atalhos.pendente() == "" and w.cmds == [] and espioes == {"tudo": 0, "sel": 0}
    _teclas(w, "Z")
    assert w.despachante_atalhos.pendente() == "Z"
    QApplication.sendEvent(alvo, QKeyEvent(QEvent.Type.KeyPress, K("E"), SEM, "e", True))
    assert w.despachante_atalhos.pendente() == "Z" and w.cmds == [] and espioes == {"tudo": 0, "sel": 0}


@pytest.mark.parametrize("campo", [QLineEdit, QDoubleSpinBox])
def test_mw_foco_em_campo_editavel_ignora(nova, espioes, campo):
    w = nova()
    ed = campo(w)
    ed.move(0, 0)
    w.show()
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w)
    ed.show()
    ed.setFocus()
    assert QApplication.focusWidget() is ed
    QTest.keyClicks(ed, "ZEVO")
    assert w.despachante_atalhos.pendente() == "" and w.cmds == []
    assert espioes == {"tudo": 0, "sel": 0} and not w.viewport_3d.navegacao.em_voo()
    if campo is QLineEdit:
        assert ed.text() == "ZEVO"


# ---------- aba Atalhos ----------

def _pref():
    from openbim_app.preferencias import carregar_preferencias
    return carregar_preferencias().atalhos


def _gravar(j, comando, codigo):
    ed = j.findChild(QWidget, f"gravador_{comando}")
    assert ed is not None, f"gravador_{comando} nao encontrado"
    ed.setFocus()
    if hasattr(ed, "selectAll"):
        ed.selectAll()
    QTest.keyClicks(ed, codigo)
    QTest.keyClick(ed, Qt.Key_Return)


def _botao(j, texto):
    bs = [b for b in j.findChildren(QPushButton) if b.text().replace("&", "") == texto]
    assert len(bs) == 1, f"botao {texto!r}: {len(bs)}"
    return bs[0]


def _aviso(j):
    return j.findChild(QLabel, "aviso_conflito")


def _fechar(j):
    j.close()  # com a janela aberta o foco real fica no gravador (campo editavel): atalhos ignorados por desenho
    j.deleteLater()


def _abrir(w):
    j = w.abrir_configuracoes("Atalhos")
    spy = []
    j.atalhos_alterados.connect(spy.append)
    return j, spy


def test_aba_codigo_livre_vale_na_hora(nova, espioes):
    w = nova()
    j, spy = _abrir(w)
    trocar, restaurar = _botao(j, "Trocar os dois"), _botao(j, "Restaurar padrão")
    assert not trocar.isEnabled()
    assert not trocar.autoDefault() and not restaurar.autoDefault()

    # Confirmar codigo inalterado nao reemite sinal nem regrava
    _gravar(j, "enquadrar_tudo", "ZE")
    assert spy == []

    # Entrada em minusculas normaliza para maiusculas (.upper())
    _gravar(j, "enquadrar_tudo", "zt")
    assert spy == [dict(TABELA, enquadrar_tudo="ZT")]
    assert w.despachante_atalhos.mapa() == spy[0] and _pref() == spy[0]
    assert j.findChild(QLineEdit, "gravador_enquadrar_tudo").text() == "ZT"
    assert (_aviso(j) is None or _aviso(j).isHidden()) and not trocar.isEnabled()
    _fechar(j)
    _teclas(w, "ZE")
    assert espioes["tudo"] == 0
    _teclas(w, "ZT")
    assert espioes["tudo"] == 1


def test_aba_conflito_inline_sem_sobrescrever(nova, espioes):
    w = nova()
    j, spy = _abrir(w)
    _gravar(j, "enquadrar_tudo", "ZS")
    av = _aviso(j)
    assert av is not None and not av.isHidden() and "ZS" in av.text()
    b = _botao(j, "Trocar os dois")
    assert b.isEnabled() and not b.isHidden()
    assert spy == [] and w.despachante_atalhos.mapa() == TABELA and _pref() == TABELA
    # Return no gravador com autoDefault=False nao aciona "Trocar os dois"
    ed = j.findChild(QLineEdit, "gravador_enquadrar_tudo")
    ed.setFocus()
    QTest.keyClick(ed, Qt.Key_Return)
    assert spy == [] and b.isEnabled()
    _fechar(j)
    _teclas(w, "ZS")
    assert espioes == {"tudo": 0, "sel": 1}  # ZS continua sendo enquadrar_selecao


def test_aba_trocar_os_dois(nova, espioes):
    w = nova()
    j, spy = _abrir(w)
    _gravar(j, "enquadrar_tudo", "ZS")
    b = _botao(j, "Trocar os dois")
    b.click()
    esperado = dict(TABELA, enquadrar_tudo="ZS", enquadrar_selecao="ZE")
    assert spy == [esperado] and w.despachante_atalhos.mapa() == esperado and _pref() == esperado
    assert j.findChild(QLineEdit, "gravador_enquadrar_tudo").text() == "ZS"
    assert j.findChild(QLineEdit, "gravador_enquadrar_selecao").text() == "ZE"
    assert not b.isEnabled()
    av = _aviso(j)
    assert av is None or av.isHidden() or not av.text()
    _fechar(j)
    _teclas(w, "ZS")
    _teclas(w, "ZE")
    assert espioes == {"tudo": 1, "sel": 1}


@pytest.mark.parametrize("ruim", ["Z", "1A", "Z1", "9"])
def test_aba_recusa_uma_letra_ou_digito(nova, espioes, ruim):
    w = nova()
    j, spy = _abrir(w)
    _gravar(j, "enquadrar_tudo", "ZS")
    assert _botao(j, "Trocar os dois").isEnabled()
    _gravar(j, "enquadrar_tudo", ruim)
    assert j.findChild(QLineEdit, "gravador_enquadrar_tudo").text() == "ZE"
    av = _aviso(j)
    assert av is not None and not av.isHidden() and bool(av.text())
    assert not _botao(j, "Trocar os dois").isEnabled()
    assert spy == [] and w.despachante_atalhos.mapa() == TABELA and _pref() == TABELA
    _fechar(j)
    _teclas(w, "ZE")
    assert espioes["tudo"] == 1


def test_aba_restaurar_padrao_aplica_e_grava(nova, espioes):
    w = nova()
    j, spy = _abrir(w)
    _gravar(j, "enquadrar_tudo", "ZT")
    assert j.findChild(QLineEdit, "gravador_enquadrar_tudo").text() == "ZT"
    assert _pref()["enquadrar_tudo"] == "ZT"
    _botao(j, "Restaurar padrão").click()
    assert spy[-1] == TABELA and w.despachante_atalhos.mapa() == TABELA
    assert j.findChild(QLineEdit, "gravador_enquadrar_tudo").text() == "ZE"
    assert not _botao(j, "Trocar os dois").isEnabled()
    assert _pref() == TABELA  # persistiu
    _fechar(j)
    _teclas(w, "ZE")
    assert espioes["tudo"] == 1


# ---------- recarga ----------

def test_recarga_zt_em_segunda_janela(nova, espioes):
    w1 = nova()
    j, _ = _abrir(w1)
    _gravar(j, "enquadrar_tudo", "ZT")
    _fechar(j)
    w1.close()
    w2 = nova()
    assert w2.despachante_atalhos.mapa() == dict(TABELA, enquadrar_tudo="ZT")
    _teclas(w2, "ZE")
    assert espioes["tudo"] == 0
    _teclas(w2, "ZT")
    assert espioes["tudo"] == 1


def test_recarga_depois_de_restaurar_padrao(nova, espioes):
    w1 = nova()
    j, _ = _abrir(w1)
    _gravar(j, "enquadrar_tudo", "ZT")
    _botao(j, "Restaurar padrão").click()
    _fechar(j)
    w1.close()
    w2 = nova()
    assert w2.despachante_atalhos.mapa() == TABELA
    _teclas(w2, "ZE")
    assert espioes["tudo"] == 1
