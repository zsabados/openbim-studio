# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ponto de entrada do aplicativo."""
import importlib
import logging
import multiprocessing
import os
import sys
import threading
import time

from PySide6.QtCore import QTimer

from . import __version__, registro
from .localidade import criar_aplicacao, numerico_ok
from .main_window import MainWindow, icone_aplicacao
from .tema import aplicar_tema

_ENV_VISIB_NATIVO = "OBIM_VISIB_NATIVO"
_OPCOES_COM_VALOR = frozenset({
    "-platform",
    "--platform",
    "-style",
    "--style",
    "-stylesheet",
    "--stylesheet",
    "-platformtheme",
    "-platformpluginpath",
    "-session",
    "-qwindowgeometry",
    "-qwindowtitle",
    "-qwindowicon",
    "-plugin",
    "-display",
    "-geometry",
})


def _extrair_arquivo_argumento(argv) -> str | None:
    """Retorna o primeiro argumento posicional (arquivo), ignorando flags."""
    it = iter(argv[1:])
    for arg in it:
        if arg == "--":
            return next(it, None) or None
        if arg in _OPCOES_COM_VALOR:
            next(it, None)
            continue
        if arg.startswith("-"):
            continue
        if arg:
            return arg
    return None


def preparar_motor_visib() -> dict[str, object]:
    """Define o motor de linhas padrao, valida o modulo nativo e aplica reserva explicita."""
    valor_env = os.environ.setdefault(_ENV_VISIB_NATIVO, "1")
    try:
        pacote = importlib.import_module("obim_geometria.processo").__package__
        visib_nativo = importlib.import_module(".visib_nativo", pacote)
        info = dict(visib_nativo.info(com_motivo=True))
    except ImportError as exc:
        motivo_imp = str(exc).strip() or type(exc).__name__
        info = {
            "ligado": valor_env == "1",
            "disponivel": False,
            "versao": None,
            "flags_fp": None,
            "motivo": motivo_imp,
        }

    if valor_env != "1":
        registro.log.info("motor de linhas: python (%s=%s)", _ENV_VISIB_NATIVO, valor_env)
        return {**info, "motivo": None, "motor": "python", "reserva": False}

    if info.get("disponivel"):
        registro.log.info(
            "motor de linhas: nativo, versao %s, flags %s",
            info.get("versao"),
            info.get("flags_fp"),
        )
        return {**info, "motivo": None, "motor": "nativo", "reserva": False}

    motivo = str(info.get("motivo") or "modulo nativo indisponivel")
    os.environ[_ENV_VISIB_NATIVO] = "0"
    registro.log.warning(
        "AVISO motor nativo indisponivel: %s; usando o motor Python (mais lento)",
        motivo,
    )
    registro._avisar(
        "Motor nativo indisponível",
        "O desenho vai sair igual, só mais devagar. Reinstale o programa para recuperar a velocidade.",
    )
    return {**info, "motivo": motivo, "motor": "python", "reserva": True}


def _linha_selftest_motor(estado: dict[str, object]) -> str:
    if estado.get("motor") == "nativo":
        return f"motor de linhas: nativo (versao {estado.get('versao')}, flags {estado.get('flags_fp')})"
    if estado.get("reserva"):
        motivo = str(estado.get("motivo") or "").replace("\r", " ").replace("\n", " ")
        return f"motor de linhas: python (reserva: {motivo})"
    return f"motor de linhas: python ({_ENV_VISIB_NATIVO}={os.environ.get(_ENV_VISIB_NATIVO, '')})"


def preferir_x11_no_wayland(env=None, plataforma=None) -> bool:
    """Linux em Wayland com XWayland: o motor nativo e o cubo de vistas só funcionam certo em X11 (PO, 03/12)."""
    env = os.environ if env is None else env
    plataforma = sys.platform if plataforma is None else plataforma
    if plataforma != "linux" or env.get("QT_QPA_PLATFORM") or not env.get("DISPLAY"):
        return False
    if env.get("XDG_SESSION_TYPE") != "wayland" and not env.get("WAYLAND_DISPLAY"):
        return False
    env["QT_QPA_PLATFORM"] = "xcb"
    return True


def _definir_app_user_model_id() -> None:
    """Define AppUserModelID no Windows para a barra de tarefas usar o icone do OpenBIM."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OpenBIM.Studio")
    except Exception:
        pass


def main(argv=None) -> int:
    # Protege a abertura em pacote congelado (Windows). No Linux e no Python comum não faz nada.
    # Quem evita a segunda janela no filho spawn é a regra do multiprocessing de não reexecutar módulos `*.__main__`.
    multiprocessing.freeze_support()
    argv = sys.argv if argv is None else argv
    selftest = "--selftest" in argv
    arquivo = _extrair_arquivo_argumento(argv)
    registro.iniciar(dialogo=not selftest)
    preferir_x11_no_wayland()
    _definir_app_user_model_id()
    app = criar_aplicacao(argv)
    aplicar_tema(app)
    registro.instalar_qt()
    motor_visib = preparar_motor_visib()  # depois da QApplication: o aviso da reserva so abre dialogo com ela
    app.setApplicationName("OpenBIM Studio")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("openbim-studio")
    icone = icone_aplicacao()
    if not icone.isNull():
        app.setWindowIcon(icone)
    if "--selftest-falha" in argv:  # só para o teste do instalador: prova que um erro na abertura fica no registro
        raise RuntimeError("falha provocada por --selftest-falha")
    window = MainWindow(mostrar_inicio=not selftest)
    if selftest:
        ok = bool(window.windowTitle()) and numerico_ok()
        registro.log.info("selftest %s", "OK" if ok else "FALHA")
        print(_linha_selftest_motor(motor_visib))
        print("OK" if ok else "FALHA")
        window.close()
        return 0 if ok else 1
    window.show()
    if arquivo is not None:
        QTimer.singleShot(0, lambda: window.abrir_argumento(arquivo))
    else:
        QTimer.singleShot(0, window.oferecer_recuperacao_sem_nome)
    rc = app.exec()
    window.aguardar_gravacoes(60.0)  # copias de gravacao terminam e se apagam antes do os._exit
    fim = time.monotonic() + 10.0
    outras = [
        t for t in threading.enumerate()
        if t is not threading.current_thread() and not isinstance(t, threading._DummyThread)
    ]
    for t in outras:
        t.join(max(0.0, fim - time.monotonic()))
    if any(t.is_alive() for t in outras):  # ainda lendo IFC: sair sem finalizar o interpretador (cai se finalizar)
        for p in multiprocessing.active_children():
            p.terminate()
        logging.shutdown()
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                try:
                    stream.flush()
                except Exception:
                    pass
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
