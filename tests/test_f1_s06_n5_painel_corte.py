# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S06-N5: oraculo do botao Corte, menu, API do painel, caixa inicial e Redefinir em PainelViewport3D.

Escopo estrito de N5 (NAO cobre arrasto de alcas N6 nem plano solto por dois cliques N7).

Contrato exigido em ``openbim_app.viewport.painel_3d.PainelViewport3D``:
1. Botao ``botao_corte`` (``QToolButton``, ``objectName == "BotaoCorte"``):
   - mesmo estilo de ``botao_camadas``, icone desenhado em codigo, sem atalho de teclado;
   - posicionado em ``_posicionar_cubo()`` a esquerda de ``botao_camadas`` (acompanha resize/move e some quando nao cabe);
   - janela ``Qt.Tool`` propria no modo nativo (``_cena is not None``);
   - escondido e marcado com ``deleteLater()`` em ``fechar()``.
2. Menu do botao (``botao_corte.menu()``):
   - acoes marcaveis exclusivas: ``"Caixa de corte"`` e ``"Plano de corte (dois cliques)"``;
   - separador e ``"Redefinir"``.
   - Clique no corpo do botao alterna ligar/desligar o corte.
3. Sinal ``corte_mudou``: emitido a cada mudanca do estado do corte (ligar, desligar, redefinir, limpar).
4. API publica (funciona tambem sem ``obimcore``):
   - ``ligar_corte(modo: str | None = None)``: ``"caixa"`` ou ``"plano"`` (``None`` usa o modo atual, padrao ``"caixa"``).
   - ``desligar_corte()``: desliga mantendo o estado na memoria da sessao.
   - ``redefinir_corte()``: no modo caixa volta a ``caixa_inicial(_caixa_total())``; no modo plano zera o plano.
   - ``estado_corte() -> dict``: ``{"ativo": bool, "modo": str, "planos": list}``.
   - ``guid_fora_do_corte(guid: str) -> bool``: usa ``corte_3d.fora_do_corte`` sobre ``_caixas[guid]``.
5. Integracao com ``Cena`` (duble e nativo):
   - ligar caixa envia 6 planos equivalentes a ``planos_da_caixa(*caixa_inicial(...))`` para ``definir_corte`` e as
     linhas de ``contorno_e_alcas(...)`` para ``definir_linhas`` (guardado por ``hasattr``);
   - desligar envia ``[]`` para ``definir_corte`` e limpa ``definir_linhas`` se existir;
   - religar restaura o estado guardado na sessao sem recalcular ``caixa_inicial``;
   - ``limpar()`` desliga e zera o corte;
   - sem ``obimcore`` (``_cena is None``), nao levanta erro, mantem o estado e emite ``aviso_estado`` avisando que o
     corte 3D precisa do desenho acelerado.

