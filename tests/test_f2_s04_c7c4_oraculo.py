# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7c rodada 3 (sonnet): fechar/trocar projeto com Medir armado e a Parede inativa nao forca a coluna em Selecionar.
Coluna e viewport seguem coerentes (os dois em Medir). Guarda: com a Parede ativa, fechar desliga tudo (ja coberto por c7c3)."""
import pytest

from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s04_c7c2_oraculo import Tela, m, tela  # noqa: F401  (fixtures)
from test_f2_s04_c7b_oraculo import ligar, pn  # noqa: F401
from test_f2_s04_c7c_oraculo import _po, _sem_niveis, qapp  # noqa: F401


def _fecha(w, como):
    w._encerrar_projeto = lambda pr: None
    w._fechar_projeto_atual() if como == "fechar" else w._limpar_interface_projeto()


@pytest.mark.parametrize("como", ["fechar", "limpar_interface"])
def test_medir_armado_sem_parede_sobrevive_ao_fechar_projeto(qapp, como):
    from openbim_app.main_window import MainWindow
    w = MainWindow()
    c = w.coluna_ferramentas
    c.definir_medir_disponivel(True)
    w.viewport_3d._medicao_ctrl._ferramenta = "medir"  # Medir nao arma no offscreen: arma o controlador direto
    c.definir_ferramenta("medir")
    assert not w.viewport_3d.parede_ativa()
    _fecha(w, como)
    assert c.ferramenta() == "medir" and w.viewport_3d._medicao_ctrl._ferramenta == "medir"  # coerentes
    w.close()


@pytest.mark.parametrize("como", ["fechar", "limpar_interface"])
def test_guarda_parede_ativa_ainda_desliga_ao_fechar(tela, monkeypatch, como):
    w, v = tela.w, tela.w.viewport_3d
    monkeypatch.setattr(v, "parar_parede", lambda: setattr(tela, "ativa", False))
    w._acionar_comando("parede")
    assert tela.ativa and tela.barra_visivel
    _fecha(w, como)
    assert not v.parede_ativa() and not tela.barra_visivel and w.coluna_ferramentas.ferramenta() == "selecionar"
