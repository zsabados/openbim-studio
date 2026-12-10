# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C6 (parte c): achados medios do LOTE_OPUS_125 (M1, M2, M3).

M1: arvore atrasada da recarga de A nao conta para a abertura de C (D2).
M2: definir_modelo de B falha depois de criar o motor -> na recarga de A a peca oculta segue oculta desde o carga_produtos.
M3: erro no 3D da recarga de A antes do 1o lote nao deixa "Carregando a árvore" preso.
Cenario A->B (Descartar) da C4: A tem a parede `ga` oculta no estado salvo.
"""
from __future__ import annotations

import threading
from pathlib import Path

from openbim_app import arvore_painel as ap, autosave as A
from openbim_app.arvore_painel import mapa_elementos
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede, _patch_abrir_projeto, _responder_dialogo
from test_f1_s10_c3_oraculo_a import _drenar
from test_f1_s10_c4_oraculo_a import CAIXA, DESCARTAR, _cenario
from test_f1_s10_c4_oraculo_c import _cancelar_e_recarregar_a

CARREGANDO = "Carregando a árvore"


def test_m1_arvore_atrasada_da_recarga_de_a_nao_conta_para_c(tmp_path, monkeypatch):
    casa_c, _, gc = _criar_ifc_com_parede(tmp_path / "obra_c", "C.ifc")
    entrou_c, liberar_c = threading.Event(), threading.Event()
    entrou_arv, liberar_arv = threading.Event(), threading.Event()
    try:
        with _cenario(tmp_path, monkeypatch) as c:
            w = c.w
            _cancelar_e_recarregar_a(c)
            orig = ap.construir_arvore

            def _lento(m):
                entrou_arv.set()
                liberar_arv.wait(10)
                return orig(m)

            monkeypatch.setattr(ap, "construir_arvore", _lento)
            w.viewport_3d.carga_primeiro_lote.emit()  # arvore da recarga de A comeca e fica presa
            assert _aguardar(entrou_arv.is_set, timeout=10.0)
            monkeypatch.setattr(ap, "construir_arvore", orig)

            ant = A.abrir_projeto

            def _fake_c(ifc, *a, **k):
                if Path(ifc).resolve() == casa_c.resolve():
                    entrou_c.set()
                    liberar_c.wait(10)
                return ant(ifc, *a, **k)

            _patch_abrir_projeto(monkeypatch, _fake_c)
            with _responder_dialogo(DESCARTAR):
                w.abrir_projeto_ui(str(casa_c))
                assert _aguardar(entrou_c.is_set, timeout=10.0)
            liberar_arv.set()
            _drenar(0.5)
            assert not w._arvore_pronta, "arvore atrasada de A contou para C"
            assert not w._abertura_s10["arvore_pronta"] and not w._abertura_s10["modelo_pronto"]

            liberar_c.set()
            assert _aguardar(
                lambda: w.projeto is not None and str(w.projeto.caminho).endswith("C.ifc") and c.ab3d[-1].endswith("C.ifc"),
                timeout=10.0,
            )
            w.viewport_3d._caixas[gc] = CAIXA
            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            assert w.abertura_em_curso(), "abertura de C fechou antes da arvore de C (D2)"
            assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)
            el = mapa_elementos(w.painel_modelo._raiz_original)
            assert gc in el and c.ga not in el
    finally:
        liberar_c.set()
        liberar_arv.set()


def test_m2_falha_em_definir_modelo_de_b_recarga_de_a_mantem_oculto_cedo(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        cv = w.controle_visibilidade
        orig = cv.aplicar_estado_salvo
        falhou: list[int] = []

        def _falha_unica(*a, **k):
            if not falhou:
                falhou.append(1)
                raise RuntimeError("falha forcada")
            return orig(*a, **k)

        monkeypatch.setattr(cv, "aplicar_estado_salvo", _falha_unica)
        w.viewport_3d._caixas[c.gb] = CAIXA
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        assert _aguardar(lambda: falhou and w.projeto is c.pr_a and c.ab3d[-1].endswith("A.ifc"), timeout=10.0)
        w.viewport_3d.carga_produtos.emit({c.ga: ("IfcWall", "Parede 1")})
        assert c.ga in w.viewport_3d._guids_ocultos, "peca oculta de A visivel na recarga (motor velho de B)"


def test_m3_erro_na_recarga_de_a_nao_deixa_carregando_preso(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        _cancelar_e_recarregar_a(c)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("erro", None))
        pm = w.painel_modelo
        preso = lambda: pm.esta_vazio() and pm.lbl_vazio.text().startswith(CARREGANDO)  # noqa: E731
        # Vale limpar (volta "Nenhum projeto aberto.") ou montar a arvore de A
        assert _aguardar(lambda: not preso(), timeout=10.0), "arvore presa em 'Carregando a árvore'"
        assert w.projeto is c.pr_a and w.abertura_em_curso() is False