Mutantes mortos:
- botao_corte ausente, sem objectName, sem icone ou com atalho -> test_botao_corte_existe_a_esquerda_do_camadas_sem_atalho
- botao_corte a direita do Camadas, cobrindo Camadas/cubo ou nao some quando estreito -> test_botao_corte_*
- fechar() nao esconde nem agenda delecao do botao_corte -> test_fechar_esconde_e_deleta_botao_corte
- menu sem opcoes exclusivas ou Redefinir desconectado -> test_menu_corte_entradas_exclusivas_e_redefinir
- clique no corpo nao alterna ligar/desligar -> test_clicar_botao_corte_liga_e_desliga
- ligar caixa nao manda 6 planos iniciais ou nao manda linhas -> test_ligar_caixa_manda_6_planos_iniciais_e_linhas
- chamada a definir_linhas sem guarda hasattr -> test_ligar_caixa_sem_definir_linhas_nao_quebra
- desligar nao manda [] ou religar recalcula caixa inicial -> test_desligar_manda_lista_vazia_e_religar_restaura_estado
- redefinir_corte nao volta a caixa inicial nem limpa plano -> test_redefinir_corte_volta_a_caixa_inicial, test_redefinir_em_modo_plano_zera_plano_e_manda_vazio
- corte_mudou nao emitido -> test_sinal_corte_mudou_emitido_nas_mudancas
- limpar() nao desliga nem zera o corte -> test_limpar_desliga_e_zera_corte
- guid_fora_do_corte errado com corte ligado/desligado/parcial -> test_guid_fora_do_corte
- reserva sem obimcore levanta erro ou nao avisa na barra -> test_sem_obimcore_nao_da_erro_e_avisa_na_barra
- modo nativo xvfb sem Qt.Tool, posicao errada ou visivel apos fechar() -> test_nativo_xvfb_botao_corte_janela_propria_e_fechar
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso xvfb: obimcore antes do Qt
    import json
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
    import obimcore  # noqa: F401

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from openbim_app.viewport.painel_3d import PainelViewport3D

    app = QApplication.instance() or QApplication([])
    painel = PainelViewport3D()
    painel.mostrar_dialogos = False
    painel.resize(800, 600)
    painel.show()
    app.processEvents()

    try:
        assert painel.motor_ativo() == "obimcore", f"motor inesperado: {painel.motor_ativo()}"
        bc = getattr(painel, "botao_corte", None)
        bm = painel.botao_camadas
        assert bc is not None, "PainelViewport3D.botao_corte ausente"
        assert bc.objectName() == "BotaoCorte", f"objectName inesperado: {bc.objectName()!r}"
        assert bool(bc.windowFlags() & Qt.Tool), "botao_corte precisa de Qt.Tool no modo nativo"
        assert bc.isVisible() and bm.isVisible(), "botoes precisam estar visiveis no modo nativo"
        assert bc.x() < bm.x(), f"botao_corte (x={bc.x()}) deve ficar a esquerda de botao_camadas (x={bm.x()})"
        assert abs(bc.y() - bm.y()) <= 2, f"alinhamento vertical divergente: {bc.y()} vs {bm.y()}"

        painel.resize(90, 400)
        app.processEvents()
        assert not bc.isVisible(), "botao_corte deve sumir quando nao cabe na largura"

        painel.resize(800, 600)
        app.processEvents()
        assert bc.isVisible(), "botao_corte deve voltar a aparecer quando volta a caber"

        painel.fechar()
        app.processEvents()
        assert not bc.isVisible(), "botao_corte deve ficar oculto apos fechar()"
        painel.close()
        print("RESULTADO " + json.dumps({"ok": True}))
    except Exception as exc:
        print("RESULTADO " + json.dumps({"ok": False, "erro": f"{type(exc).__name__}: {exc}"}))
        sys.exit(1)
    sys.exit(0)

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QShortcut
from PySide6.QtWidgets import QApplication, QToolButton

from obrigatorio import pular
from openbim_app.viewport import corte_3d

CHAVE = "OBIM_S04_OBRIGATORIO"
ESTE = Path(__file__).resolve()


class _CenaDubleBase:
    """Duble minimo de Cena sem definir_linhas para testar guarda hasattr."""

    def __init__(self):
        self.planos_historico = []
        self.planos = []
        self.limpou = 0

    def adicionar_lote(self, lote):
        pass

    def limpar(self):
        self.limpou += 1
        self.planos = []

    def definir_selecao(self, guids):
        pass

    def definir_corte(self, planos):
        copia = [tuple(float(v) for v in p) for p in planos]
        self.planos = copia
        self.planos_historico.append(copia)


class _CenaDuble(_CenaDubleBase):
    """Duble completo de Cena gravando definir_corte e definir_linhas."""

    def __init__(self):
        super().__init__()
        self.linhas_historico = []
        self.segmentos = None
        self.cores = None

    def definir_linhas(self, segmentos, cores):
        seg = np.asarray(segmentos, dtype=float)
        cor = np.asarray(cores, dtype=float)
        self.segmentos = seg
        self.cores = cor
        self.linhas_historico.append((len(seg), len(cor)))


class _LoteFalso:
    def __init__(self, *itens):
        self.objetos = [
            {
                "guid": guid.encode().ljust(22, b"\0"),
                "caixa_min": tuple(float(v) for v in mn),
                "caixa_max": tuple(float(v) for v in mx),
            }
            for guid, mn, mx in itens
        ]


def _lote_padrao():
    return _LoteFalso(("A" * 22, (0.0, 0.0, 0.0), (2.0, 2.0, 2.0)))


