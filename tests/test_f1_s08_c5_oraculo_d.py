# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C5 parte D: bloqueantes B1 e B2 (modo plano sem pontos).

Contrato exigido (B1):
- Quando o painel tem corte ligado e salvo em `Lateral` (`corte/atual` com `ativo: True`),
  trocar para modo `"plano"` sem clicar pontos (ou chamar `redefinir_corte()` no modo
  `"plano"`, limpando o plano) e depois chamar `desligar_corte()` DEVE persistir
  `{**atual, "ativo": False}` em `corte/atual` (preservando demais campos validos) e
  registrar o passo de vista no diario, fora do desfazer (F2-S01 §4.1).

Contrato exigido (B2):
- Quando `corte/atual` ja esta salvo e desligado (`ativo: False`, ex. modo `"caixa"`),
  chamar `ligar_corte("plano")` sem clicar pontos (estado incompleto com `ativo: True`)
  NAO pode gravar nada em `Lateral` nem abrir transacao no `Historico`: o fallback de
  estado incompleto so vale quando o novo `ativo` e `False`.
"""
from __future__ import annotations

import json
import zipfile

from openbim_app import diario as D, estado_projeto as ep
from test_f1_s08_c5_oraculo_b import _cena_projeto, _painel_com_caixa


def test_01_desligar_corte_apos_trocar_para_plano_sem_pontos_persiste_e_desfaz(tmp_path):
    with _cena_projeto(tmp_path) as (casa, _, sessao, hist, lat, diario, auto), _painel_com_caixa() as painel:
        painel.vincular_corte(sessao, hist, lat)
        painel.ligar_corte("caixa")
        estado_caixa = painel.estado_corte_completo()
        assert estado_caixa["ativo"] is True
        assert lat.obter("corte", "atual") == estado_caixa

        # Troca para modo plano sem clicar pontos: painel fica com plano=None
        painel.ligar_corte("plano")
        assert painel.estado_corte_completo()["modo"] == "plano"
        assert painel.estado_corte_completo()["plano"] is None
        assert lat.obter("corte", "atual") == estado_caixa

        rev_antes = hist.revisao
        painel.desligar_corte()

        assert painel.estado_corte()["ativo"] is False
        esperado_desligado = {**estado_caixa, "ativo": False}
        assert lat.obter("corte", "atual") == esperado_desligado
        assert ep.validar_corte(lat.obter("corte", "atual")) == esperado_desligado
        # Historico._aberto incrementa revisao em +1 ao abrir e +1 ao fechar a transacao.
        assert hist.revisao == rev_antes + 2
        assert D.ler_diario(str(diario.caminho))[0][-1]["lado"] == [["corte", "atual", estado_caixa, esperado_desligado]]

        # Salvar e conferir no .obim que reabrir traz corte desligado
        auto.gravar_normal_somente_obim()
        with zipfile.ZipFile(casa.with_suffix(".obim")) as zf:
            assert json.loads(zf.read("corte/atual.json").decode("utf-8")) == esperado_desligado

        # Passo de vista (F2-S01 §4.1): fora do desfazer
        with sessao.escrever() as esc:
            assert hist.desfazer(esc) is None
        assert lat.obter("corte", "atual") == esperado_desligado


def test_02_redefinir_corte_em_modo_plano_e_desligar_persiste_e_desfaz(tmp_path):
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, diario, _), _painel_com_caixa() as painel:
        painel.vincular_corte(sessao, hist, lat)
        estado_plano = {
            "versao": 1,
            "ativo": True,
            "modo": "plano",
            "caixa": None,
            "plano": [0.0, 1.0, 0.0, -2.5],
        }
        with sessao.escrever() as esc, hist.transacao(esc, desfazivel=False) as t:
            t.lado.criar("corte", "atual", estado_plano)
        painel.restaurar_corte(estado_plano)
        assert lat.obter("corte", "atual") == estado_plano

        # Redefinir no modo plano limpa o plano sem alterar o Lateral ainda
        painel.redefinir_corte()
        assert painel.estado_corte_completo()["modo"] == "plano"
        assert painel.estado_corte_completo()["plano"] is None
        assert lat.obter("corte", "atual") == estado_plano

        rev_antes = hist.revisao
        painel.desligar_corte()

        assert painel.estado_corte()["ativo"] is False
        esperado_desligado = {**estado_plano, "ativo": False}
        assert lat.obter("corte", "atual") == esperado_desligado
        assert ep.validar_corte(lat.obter("corte", "atual")) == esperado_desligado
        # Historico._aberto incrementa revisao em +1 ao abrir e +1 ao fechar a transacao.
        assert hist.revisao == rev_antes + 2

        # Passo de vista (F2-S01 §4.1): no diario, fora do desfazer, plano preservado
        assert D.ler_diario(str(diario.caminho))[0][-1]["lado"] == [["corte", "atual", estado_plano, esperado_desligado]]
        with sessao.escrever() as esc:
            assert hist.desfazer(esc) is None
        assert lat.obter("corte", "atual")["plano"] == [0.0, 1.0, 0.0, -2.5]


def test_03_ligar_plano_sem_pontos_com_corte_salvo_desligado_nao_grava_nada(tmp_path):
    with _cena_projeto(tmp_path) as (_, _, sessao, hist, lat, _, _), _painel_com_caixa() as painel:
        painel.vincular_corte(sessao, hist, lat)
        painel.ligar_corte("caixa")
        painel.desligar_corte()

        antes = lat.obter("corte", "atual")
        assert antes is not None
        assert antes["ativo"] is False
        assert antes["modo"] == "caixa"
        rev_antes = hist.revisao

        # Ligar modo plano sem clicar pontos nao pode reativar o corte em caixa salvo
        painel.ligar_corte("plano")
        assert painel.estado_corte_completo()["modo"] == "plano"
        assert painel.estado_corte_completo()["plano"] is None
        assert lat.obter("corte", "atual") == antes
        assert hist.revisao == rev_antes
