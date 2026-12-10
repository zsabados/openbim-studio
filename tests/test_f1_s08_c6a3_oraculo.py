# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a3: dialogos (travado, recuperacao, D2, D6, Salvar/Descartar/Cancelar, Esc) e avisos.

Contrato dos falsos (M11):
- Os testes que interceptam a abertura chamam `_patch_abrir_projeto`: a tela deve chamar
  `autosave.abrir_projeto` via atributo do modulo (`A.abrir_projeto`) ou pelo nome
  importado em `openbim_app.main_window`.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import ifcopenshell
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, obim_zip, pastas_projeto
from openbim_app.trava import TravaProjeto
from test_f1_s08_c5_oraculo_a import _criar_ifc
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _descartar_ao_fechar,
    _esperar_fechamento,
    _janela_isolada,
    _patch_abrir_projeto,
    _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta


def _texto_completo(info: dict) -> str:
    return f"{info['titulo']} {info['texto']} {info['detalhe']}".strip()


def _contem_tamanho(texto: str, n_bytes: int) -> bool:
    if str(n_bytes) in texto:
        return True
    if n_bytes >= 1024:
        kb = n_bytes / 1024.0
        for fmt in (f"{kb:.1f}", f"{kb:.0f}", f"{kb:.2f}"):
            if fmt in texto or fmt.replace(".", ",") in texto:
                return True
    return bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:bytes|b|kb|mb)\b", texto.casefold()))


def _criar_sessao_caida(casa: Path, base: Path, nome_pasta: str) -> None:
    pr = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, nome_pasta)
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()


def test_07_projeto_travado_oferece_somente_leitura_sem_tocar_diario(tmp_path, monkeypatch):
    # Spec §3: projeto travado oferece "Abrir somente leitura" (sem diario/autosave) ou Cancelar sem tocar arquivos.
    casa, meta = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    sentinela_diario = pasta_proj / "diario" / "diario.obimlog"
    sentinela_tmp = pasta_proj / "autosave" / "parcial.tmp"
    sentinela_diario.parent.mkdir(parents=True, exist_ok=True)
    sentinela_tmp.parent.mkdir(parents=True, exist_ok=True)
    sentinela_diario.write_bytes(b"DIARIO-OUTRA-JANELA")
    sentinela_tmp.write_bytes(b"TMP-OUTRA-JANELA")
    trava_externa = TravaProjeto.adquirir(pasta_proj, ifc_caminho=casa)
    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            assert hasattr(w, "abrir_projeto_ui")
            with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos:
                w.abrir_projeto_ui(str(casa))
                assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
                _aguardar(lambda: False, timeout=0.1)
            assert vistos[0]["na_thread_ui"] is True and "aberto em outra janela" in _texto_completo(vistos[0]).casefold()
            assert getattr(w, "projeto", None) is None
            assert sentinela_diario.read_bytes() == b"DIARIO-OUTRA-JANELA" and sentinela_tmp.read_bytes() == b"TMP-OUTRA-JANELA"

        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "somente leitura")) as vistos:
                w.abrir_projeto_ui(str(casa))
                assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)
            assert len(vistos) >= 1 and vistos[0]["na_thread_ui"] is True
            assert "aberto em outra janela" in _texto_completo(vistos[0]).casefold()
            assert w.projeto.somente_leitura is True and w.projeto.diario is None and w.projeto.autosave is None
            assert sentinela_diario.read_bytes() == b"DIARIO-OUTRA-JANELA" and sentinela_tmp.read_bytes() == b"TMP-OUTRA-JANELA"
    finally:
        trava_externa.soltar()


def test_08_dialogo_recuperacao_sim_restaura_sem_gravar_disco(tmp_path, monkeypatch):
    # Spec §3: dialogo "Recuperar o trabalho de HH:MM?"; "Sim" restaura em memoria, marca * e nunca grava .obim/.ifc.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    _criar_sessao_caida(casa, tmp_path / "rec", "PastaRecuperada")
    ifc_bytes_antes, ifc_mtime_antes = casa.read_bytes(), os.stat(casa).st_mtime_ns
    obim_path = casa.with_suffix(".obim")
    assert not obim_path.exists()

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "sim", "yes")) as vistos:
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)

        assert len(vistos) >= 1 and vistos[0]["na_thread_ui"] is True
        assert re.search(r"Recuperar o trabalho de \d{2}:\d{2}\?", _texto_completo(vistos[0]))
        assert w.projeto.recuperado is True
        assert "PastaRecuperada" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
        assert "*" in w.windowTitle()
        assert not obim_path.exists(), "recuperacao nunca grava Casa.obim sozinha"
        assert casa.read_bytes() == ifc_bytes_antes and os.stat(casa).st_mtime_ns == ifc_mtime_antes
        with _descartar_ao_fechar():
            w.close()