def _planos_equivalentes(a, b, tol=1e-6):
    if len(a) != len(b):
        return False
    for pa, pb in zip(a, b):
        na = np.linalg.norm(pa[:3])
        nb = np.linalg.norm(pb[:3])
        if na < 1e-9 or nb < 1e-9:
            return False
        va = np.asarray(pa, dtype=float) / na
        vb = np.asarray(pb, dtype=float) / nb
        if not np.allclose(va, vb, atol=tol):
            return False
    return True


def _acoes_por_texto(menu):
    return {a.text(): a for a in menu.actions() if not a.isSeparator()}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def painel_duble(qapp, tmp_path, monkeypatch):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod

    app = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n5"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    p._cena = _CenaDuble()
    p.resize(600, 400)
    p.show()
    app.processEvents()
    yield p
    p._cena = None
    p.fechar()
    p.close()
    shiboken6.delete(p)
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


@pytest.fixture
def painel_reserva(qapp, tmp_path, monkeypatch):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod

    app = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n5-res"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    p.resize(600, 400)
    p.show()
    app.processEvents()
    yield p
    p.fechar()
    p.close()
    shiboken6.delete(p)
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


def test_botao_corte_existe_a_esquerda_do_camadas_sem_atalho(painel_duble):
    bc = painel_duble.botao_corte
    bm = painel_duble.botao_camadas
    assert isinstance(bc, QToolButton)
    assert bc.objectName() == "BotaoCorte"
    assert not bc.icon().isNull()
    assert bc.isVisible() and not bm.isVisible()  # C4a: Camadas novo vive na faixa de abas; o antigo e so a ancora de posicao
    assert bc.shortcut().isEmpty()
    for a in painel_duble.findChildren(QAction):
        assert "corte" not in a.text().lower() or a.shortcut().isEmpty()
    for s in painel_duble.findChildren(QShortcut):
        assert not s.key().toString() or "corte" not in (s.objectName() or "").lower()

    assert not bc.geometry().intersects(painel_duble.cubo_vistas.geometry())


def test_botao_corte_fica_a_esquerda_do_camadas_da_faixa_de_abas(qapp, tmp_path, monkeypatch):
    from openbim_app.main_window import MainWindow

    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n5-j"))
    j = MainWindow()
    j.resize(1200, 800)
    j.show()
    qapp.processEvents()
    bc, bm = j.viewport_3d.botao_corte, j.abas.botao_camadas
    rc = bc.rect().translated(bc.mapTo(j.abas, bc.rect().topLeft()))
    rm = bm.rect().translated(bm.mapTo(j.abas, bm.rect().topLeft()))
    assert bm.isVisible() and bc.isVisible()
    assert rc.right() < rm.left()
    assert not rc.intersects(rm)
    j.close()


def test_botao_corte_move_com_janela_e_some_quando_nao_cabe(painel_duble, qapp):
    bc = painel_duble.botao_corte
    x_antes = bc.x()
    painel_duble.resize(800, 400)
    qapp.processEvents()
    assert bc.x() > x_antes
    assert bc.isVisible()

    painel_duble.resize(90, 400)
    qapp.processEvents()
    assert not bc.isVisible()

    painel_duble.resize(600, 400)
    qapp.processEvents()
    assert bc.isVisible()


def test_fechar_esconde_e_deleta_botao_corte(qapp, tmp_path, monkeypatch):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod

    app = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n5-fechar"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    p._cena = _CenaDuble()
    p.resize(600, 400)
    p.show()
    app.processEvents()

    bc = p.botao_corte
    assert bc.isVisible()
    p._cena = None
    p.fechar()
    assert not bc.isVisible()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert not shiboken6.isValid(bc)
    p.close()


