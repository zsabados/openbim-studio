# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C8b parte 1 (sonnet): janela do tipo de parede (spec F2-S04 §5.2, §3.5, decisoes 14 e 19). Hoje: ModuleNotFoundError.
Painel e ler com espera: test_f2_s04_c8b2_oraculo. So le cartao+spec+este teste.
CONTRATO. Modulo novo `openbim_app.dialogo_tipo_parede`: `DialogoTipoParede(QDialog)`, nunca levanta (nem no construtor):
  DialogoTipoParede(sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None)
  tipo = GlobalId de IfcWallType (modo editar) ou None (modo novo). unidade = (simbolo, metros por unidade, casas) como no painel.
  Widgets: edt_nome, edt_espessura (QLineEdit; texto = unidades.numero(esp_m/mpu, simbolo, casas), sem simbolo), cmb_material (QComboBox
  editavel; itens = nomes dos IfcMaterial do arquivo, sem repetir; texto = material do tipo), btn_ok, btn_cancelar, lbl_erro (QLabel).
  Novo: nome vazio, espessura 0,15 m na unidade, material vazio. `valido` (bool): False (btn_ok desligado, lbl_erro com texto) se tipo
  nao e IfcWallType de 1 camada ou o modelo esta ocupado (leitura com ler(espera=0.5): nao trava a tela).
  btn_ok.clicked = ok(): le os campos; erro = nada grava, a janela fica aberta (result != Accepted), lbl_erro com texto, e
  property("invalido") True no campo culpado (edt_nome: vazio ou repetido entre IfcWallType, sem contar o proprio tipo; edt_espessura:
  nao numero, nan, inf, 1e400, ou fora de 0,01 a 2,00 m; o limite vale so se o texto mudou: texto igual ao exibido mantem a espessura
  exata do arquivo, sem arredondar); campo corrigido volta a False. Material vazio: lbl_erro. Modelo ocupado ou ParedeInvalida: `avisar(texto)`.
  Editar: `paredes.editar_tipo` em 1 passo "Editar tipo de parede"; `.resumo` = Resumo (None se nada mudou). Com espessura mudada e
  paredes travadas: `confirmar(lista)` (lista = [(nome da parede, nome do nivel)], uma por travada) -> bool; False = Desistir: nada
  grava e a janela fica aberta; True = continuar_travadas=True. O padrao e QMessageBox com botoes "Continuar" (aceita) e "Desistir",
  lista no texto ou no detalhe. Novo: `paredes.criar_tipo` (passo "Criar tipo de parede"); `.guid_tipo` = GlobalId do tipo (novo ou editado)."""
import threading
import time
from collections import Counter

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from openbim_app import paredes, unidades
from test_f2_s04_c2a_oraculo import _travada, ida_e_volta, intacto
from test_f2_s04_c8a_oraculo import CM, FAB, _parede, m, qapp  # noqa: F401  (m = fixture)
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)


@pytest.fixture(autouse=True)
def _app(qapp):  # QApplication viva em todo teste (janelas)
    return qapp

UNIDADES = [("m", 2), ("cm", 1), ("mm", 0), ("ft", 3), ("in", 2)]


def _tipo(m, nome=FAB[0]):
    with m.s.ler() as f:
        return next(t.GlobalId for t in f.by_type("IfcWallType") if t.Name == nome)


class D:
    def __init__(self, m, tipo, unidade=CM, resp=True):
        from openbim_app.dialogo_tipo_parede import DialogoTipoParede
        self.avisos, self.perguntas, self.resp, self.m = [], [], resp, m
        self.w = DialogoTipoParede(m.s, m.h, unidade, tipo=tipo, avisar=self.avisos.append, confirmar=self._conf)

    def _conf(self, lista):
        self.perguntas.append(Counter(lista))
        return self.resp

    def ok(self, nome=None, esp=None, mat=None):
        w = self.w
        for ed, t in ((w.edt_nome, nome), (w.edt_espessura, esp)):
            if t is not None:
                ed.setText(t)
        if mat is not None:
            w.cmb_material.setCurrentText(mat)
        w.btn_ok.click()
        return w.result() == QDialog.DialogCode.Accepted


@pytest.mark.parametrize("simbolo,casas", UNIDADES)
def test_editar_unidades_e_um_passo(m, simbolo, casas):
    mpu, u = unidades.metros_por(simbolo), (simbolo, unidades.metros_por(simbolo), casas)
    w, tp = _parede(m), _tipo(m)
    d, antes, n = D(m, tp, u), m.foto(), len(m.h._lh)
    assert d.w.valido and d.w.edt_nome.text() == FAB[0] and d.w.cmb_material.currentText() == FAB[1]
    assert d.w.edt_espessura.text() == unidades.numero(0.15 / mpu, simbolo, casas)
    itens = [d.w.cmb_material.itemText(i) for i in range(d.w.cmb_material.count())]
    with m.s.ler() as f:
        assert sorted(itens) == sorted({x.Name for x in f.by_type("IfcMaterial")}) and FAB[1] in itens
    txt = unidades.numero(0.2 / mpu, simbolo, casas) + " " + simbolo
    assert d.ok("Novo nome", txt, "Concreto") and not d.perguntas and not d.avisos
    esp = unidades.ler_comprimento(txt, simbolo) * mpu
    assert len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == "Editar tipo de parede" and d.w.resumo.alterados and d.w.guid_tipo == tp
    with m.s.ler() as f:
        t = f.by_guid(tp)
        assert t.Name == "Novo nome" and paredes._esp(f, t) == pytest.approx(esp, abs=1e-9)
        assert paredes._camada(t)[1].Material.Name == "Concreto" and paredes.ler(f, w).espessura == pytest.approx(esp, abs=1e-9)
    ida_e_volta(m, antes, m.foto())


def test_sem_mudar_espessura_nao_arredonda_nem_pergunta(m):  # 12,3 cm exibido; o arquivo guarda 0,1234 m
    w = _parede(m)
    paredes.editar_tipo(m.s, m.h, _tipo(m), FAB[0], 0.1234, FAB[1])
    _travada(m, m.f.by_guid(w))
    d, n = D(m, _tipo(m)), len(m.h._lh)
    assert d.w.edt_espessura.text() == "12,3" and d.ok("Outro nome") and not d.perguntas and len(m.h._lh) == n + 1
    t2 = _tipo(m, "Outro nome")
    with m.s.ler() as f:
        assert paredes._esp(f, f.by_guid(t2)) == pytest.approx(0.1234, abs=1e-9)
    d = D(m, t2, resp=False)
    assert not d.ok(esp="12,4") and len(d.perguntas) == 1 and len(m.h._lh) == n + 1  # espessura mudou: pergunta (Desistir)


def _casa_com_travadas(m):
    a, t1, t2 = _parede(m), _parede(m, p1=(0.0, 1.0), p2=(3.0, 1.0)), _parede(m, "Cobertura", p1=(0.0, 2.0), p2=(3.0, 2.0))
    _travada(m, m.f.by_guid(t1))
    _travada(m, m.f.by_guid(t2))
    return a, t1, t2


def test_travadas_desistir_nao_grava_continuar_grava_um_passo(m):
    a, t1, t2 = _casa_com_travadas(m)
    d, antes, n = D(m, _tipo(m), resp=False), m.foto(), len(m.h._lh)
    assert not d.ok(esp="20") and d.perguntas == [Counter({(FAB[0], "Térreo"): 1, (FAB[0], "Cobertura"): 1})]
    intacto(m, antes, n)
    assert not d.avisos  # Desistir nao e erro
    d.resp = True
    assert d.ok() and len(d.perguntas) == 2 and len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == "Editar tipo de parede"
    with m.s.ler() as f:
        assert paredes.ler(f, a).espessura == pytest.approx(0.2)
        assert {x.Name for x in f.by_type("IfcWallType")} == {FAB[0], FAB[0] + " (espessura antiga)"}
    ida_e_volta(m, antes, m.foto())


@pytest.mark.parametrize("botao,grava", [("Desistir", False), ("Continuar", True)])
def test_caixa_padrao(m, monkeypatch, botao, grava):
    from openbim_app.dialogo_tipo_parede import DialogoTipoParede
    _casa_com_travadas(m)
    vistos = []

    def exec_(self):
        vistos.append(([b.text() for b in self.buttons()], self.text() + self.detailedText()))
        next(b for b in self.buttons() if b.text() == botao).click()
        return 0
    monkeypatch.setattr(QMessageBox, "exec", exec_)
    w, antes, n = DialogoTipoParede(m.s, m.h, CM, tipo=_tipo(m)), m.foto(), len(m.h._lh)
    w.edt_espessura.setText("20")
    w.btn_ok.click()
    (bots, txt), = vistos
    assert {"Continuar", "Desistir"} <= set(bots) and "Térreo" in txt and "Cobertura" in txt
    assert (len(m.h._lh) == n + 1) is grava and (w.result() == QDialog.DialogCode.Accepted) is grava


def test_novo_tipo(m):
    _parede(m)
    d, antes, n = D(m, None), m.foto(), len(m.h._lh)
    assert d.w.valido and d.w.edt_nome.text() == "" and d.w.edt_espessura.text() == "15,0" and d.w.cmb_material.currentText() == ""
    assert not d.ok("Parede 20 cm", "20", "")  # material vazio
    assert d.w.lbl_erro.text() and len(m.h._lh) == n
    assert d.ok(mat="Concreto") and len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == "Criar tipo de parede"
    with m.s.ler() as f:
        [t] = [x for x in f.by_type("IfcWallType") if x.Name == "Parede 20 cm"]
        assert d.w.guid_tipo == t.GlobalId and paredes._esp(f, t) == pytest.approx(0.2) and paredes._camada(t)[1].Material.Name == "Concreto"
    ida_e_volta(m, antes, m.foto())


@pytest.mark.parametrize("modo", ["novo", "editar"])
@pytest.mark.parametrize("esp", ["0", "-5", "0,5", "300", "200,1", "nan", "inf", "1e400", "abc", "", " "])
def test_espessura_invalida_nao_grava(m, modo, esp):
    _parede(m)
    d, antes, n = D(m, None if modo == "novo" else _tipo(m)), m.foto(), len(m.h._lh)
    assert not d.ok("Parede X", esp, "Alvenaria") and d.w.edt_espessura.property("invalido") is True and d.w.lbl_erro.text()
    intacto(m, antes, n)
    assert d.ok(esp="20" if modo == "novo" else "1") and d.w.edt_espessura.property("invalido") is False  # 1 cm = limite de baixo (0,01 m)


@pytest.mark.parametrize("nome", ["", "   ", "Parede 15 cm", "  Parede 15 cm ", "x" * 256])
def test_nome_invalido_nao_grava(m, nome):
    _parede(m)
    t2 = paredes.criar_tipo(m.s, m.h, "Parede 25 cm", 0.25, "Alvenaria")
    antes, n = m.foto(), len(m.h._lh)
    d = D(m, t2)
    assert not d.ok(nome) and d.w.edt_nome.property("invalido") is True and d.w.lbl_erro.text()
    intacto(m, antes, n)
    assert d.ok("Parede 25 cm ") and len(m.h._lh) == n and d.w.resumo is None  # o proprio nome nao e repetido; nada muda: sem passo


def test_tipo_invalido_e_modelo_ocupado(m):
    w = _parede(m)
    for t in ("0" * 22, w, "", 5):
        d = D(m, t)
        assert d.w.valido is False and not d.w.btn_ok.isEnabled() and d.w.lbl_erro.text()
    tp = _tipo(m)
    d, antes, n = D(m, tp), m.foto(), len(m.h._lh)
    solta, preso = threading.Event(), threading.Event()

    def segura():
        with m.s.escrever():
            preso.set()
            solta.wait(5)
    th = threading.Thread(target=segura, daemon=True)
    th.start()
    preso.wait(2)
    try:
        t0 = time.monotonic()
        assert not d.ok(esp="20") and len(d.avisos) == 1 and time.monotonic() - t0 < 1.5  # espera curta, sem levantar
        t0 = time.monotonic()
        assert D(m, tp).w.valido is False and time.monotonic() - t0 < 1.5
    finally:
        solta.set()
        th.join()
    intacto(m, antes, n)
