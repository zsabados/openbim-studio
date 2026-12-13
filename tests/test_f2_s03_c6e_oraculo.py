# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C6e (Opus; só o Opus edita): a cópia da sessão para a recarga do 3D é gravada FORA da thread da interface.
Mesmo modelo e fixture `t` do test_f2_s03_c6_oraculo.py (3D real). Medição de 13/12: gravar na UI congela 2,5 s a 30 s.
Contrato fixado (o implementador segue):
  - a cópia é gravada com `ifcopenshell.file.write` num arquivo `obim_*.ifc` do temporário do sistema (como hoje), dentro de
    `sessao.ler()` segurado PELA PRÓPRIA thread de gravação, que é um `threading.Thread` (não QThreadPool/QThread: essas aparecem
    como _DummyThread e não dá para conferir que terminaram). Vale nos DOIS lugares que gravam cópia (_recarregar_3d e
    _iniciar_recarga_anterior), e em qualquer outro que venha a gravar `obim_*`;
  - durante a gravação a barra de estado mostra self.tr("Atualizando o desenho 3D..."), que some quando o 3D fica pronto;
  - erro na gravação: a cópia parcial é apagada, o 3D fica como estava, nada de QMessageBox, e a barra mostra
    self.tr("Não foi possível atualizar o desenho 3D.");
  - escrita do modelo durante a gravação (apagar peça, Ctrl+Z) é recusada pela trava de hoje (ModeloOcupado, espera 0,2 s) e a tela
    avisa "Modelo ocupado"; terminada a gravação, a escrita volta a funcionar;
  - troca de projeto, troca cancelada, fechar projeto e fechar a janela durante a gravação: nada trava, a cópia some, nenhum
    leitor fica preso na sessão, a thread termina, nenhuma exceção escapa; a cópia velha nunca é aberta depois da saída.
  Barra = statusBar().currentMessage() mais os textos dos QLabel da barra (vale showMessage ou rótulo).
Escolhas (mais simples): "cancelar" = cancelar a troca de projeto (cancelar_abertura, padrão do c6d); limite de resposta da UI
  0,5 s (não 0,2 s: CI do Windows oscila), com a gravação presa 2,5 s; o 3D não é conferido durante a gravação.
