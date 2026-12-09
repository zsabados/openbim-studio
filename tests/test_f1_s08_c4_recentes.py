# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes F1-S08-C4: lista de projetos recentes em openbim_app.preferencias."""
import json
import os
import sys

import pytest

from openbim_app.gravacao_atomica import FalhaGravacao
from openbim_app.preferencias import (
    Preferencias,
    arquivo_preferencias,
    carregar_preferencias,
    limpar_recentes,
    registrar_recente,
    salvar_preferencias,
)


@pytest.fixture(autouse=True)
def cfg_tmp(tmp_path, monkeypatch):
    monkeypatch.delenv("OBIM_S05_FALHA_EM", raising=False)
    monkeypatch.delenv("OBIM_S05_MORRER_EM", raising=False)
    pasta = tmp_path / "cfg"
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(pasta))
    return pasta


def test_recentes_vazio_por_padrao():
    assert Preferencias().recentes == []
    assert carregar_preferencias().recentes == []


def test_registrar_ordem_e_persistencia(tmp_path):
    p1 = tmp_path / "a.obim"
    p2 = tmp_path / "b.obim"
    p3 = tmp_path / "c.obim"

    assert registrar_recente(p1) == [str(p1)]
    assert registrar_recente(p2) == [str(p2), str(p1)]
    retorno = registrar_recente(p3)

    esperado = [str(p3), str(p2), str(p1)]
    assert retorno == esperado
    assert carregar_preferencias().recentes == esperado


def test_registrar_duplicata_move_para_topo(tmp_path):
    p1 = tmp_path / "a.obim"
    p2 = tmp_path / "b.obim"
    p3 = tmp_path / "c.obim"

    registrar_recente(p1)
    registrar_recente(p2)
    registrar_recente(p3)
    retorno = registrar_recente(p1)

    esperado = [str(p1), str(p3), str(p2)]
    assert retorno == esperado
    assert carregar_preferencias().recentes == esperado


def test_limite_10_com_12_registros(tmp_path):
    caminhos = [tmp_path / f"proj_{i:02d}.obim" for i in range(12)]
    for c in caminhos:
        retorno = registrar_recente(c)

    esperado = [str(c) for c in reversed(caminhos[2:])]
    assert len(retorno) == 10
    assert retorno == esperado
    assert carregar_preferencias().recentes == esperado


def test_normalizacao_pontos_e_barras(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    sub = tmp_path / "sub"
    sub.mkdir()
    bruto = "sub//..//sub/./modelo.obim"
    esperado = os.path.normpath(os.path.abspath(bruto))

    retorno = registrar_recente(bruto)
    assert retorno == [esperado]
    assert ".." not in retorno[0]
    assert "//" not in retorno[0]
    assert registrar_recente(sub / "modelo.obim") == [esperado]


@pytest.mark.skipif(sys.platform != "win32", reason="comparacao sem caixa apenas no Windows")
def test_windows_sem_diferenca_de_caixa_guarda_normalizado(tmp_path):
    alvo_1 = str(tmp_path / "Projeto" / "Casa.obim")
    alvo_2 = str(tmp_path / "projeto" / "casa.obim")
    registrar_recente(alvo_1)
    retorno = registrar_recente(alvo_2)
    assert retorno == [os.path.normpath(os.path.abspath(alvo_2))]


def test_limpar_recentes(tmp_path):
    registrar_recente(tmp_path / "a.obim")
    registrar_recente(tmp_path / "b.obim")
    limpar_recentes()
    assert carregar_preferencias().recentes == []


def test_arquivo_antigo_sem_campo_e_valor_invalido():
    arq = arquivo_preferencias()
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps({"modo_mouse": "B", "velocidade_voo": 8.0}), "utf-8")

    pref = carregar_preferencias()
    assert pref.modo_mouse == "B"
    assert pref.velocidade_voo == pytest.approx(8.0)
    assert pref.recentes == []

    for ruim in ("nao_lista", 123, ["/a.obim", 42], [None]):
        arq.write_text(json.dumps({"modo_mouse": "A", "recentes": ruim}), "utf-8")
        pref_invalida = carregar_preferencias()
        assert pref_invalida.modo_mouse == "A"
        assert pref_invalida.recentes == []


def test_arquivo_corrompido_nao_levanta_ao_registrar_ou_limpar(tmp_path):
    arq = arquivo_preferencias()
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text("{json corrompido", "utf-8")

    alvo = str(tmp_path / "novo.obim")
    assert registrar_recente(alvo) == [alvo]
    assert carregar_preferencias().recentes == [alvo]

    arq.write_text("{corrompido de novo", "utf-8")
    limpar_recentes()
    assert carregar_preferencias().recentes == []


def test_outros_campos_preservados_entre_janelas(tmp_path):
    salvar_preferencias(Preferencias(modo_mouse="B", velocidade_voo=12.5, largura_coluna=76, tampa_corte=False))
    p1 = str(tmp_path / "win1.obim")
    registrar_recente(p1)

    # Simula outra janela alterando um campo e gravando no disco
    outra = carregar_preferencias()
    outra.velocidade_voo = 19.0
    salvar_preferencias(outra)

    p2 = str(tmp_path / "win2.obim")
    registrar_recente(p2)

    final = carregar_preferencias()
    assert final.modo_mouse == "B"
    assert final.velocidade_voo == pytest.approx(19.0)
    assert final.largura_coluna == 76
    assert final.tampa_corte is False
    assert final.recentes == [p2, p1]


def test_atomicidade_falha_os_replace_nao_corrompe(tmp_path, monkeypatch):
    p1 = str(tmp_path / "bom.obim")
    registrar_recente(p1)
    conteudo_anterior = arquivo_preferencias().read_bytes()

    replace_real = os.replace

    def replace_mock(src, dst):
        if str(dst).endswith("preferencias.json"):
            raise OSError("falha simulada no os.replace")
        return replace_real(src, dst)

    monkeypatch.setattr(os, "replace", replace_mock)
    with pytest.raises(FalhaGravacao):
        registrar_recente(tmp_path / "falho.obim")

    assert arquivo_preferencias().read_bytes() == conteudo_anterior
    assert carregar_preferencias().recentes == [p1]
