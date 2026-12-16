# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7d (sonnet): a parede desenhada aparece no 3D, na arvore e na visibilidade, e Ctrl+Z/Y a tiram e devolvem
(spec F2-S04 §6, "Junto do 3D (C6b)"). So le cartao+spec+este teste. Hoje: parede_criada nao esta ligado a nada.
CONTRATO (so MainWindow muda; paredes.criar continua devolvendo o guid, nao o Resumo; o Resumo da criacao nao sai de la):
  Na criacao da janela, `viewport_3d.parede_criada(guid)` liga a um slot da MainWindow. O slot chama `self._aplicar_resumo(r)` (buscado
  em self na hora da chamada, para o teste espiar) com `r = transacao.Resumo((guid,), (), (), (), (), ())`: criados = o guid, o resto
  vazio. Nada de rereler o arquivo, recarga inteira ou enquadrar: o parcial do C6b faz o resto (peca em _produtos_3d, viewport_3d._caixas,
  cena.atualizar com o lote, arvore do modelo, mapas do controle de visibilidade, categoria Parede nasce se nao existia).
  Sem projeto (fechado) ou guid que nao existe mais: sem excecao, sem chamada a cena. Ctrl+Z e Ctrl+Y (action_desfazer/refazer)
  ja passam o Resumo real (desfazer_global); a parede some e volta pelo mesmo parcial. Duas criacoes = dois passos de "Criar parede".
Fixtures e helpers do C6b (c6, passo, ok, gl, guid, laje, com_malha)."""
import numpy as np
import pytest

from openbim_app import paredes
from openbim_app.transacao import Resumo
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  (fixtures)
from test_f2_s04_c6b_oraculo import _vis_tem, c6, gl, guid, ok, passo  # noqa: F401  (c6 = fixture)

FAB = ("Parede 15 cm", "Alvenaria")


def _posicao(c6):  # o modelo do S01 nasce com o nivel sem posicao (paredes.criar recusa): da uma, sem parcial
    ter = guid(c6, "Terreo")

    def f(a):
        s = a.by_guid(ter)
        s.ObjectPlacement, s.Elevation = a.createIfcLocalPlacement(None, a.createIfcAxis2Placement3D(
            a.createIfcCartesianPoint((0.0, 0.0, 0.0)))), 0.0
    passo(c6, f)
    ok(c6)
    return ter


def parede(c6, ter, x0=0.0, emitir=True):
    """paredes.criar como o ControladorParede e, no fim, o sinal; devolve o guid."""
    pr = c6.w.projeto
    g = paredes.criar(pr.sessao, pr.historico, paredes.Geo(ter, (x0, 0.0), (x0 + 4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None), fabrica=FAB)
    if emitir:
        c6.w.viewport_3d.parede_criada.emit(g)
    return g


def _espiar(c6, monkeypatch):
    w, vistos, orig = c6.w, [], c6.w._aplicar_resumo
    monkeypatch.setattr(w, "_aplicar_resumo", lambda r=None, **k: (vistos.append(r), orig(r, **k))[1])
    return vistos


def _na_arvore(w, g):
    return bool(w.painel_modelo.modelo_arvore().indices_para_guids([g]))


def test_1_sinal_chama_aplicar_resumo_com_o_guid_nos_criados(c6, monkeypatch):
    ter = _posicao(c6)
    vistos = _espiar(c6, monkeypatch)
    g = parede(c6, ter)
    ok(c6)
    assert len(vistos) == 1 and isinstance(vistos[0], Resumo), vistos
    assert vistos[0].criados == (g,) and not vistos[0].alterados and not vistos[0].apagados


def test_2_parede_entra_no_3d_arvore_e_visibilidade_e_e_selecionavel(c6):
    w, v = c6.w, c6.w.viewport_3d
    ter = _posicao(c6)
    antes = len(c6.cena.at)
    g = parede(c6, ter)
    ok(c6)
    assert len(c6.cena.at) == antes + 1 and g in gl(c6.cena.at[-1][0]) and g in c6.cena.guids
    assert c6.lotes == [] and c6.enq == [], "sem recarga inteira nem mexer na camera"
    assert w._produtos_3d.get(g, ("",))[0] == "IfcWall" and g in v._caixas
    assert _aguardar(lambda: _vis_tem(w, g, "IfcWall"), 10), "parede e categoria Parede nos mapas da visibilidade"
    assert _aguardar(lambda: _na_arvore(w, g), 10), "parede na arvore do modelo"
    v.definir_selecao((g,))
    assert v.guids_selecionados() == (g,), "parede selecionavel"


def test_3_desfazer_tira_de_tudo_e_refazer_devolve(c6):
    w, v = c6.w, c6.w.viewport_3d
    ter = _posicao(c6)
    g = parede(c6, ter)
    ok(c6)
    assert _aguardar(lambda: _na_arvore(w, g), 10)
    w.action_desfazer.trigger()
    ok(c6)
    assert g not in c6.cena.guids and g in c6.cena.at[-1][1], "sumiu do 3D"
    assert g not in w._produtos_3d or g in v.escondidos()
    assert _aguardar(lambda: not _na_arvore(w, g), 10), "sumiu da arvore"
    assert c6.lotes == []
    w.action_refazer.trigger()
    ok(c6)
    assert g in c6.cena.guids and g in w._produtos_3d and g in v._caixas, "voltou ao 3D e a selecao"
    assert _aguardar(lambda: _na_arvore(w, g) and _vis_tem(w, g, "IfcWall"), 10), "voltou a arvore e a visibilidade"
    assert c6.lotes == []


def test_4_duas_paredes_sao_dois_passos(c6):
    w, h = c6.w, c6.w.projeto.historico
    ter = _posicao(c6)
    g1, g2 = parede(c6, ter), parede(c6, ter, x0=10.0)
    ok(c6)
    assert {g1, g2} <= c6.cena.guids and {g1, g2} <= set(w._produtos_3d)
    assert h.rotulo_desfazer == "Criar parede"
    w.action_desfazer.trigger()
    ok(c6)
    assert g2 not in c6.cena.guids and g1 in c6.cena.guids and h.rotulo_desfazer == "Criar parede"
    w.action_desfazer.trigger()
    ok(c6)
    assert g1 not in c6.cena.guids and h.rotulo_desfazer != "Criar parede", "dois passos, nao um"


def test_5_guid_inexistente_ou_sem_projeto_nao_quebra(c6):
    w, v = c6.w, c6.w.viewport_3d
    ter = _posicao(c6)
    n = len(c6.cena.at)
    v.parede_criada.emit("0" * 22)
    ok(c6)
    assert len(c6.cena.at) == n and "0" * 22 not in w._produtos_3d
    g = parede(c6, ter, emitir=False)  # guid valido mas o projeto fecha antes do sinal
    w._fechar_projeto_atual()
    v.parede_criada.emit(g)
    assert w.aguardar_3d(15.0)
    assert len(c6.cena.at) == n and g not in w._produtos_3d
