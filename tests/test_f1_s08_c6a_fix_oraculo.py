# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a-fix: bloqueantes B1/B2 e medios M1/M2 do lote Opus 112.

Cobertura:
- B1: troca A -> B so inicia 3D de B apos thread/dialogo aceito (normal e recuperacao):
  visibilidade salva de B aparece, menu responde, nada e gravado no Lateral/diario de A.
- B2: "Salvar" no dialogo de alteracoes nao salvas nao altera bytes de Casa.ifc
  (intacto ou editado por fora); avisa em pt-BR sem jargao e nao perde nada.
- M1: avisos reais D3, D4 e D5 chegam a barra de status sem injecao manual.
- M2: abertura nao chama ifcopenshell.open na thread da tela (espiao registra a thread).
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import numpy as np
import pytest

from openbim_app import autosave as A, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.lateral import Lateral
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _acao_por_texto, _criar_ifc
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _esperar_fechamento,
    _janela_isolada,
    _patch_abrir_projeto,
    _preparar_estado_3d,
    _responder_dialogo,
)
from test_f1_s08_c6a3_oraculo import _criar_sessao_caida


def _criar_ifc_com_pset(pasta: Path, nome: str, side_id: str, revisao: int) -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid = ifcopenshell.file(schema="IFC4"), ifcopenshell.guid.new()
    proj = ifc.create_entity("IfcProject", GlobalId=gid, Name=Path(nome).stem)
    ps = ifcopenshell.api.run("pset.add_pset", ifc, product=proj, name="OBIM_Project")
    ifcopenshell.api.run("pset.edit_pset", ifc, pset=ps, properties={"SideId": side_id, "Revision": revisao})
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    return destino, {
        "ifc_name": nome,
        "ifc_sha256": hashlib.sha256(bruto).hexdigest(),
        "ifc_size": len(bruto),
        "ifc_project_globalid": gid,
    }


def _concluir_carga_3d(w, guid_wall: str) -> None:
    w.viewport_3d._caixas[guid_wall] = (np.array([0.0, 0.0, 0.0]), np.array([2.0, 2.0, 2.0]))
    w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))
    assert _aguardar(lambda: w._vp_pronto and w._arvore_pronta and w._modelo_ifc is not None, timeout=10.0)


def _abrir_projeto_pronto(w, casa: Path, guid_wall: str, monkeypatch) -> None:
    vp_ok, orig_vp = threading.Event(), w.viewport_3d.abrir_ifc
    monkeypatch.setattr(w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_ok.set(), orig_vp(cam, resumo=resumo)))
    w.abrir_projeto_ui(str(casa))
    assert _aguardar(
        lambda: getattr(w, "projeto", None) is not None
        and Path(w.projeto.caminho).resolve() == casa.resolve()
        and vp_ok.is_set(),
        timeout=10.0,
    )
    _concluir_carga_3d(w, guid_wall)
    assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
    monkeypatch.setattr(w.viewport_3d, "abrir_ifc", orig_vp)


def _mutar_paineis_e_conferir_a_intacto(w, pr_a, lat_a_antes: bytes, seq_a_antes: int, guid_b: str) -> None:
    w.painel_modelo.sessao_pastas.criar("DuranteTroca")
    w.viewport_3d.ligar_corte("caixa")
    menu_meio = w.controle_visibilidade.menu([guid_b])
    if menu_meio.actions():
        _acao_por_texto(menu_meio, "Ocultar elemento").trigger()
        _acao_por_texto(w.controle_visibilidade.menu([guid_b]), "Mostrar elemento").trigger()
    assert pr_a.lateral.canonico() == lat_a_antes, "troca gravou no Lateral de A"
    assert pr_a.diario.ultimo_seq == seq_a_antes, "troca gravou no diario de A"


def _conferir_visibilidade_e_menu_b(w, guid_b: str) -> None:
    assert w.controle_visibilidade.vis is not None, "vis de B foi apagada ao ligar B"
    assert guid_b in w.controle_visibilidade.vis.ocultos(), "oculto salvo de B nao aplicado"
    assert guid_b in w.viewport_3d._guids_ocultos
    menu_b = w.controle_visibilidade.menu([guid_b])
    assert menu_b.actions(), "menu de visibilidade de B ficou morto"
    _acao_por_texto(menu_b, "Mostrar elemento").trigger()
    assert guid_b not in w.controle_visibilidade.vis.ocultos()
    assert guid_b not in w.viewport_3d._guids_ocultos


