# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b-fix parte A: B1 (confere apos autosave), B2 (falha no Salvar como), M3 (extras no confere)."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _criar_ifc_com_parede, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta, _trava_esta_livre
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _janela_c6b, _sem_dialogo


def _simular_queda(w) -> None:
    """Encerra handles sem zerar o diario (viavel no Windows) e desvincula da janela."""
    pr = w.projeto
    w.projeto = None
    if pr is None:
        return
    if pr.autosave is not None:
        pr.autosave.parar()
    if pr.diario is not None:
        pr.diario.fechar()
    pr.historico.encerrar()
    if pr.trava is not None:
        pr.trava.soltar()


def _nomes_pastas(lateral) -> list[str]:
    return [p.nome for p in pastas_projeto.carregar_pastas(lateral)]


def test_b1_confere_apos_autosave_rebaseia_diario_e_preserva_trabalho_pos_queda(tmp_path, monkeypatch):
    # B1: autosave -> desfazer (volta ao disco) -> Ctrl+S ('confere') -> nova edicao -> queda -> recuperar traz a edicao nova.
    base = tmp_path / "rec"
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaBase")
        with _sem_dialogo():
            assert w.salvar_projeto() is True
        assert obim.exists() and "*" not in w.windowTitle()

        # Edicao + autosave: base do diario passa a apontar para o .obim do autosave.
        w.painel_modelo.sessao_pastas.criar("PastaTemp")
        assert w.projeto.autosave.salvar_somente_obim() is True

        # Desfazer: memoria volta igual ao Casa.obim do disco -> Ctrl+S cai no ramo 'confere'.
        with w.projeto.sessao.escrever() as esc:
            assert w.projeto.historico.desfazer(esc) is not None
        obim_bytes_antes = obim.read_bytes()
        gravacoes: list[Path] = []
        orig_gravar = GP.gravar_somente_obim
        with monkeypatch.context() as mp:
            mp.setattr(
                GP,
                "gravar_somente_obim",
                lambda *a, **kw: (gravacoes.append(Path(a[0])), orig_gravar(*a, **kw))[1],
            )
            with _sem_dialogo():
                assert w.salvar_projeto() is True
        assert gravacoes == [], "ramo 'confere' nao deve regravar Casa.obim"
        assert obim.read_bytes() == obim_bytes_antes and "*" not in w.windowTitle()

        # Trabalho novo depois do 'confere' seguido de queda.
        w.painel_modelo.sessao_pastas.criar("PastaPosConfere")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        _simular_queda(w)

    perguntas: list[str] = []
    pr2 = A.abrir_projeto(casa, perguntar=lambda msg: (perguntas.append(msg), True)[1], pasta_base=base)
    try:
        assert len(perguntas) == 1, f"reabertura deveria oferecer recuperacao; avisos={pr2.avisos}"
        assert pr2.recuperado is True
        assert all("descartado" not in a.casefold() for a in pr2.avisos), f"diario descartado: {pr2.avisos}"
        assert _nomes_pastas(pr2.lateral) == ["PastaBase", "PastaPosConfere"]
    finally:
        if pr2.diario is not None:
            pr2.diario.fechar()
        if pr2.trava is not None:
            pr2.trava.soltar()
        pr2.historico.encerrar()


def test_b2_salvar_como_falha_em_diario_abrir_preserva_sessao_e_recuperacao_antiga(tmp_path, monkeypatch):
    # B2 (caso Diario.abrir): falha ao abrir diario novo nao fecha/zera diario antigo nem apaga autosave antigo.
    base = tmp_path / "rec"
    casa, _, meta = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaBase")
    pasta_antiga = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    destino_ifc = tmp_path / "copia" / "FalhaDiario.ifc"
    destino_ifc.parent.mkdir(parents=True, exist_ok=True)
    pasta_nova = D.pasta_projeto(D.chave_local(destino_ifc, meta["ifc_project_globalid"]), pasta_base=base)

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaNoAutosave")
        assert w.projeto.autosave.salvar_somente_obim() is True
        pasta_auto_antiga = pasta_antiga / "autosave"
        autosave_antes = sorted(p.name for p in pasta_auto_antiga.iterdir())
        assert autosave_antes, "esperado arquivo em autosave antigo antes do Salvar como"

        w.painel_modelo.sessao_pastas.criar("PastaNoDiario")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        diario_antigo = w.projeto.diario

        orig_abrir_diario = D.Diario.abrir

        def falhar_diario_novo(cls, lado_id, ifc_cam, *a, **kw):
            if Path(ifc_cam).resolve() == destino_ifc.resolve():
                raise OSError("espaco insuficiente no disco")
            return orig_abrir_diario(lado_id, ifc_cam, *a, **kw)

        with monkeypatch.context() as mp:
            mp.setattr(D.Diario, "abrir", classmethod(falhar_diario_novo))
            mp.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(destino_ifc), "*.ifc"))
            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "ok", "fechar", "cancelar")):
                assert w.salvar_projeto_como() is False
                _app().processEvents()

        assert Path(w.projeto.caminho).resolve() == casa.resolve()
        assert w.projeto.diario is diario_antigo
        assert "*" in w.windowTitle() and w.projeto.autosave.modificado is True
        assert _trava_esta_livre(pasta_nova, destino_ifc)
        assert not _trava_esta_livre(pasta_antiga, casa)
        assert sorted(p.name for p in pasta_auto_antiga.iterdir()) == autosave_antes

        # Diario antigo deve continuar aberto e aceitando novas transacoes sem ValueError.
        with w.projeto.sessao.escrever() as esc, w.projeto.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "PastaAposFalha")

        _simular_queda(w)

    perguntas: list[str] = []
    pr2 = A.abrir_projeto(casa, perguntar=lambda msg: (perguntas.append(msg), True)[1], pasta_base=base)
    try:
        assert len(perguntas) == 1 and pr2.recuperado is True
        assert _nomes_pastas(pr2.lateral) == ["PastaBase", "PastaNoAutosave", "PastaNoDiario", "PastaAposFalha"]
    finally:
        if pr2.diario is not None:
            pr2.diario.fechar()
        if pr2.trava is not None:
            pr2.trava.soltar()
        pr2.historico.encerrar()


