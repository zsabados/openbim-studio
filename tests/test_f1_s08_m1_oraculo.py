# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-M1: Salvar como apos IfcAlteradoNaSessao copia o IFC atual do disco com aviso em pt-BR."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, gravacao_atomica as GA, obim_zip, pastas_projeto
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta
from test_f1_s08_c6a3_oraculo import _texto_completo
from test_f1_s08_c6b1_oraculo import (
    _abrir_e_esperar,
    _botao_sem,
    _janela_c6b,
    _sem_dialogo,
    _texto_barra,
)

_JARGONES = (
    "sha256",
    "hash",
    "mtime",
    "ifcalteradonasessao",
    "traceback",
    "errno",
    "sideid",
    "valueerror",
    "exception",
)


def _modificar_ifc_no_disco(caminho: Path, nome_parede: str) -> tuple[bytes, str, int]:
    arq = ifcopenshell.open(str(caminho))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name=nome_parede)
    arq.write(str(caminho))
    dados = caminho.read_bytes()
    return dados, hashlib.sha256(dados).hexdigest(), os.stat(caminho).st_size


def _validar_aviso_copia_atual(dialogo: dict) -> None:
    txt = _texto_completo(dialogo).casefold()
    for termo in _JARGONES:
        assert termo not in txt, f"aviso vazou jargao {termo!r}: {txt}"
    assert any(k in txt for k in ("disco", "atual", "agora", "alterad", "vers", "copi")), (
        f"aviso deve explicar em pt-BR que copiara o IFC atual do disco: {txt}"
    )
    botoes = " ".join(dialogo["botoes"]).casefold()
    assert "cancelar" in botoes, f"aviso deve permitir cancelar: {dialogo['botoes']}"


def test_01_salvar_como_apos_ifc_alterado_avisa_copia_bytes_atuais_e_reabre_sem_divergencia(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa, obim_orig, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaInicial")
    obim_orig_bytes = obim_orig.read_bytes()
    destino_ifc = tmp_path / "copia" / "CasaNova.ifc"
    destino_obim = destino_ifc.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaSessao")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        ifc_atual_bytes, sha_atual, tam_atual = _modificar_ifc_no_disco(casa, "Parede Externa M1")
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (str(destino_ifc), "Arquivos IFC (*.ifc)"),
        )

        etapa = [0]

        def escolher(_box, btns):
            etapa[0] += 1
            if etapa[0] == 1:
                return _botao_contendo(btns, "salvar como")
            return _botao_sem(btns, "cancelar", "continuar", "copiar", "salvar", "confirmar", "sim", "ok")

        with _responder_dialogo(escolher) as vistos:
            ok = w.salvar_projeto()

        assert ok is True, "Salvar como apos confirmar aviso deve concluir com sucesso"
        assert len(vistos) == 2, f"esperado dialogo de IFC alterado + aviso pre-copia, veio {len(vistos)}: {vistos}"
        _validar_aviso_copia_atual(vistos[1])

        assert destino_ifc.exists() and destino_ifc.read_bytes() == ifc_atual_bytes
        assert destino_obim.exists()
        lido_dest = obim_zip.ler(destino_obim)
        assert lido_dest.manifesto["ifc_sha256"] == sha_atual
        assert lido_dest.manifesto["ifc_size"] == tam_atual
        assert lido_dest.manifesto["ifc_name"] == destino_ifc.name
        nomes_dest = [p.nome for p in pastas_projeto.carregar_pastas(lido_dest.lateral)]
        assert "PastaInicial" in nomes_dest and "PastaSessao" in nomes_dest

        assert casa.read_bytes() == ifc_atual_bytes
        assert obim_orig.read_bytes() == obim_orig_bytes
        assert Path(w.projeto.caminho).resolve() == destino_ifc.resolve()
        assert "*" not in w.windowTitle()
        assert "PastaSessao" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]

    with _janela_c6b(tmp_path, monkeypatch) as (w2, _):
        with _sem_dialogo():
            _abrir_e_esperar(w2, destino_ifc)
        assert getattr(w2.projeto, "divergencia", None) is None
        nomes_reaberto = [p.nome for p in w2.painel_modelo.sessao_pastas.pastas()]
        assert "PastaInicial" in nomes_reaberto and "PastaSessao" in nomes_reaberto


