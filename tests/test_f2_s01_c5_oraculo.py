# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C5 (Opus; só o Opus edita): árvore e propriedades leem o modelo da sessão.
Regras: spec F2-S01 §2 (6), §4.7; cartão F2-S01-C5 critérios 1 a 5 (o 6 é medição, fora daqui).
API fixada (os espiões trocam NOMES DE MÓDULO; chamar por eles):
  PainelModelo.carregar_sessao(sessao): thread fora da UI chama `arvore_painel.construir_arvore(sessao._arquivo)` dentro
      de sessao.ler(); sem ifcopenshell.open; montagem velha nunca aparece; erro solta ler() e não mostra árvore.
      modelo_ifc_pronto emite algo não-None (livre) e MainWindow._modelo_ifc fica não-None (helpers C6a dependem).
  ControladorPropriedades.definir_sessao(sessao|None): selecao_mudou chama `propriedades_ligacao.ficha_propriedades` dentro
      de sessao.ler(espera<=0,5). ModeloOcupado: pilha em lbl_vazio com "Modelo ocupado"; seleção vazia seguinte volta
      a "Nenhum elemento selecionado.".
  MainWindow: `main_window.mapa_partes` e `ifcopenshell.util.unit.get_project_unit` (de main_window.py, thread qualquer)
      dentro de ler() da sessão do projeto.
Critério 5: contrato LIMITE (não pedaços): um ler() durante construir_arvore inteiro. Pedaços pedem mexer em
  arvore_modelo.py (fora dos permitidos) e um apagar entre pedaços invalida entidades guardadas (árvore rasgada ou
  queda). Na abertura edição está desligada e a visibilidade nasce com a árvore; colidem só corte e pastas (espera 0,2,
  já avisam) e autosave (thread). 20 mil paredes = 0,25 s (> 0,2 s): limite real, vai ao PO. Exige-se: escrita curta não
  trava a tela (> 1 s), leitores convivem, ler() solto no fim mesmo com erro.