def test_b2_salvar_como_falha_em_unlink_autosave_antigo_nao_quebra_sessao(tmp_path, monkeypatch):
    # B2 (caso Windows/antivirus segurando autosave antigo): falha no unlink nunca deixa diario fechado/sessao quebrada.
    base = tmp_path / "rec"
    casa, _, meta = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaBase")
    pasta_antiga = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    pasta_auto_antiga = (pasta_antiga / "autosave").resolve()
    destino_ifc = tmp_path / "copia" / "CopiaUnlink.ifc"
    destino_ifc.parent.mkdir(parents=True, exist_ok=True)

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaAntes")
        assert w.projeto.autosave.salvar_somente_obim() is True
        w.painel_modelo.sessao_pastas.criar("PastaNoDiario")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        diario_antigo = w.projeto.diario

        orig_unlink = Path.unlink

        def falhar_unlink_autosave(self, *a, **kw):
            try:
                eh_auto = self.resolve().is_relative_to(pasta_auto_antiga)
            except ValueError:
                eh_auto = False
            if eh_auto:
                raise PermissionError("arquivo de autosave preso por outro processo")
            return orig_unlink(self, *a, **kw)

        with monkeypatch.context() as mp:
            mp.setattr(Path, "unlink", falhar_unlink_autosave)
            mp.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(destino_ifc), "*.ifc"))
            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "ok", "fechar", "cancelar")):
                concluiu = w.salvar_projeto_como()
                _app().processEvents()

        # Independentemente de concluir no destino (limpeza em try) ou reverter para a origem,
        # a sessao ativa precisa continuar integra: diario aberto, transacao e Ctrl+S funcionando.
        with w.projeto.sessao.escrever() as esc, w.projeto.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "PastaPosUnlink")

        esperadas = ["PastaBase", "PastaAntes", "PastaNoDiario", "PastaPosUnlink"]
        if concluiu:
            assert Path(w.projeto.caminho).resolve() == destino_ifc.resolve()
            assert w.projeto.diario is not diario_antigo
            with _sem_dialogo():
                assert w.salvar_projeto() is True
            assert _nomes_pastas(obim_zip.ler(destino_ifc.with_suffix(".obim")).lateral) == esperadas
        else:
            assert Path(w.projeto.caminho).resolve() == casa.resolve()
            assert w.projeto.diario is diario_antigo
            with _sem_dialogo():
                assert w.salvar_projeto() is True
            assert _nomes_pastas(obim_zip.ler(casa.with_suffix(".obim")).lateral) == esperadas


def test_m3_regra_confere_nao_reescreve_obim_com_extras_na_abertura(tmp_path, monkeypatch):
    # M3: .obim com entradas extras (views/, sheets/) nao deve ser regravado no Ctrl+S sem alteracao.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")
    extras_esperados = {
        "anexos/nota.txt": b"nota-original",
        "anexos/carimbo.bin": b"\x01\x02\x03",
    }

    with _janela_c6b(tmp_path, monkeypatch) as (w1, _):
        _abrir_e_esperar(w1, casa)
        w1.painel_modelo.sessao_pastas.criar("PastaExtras")
        with _sem_dialogo():
            assert w1.salvar_projeto() is True

    lido = obim_zip.ler(obim)
    obim_zip.escrever(obim, lido.lateral, lido.manifesto, extras=extras_esperados)
    obim_bytes_antes = obim.read_bytes()
    obim_mtime_antes = os.stat(obim).st_mtime_ns

    with _janela_c6b(tmp_path, monkeypatch) as (w2, _):
        with _sem_dialogo():
            _abrir_e_esperar(w2, casa)
        gravacoes: list[Path] = []
        orig_gravar = GP.gravar_somente_obim
        with monkeypatch.context() as mp:
            mp.setattr(
                GP,
                "gravar_somente_obim",
                lambda *a, **kw: (gravacoes.append(Path(a[0])), orig_gravar(*a, **kw))[1],
            )
            with _sem_dialogo():
                assert w2.salvar_projeto() is True

        assert gravacoes == [], "Ctrl+S sem alteracao em .obim com extras nao deve chamar gravar_somente_obim"
        assert obim.read_bytes() == obim_bytes_antes
        assert os.stat(obim).st_mtime_ns == obim_mtime_antes
        assert obim_zip.ler(obim).extras == extras_esperados
