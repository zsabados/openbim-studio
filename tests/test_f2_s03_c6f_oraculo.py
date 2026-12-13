# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C6f (Opus; só o Opus edita): conserto da revisão Opus que reprovou o C6e (2229875).
Mesma fixture `t` do c6 (3D real) e gravação presa `grav` do c6e. Contrato fixado (o implementador segue):
  1. cancelar a troca com a gravação da cópia presa NÃO congela (< 0,5 s) e o estado da lateral (câmera, corte) do anterior
     fica guardado para a recarga (_estado_inicial_pendente não é None):
     ler o necessário (estado da lateral) ANTES de iniciar a gravação em _iniciar_recarga_anterior, ou sem esperar a thread;
  2. MainWindow.aguardar_gravacoes(limite_s: float) -> bool: junta a(s) thread(s) de cópia (inclusive as já canceladas),
     True se terminaram no limite; terminada, a cópia de gravação cancelada já sumiu do disco (sem laço de eventos).
     main.py chama window.aguardar_gravacoes(60...) depois de app.exec() e ANTES do join genérico de 10 s e do os._exit;
  3. thread de gravação: em todo ramo sem emit a cópia é apagada (cancelar entre as duas conferências não deixa sobra);
  4. na recarga do anterior com gravação em curso a barra mostra "Atualizando o desenho 3D..." (não é limpa por
     _religar_paineis_projeto_atual).
Fora do oráculo (só registro): itens 5 e 6 do revisor.
Mutantes mentais: M1 escrever(espera) depois de _gravar_copia: test_1; M2 aguardar só a gravação corrente (_grav_cancel,
  que o fechar zera) ou não apagar a cópia na thread: test_2a; M3 sem chamada no main.py ou depois do 10 s: test_2b;
  M4 conferir cancel duas vezes sem apagar no ramo sem emit: test_3; M5 clearMessage depois do showMessage: test_4."""
import inspect
import re
import threading
import time
import types

import openbim_app.autosave as AS
import openbim_app.main as M
import openbim_app.main_window as MW
from test_f1_s08_c6a2_oraculo_a import _aguardar, _descartar_ao_fechar
from test_f2_s03_c6_oraculo import N, montar, t  # noqa: F401  (fixture)
from test_f2_s03_c6c_oraculo import _copias_tmp
from test_f2_s03_c6e_oraculo import ATUALIZANDO, _barra, _fim, _gravando, grav  # noqa: F401  (fixture)


def _cancelar_preso(t, grav, tmp_path, monkeypatch):
    """Cota muda (cópia presa); troca para Outra (abre lento); cancela. Devolve o tempo do cancelar."""
    outra = tmp_path / "obra2" / "Outra.ifc"
    outra.parent.mkdir()
    montar(outra)

    def abrir(*a, **k):
        time.sleep(3.0)
        raise RuntimeError("não chega aqui: cancelada")
    monkeypatch.setattr(AS, "abrir_projeto", abrir)
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    assert _aguardar(lambda: _gravando(grav), 3), "controle: gravação presa em curso"
    t.w.abrir_projeto_ui(str(outra), ja_confirmado=True)
    _aguardar(lambda: False, 0.3)
    t0 = time.monotonic()
    assert t.w.cancelar_abertura(), "controle: havia abertura cancelável"
    return time.monotonic() - t0


def test_1_cancelar_com_gravacao_presa_nao_congela_e_guarda_estado_do_anterior(t, grav, tmp_path, monkeypatch):
    dt = _cancelar_preso(t, grav, tmp_path, monkeypatch)
    assert dt < 0.5, f"cancelar congelou {dt:.2f} s (escrever() esperando o ler() da gravação)"
    # câmera/corte do anterior são reaplicados por _aplicar_estado_3d_pendente quando o 3D carregar: o estado tem de estar
    # guardado (o 3D não carrega enquanto a gravação está presa, então nada o consumiu ainda)
    assert t.w._estado_inicial_pendente is not None, "estado (câmera, corte) do anterior perdido: ModeloOcupado na leitura"
    _fim(t, grav)


def test_4_barra_avisa_atualizando_na_recarga_do_anterior(t, grav, tmp_path, monkeypatch):
    _cancelar_preso(t, grav, tmp_path, monkeypatch)
    _aguardar(lambda: False, 0.1)
    assert _gravando(grav), "controle: gravação da recarga do anterior em curso"
    assert ATUALIZANDO in _barra(t.w), f"barra sem aviso na recarga do anterior: {_barra(t.w)!r}"
    _fim(t, grav)


def test_2a_aguardar_gravacoes_junta_thread_e_copia_some(t, grav):
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    assert _aguardar(lambda: _gravando(grav), 3), "controle: gravação presa em curso"
    with _descartar_ao_fechar():
        t.w.close()
    aguardar = getattr(t.w, "aguardar_gravacoes", None)
    assert callable(aguardar), "contrato: MainWindow.aguardar_gravacoes(limite_s) -> bool ausente"
    t0 = time.monotonic()
    r = aguardar(0.3)
    dt = time.monotonic() - t0
    assert r is False and 0.25 <= dt < 1.0, f"gravação presa: devolve False no limite ({r!r} em {dt:.2f} s)"
    grav.liberar.set()
    assert aguardar(5.0) is True, "liberada: devolve True"
    assert not any(r["th"].is_alive() for r in grav.regs), "thread de gravação viva depois de aguardar True"
    assert not (_copias_tmp() - grav.antes), "cópia sobrou em disco (antes do os._exit, sem laço de eventos)"
    _fim(t, grav)


def test_2b_main_aguarda_gravacoes_60s_antes_do_join_e_exit():
    src = inspect.getsource(M.main)
    m = re.search(r"aguardar_gravacoes\(\s*60", src)
    assert m, "main.py não chama window.aguardar_gravacoes(60...) no fechamento"
    i = m.start()
    assert src.index("app.exec()") < i < src.index("+ 10.0") and i < src.index("os._exit"), \
        "aguardar_gravacoes deve vir depois de app.exec() e antes do join de 10 s e do os._exit"


class _EventCorrida(threading.Event):
    """1ª conferência fora da thread principal devolve False e o cancelar chega logo depois (pior interleaving)."""

    def __init__(self):
        super().__init__()
        self._primeira = True

    def is_set(self):
        if self._primeira and threading.current_thread() is not threading.main_thread():
            self._primeira = False
            self.set()
            return False
        return super().is_set()


def test_3_cancelar_entre_as_conferencias_nao_deixa_copia(t, grav, monkeypatch):
    grav.liberar.set()
    monkeypatch.setattr(MW, "threading", types.SimpleNamespace(**{**vars(threading), "Event": _EventCorrida}))
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    assert _aguardar(lambda: bool(grav.regs), 3), "controle: a cópia foi gravada"
    grav.regs[0]["th"].join(10)
    assert not grav.regs[0]["th"].is_alive()
    _aguardar(lambda: False, 0.5)
    sobra = sorted(_copias_tmp() - grav.antes)
    assert not sobra, f"cancelar entre as duas conferências deixou a cópia em disco: {sobra}"
