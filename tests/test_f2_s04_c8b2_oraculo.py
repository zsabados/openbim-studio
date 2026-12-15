# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C8b parte 2 (sonnet): painel da parede abre a janela do tipo e le sem travar a tela (spec §5.1, §5.2).
Janela em si: test_f2_s04_c8b_oraculo. So le cartao+spec+este teste. Hoje: AttributeError / tela travada ate o fim da escrita.
CONTRATO (so `openbim_app.painel_parede`; main_window nao muda: os sinais editar_tipo_pedido/novo_tipo_pedido sao tratados dentro do painel).
  O painel liga os proprios sinais: editar_tipo_pedido(guid) e novo_tipo_pedido() (emitidos pelos botoes ou direto) criam
  `DialogoTipoParede(sessao, historico, unidade, tipo=guid | None, parent=painel)` (nome buscado em painel_parede na hora; sessao,
  historico e unidade do ultimo `mostrar`), chamam `exec()`; se aceito (exec() == Accepted) e `dialogo.resumo` nao e None, emite
  editou(resumo); depois refaz o painel (mostrar de novo: lista de tipos nova). Sem `mostrar` valido (limpar() ou parede travada ou
  sinal sem contexto): nenhuma janela e nenhuma excecao.
  Leitura sem espera na tela (revisao do C8a2): `mostrar` le o arquivo com ler(espera=0.5); ModeloOcupado = esconde o painel, seta
  None, devolve False (nunca trava a thread da tela mais que ~0,5 s). Vale tambem para a lista de tipos (parede_opcoes.ler_tipos pode ganhar
  `espera`, ou o painel le os tipos dentro da mesma leitura; o teste so mede o painel)."""
import threading
import time

import pytest
from PySide6.QtWidgets import QDialog

from openbim_app import paredes
from test_f2_s04_c8a_oraculo import FAB, P, _parede, m, qapp  # noqa: F401  (m = fixture)
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)


@pytest.fixture(autouse=True)
def _app(qapp):  # QApplication viva em todo teste (janelas)
    return qapp

SENT = object()


class Falso:  # no lugar da janela: registra o pedido e roda um efeito no arquivo
    chamadas, ret, resumo, efeito = [], 1, None, staticmethod(lambda: None)

    def __init__(self, *a, **k):
        Falso.chamadas.append((a, k))
        self.resumo = Falso.resumo

    def exec(self):
        Falso.efeito()
        return Falso.ret


@pytest.fixture
def pf(m, monkeypatch):
    from openbim_app import painel_parede
    monkeypatch.setattr(painel_parede, "DialogoTipoParede", Falso)
    Falso.chamadas, Falso.ret, Falso.resumo, Falso.efeito = [], 1, None, staticmethod(lambda: None)
    return P(m, _parede(m))


def _nomes(p):
    return [p.w.cmb_tipo.itemText(i) for i in range(p.w.cmb_tipo.count())]


def test_botoes_abrem_a_janela_e_refrescam(pf, m):
    p = pf
    tipo = p.w.cmb_tipo.currentData()
    Falso.efeito, Falso.resumo = staticmethod(lambda: paredes.criar_tipo(m.s, m.h, "Parede 30 cm", 0.3, "Alvenaria")), SENT
    p.w.btn_editar_tipo.click()
    (a, k), = Falso.chamadas
    assert a[:3] == (m.s, m.h, p.u) and k == {"tipo": tipo, "parent": p.w} and p.res == [SENT]
    assert "Parede 30 cm" in _nomes(p)  # refez a lista
    Falso.chamadas.clear()
    Falso.efeito, Falso.resumo = staticmethod(lambda: paredes.criar_tipo(m.s, m.h, "Parede 40 cm", 0.4, "Alvenaria")), None
    p.res.clear()
    p.w.btn_novo_tipo.click()
    (a, k), = Falso.chamadas
    assert k["tipo"] is None and k["parent"] is p.w and p.res == [] and "Parede 40 cm" in _nomes(p)  # novo tipo: sem Resumo, lista nova
    p.w.editar_tipo_pedido.emit(tipo)  # o sinal direto faz o mesmo
    assert len(Falso.chamadas) == 2 and Falso.chamadas[1][1]["tipo"] == tipo


def test_recusado_nao_emite_e_sem_contexto_nao_abre(pf):
    p = pf
    Falso.ret, Falso.resumo = 0, SENT
    p.w.btn_editar_tipo.click()
    assert len(Falso.chamadas) == 1 and p.res == []  # Cancelar: sem editou
    p.w.limpar()
    p.w.editar_tipo_pedido.emit("abc")
    p.w.novo_tipo_pedido.emit()
    assert len(Falso.chamadas) == 1


def test_janela_real_pelo_painel(m, monkeypatch):
    from openbim_app.dialogo_tipo_parede import DialogoTipoParede

    def exec_(self):
        self.edt_espessura.setText("20")
        self.btn_ok.click()
        return int(self.result())
    monkeypatch.setattr(DialogoTipoParede, "exec", exec_)
    p = P(m, _parede(m))
    n, setas = len(m.h._lh), len(p.seta)
    p.w.btn_editar_tipo.click()
    assert len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == "Editar tipo de parede" and len(p.res) == 1 and p.res[0].alterados
    assert p.geo().espessura == pytest.approx(0.2) and len(p.seta) > setas and not p.w.isHidden()
    assert p.w.cmb_tipo.currentText() == FAB[0]


def test_mostrar_nao_trava_a_tela(m):
    p = P(m, _parede(m))
    solta, preso = threading.Event(), threading.Event()

    def segura():
        with m.s.escrever():
            preso.set()
            solta.wait(2.5)
    th = threading.Thread(target=segura, daemon=True)
    th.start()
    preso.wait(2)
    try:
        t0 = time.monotonic()
        assert p.mostrar() is False and time.monotonic() - t0 < 1.2
        assert p.w.isHidden() and p.seta[-1] is None
    finally:
        solta.set()
        th.join()
    assert p.mostrar() is True and not p.w.isHidden() and p.seta[-1] is not None