Rodada 2 (revisão Opus item 1): PainelModelo.limpar() e fechar o projeto soltam a sessão (weakref morre após gc), já na
  entrada de abrir_projeto(B): pico de memória nunca soma A+B."""
import gc
import logging
import threading
import time
import traceback
import weakref
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.root
import ifcopenshell.util.unit
import pytest

from openbim_app import arvore_painel as AP, autosave as A, edicao as E, main_window as mw_mod, propriedades_ligacao as PL
from openbim_app.arvore_painel import PainelModelo, mapa_elementos
from openbim_app.propriedades_ligacao import ControladorPropriedades
from openbim_app.propriedades_painel import PainelPropriedades
from openbim_app.sessao_modelo import ModeloOcupado, SessaoModelo
from test_f1_s08_c3_oraculo_a import _abrir_fechando
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede, _janela_isolada, _patch_abrir_projeto
from test_f1_s08_c6a_fix_oraculo import _abrir_projeto_pronto
from test_f2_s01_c3a_oraculo import PA, PB, _casa

_PROIBIDOS = ("arvore_painel.py", "propriedades_ligacao.py", "propriedades_modelo.py", "visibilidade_controle.py")


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec_env"))


def _sessao(tmp_path, nome="obra"):
    _app()
    casa, _, _ = _casa(tmp_path / nome)
    return SessaoModelo(ifcopenshell.open(str(casa)))


def _nomes(painel):
    raiz = painel._raiz_original
    return {} if raiz is None else {g: n for g, (n, _) in mapa_elementos(raiz).items()}


def _espiar_open(monkeypatch):
    chamadas, real = [], ifcopenshell.open

    def espiao(*a, **k):
        chamadas.append([Path(f.filename).name for f in traceback.extract_stack()])
        return real(*a, **k)

    monkeypatch.setattr(ifcopenshell, "open", espiao)
    return chamadas


def _espiar_arvore(monkeypatch, sessoes, *, segurar=None, falhar=False):
    """Troca arvore_painel.construir_arvore; `segurar` = {id(arquivo): Event} atrasa a montagem daquele arquivo."""
    vistos, real, ui = [], AP.construir_arvore, threading.get_ident()

    def espiao(arquivo):
        s = next((s for s in sessoes if s._arquivo is arquivo), None)
        vistos.append({"da_sessao": s is not None, "sob_ler": s is not None and threading.get_ident() in s._leitores,
                       "fora_da_ui": threading.get_ident() != ui, "arquivo": id(arquivo)})
        ev = (segurar or {}).get(id(arquivo))
        if ev is not None:
            ev.wait(timeout=5.0)
        if falhar:
            raise RuntimeError("falha injetada na árvore")
        return real(arquivo)

    monkeypatch.setattr(AP, "construir_arvore", espiao)
    return vistos


def _carregar(painel, sessao):
    assert hasattr(painel, "carregar_sessao"), "PainelModelo.carregar_sessao(sessao) (cartão C5)"
    painel.carregar_sessao(sessao)


def _ctrl(sessao):
    painel = PainelPropriedades()
    ctrl = ControladorPropriedades(painel)
    assert hasattr(ctrl, "definir_sessao"), "ControladorPropriedades.definir_sessao(sessao) (cartão C5)"
    ctrl.definir_sessao(sessao)
    return ctrl, painel


def _escrita_curta(s):
    with s.escrever(espera=0.2):
        pass


def _mostra_vazio(painel):
    return painel._pilha.currentWidget() is painel.lbl_vazio and painel.lbl_titulo.text() == ""


def test_01_arvore_monta_do_modelo_da_sessao_sem_reabrir(tmp_path, monkeypatch):
    # Critérios 1 (estado atual da sessão), 3; spec §2 (6).
    s = _sessao(tmp_path)
    with s.escrever() as esc:
        esc.arquivo.by_guid(PA).Name = "A1"
        ifcopenshell.api.root.remove_product(esc.arquivo, product=esc.arquivo.by_guid(PB))
    aberturas, vistos, prontos = _espiar_open(monkeypatch), _espiar_arvore(monkeypatch, [s]), []
    p = PainelModelo()
    p.modelo_ifc_pronto.connect(prontos.append)
    _carregar(p, s)
    assert _aguardar(lambda: not p.esta_vazio(), timeout=10.0), "árvore não ficou pronta"
    assert _nomes(p) == {PA: "A1"}, "árvore mostra o disco, não a sessão"
    assert aberturas == [], "segundo ifcopenshell.open na árvore"
    assert vistos and all(v["da_sessao"] and v["sob_ler"] and v["fora_da_ui"] for v in vistos), vistos
    assert prontos and prontos[-1] is not None
    assert _aguardar(lambda: s.estado()["leitores"] == 0, timeout=2.0), "árvore não soltou ler()"


def test_02_erro_na_montagem_solta_a_leitura(tmp_path, monkeypatch):
    s = _sessao(tmp_path)
    vistos = _espiar_arvore(monkeypatch, [s], falhar=True)
    p = PainelModelo()
    _carregar(p, s)
    assert _aguardar(lambda: bool(vistos) and s.estado()["leitores"] == 0, timeout=5.0)
    assert not _aguardar(lambda: not p.esta_vazio(), timeout=0.2)
    _escrita_curta(s)


def test_03_troca_a_para_b_arvore_atrasada_de_a_nunca_aparece(tmp_path, monkeypatch):
    # Critério 4 (regra do C6a2 da F1-S08), no painel: a montagem de A termina depois de B.
    sa, sb = _sessao(tmp_path, "a"), _sessao(tmp_path, "b")
    with sb.escrever() as esc:
        esc.arquivo.by_guid(PA).Name = "SoEmB"
    solta_a = threading.Event()
    vistos = _espiar_arvore(monkeypatch, [sa, sb], segurar={id(sa._arquivo): solta_a})
    p = PainelModelo()
    try:
        _carregar(p, sa)
        assert _aguardar(lambda: any(v["arquivo"] == id(sa._arquivo) for v in vistos), timeout=5.0)
        _carregar(p, sb)
        assert _aguardar(lambda: _nomes(p).get(PA) == "SoEmB", timeout=10.0)
    finally:
        solta_a.set()
    assert _aguardar(lambda: sa.estado()["leitores"] == 0, timeout=5.0)
    assert not _aguardar(lambda: _nomes(p).get(PA) != "SoEmB", timeout=0.5), "árvore de A apareceu em B"


def test_04_limite_escrita_curta_nao_trava_enquanto_a_arvore_monta(tmp_path, monkeypatch):
    # Critério 5 (contrato LIMITE, docstring do topo).
    s = _sessao(tmp_path)
    solta = threading.Event()
    vistos = _espiar_arvore(monkeypatch, [s], segurar={id(s._arquivo): solta})
    p = PainelModelo()
    try:
        _carregar(p, s)
        assert _aguardar(lambda: bool(vistos), timeout=5.0)
        t0 = time.monotonic()
        try:
            _escrita_curta(s)
        except ModeloOcupado:
            pass
        assert time.monotonic() - t0 < 1.0, "escrita curta travou a tela durante a montagem"
        ctrl, painel = _ctrl(s)
        t0 = time.monotonic()
        ctrl.selecao_mudou((PA,))
        assert time.monotonic() - t0 < 1.0 and painel.lbl_titulo.text() == "A", "leitores devem conviver"
    finally:
        solta.set()
    assert _aguardar(lambda: not p.esta_vazio() and s.estado()["leitores"] == 0, timeout=5.0)
    _escrita_curta(s)


def test_05_propriedades_leem_a_sessao_sem_reabrir(tmp_path, monkeypatch):
    # Critério 1 (ficha) e spec §4.7 (peça apagada selecionada: painel limpa).
    s = _sessao(tmp_path)
    aberturas, sob_ler, real = _espiar_open(monkeypatch), [], PL.ficha_propriedades
    monkeypatch.setattr(PL, "ficha_propriedades",
                        lambda m, g, *a, **k: (sob_ler.append(threading.get_ident() in s._leitores), real(m, g, *a, **k))[1])
    ctrl, painel = _ctrl(s)
    ctrl.selecao_mudou((PA,))
    assert painel.lbl_titulo.text() == "A"
    with s.escrever() as esc:
        esc.arquivo.by_guid(PA).Name = "A1"
    ctrl.selecao_mudou((PA,))
    assert painel.lbl_titulo.text() == "A1", "ficha não viu o nome novo da sessão"
    with s.escrever() as esc:
        ifcopenshell.api.root.remove_product(esc.arquivo, product=esc.arquivo.by_guid(PB))
    ctrl.selecao_mudou((PB,))
    assert _mostra_vazio(painel), "peça apagada selecionada: o painel limpa"
    assert sob_ler and all(sob_ler), "ficha lida fora de ler()"
    assert aberturas == []


def test_06_modelo_ocupado_mostra_aviso_sem_travar(tmp_path):
    s = _sessao(tmp_path)
    ctrl, painel = _ctrl(s)
    dentro, solta = threading.Event(), threading.Event()

    def escritor():  # outra thread: na mesma, ReentradaProibida (filha de ModeloOcupado) passaria à toa
        with s.escrever():
            dentro.set()
            solta.wait(timeout=5.0)

    t = threading.Thread(target=escritor, daemon=True)
    t.start()
    try:
        assert dentro.wait(timeout=5.0)
        t0 = time.monotonic()
        ctrl.selecao_mudou((PA,))
        assert time.monotonic() - t0 < 1.0, "ficha esperou o escritor (tela travada)"
        assert painel._pilha.currentWidget() is painel.lbl_vazio and "Modelo ocupado" in painel.lbl_vazio.text()
    finally:
        solta.set()
        t.join(5.0)
    ctrl.selecao_mudou(())
    assert painel.lbl_vazio.text() == "Nenhum elemento selecionado."
    ctrl.selecao_mudou((PA,))
    assert painel.lbl_titulo.text() == "A"


def test_07_recuperacao_com_peca_apagada_e_renomeada(tmp_path, monkeypatch):
    # Critério 2.
    _app()
    casa, base, _ = _casa(tmp_path)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        E.apagar(pr.sessao, pr.historico, [PB])
        E.renomear(pr.sessao, pr.historico, PA, "A1")
    aberturas = _espiar_open(monkeypatch)
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base) as pr:
        assert pr.recuperado is True
        n_abertura = len(aberturas)
        p = PainelModelo()
        _carregar(p, pr.sessao)
        assert _aguardar(lambda: not p.esta_vazio(), timeout=10.0)
        assert _nomes(p) == {PA: "A1"}, "árvore mostra o disco antigo, não o recuperado"
        ctrl, painel = _ctrl(pr.sessao)
        ctrl.selecao_mudou((PA,))
        assert painel.lbl_titulo.text() == "A1"
        ctrl.selecao_mudou((PB,))
        assert _mostra_vazio(painel)
        assert len(aberturas) == n_abertura, "ifcopenshell.open depois da abertura do projeto"


def test_08_janela_sem_segundo_open_e_leituras_sob_trava(tmp_path, monkeypatch):
    # Critérios 1 e 3 na janela: ligação da sessão, mapa_partes e unidade sob ler().
    casa, _, guid = _criar_ifc_com_parede(tmp_path / "obra")
    aberturas, w_ref, partes, unid = _espiar_open(monkeypatch), [], [], []
    real_partes, real_unid = mw_mod.mapa_partes, ifcopenshell.util.unit.get_project_unit

    def _sob_ler():
        pr = getattr(w_ref[0], "projeto", None) if w_ref else None
        return pr is not None and threading.get_ident() in pr.sessao._leitores

    monkeypatch.setattr(mw_mod, "mapa_partes", lambda *a, **k: (partes.append(_sob_ler()), real_partes(*a, **k))[1])

    def espiao_unid(*a, **k):
        if any(Path(f.filename).name == "main_window.py" for f in traceback.extract_stack()):
            unid.append(_sob_ler())
        return real_unid(*a, **k)

    monkeypatch.setattr(ifcopenshell.util.unit, "get_project_unit", espiao_unid)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w_ref.append(w)
        _abrir_projeto_pronto(w, casa, guid, monkeypatch)
        assert w._modelo_ifc is not None
        ruins = [pilha for pilha in aberturas if any(n in _PROIBIDOS for n in pilha)]
        assert ruins == [], f"ifcopenshell.open fora da abertura do projeto: {ruins[0][-6:]!r}"
        assert partes and all(partes), "mapa_partes fora de ler() da sessão"
        assert unid and all(unid), "unidade lida fora de ler() da sessão"
        assert _nomes(w.painel_modelo) == {guid: "Parede 1"}
        w._ctrl_propriedades.selecao_mudou((guid,))
        assert w.painel_propriedades.lbl_titulo.text() == "Parede 1"
        E.renomear(w.projeto.sessao, w.projeto.historico, guid, "Nova")
        w._ctrl_propriedades.selecao_mudou((guid,))
        assert w.painel_propriedades.lbl_titulo.text() == "Nova", "ficha não lê a sessão do projeto"



def _soltar_logs():
    # registros do pytest guardam a exceção do aviso de unidade (o IFC de teste não tem unidade) e, nela, a sessão
    for h in logging.getLogger().handlers:
        getattr(h, "records", []).clear()


def test_09_limpar_solta_a_sessao(tmp_path):
    s = _sessao(tmp_path)
    p, refs = PainelModelo(), [weakref.ref(s), weakref.ref(s._arquivo)]
    _carregar(p, s)
    assert _aguardar(lambda: not p.esta_vazio() and s.estado()["leitores"] == 0, timeout=10.0)
    with s.ler():
        p.sessao_modelo, p.raiz_pronta = s, AP.construir_arvore(s._arquivo)  # como a janela deixa ao abrir
    p.limpar()
    assert (p.sessao_modelo, p.raiz_pronta) == (None, None)
    del s
    gc.collect()
    assert [r() is None for r in refs] == [True, True], "painel limpo ainda segura a sessão/modelo do projeto fechado"


def test_10_fechar_a_solta_a_sessao_antes_de_abrir_b(tmp_path, monkeypatch):
    casa_a, _, ga = _criar_ifc_com_parede(tmp_path / "a", "A.ifc")
    casa_b, _, gb = _criar_ifc_com_parede(tmp_path / "b", "B.ifc")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, ga, monkeypatch)
        ref, vivas, real = weakref.ref(w.projeto.sessao), [], A.abrir_projeto
        w._fechar_projeto_atual()
        w._limpar_interface_projeto()
        _soltar_logs()
        gc.collect()
        vivas.append(ref() is not None)
        _patch_abrir_projeto(monkeypatch, lambda *a, **k: (_soltar_logs(), gc.collect(), vivas.append(ref() is not None), real(*a, **k))[3])
        _abrir_projeto_pronto(w, casa_b, gb, monkeypatch)
        assert vivas[:2] == [False, False], f"sessão de A viva [após fechar, na abertura de B]: {vivas}"