def test_menu_corte_entradas_exclusivas_e_redefinir(painel_duble):
    menu = painel_duble.botao_corte.menu()
    assert menu is not None
    acoes = _acoes_por_texto(menu)
    assert "Caixa de corte" in acoes
    assert "Plano de corte (dois cliques)" in acoes
    assert "Redefinir" in acoes
    assert any(a.isSeparator() for a in menu.actions())

    ac_caixa = acoes["Caixa de corte"]
    ac_plano = acoes["Plano de corte (dois cliques)"]
    assert ac_caixa.isCheckable() and ac_plano.isCheckable()
    assert ac_caixa.isChecked() and not ac_plano.isChecked()

    ac_plano.trigger()
    assert ac_plano.isChecked() and not ac_caixa.isChecked()
    assert painel_duble.estado_corte()["modo"] == "plano"

    ac_caixa.trigger()
    assert ac_caixa.isChecked() and not ac_plano.isChecked()
    assert painel_duble.estado_corte()["modo"] == "caixa"

    painel_duble.adicionar_lote(_lote_padrao())
    painel_duble.ligar_corte("caixa")
    painel_duble.adicionar_lote(_LoteFalso(("B" * 22, (4.0, 4.0, 4.0), (6.0, 6.0, 6.0))))
    acoes["Redefinir"].trigger()
    mn_esp, mx_esp = corte_3d.caixa_inicial((0.0, 0.0, 0.0), (6.0, 6.0, 6.0))
    assert _planos_equivalentes(painel_duble._cena.planos, corte_3d.planos_da_caixa(mn_esp, mx_esp))


def test_clicar_botao_corte_liga_e_desliga(painel_duble):
    painel_duble.adicionar_lote(_lote_padrao())
    assert painel_duble.estado_corte()["ativo"] is False

    painel_duble.botao_corte.click()
    assert painel_duble.estado_corte()["ativo"] is True
    assert len(painel_duble._cena.planos) == 6

    painel_duble.botao_corte.click()
    assert painel_duble.estado_corte()["ativo"] is False
    assert painel_duble._cena.planos == []