def test_b1_troca_projeto_3d_so_apos_thread_mantem_visibilidade_b_e_nao_suja_a(tmp_path, monkeypatch):
    # B1: troca A -> B nao inicia 3D de B antes da thread aceitar; apos aceite, 3D/visibilidade de B funcionam e A intacto.
    base = tmp_path / "rec"
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")
    _preparar_estado_3d(casa_b, base, guid_b)

    b_entrou, liberar_b, real_abrir = threading.Event(), threading.Event(), A.abrir_projeto

    def fake_abrir(ifc_caminho, *args, **kwargs):
        if Path(ifc_caminho).resolve() == casa_b.resolve():
            b_entrou.set()
            liberar_b.wait(timeout=10.0)
        return real_abrir(ifc_caminho, *args, **kwargs)

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
            pr_a, lat_a_antes, seq_a_antes = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

            vp_b, orig_vp = threading.Event(), w.viewport_3d.abrir_ifc
            monkeypatch.setattr(w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_b.set(), orig_vp(cam, resumo=resumo)))
            _patch_abrir_projeto(monkeypatch, fake_abrir)

            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(b_entrou.is_set, timeout=10.0)
            assert not vp_b.is_set(), "3D de B nao pode comecar antes da thread de B aceitar"
            _mutar_paineis_e_conferir_a_intacto(w, pr_a, lat_a_antes, seq_a_antes, guid_b)
            assert not vp_b.is_set(), "3D de B iniciou durante a thread de B"

            liberar_b.set()
            assert _aguardar(
                lambda: getattr(w, "projeto", None) is not None
                and Path(w.projeto.caminho).resolve() == casa_b.resolve()
                and vp_b.is_set(),
                timeout=10.0,
            )
            _concluir_carga_3d(w, guid_b)
            assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
            _conferir_visibilidade_e_menu_b(w, guid_b)
            assert pr_a.lateral.canonico() == lat_a_antes and pr_a.diario.ultimo_seq == seq_a_antes
    finally:
        liberar_b.set()


def test_b1_troca_projeto_com_recuperacao_3d_so_apos_resposta(tmp_path, monkeypatch):
    # B1 (recuperacao): A aberto -> abre B que pede recuperacao; 3D de B so comeca apos responder Sim.
    base = tmp_path / "rec"
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")
    _preparar_estado_3d(casa_b, base, guid_b)
    _criar_sessao_caida(casa_b, base, "PastaRecB")

    dialogo_aberto, pode_responder = threading.Event(), threading.Event()

    def escolher_rec(_box, btns):
        dialogo_aberto.set()
        return _botao_contendo(btns, "sim", "yes") if pode_responder.is_set() else None

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
            pr_a, lat_a_antes, seq_a_antes = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

            vp_b, orig_vp = threading.Event(), w.viewport_3d.abrir_ifc
            monkeypatch.setattr(w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_b.set(), orig_vp(cam, resumo=resumo)))

            with _responder_dialogo(escolher_rec) as vistos:
                w.abrir_projeto_ui(str(casa_b))
                assert _aguardar(dialogo_aberto.is_set, timeout=10.0)
                assert not vp_b.is_set(), "3D de B nao pode comecar antes da resposta ao dialogo"
                _mutar_paineis_e_conferir_a_intacto(w, pr_a, lat_a_antes, seq_a_antes, guid_b)
                assert not vp_b.is_set(), "3D de B iniciou enquanto dialogo estava aberto"

                pode_responder.set()
                assert _aguardar(
                    lambda: getattr(w, "projeto", None) is not None
                    and Path(w.projeto.caminho).resolve() == casa_b.resolve()
                    and vp_b.is_set(),
                    timeout=10.0,
                )

            _concluir_carga_3d(w, guid_b)
            assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
            assert len(vistos) >= 1 and w.projeto.recuperado is True
            assert "PastaRecB" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
            _conferir_visibilidade_e_menu_b(w, guid_b)
            assert pr_a.lateral.canonico() == lat_a_antes and pr_a.diario.ultimo_seq == seq_a_antes
    finally:
        pode_responder.set()