def test_02_salvar_como_apos_ifc_alterado_cancelar_nao_copia_nem_grava(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa, obim_orig, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaInicial")
    obim_orig_bytes = obim_orig.read_bytes()
    destino_ifc = tmp_path / "copia" / "CasaCancelada.ifc"
    destino_obim = destino_ifc.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaMantida")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        ifc_atual_bytes, _, _ = _modificar_ifc_no_disco(casa, "Parede Cancelada M1")
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (str(destino_ifc), "Arquivos IFC (*.ifc)"),
        )

        etapa = [0]

        def escolher(_box, btns):
            etapa[0] += 1
            if etapa[0] == 1:
                return _botao_contendo(btns, "salvar como")
            return _botao_contendo(btns, "cancelar", "cancel")

        with _responder_dialogo(escolher) as vistos:
            ok = w.salvar_projeto()

        assert ok is False
        assert len(vistos) == 2, f"esperado dialogo de IFC alterado + aviso cancelavel, veio {len(vistos)}: {vistos}"
        _validar_aviso_copia_atual(vistos[1])

        assert not destino_ifc.exists()
        assert not destino_obim.exists()
        assert not destino_ifc.parent.exists() or list(destino_ifc.parent.glob("*.tmp")) == []
        assert casa.read_bytes() == ifc_atual_bytes
        assert obim_orig.read_bytes() == obim_orig_bytes
        assert Path(w.projeto.caminho).resolve() == casa.resolve()
        assert "*" in w.windowTitle()
        assert "PastaMantida" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]


def test_03_ifc_muda_de_novo_durante_copia_falha_limpa_sem_arquivo_pela_metade(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa, obim_orig, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaInicial")
    obim_orig_bytes = obim_orig.read_bytes()
    destino_ifc = tmp_path / "copia" / "CasaCorrida.ifc"
    destino_obim = destino_ifc.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaCorrida")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        _modificar_ifc_no_disco(casa, "Parede Alteracao 1")
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (str(destino_ifc), "Arquivos IFC (*.ifc)"),
        )

        orig_gravar_atomico = GA.gravar_atomico
        disparou_corrida = [False]

        def spy_gravar_atomico(destino, escrever, *args, **kwargs):
            if Path(destino).resolve() == destino_ifc.resolve() and not disparou_corrida[0]:
                disparou_corrida[0] = True

                def escrever_com_corrida(tmp_arq):
                    _modificar_ifc_no_disco(casa, "Parede Corrida Antes")
                    escrever(tmp_arq)
                    _modificar_ifc_no_disco(casa, "Parede Corrida Depois")

                return orig_gravar_atomico(destino, escrever_com_corrida, *args, **kwargs)
            return orig_gravar_atomico(destino, escrever, *args, **kwargs)

        monkeypatch.setattr(GA, "gravar_atomico", spy_gravar_atomico)

        etapa = [0]

        def escolher(_box, btns):
            etapa[0] += 1
            if etapa[0] == 1:
                return _botao_contendo(btns, "salvar como")
            if etapa[0] == 2:
                return _botao_sem(btns, "cancelar", "continuar", "copiar", "salvar", "confirmar", "sim", "ok")
            return _botao_contendo(btns, "ok", "fechar", "cancelar")

        with _responder_dialogo(escolher) as vistos:
            ok = w.salvar_projeto()

        assert ok is False, "Salvar como deve falhar de forma limpa quando o IFC muda de novo durante a copia"
        assert disparou_corrida == [True], "copia atomica do destino deveria ter sido acionada"
        assert len(vistos) >= 2
        _validar_aviso_copia_atual(vistos[1])

        txt_erro = " ".join(_texto_completo(v) for v in vistos[2:]) + " " + _texto_barra(w, avisos_bar)
        for termo in _JARGONES:
            assert termo not in txt_erro.casefold(), f"erro de corrida vazou jargao {termo!r}: {txt_erro}"

        assert not destino_ifc.exists(), "nao pode sobrar IFC pela metade no destino"
        assert not destino_obim.exists(), "nao pode gravar .obim se a copia do IFC falhou"
        assert not destino_ifc.parent.exists() or list(destino_ifc.parent.glob("*.tmp")) == []
        assert obim_orig.read_bytes() == obim_orig_bytes
        assert Path(w.projeto.caminho).resolve() == casa.resolve()
        assert "*" in w.windowTitle()
        assert "PastaCorrida" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]


def test_04_salvar_como_sem_ifc_alterado_continua_sem_aviso(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa, _, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaBase")
    ifc_orig_bytes = casa.read_bytes()
    destino_ifc = tmp_path / "copia" / "CasaSemAviso.ifc"
    destino_obim = destino_ifc.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaNormal")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (str(destino_ifc), "Arquivos IFC (*.ifc)"),
        )
        with _sem_dialogo():
            ok = w.salvar_projeto_como()

        assert ok is True
        assert destino_ifc.read_bytes() == ifc_orig_bytes
        assert destino_obim.exists()
        assert "*" not in w.windowTitle()
        nomes = [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(destino_obim).lateral)]
        assert "PastaBase" in nomes and "PastaNormal" in nomes