def test_ligar_caixa_manda_6_planos_iniciais_e_linhas(painel_duble):
    painel_duble.adicionar_lote(_lote_padrao())
    painel_duble.ligar_corte("caixa")

    mn_esp, mx_esp = corte_3d.caixa_inicial((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    planos_esp = corte_3d.planos_da_caixa(mn_esp, mx_esp)
    seg_esp, _ = corte_3d.contorno_e_alcas(mn_esp, mx_esp)

    est = painel_duble.estado_corte()
    assert est["ativo"] is True
    assert est["modo"] == "caixa"
    assert _planos_equivalentes(est["planos"], planos_esp)
    assert _planos_equivalentes(painel_duble._cena.planos, planos_esp)
    assert len(painel_duble._cena.segmentos) == len(seg_esp)
    assert len(painel_duble._cena.cores) == len(seg_esp)


def test_ligar_caixa_sem_definir_linhas_nao_quebra(painel_duble):
    painel_duble._cena = _CenaDubleBase()
    painel_duble.adicionar_lote(_lote_padrao())
    painel_duble.ligar_corte("caixa")
    assert len(painel_duble._cena.planos) == 6
    painel_duble.desligar_corte()
    assert painel_duble._cena.planos == []


def test_desligar_manda_lista_vazia_e_religar_restaura_estado(painel_duble):
    painel_duble.adicionar_lote(_lote_padrao())
    painel_duble.ligar_corte("caixa")
    planos_lote1 = list(painel_duble._cena.planos)

    painel_duble.desligar_corte()
    assert painel_duble.estado_corte()["ativo"] is False
    assert painel_duble.estado_corte()["planos"] == []
    assert painel_duble._cena.planos == []
    assert len(painel_duble._cena.segmentos) == 0

    painel_duble.adicionar_lote(_LoteFalso(("B" * 22, (10.0, 10.0, 10.0), (12.0, 12.0, 12.0))))
    painel_duble.ligar_corte()
    assert painel_duble.estado_corte()["ativo"] is True
    assert _planos_equivalentes(painel_duble._cena.planos, planos_lote1)
    assert len(painel_duble._cena.segmentos) > 0


def test_redefinir_corte_volta_a_caixa_inicial(painel_duble):
    painel_duble.adicionar_lote(_lote_padrao())
    painel_duble.ligar_corte("caixa")
    painel_duble.adicionar_lote(_LoteFalso(("B" * 22, (8.0, 0.0, 0.0), (10.0, 2.0, 2.0))))
    painel_duble.redefinir_corte()

    mn_esp, mx_esp = corte_3d.caixa_inicial((0.0, 0.0, 0.0), (10.0, 2.0, 2.0))
    planos_esp = corte_3d.planos_da_caixa(mn_esp, mx_esp)
    assert _planos_equivalentes(painel_duble._cena.planos, planos_esp)
    assert _planos_equivalentes(painel_duble.estado_corte()["planos"], planos_esp)


def test_redefinir_em_modo_plano_zera_plano_e_manda_vazio(painel_duble):
    painel_duble.adicionar_lote(_lote_padrao())
    painel_duble.ligar_corte("plano")
    painel_duble.redefinir_corte()
    est = painel_duble.estado_corte()
    assert est["modo"] == "plano"
    assert est["planos"] == []
    assert painel_duble._cena.planos == []


def test_sinal_corte_mudou_emitido_nas_mudancas(painel_duble):
    painel_duble.adicionar_lote(_lote_padrao())
    eventos = []
    painel_duble.corte_mudou.connect(lambda *_: eventos.append(1))

    painel_duble.ligar_corte("caixa")
    painel_duble.redefinir_corte()
    painel_duble.desligar_corte()
    painel_duble.ligar_corte("caixa")
    painel_duble.limpar()
    assert len(eventos) >= 5


def test_limpar_desliga_e_zera_corte(painel_duble):
    painel_duble.adicionar_lote(_lote_padrao())
    painel_duble.ligar_corte("caixa")
    assert painel_duble.estado_corte()["ativo"] is True

    painel_duble.limpar()
    est = painel_duble.estado_corte()
    assert est["ativo"] is False
    assert est["planos"] == []
    assert painel_duble._cena.planos == []
    assert len(painel_duble._cena.segmentos) == 0
    assert painel_duble.guid_fora_do_corte("A" * 22) is False


def test_guid_fora_do_corte(painel_duble):
    g_dentro = "A" * 22
    g_fora = "B" * 22
    painel_duble.adicionar_lote(
        _LoteFalso(
            (g_dentro, (0.0, 0.0, 0.0), (2.0, 2.0, 2.0)),
        )
    )
    assert painel_duble.guid_fora_do_corte(g_dentro) is False
    painel_duble.ligar_corte("caixa")
    assert painel_duble.guid_fora_do_corte(g_dentro) is False
    assert painel_duble.guid_fora_do_corte("INEXISTENTE" + "X" * 11) is False

    # Pecas adicionadas depois fora da caixa inicial guardada ficam fora do corte atual
    painel_duble.adicionar_lote(_LoteFalso((g_fora, (50.0, 50.0, 50.0), (52.0, 52.0, 52.0))))
    assert painel_duble.guid_fora_do_corte(g_fora) is True
    assert painel_duble.guid_fora_do_corte(g_dentro) is False


def test_sem_obimcore_nao_da_erro_e_avisa_na_barra(painel_reserva):
    avisos = []
    painel_reserva.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))

    painel_reserva.ligar_corte("caixa")
    assert painel_reserva.estado_corte()["ativo"] is True
    assert avisos, "esperava aviso na barra de estado ao ligar corte sem obimcore"
    assert any("acelerado" in m.lower() or "corte" in m.lower() for m in avisos)

    painel_reserva.redefinir_corte()
    painel_reserva.desligar_corte()
    assert painel_reserva.estado_corte()["ativo"] is False
    painel_reserva.limpar()


def test_nativo_xvfb_botao_corte_janela_propria_e_fechar():
    if importlib.util.find_spec("obimcore") is None:
        pular("obimcore ausente: caso nativo do botao Corte (N5) NAO EXECUTADO", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("sem tela virtual (xvfb-run; Windows so no CI): caso nativo N5 NAO EXECUTADO", CHAVE)

    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")} | {"LC_ALL": "C"}
    env.update(QT_QPA_PLATFORM="windows", RHI="d3d11") if win else env.update(
        QT_QPA_PLATFORM="xcb", LIBGL_ALWAYS_SOFTWARE="1"
    )
    pre = [] if win else ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24"]
    proc = subprocess.run([*pre, sys.executable, str(ESTE)], env=env, capture_output=True, text=True, timeout=120)
    linhas = [x for x in proc.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert proc.returncode == 0 and linhas, f"subprocesso xvfb falhou ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
    dados = json.loads(linhas[-1][10:])
    assert dados.get("ok") is True, dados.get("erro")