def test_b2_salvar_ao_trocar_nao_altera_ifc_e_protege_edicao_externa(tmp_path, monkeypatch):
    # B2: "Salvar" nao altera bytes de Casa.ifc (intacto ou editado por fora), avisa em pt-BR sem jargao e nao perde nada.
    casa_a, _ = _criar_ifc(tmp_path / "obra_a", "Casa.ifc")
    casa_b, _ = _criar_ifc(tmp_path / "obra_b", "CasaB.ifc")
    casa_c, _ = _criar_ifc(tmp_path / "obra_c", "CasaC.ifc")
    bytes_a_antes = casa_a.read_bytes()

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        w.abrir_projeto_ui(str(casa_a))
        assert _aguardar(lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa_a.resolve(), timeout=10.0)
        _esperar_fechamento(w)
        w.painel_modelo.sessao_pastas.criar("PastaSalvaA")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        # 1) IFC intacto: grava .obim mas bytes de Casa.ifc permanecem identicos
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "salvar", "save")) as vistos1:
            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == casa_b.resolve(), timeout=10.0)
            _esperar_fechamento(w)
        assert len(vistos1) >= 1
        assert casa_a.read_bytes() == bytes_a_antes, "Salvar reescreveu os bytes de Casa.ifc"
        obim_a = casa_a.with_suffix(".obim")
        assert obim_a.exists()
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim_a).lateral)] == ["PastaSalvaA"]

        # 2) IFC editado por fora: preserva edicao externa, avisa em pt-BR sem jargao e mantem B aberto
        w.painel_modelo.sessao_pastas.criar("TrabalhoEmB")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        arq_ext = ifcopenshell.open(str(casa_b))
        arq_ext.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="EdicaoExterna")
        arq_ext.write(str(casa_b))
        bytes_b_externo = casa_b.read_bytes()

        avisos: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
        w.statusBar().messageChanged.connect(lambda msg: avisos.append(msg) if msg else None)
        w.last_error = None

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "salvar", "save")) as vistos2:
            w.abrir_projeto_ui(str(casa_c))
            assert _aguardar(lambda: len(vistos2) >= 1, timeout=10.0)
            _aguardar(lambda: bool(w.last_error) or bool(avisos), timeout=1.0)
            _esperar_fechamento(w)

        assert casa_b.read_bytes() == bytes_b_externo, "Salvar sobrescreveu edicao externa do IFC"
        assert Path(w.projeto.caminho).resolve() == casa_b.resolve(), "nao deveria trocar para C"
        assert "TrabalhoEmB" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
        assert w.projeto.autosave.modificado is True

        msg = " ".join(avisos + [w.last_error or ""]).casefold()
        assert msg.strip(), "faltou aviso ao usuario quando IFC foi editado fora"
        assert any(k in msg for k in ("alterado", "modificado", "fora", "externo")), f"aviso pouco claro: {msg}"
        for jargao in ("traceback", "ifcalteradonasessao", "lateralalheio", "sha256", "mtime"):
            assert jargao not in msg, f"aviso vazou jargao {jargao!r}: {msg}"


@pytest.mark.parametrize("caso", ["D3", "D4", "D5"])
def test_m1_avisos_reais_d3_d4_d5_chegam_a_barra_de_status(tmp_path, monkeypatch, caso):
    # M1: D3, D4 e D5 reais (sem falso de abrir_projeto) enviam aviso para a barra de status.
    if caso == "D3":
        ifc_path, meta = _criar_ifc_com_pset(tmp_path / "d3", "D3.ifc", "lado-d3", 2)
        GP.gravar_somente_obim(ifc_path, Lateral(), "lado-d3", ifc_meta=meta, revisao=5)
        trechos = ("mais nova",)
    elif caso == "D4":
        ifc_path, _ = _criar_ifc_com_pset(tmp_path / "d4", "D4.ifc", "lado-d4", 1)
        trechos = ("não encontrada", "nao encontrada")
    else:
        ifc_path, _ = _criar_ifc(tmp_path / "d5", "D5.ifc")
        _, meta_outro = _criar_ifc(tmp_path / "outro", "Outro.ifc")
        GP.gravar_somente_obim(
            ifc_path,
            Lateral({"pastas": {"p1": {"nome": "Alheia", "itens": []}}}),
            "lado-outro",
            ifc_meta=meta_outro,
        )
        trechos = ("outro projeto",)

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        msgs: list[str] = []
        w.statusBar().messageChanged.connect(lambda m: msgs.append(m) if m else None)
        w.viewport_3d.aviso_estado.connect(lambda m, _ms: msgs.append(m))
        w.abrir_projeto_ui(str(ifc_path))
        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == ifc_path.resolve(),
            timeout=10.0,
        )
        assert _aguardar(
            lambda: any(t in " ".join(msgs + [w.statusBar().currentMessage()]).casefold() for t in trechos),
            timeout=0.5,
        ), f"aviso real de {caso} nao chegou a barra; vistos={msgs!r}"
        assert getattr(w.projeto.divergencia, "caso", None) == caso
        if caso == "D5":
            assert w.projeto.lateral.ids("pastas") == []


def test_m2_abertura_nao_chama_ifcopenshell_open_na_thread_da_tela(tmp_path, monkeypatch):
    # M2: abrir_projeto_ui nao pode chamar ifcopenshell.open sincrono na thread da UI.
    casa, _ = _criar_ifc(tmp_path / "obra", "Casa.ifc")
    ui_tid, lock, chamadas, real_open = threading.get_ident(), threading.Lock(), [], ifcopenshell.open

    def espiao_open(*args, **kwargs):
        with lock:
            chamadas.append((threading.get_ident(), threading.current_thread().name))
        return real_open(*args, **kwargs)

    monkeypatch.setattr(ifcopenshell, "open", espiao_open)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.abrir_projeto_ui(str(casa))
        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa.resolve(),
            timeout=10.0,
        )

    assert chamadas, "espiao nao registrou nenhuma chamada a ifcopenshell.open"
    na_ui = [(tid, nome) for tid, nome in chamadas if tid == ui_tid]
    assert na_ui == [], f"ifcopenshell.open rodou na thread da UI: {na_ui!r}"
