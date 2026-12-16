# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7c parte 2 (sonnet): ligacao da MainWindow (contrato "MainWindow" no docstring de test_f2_s04_c7c_oraculo).
Viewport falso por monkeypatch (iniciar_parede, parede_ativa, encerrar_cadeia_parede, definir_ferramenta); projeto falso com sessao/historico reais."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.lateral import Lateral
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo = fixture)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s04_c7c_oraculo import _po, _sem_niveis, qapp  # noqa: F401


@pytest.fixture
def m(novo):
    return novo(casa(unidade="MILLIMETRE"), k=1000)


class Tela:
    def __init__(self, w, m, mp):
        self.w, self.m, self.mp = w, m, mp
        self.iniciar, self.defs, self.avisos, self.ordem = [], [], [], []
        self.ativa, self.ok = False, True
        v = w.viewport_3d
        v.aviso_estado.connect(lambda t, ms: self.avisos.append((t, ms)))
        mp.setattr(v, "iniciar_parede", self._iniciar)
        mp.setattr(v, "parede_ativa", lambda: self.ativa)
        mp.setattr(v, "encerrar_cadeia_parede", lambda: self.ordem.append("encerrar"))
        mp.setattr(v, "definir_ferramenta", self.defs.append)
        mp.setattr(w, "_edicao_ligada", lambda: True)
        mp.setattr(w, "_aplicar_resumo", lambda *a, **k: None)
        mp.setattr(w.painel_modelo, "sessao_pastas", SimpleNamespace(reiniciar=lambda: None, desfazer=lambda: self.ordem.append("desfazer") or None))
        w.projeto = SimpleNamespace(sessao=m.s, historico=m.h, arquivo=m.f, lateral=Lateral(), somente_leitura=False, autosave=object())

    def _iniciar(self, sessao, historico, molde, **kw):
        self.iniciar.append((sessao, historico, molde, kw))
        self.ativa = self.ok
        return self.ok

    @property
    def barra_visivel(self):
        return self.w.barra_parede_visivel()


@pytest.fixture
def tela(qapp, m, monkeypatch):
    from openbim_app.main_window import MainWindow
    w = MainWindow()
    yield Tela(w, m, monkeypatch)
    w.projeto = None
    w.close()


def test_wa_inicia_com_a_barra(tela, m):
    from openbim_app import unidades
    w = tela.w
    w._acionar_comando("parede")
    [(s, h, molde, kw)] = tela.iniciar
    ter = _po().ler_niveis_validos(m.s)[0]
    assert (s, h) == (m.s, m.h) and molde.nivel == ter.guid and kw["cota"] == 0.0 and kw["encadear"] is True and kw["topo_preso"] is False
    assert kw["simbolo"] == unidades.escolhas(w._prefs_unidades(), m.f)["comprimento"][0] and kw["fabrica"] == ("Parede 15 cm", "Alvenaria")
    assert w.coluna_ferramentas.ferramenta() == "parede" and tela.barra_visivel and "parede" not in tela.defs
    w.barra_parede.definir_topo_preso(True)  # barra muda com a parede ativa: reinicia com o novo ajuste (§4.1)
    assert len(tela.iniciar) == 2 and tela.iniciar[1][3]["topo_preso"] is True
    w.barra_parede.definir_topo_preso(False)
    w.barra_parede.digitar_altura("x")
    assert len(tela.iniciar) == 3  # molde invalido: nao reinicia


def test_esc_e_outra_ferramenta_escondem_a_barra(tela):
    w = tela.w
    w._acionar_comando("parede")
    w.viewport_3d.ferramenta_mudou.emit("selecionar")  # Esc do controlador (C7b)
    assert w.coluna_ferramentas.ferramenta() == "selecionar" and not tela.barra_visivel
    w._acionar_comando("parede")
    w.coluna_ferramentas.definir_medir_disponivel(True)
    w.coluna_ferramentas.escolher_ferramenta("medir")
    assert not tela.barra_visivel and tela.defs == ["medir"] and w.coluna_ferramentas.ferramenta() == "medir"


def test_nivel_lembrado_na_sessao_e_cota_do_nivel(tela, m):
    w = tela.w
    w._acionar_comando("parede")
    cob = _po().ler_niveis_validos(m.s)[1].guid
    w.barra_parede.definir_nivel(cob)
    assert tela.iniciar[-1][3]["cota"] == 3.0 and tela.iniciar[-1][2].nivel == cob
    w.viewport_3d.ferramenta_mudou.emit("selecionar")
    w._acionar_comando("parede")
    assert tela.iniciar[-1][2].nivel == cob and tela.iniciar[-1][3]["cota"] == 3.0


@pytest.mark.parametrize("caso", ["sem_edicao", "sem_nivel", "altura_invalida", "iniciar_false", "ocupado"])
def test_nao_entra_com_aviso(tela, m, caso):
    w = tela.w
    if caso == "sem_edicao":
        tela.mp.setattr(w, "_edicao_ligada", lambda: False)
    elif caso == "sem_nivel":
        _sem_niveis(m)
    elif caso == "altura_invalida":
        w.barra_parede.recarregar(_po().ler_niveis_validos(m.s), [])
        w.barra_parede.digitar_altura("zzz")
    elif caso == "iniciar_false":
        tela.ok = False
    else:
        from openbim_app.sessao_modelo import ModeloOcupado

        def ocupado(*a, **k):
            raise ModeloOcupado("x")
        tela.mp.setattr(_po(), "ler_niveis_validos", ocupado)
    w._acionar_comando("parede")
    assert any(ms > 0 for _, ms in tela.avisos)
    assert w.coluna_ferramentas.ferramenta() == "selecionar" and not tela.barra_visivel


def test_ctrl_z_encerra_a_cadeia_antes_de_desfazer(tela):
    w = tela.w
    w.desfazer_global()
    assert tela.ordem == ["desfazer"]  # sem parede ativa
    tela.ordem.clear()
    tela.ativa = True
    w.desfazer_global()
    assert tela.ordem == ["encerrar", "desfazer"]
