# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S02-N11: em Wayland (com XWayland) no Linux o app abre em X11, salvo escolha do usuario."""
import pytest

from openbim_app.main import preferir_x11_no_wayland as f


@pytest.mark.parametrize("env,plat,esperado,final", [
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, "linux", True, "xcb"),
    ({"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}, "linux", True, "xcb"),
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0", "QT_QPA_PLATFORM": "wayland"}, "linux", False, "wayland"),
    ({"XDG_SESSION_TYPE": "wayland"}, "linux", False, None),  # sem XWayland
    ({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}, "linux", False, None),
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, "win32", False, None),
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, "darwin", False, None),
])
def test_regra(env, plat, esperado, final):
    assert f(env, plat) is esperado
    assert env.get("QT_QPA_PLATFORM") == final