def test_09_dialogo_d2_usar_obim_e_abrir_sem_obim(tmp_path, monkeypatch):
    # Spec §4 + L7: D2 mostra aviso, nome e tamanho do IFC; "Usar .obim" carrega estado e "Abrir sem .obim" preserva .obim.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaDoObim")
    obim_bytes = obim.read_bytes()

    arq = ifcopenshell.open(str(casa))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Nova Externa")
    arq.write(str(casa))
    tam_ifc = os.stat(casa).st_size

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "usar", "antigo")) as vistos:
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)
        assert len(vistos) >= 1
        txt = _texto_completo(vistos[0])
        assert "alterado" in txt.casefold() and "Casa.ifc" in txt and _contem_tamanho(txt, tam_ifc)
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaDoObim"]

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "sem")) as vistos:
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)
        assert len(vistos) >= 1
        assert w.projeto.lateral.ids("pastas") == []
        assert obim.read_bytes() == obim_bytes


def test_10_dialogo_d6_orfao_localizar_ifc_abre_par(tmp_path, monkeypatch):
    # Spec §4 + L4: .obim orfao abre D6 com "Localizar o arquivo IFC...", chama seletor e abre o par.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "origem", tmp_path / "rec", "PastaOrfao")
    outra = tmp_path / "movido"
    outra.mkdir()
    ifc_movido = outra / casa.name
    shutil.move(str(casa), str(ifc_movido))

    seletor_chamado: list[str] = []

    def fake_seletor(*args, **kwargs):
        filtro = args[3] if len(args) > 3 else kwargs.get("filter", "")
        seletor_chamado.append(str(filtro))
        return (str(ifc_movido), str(filtro))

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_seletor)
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "localizar")) as vistos:
            w.abrir_projeto_ui(str(obim))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)

        assert len(vistos) >= 1
        assert "Casa.ifc" in _texto_completo(vistos[0]) and "Casa.obim" in _texto_completo(vistos[0])
        assert len(seletor_chamado) == 1 and Path(w.projeto.caminho).resolve() == ifc_movido.resolve()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaOrfao"]


def test_10b_abrir_obim_com_ifc_ao_lado_carrega_par(tmp_path, monkeypatch):
    # M9 (D6-par-ok): abrir Casa.obim com Casa.ifc ao lado abre o par com estado sem dialogo.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaParOk")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, btns: btns[0] if btns else None) as vistos:
            w.abrir_projeto_ui(str(obim))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa.resolve(), timeout=10.0)
        assert vistos == [] and [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaParOk"]


def test_11_alteracoes_nao_salvas_salvar_descartar_cancelar_e_reabrir_descartado(tmp_path, monkeypatch):
    # Spec §2, §3 + B3: Salvar/Descartar/Cancelar; passo 3 abre C novo; reabrir A apos Descartar pergunta recuperacao.
    casa_a, _ = _criar_ifc(tmp_path / "obra_a", "A.ifc")
    casa_b, _ = _criar_ifc(tmp_path / "obra_b", "B.ifc")
    casa_c, _ = _criar_ifc(tmp_path / "obra_c", "C.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        w.abrir_projeto_ui(str(casa_a))
        assert _aguardar(lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa_a.resolve(), timeout=10.0)
        _esperar_fechamento(w)
        w.painel_modelo.sessao_pastas.criar("NaoSalvaA")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        # 1) Cancelar mantem A
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos:
            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
            _aguardar(lambda: False, timeout=0.1)
        botoes_txt = " ".join(vistos[0]["botoes"]).casefold()
        assert "salvar" in botoes_txt and "descartar" in botoes_txt and "cancelar" in botoes_txt
        assert Path(w.projeto.caminho).resolve() == casa_a.resolve() and not casa_a.with_suffix(".obim").exists()

        # 2) Descartar abre B sem gravar A.obim
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "descartar", "discard")) as vistos:
            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == casa_b.resolve(), timeout=10.0)
            _esperar_fechamento(w)
        assert len(vistos) >= 1 and not casa_a.with_suffix(".obim").exists()

        # 3) Salvar em B ao abrir projeto C novo -> grava B.obim e abre C
        w.painel_modelo.sessao_pastas.criar("SalvaB")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "salvar", "save")) as vistos:
            w.abrir_projeto_ui(str(casa_c))
            assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == casa_c.resolve(), timeout=10.0)
            _esperar_fechamento(w)
        assert len(vistos) >= 1
        obim_b = casa_b.with_suffix(".obim")
        assert obim_b.exists()
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim_b).lateral)] == ["SalvaB"]

        # 4) B3: reabrir A depois de Descartar pergunta recuperacao; responder Nao abre disco sem NaoSalvaA
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "não", "nao", "no")) as vistos:
            w.abrir_projeto_ui(str(casa_a))
            assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == casa_a.resolve(), timeout=10.0)
            _esperar_fechamento(w)
        assert len(vistos) >= 1
        assert re.search(r"Recuperar o trabalho de \d{2}:\d{2}\?", _texto_completo(vistos[0]))
        assert w.projeto.recuperado is False
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == []


