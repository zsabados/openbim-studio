# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C0: tema global (Fusion, fundo branco, Highlight azul) e fontes opcionais."""
import pytest
from PySide6.QtGui import QPalette

from openbim_app import tema
from openbim_app.localidade import criar_aplicacao


@pytest.fixture
def app():
    a = criar_aplicacao([])
    tema.aplicar_tema(a)
    return a


def test_estilo_fusion(app):
    # com QSS global o Qt embrulha o estilo (name() vem vazio); limpar o QSS mostra o estilo de base
    qss = app.styleSheet()
    assert qss
    app.setStyleSheet("")
    try:
        assert app.style().name().lower() == "fusion"
    finally:
        app.setStyleSheet(qss)


def test_fundo_e_highlight(app):
    pal = app.palette()
    assert pal.color(QPalette.ColorRole.Window).name().upper() == "#FFFFFF"
    assert pal.color(QPalette.ColorRole.Highlight).name().upper() == "#0975C7"


def test_fontes_sem_arquivos_nao_falha(app, tmp_path):
    assert tema.carregar_fontes(tmp_path) == []
    assert tema.carregar_fontes(tmp_path / "nao_existe") == []
    (tmp_path / "ruim.ttf").write_bytes(b"nao e fonte")
    assert tema.carregar_fontes(tmp_path) == []


def test_fontes_empacotadas_registradas(app):
    from PySide6.QtGui import QFontDatabase
    assert {"Inter", "JetBrains Mono"} <= set(tema.carregar_fontes())
    assert {"Inter", "JetBrains Mono"} <= set(QFontDatabase.families())