Mutantes mentais (cada um cai em pelo menos um teste):
  M1 gravar na thread da UI (ou só em _recarregar_3d e esquecer _iniciar_recarga_anterior): test_1 (tempo, ticks, thread) e
     _fim (nenhuma gravação na thread principal) no caso "cancelar", que redesenha o anterior por cópia;
  M2 soltar o ler() antes de gravar (cópia sem trava): test_1 (leitores >= 1 durante a gravação) e test_2 (apagar passaria);
  M3 não apagar a cópia parcial no erro / mostrar QMessageBox / calar: test_3;
  M4 não recusar a escrita (gravar fora da trava, ou escrever com a cópia velha): test_2;
  M5 não tratar troca/cancelar/fechar (cópia sobra, leitor preso, cópia velha aberta no projeto novo) ou esperar a gravação
     terminar dentro de close/troca/fechar (UI presa até 30 s): test_4 (a gravação tem de seguir em curso depois da chamada)."""
import sys
import tempfile
import threading
import time
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel

import openbim_app.autosave as AS
from test_f1_s08_c6a2_oraculo_a import _aguardar, _descartar_ao_fechar, _responder_dialogo
from test_f2_s03_c6_oraculo import N, montar, t  # noqa: F401  (fixture)
from test_f2_s03_c6c_oraculo import _copias_tmp

ATUALIZANDO, FALHOU, OCUPADO = "Atualizando o desenho 3D", "Não foi possível atualizar o desenho 3D", "Modelo ocupado"


class _Grav:
    """Troca ifcopenshell.file.write só para `obim_*`: registra thread e trava, prende até `liberar` (no máximo 2,5 s)."""

    def __init__(self, sessao):
        self.sessao, self.liberar, self.regs, self.saidas, self.erro = sessao, threading.Event(), [], 0, False

    def __call__(self, real, arq, caminho, *a, **k):
        if not Path(str(caminho)).name.startswith("obim_"):
            return real(arq, caminho, *a, **k)
        th = threading.current_thread()
        self.regs.append({"th": th, "main": th is threading.main_thread(), "caminho": str(caminho), **self.sessao.estado()})
        try:
            if self.erro:
                Path(caminho).write_text("ISO-10303-21;\nparcial")
                raise OSError("disco cheio (simulado)")
            self.liberar.wait(2.5)
            return real(arq, caminho, *a, **k)
        finally:
            self.saidas += 1


@pytest.fixture
def grav(t, monkeypatch):
    erros = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: erros.append(a))
    monkeypatch.setattr(threading, "excepthook", lambda a: erros.append(a))
    g = _Grav(t.w.projeto.sessao)
    real = ifcopenshell.file.write
    monkeypatch.setattr(ifcopenshell.file, "write", lambda arq, c, *a, **k: g(real, arq, c, *a, **k))
    g.erros, g.antes = erros, _copias_tmp()
    yield g
    g.liberar.set()
    for r in g.regs:
        if r["th"].is_alive() and not r["main"] and not isinstance(r["th"], threading._DummyThread):
            r["th"].join(10)
    for c in _copias_tmp() - g.antes:  # não deixa lixo na máquina mesmo falhando
        Path(c).unlink(missing_ok=True)


def _barra(w):
    sb = w.statusBar()
    return " | ".join([sb.currentMessage(), *(x.text() for x in sb.findChildren(QLabel) if x.isVisibleTo(w))])


def _gravando(g):  # a gravação começou e ainda não terminou
    return bool(g.regs) and g.saidas < len(g.regs)


def _fim(t, g):
    """Regras (a) e (e) do C6: tudo solto, nenhuma cópia sobra, nenhuma gravação na UI, nenhuma exceção."""
    g.liberar.set()
    assert not [r for r in g.regs if r["main"]], f"gravou cópia na thread da interface: {[r['caminho'] for r in g.regs]}"
    for r in g.regs:
        assert not isinstance(r["th"], threading._DummyThread), "use threading.Thread (contrato), não QThread/QThreadPool"
        r["th"].join(10)
        assert not r["th"].is_alive(), "thread de gravação continua viva"
    assert _aguardar(lambda: g.saidas == len(g.regs), 10)
    t.ocioso()
    sobra = [r["caminho"] for r in g.regs if Path(r["caminho"]).exists()] + sorted(_copias_tmp() - g.antes)
    assert not sobra, f"cópia sobrou em disco: {sobra}"
    assert g.sessao.estado()["leitores"] == 0, "leitor preso na sessão"
    assert not g.erros, f"exceção escapou: {g.erros}"


def test_1_ui_responde_durante_a_gravacao_e_barra_avisa(t, grav):
    g, z0, ticks = t.g, t.mundo("A")[0][2], []
    tm = QTimer()
    tm.timeout.connect(lambda: ticks.append(time.monotonic()))
    tm.start(20)
    t0 = time.monotonic()
    t.plano(N.MudarCota(g["Terreo"], 1.0, False))
    dt = time.monotonic() - t0
    assert dt < 0.5, f"interface congelou {dt:.2f} s mudando a cota (gravação da cópia na thread da UI)"
    assert t.avisos == [1], "niveis_mudaram emitido"
    assert _aguardar(lambda: bool(grav.regs), 3), "controle: a cópia foi gravada"
    r = grav.regs[0]
    assert not r["main"], "cópia gravada na thread da interface"
    assert r["leitores"] >= 1 and r["escritor"] is None, f"gravação sem sessao.ler() segurado: {r}"
    n = len(ticks)
    _aguardar(lambda: False, 0.3)
    assert _gravando(grav), "controle: gravação ainda presa"
    assert t.w.projeto.sessao.estado()["leitores"] >= 1, "gravação sem sessao.ler() segurado"
    assert len(ticks) - n >= 5, f"laço de eventos parado durante a gravação: {len(ticks) - n} ticks em 0,3 s"
    assert ATUALIZANDO in _barra(t.w), f"barra sem aviso durante a gravação: {_barra(t.w)!r}"
    grav.liberar.set()
    t.ocioso(2)
    tm.stop()
    assert abs(t.mundo("A")[0][2] - (z0 + 1.0)) < 1e-3, "3D recarregado com a cota nova"
    assert ATUALIZANDO not in _barra(t.w), f"aviso ficou na barra: {_barra(t.w)!r}"
    _fim(t, grav)


def test_2_escrita_recusada_durante_a_gravacao_e_volta_depois(t, grav):
    g = t.g
    t.plano(N.MudarCota(g["Terreo"], 1.0, False))
    assert _aguardar(lambda: _gravando(grav), 3), "controle: gravação em curso (fora da UI)"
    t0 = time.monotonic()
    t.w.apagar_guids([g["D"]])
    assert time.monotonic() - t0 < 0.5, "apagar travou a interface esperando a gravação"
    assert OCUPADO in _barra(t.w), f"recusa não avisada: {_barra(t.w)!r}"
    with t.w.projeto.sessao.ler(espera=1.0) as a:
        assert t.w._existe(a, g["D"]), "peça apagada durante a gravação (escrita não foi recusada)"
    t.w.action_desfazer.trigger()  # Ctrl+Z logo depois de mudar a cota: a escrita mais provável
    assert _gravando(grav), "controle: ainda gravando"
    with t.w.projeto.sessao.ler(espera=1.0) as a:
        assert {n.nome: n.cota for n in N.ler_niveis(a)}["Terreo"] == 1.0, "Ctrl+Z escreveu durante a gravação"
    grav.liberar.set()
    t.ocioso(2)
    t.w.apagar_guids([g["D"]])
    with t.w.projeto.sessao.ler(espera=1.0) as a:
        assert not t.w._existe(a, g["D"]), "depois da gravação a escrita volta a funcionar"
    _fim(t, grav)


def test_3_erro_na_gravacao_apaga_parcial_mantem_3d_sem_dialogo(t, grav):
    g, z0 = t.g, t.mundo("A")[0][2]
    grav.erro = True
    t.w.show_error_dialogs = True
    with _responder_dialogo(lambda _b, bs: bs[0] if bs else "ESC") as vistos:
        t.plano(N.MudarCota(g["Terreo"], 1.0, False))
        assert _aguardar(lambda: grav.saidas >= 1, 5), "controle: gravação tentada"
        assert _aguardar(lambda: FALHOU in _barra(t.w), 5), f"falha não avisada na barra: {_barra(t.w)!r}"
    assert vistos == [] and t.w.last_error is None, f"diálogo bloqueante na falha: {vistos} {t.w.last_error}"
    assert ATUALIZANDO not in _barra(t.w)
    assert len(t.ab) == 1 and len(t.vp._caixas) == 3 and abs(t.mundo("A")[0][2] - z0) < 1e-3, "3D mantém o desenho anterior"
    _fim(t, grav)


@pytest.mark.parametrize("modo", ["troca", "cancelar", "fechar_projeto", "fechar_janela"])
def test_4_sair_durante_a_gravacao(t, grav, tmp_path, monkeypatch, modo):
    outra = tmp_path / "obra2" / "Outra.ifc"
    outra.parent.mkdir()
    montar(outra)
    z0 = t.mundo("A")[0][2]
    if modo == "cancelar":
        def abrir(*a, **k):
            time.sleep(3.0)
            raise RuntimeError("não chega aqui: cancelada")
        monkeypatch.setattr(AS, "abrir_projeto", abrir)
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    assert _aguardar(lambda: bool(grav.regs), 3) and not grav.regs[0]["main"], "cópia gravada na thread da interface"
    assert _gravando(grav), "controle: saída começa com a gravação em curso"
    n = len(t.ab)
    if modo in ("troca", "cancelar"):
        t.w.abrir_projeto_ui(str(outra), ja_confirmado=True)
        if modo == "cancelar":
            _aguardar(lambda: False, 0.3)
            assert t.w.cancelar_abertura(), "controle: havia abertura cancelável"
    elif modo == "fechar_projeto":
        t.w._fechar_projeto_atual()
    else:
        with _descartar_ao_fechar():
            t.w.close()
    assert _gravando(grav), f"{modo}: a interface esperou a gravação terminar (travou)"
    grav.liberar.set()
    assert _aguardar(lambda: not t.w.abertura_em_curso(), 20), "abertura travou"
    if modo == "cancelar":
        _aguardar(lambda: False, 2.5)  # redesenho do anterior pela cópia da sessão (c6d)
    _fim(t, grav)
    if modo == "troca":
        assert Path(t.w.projeto.caminho).resolve() == outra.resolve() and set(t.vp._caixas) == {t.g[x] for x in "ABD"}
        assert not [c for c, _ in t.ab[n:] if Path(c).name.startswith("obim_")], "cópia velha aberta depois da troca"
    elif modo == "cancelar":
        assert Path(t.w.projeto.caminho).resolve() == t.casa.resolve(), "fica o projeto anterior"
        assert abs(t.mundo("A")[0][2] - (z0 + 1.0)) < 1e-3, "regra (d): anterior redesenhado pela sessão"
    else:
        assert not [c for c, _ in t.ab[n:] if Path(c).name.startswith("obim_")], "cópia aberta depois de fechar"
        assert t.w.projeto is None