def test_05_autosave_salvar_como_padrao_recusa_ifc_alterado_sem_criar_destino(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa, obim_orig, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaInicial")
    obim_orig_bytes = obim_orig.read_bytes()
    destino_ifc = tmp_path / "copia" / "CasaPadraoFalha.ifc"
    destino_obim = destino_ifc.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        _modificar_ifc_no_disco(casa, "Parede Alterada Padrao")

        with pytest.raises((GA.FalhaGravacao, ValueError)):
            w.projeto.autosave.salvar_como(destino_ifc)

        assert not destino_ifc.exists(), "nao pode criar IFC no destino quando salvar_como usa padrao"
        assert not destino_obim.exists(), "nao pode criar .obim no destino quando salvar_como falha"
        assert not destino_ifc.parent.exists() or list(destino_ifc.parent.iterdir()) == []
        assert obim_orig.read_bytes() == obim_orig_bytes
        assert Path(w.projeto.caminho).resolve() == casa.resolve()


def test_06_salvar_como_normal_ifc_muda_entre_checagem_e_copia_sem_aviso_falha_limpa(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa, obim_orig, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaInicial")
    obim_orig_bytes = obim_orig.read_bytes()
    destino_ifc = tmp_path / "copia" / "CasaCorridaNormal.ifc"
    destino_obim = destino_ifc.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaSessaoIntacta")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (str(destino_ifc), "Arquivos IFC (*.ifc)"),
        )

        orig_checagem = w.projeto.autosave.ifc_alterado_no_disco
        alterou_apos_checagem = [False]

        def checagem_com_corrida():
            alterado = orig_checagem()
            assert alterado is False, "IFC nao deveria estar alterado no momento da checagem"
            if not alterou_apos_checagem[0]:
                alterou_apos_checagem[0] = True
                _modificar_ifc_no_disco(casa, "Parede Entre Checagem E Copia")
            return alterado

        monkeypatch.setattr(w.projeto.autosave, "ifc_alterado_no_disco", checagem_com_corrida)

        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "ok", "fechar", "cancelar")) as vistos:
            ok = w.salvar_projeto_como()

        assert alterou_apos_checagem == [True], "checagem inicial deveria ter sido executada"
        assert ok is False, "Salvar como normal deve falhar se IFC mudar entre checagem e copia"
        for dialogo in vistos:
            botoes = " ".join(dialogo["botoes"]).casefold()
            assert "cancelar" not in botoes, f"nao pode exibir aviso de confirmacao no fluxo normal: {dialogo}"

        txt_erro = " ".join(_texto_completo(v) for v in vistos) + " " + _texto_barra(w, avisos_bar)
        assert txt_erro.strip(), "falha limpa deve informar o erro ao usuario"
        for termo in _JARGONES:
            assert termo not in txt_erro.casefold(), f"erro vazou jargao {termo!r}: {txt_erro}"

        assert not destino_ifc.exists(), "nao pode criar IFC no destino"
        assert not destino_obim.exists(), "nao pode criar .obim no destino"
        assert not destino_ifc.parent.exists() or list(destino_ifc.parent.iterdir()) == []
        assert obim_orig.read_bytes() == obim_orig_bytes
        assert Path(w.projeto.caminho).resolve() == casa.resolve()
        assert "*" in w.windowTitle()
        assert "PastaSessaoIntacta" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]


@pytest.mark.parametrize("cenario", ["os_stat", "diario_sem_base"])
def test_07_erro_em_ifc_alterado_no_disco_durante_salvar_como_vira_mensagem_usuario(tmp_path, monkeypatch, cenario):
    base = tmp_path / "rec"
    casa, obim_orig, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaInicial")
    obim_orig_bytes = obim_orig.read_bytes()
    destino_ifc = tmp_path / "copia" / f"CasaErro_{cenario}.ifc"
    destino_obim = destino_ifc.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaErroChecagem")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (str(destino_ifc), "Arquivos IFC (*.ifc)"),
        )

        if cenario == "os_stat":
            class _OsComErroStat:
                def __getattr__(self, nome):
                    return getattr(os, nome)

                @staticmethod
                def stat(_caminho, *args, **kwargs):
                    raise OSError("Falha ao acessar arquivo no disco")

            monkeypatch.setattr(A, "os", _OsComErroStat())
        else:
            _modificar_ifc_no_disco(casa, "Parede Sem Base Valida")
            w.projeto.autosave._ifc_meta = None
            w.projeto.autosave._diario._base = None

        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "ok", "fechar", "cancelar")) as vistos:
            ok = w.salvar_projeto_como()

        assert ok is False, "erro em ifc_alterado_no_disco deve retornar False sem propagar excecao"
        txt_erro = " ".join(_texto_completo(v) for v in vistos) + " " + _texto_barra(w, avisos_bar)
        assert txt_erro.strip(), "erro em ifc_alterado_no_disco deve gerar mensagem ao usuario"
        assert not destino_ifc.exists()
        assert not destino_obim.exists()
        assert obim_orig.read_bytes() == obim_orig_bytes
        assert Path(w.projeto.caminho).resolve() == casa.resolve()
        assert "*" in w.windowTitle()
        assert "PastaErroChecagem" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