def test_11b_esc_nos_dialogos_d2_e_recuperacao_cancela_sem_descartar(tmp_path, monkeypatch):
    # Decisao 5 / M7: Esc nos dialogos D2 e recuperacao cancela abertura e nao move nada para *-descartado.
    base = tmp_path / "rec"
    # 1) Esc no D2
    casa_d2, obim_d2, meta_d2 = _preparar_par_com_pasta(tmp_path / "obra_d2", base, "PastaD2")
    obim_bytes = obim_d2.read_bytes()
    pasta_d2 = D.pasta_projeto(D.chave_local(casa_d2, meta_d2["ifc_project_globalid"]), pasta_base=base)
    arq = ifcopenshell.open(str(casa_d2))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Extra")
    arq.write(str(casa_d2))

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, _btns: "ESC") as vistos:
            w.abrir_projeto_ui(str(casa_d2))
            assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
            _aguardar(lambda: False, timeout=0.15)
        assert getattr(w, "projeto", None) is None
        assert obim_d2.read_bytes() == obim_bytes
        assert not list(pasta_d2.glob("*-descartado*"))

    # 2) Esc na recuperacao
    casa_rec, meta_rec, _ = _criar_ifc_com_parede(tmp_path / "obra_rec", "Rec.ifc")
    _criar_sessao_caida(casa_rec, base, "PastaRecEsc")
    pasta_rec = D.pasta_projeto(D.chave_local(casa_rec, meta_rec["ifc_project_globalid"]), pasta_base=base)
    diario_arq = pasta_rec / "diario" / "diario.obimlog"
    diario_antes = diario_arq.read_bytes()

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        with _responder_dialogo(lambda _box, _btns: "ESC") as vistos:
            w.abrir_projeto_ui(str(casa_rec))
            assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
            _aguardar(lambda: False, timeout=0.15)
        assert getattr(w, "projeto", None) is None
        assert not list(pasta_rec.glob("*-descartado*"))
        assert diario_arq.read_bytes() == diario_antes


def test_11c_avisos_na_barra_lateral_incompativel_somente_leitura_e_ifc_invalido_ptbr(tmp_path, monkeypatch):
    # Decisao 7 / M8: Projeto.avisos na barra, LateralIncompativel somente leitura, IfcInvalido pt-BR sem jargao.
    base = tmp_path / "rec"
    # 1) Projeto.avisos aparece na barra de estado
    casa1, _ = _criar_ifc(tmp_path / "obra_av", "Aviso.ifc")
    real_abrir = A.abrir_projeto

    def fake_com_aviso(*args, **kwargs):
        pr = real_abrir(*args, **kwargs)
        pr.avisos.append("Documentação mais nova que o modelo.")
        return pr

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        avisos_bar: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos_bar.append(msg))
        _patch_abrir_projeto(monkeypatch, fake_com_aviso)
        w.abrir_projeto_ui(str(casa1))
        assert _aguardar(lambda: getattr(w, "projeto", None) is not None and "mais nova" in " ".join(avisos_bar + [w.statusBar().currentMessage()]).casefold(), timeout=10.0)

    # 2) LateralIncompativel (format_version futura): tela abre somente leitura e mostra aviso na barra
    casa2, obim2, _ = _preparar_par_com_pasta(tmp_path / "obra_inc", base, "PastaFutura", "Futuro.ifc")
    lido = obim_zip.ler(obim2)
    obim_zip.escrever(obim2, lido.lateral, {**lido.manifesto, "format_version": "9.0.0"})

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        avisos2: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos2.append(msg))
        w.abrir_projeto_ui(str(casa2))
        assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)
        assert w.projeto.somente_leitura is True
        assert _aguardar(
            lambda: any(
                k in " ".join(avisos2 + [w.statusBar().currentMessage()]).casefold()
                for k in ("leitura", "versão", "versao")
            ),
            timeout=10.0,
        )

    # 3) IfcInvalido vira mensagem pt-BR sem jargao tecnico
    ruim = tmp_path / "obra_ruim" / "SemProjeto.ifc"
    ruim.parent.mkdir(parents=True, exist_ok=True)
    ifcopenshell.file(schema="IFC4").write(str(ruim))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        avisos3: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos3.append(msg))

        def _status_aviso() -> str:
            txt = w.statusBar().currentMessage().strip()
            return "" if txt.casefold() in ("", "pronto") else txt

        w.abrir_projeto_ui(str(ruim))
        assert _aguardar(
            lambda: bool(avisos3) or bool(w.last_error) or bool(_status_aviso()),
            timeout=10.0,
        )
        msg3 = " ".join(avisos3 + [w.last_error or "", _status_aviso()]).casefold()
        assert msg3.strip() != ""
        for jargao in ("traceback", "ifcinvalido", "ifcproject", "globalid"):
            assert jargao not in msg3, f"mensagem ao usuario vazou jargao {jargao!r}: {msg3}"
