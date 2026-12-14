# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C6b (Opus; só o Opus edita): a janela liga o motor C6a à cena (spec F2-S04 §6, cartão C6b, ADR-004
regra 9 emenda 1). Caminhos de thread, descarte, teto, exceção, projeto fechado e carga em curso: test_f2_s04_c6b2_oraculo.
API fixada (MainWindow; motor = openbim_app.viewport.atualizacao_3d, chamado como módulo: A.afetados, A.passa_do_teto,
A.lote_parcial; o teto é lido de A.TETO_PECAS na hora, nunca copiado):
  w._aplicar_resumo(resumo)  com um transacao.Resumo = o passo chega ao 3D. Sem resumo (None, o padrão): só o de hoje
      (apagados, nomes, níveis), nenhum parcial. Todo passo feito pela janela passa o seu Resumo: apagar_guids, renomear,
      Ctrl+Z e Ctrl+Y (action_desfazer/action_refazer), e as ferramentas que vierem (C7b, C8a, C10).
  Parcial: afetados + lote_parcial numa thread sob sessao.ler, com o deslocamento da cena (viewport_3d._adaptador.deslocamento);
      aplicado na thread da tela por UMA chamada cena.atualizar(lote_ou_None, remover) por resultado, remover = lista (ou
      tupla) de GlobalId = afetados.remover; lote = as peças de afetados.refazer (None se nenhuma tem malha). Afetados vazio:
      nenhuma chamada. Sem recarga (abrir_ifc), sem enquadrar.
  Depois do parcial: peça nova em w._produtos_3d (classe, nome) e em viewport_3d._caixas (selecionável); árvore do modelo
      e mapas do controle de visibilidade com a peça (categoria nova nasce); peça refeita que estava selecionada ou oculta
      continua assim. Peça removida sai de _produtos_3d (ou fica em apagados) e nunca fica visível.
  w.aguardar_3d(limite_s) -> bool  processa eventos até nenhum parcial pendente (pedido, em thread ou por aplicar); True se
      terminou no limite. Hoje: AttributeError (único erro de API aceito como "falha pelo motivo certo").
  Passo que recarrega o 3D pelo caminho de hoje (cota de nível mudou: oráculos F2-S03-C6*): sem parcial.
  3D sem modelo (_produtos_3d vazio) ou sem cena que troca peças (viewport_3d._cena None, reserva offscreen dos oráculos
      S03-C6*): sem parcial e sem recarga nova (os apagados seguem por definir_apagados, como hoje).
Leituras escolhidas (spec ambígua, ao líder): níveis ficam na recarga de hoje (a spec §6 os põe no parcial, os oráculos
S03-C6/C6b/C6c contam recargas no Ctrl+Z de cota); o Resumo do Ctrl+Z hoje some em SessaoPastas.desfazer/refazer e nos
diálogos de níveis e eixos (arquivos fora do cartão). A cena falsa recusa remover que não é lista/tupla de texto (nanobind)
e, como a real, perde o oculto de uma peça que volta num lote."""
import threading

import numpy as np
import pytest

from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  (fixtures)
from test_f2_s01_c7a_oraculo import _Cena as _CenaC7a

DESL = (1000.0, -2000.0, 3.0)


def _a3():
    import openbim_app.viewport.atualizacao_3d as A
    return A


def gl(lote):
    return set() if lote is None else {bytes(o["guid"]).rstrip(b"\0").decode("ascii") for o in lote.objetos}


class _Cena(_CenaC7a):
    def __init__(self, guids):
        super().__init__()
        self.guids, self.at = set(guids), []

    def atualizar(self, lote, remover):
        if not isinstance(remover, (list, tuple)) or not all(isinstance(g, str) for g in remover):
            raise TypeError("guids_remover: esperada uma lista de textos")
        self.at.append((lote, list(remover), threading.get_ident()))
        novos = gl(lote)
        self.guids = (self.guids - set(remover)) | novos
        self.ocultos = [g for g in self.ocultos if g not in novos]  # peça que volta num lote volta visível
        return len(self.at)


def com_malha(a):
    A = _a3()
    return {p.GlobalId: (p.is_a(), p.Name) for p in a.by_type("IfcProduct") if p.Representation is not None
            and not any(p.is_a(c) for c in A.EXCLUIR)}


@pytest.fixture
def c6(tela, monkeypatch):  # noqa: F811
    w, v = tela.w, tela.w.viewport_3d
    with w.projeto.sessao.ler() as a:
        prods = com_malha(a)
    tela.cena, tela.lotes, tela.enq = _Cena(prods), [], []
    monkeypatch.setattr(v, "_cena", tela.cena)
    monkeypatch.setattr(v, "abrir_ifc", lambda *a, **k: tela.lotes.append(a))
    monkeypatch.setattr(v._adaptador, "abrir", lambda *a, **k: tela.lotes.append(a))
    for nome in ("enquadrar", "enquadrar_tudo", "enquadrar_selecao"):
        monkeypatch.setattr(v, nome, lambda *a, **k: tela.enq.append(1))
    for i, g in enumerate(prods):
        v._caixas[g] = (np.full(3, 10.0 * i), np.full(3, 10.0 * i + 1))
    w._produtos_3d = dict(prods)
    v._adaptador.deslocamento = np.array(DESL)
    return tela


def passo(t, fn):
    pr = t.w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        fn(tx.ifc)
    t.w._aplicar_resumo(tx.resumo)
    return tx.resumo


def laje(f):  # IfcSlab no Térreo: a categoria não existe no arquivo antes
    import ifcopenshell.api
    import ifcopenshell.util.representation as UR
    run = lambda u, **k: ifcopenshell.api.run(u, f, **k)  # noqa: E731
    s = run("root.create_entity", ifc_class="IfcSlab", name="Laje")
    run("geometry.edit_object_placement", product=s)
    run("geometry.assign_representation", product=s, representation=run(
        "geometry.add_wall_representation", context=UR.get_context(f, "Model", "Body", "MODEL_VIEW"), length=3, height=0.1, thickness=3))
    run("spatial.assign_container", products=[s], relating_structure=f.by_type("IfcBuildingStorey")[0])


def mover(*nomes, dx=1.0):
    def fn(f):
        for n in nomes:
            e = next(x for x in f.by_type("IfcProduct") if x.Name == n)
            p = e.ObjectPlacement.RelativePlacement
            p.Location = f.createIfcCartesianPoint((p.Location.Coordinates[0] + dx, *p.Location.Coordinates[1:]))
    return fn


def guid(t, nome):
    with t.w.projeto.sessao.ler() as a:
        return next(e.GlobalId for e in a.by_type("IfcRoot") if e.Name == nome)


def af_de(t, r):
    with t.w.projeto.sessao.ler() as a:
        return _a3().afetados(a, r)


def ok(t):
    assert t.w.aguardar_3d(15.0), "parcial não terminou"


def _vis_tem(w, g, classe):
    vis = w.controle_visibilidade.vis
    try:
        vis.ocultar_elementos([g]), vis.mostrar_elementos([g]), vis.ocultar_categoria(classe), vis.mostrar_categoria(classe)
    except (KeyError, AttributeError):
        return False
    return True


def test_01_criar_entra_na_cena_arvore_e_visibilidade_sem_recarga(c6):
    w, v = c6.w, c6.w.viewport_3d
    a_, b_ = guid(c6, "A"), guid(c6, "B")
    w.controle_visibilidade.vis.ocultar_elementos([b_])  # oculto pelo usuário (camadas), antes da árvore remontar
    w.controle_visibilidade.aplicar()
    c6.sel("A")
    passo(c6, laje)
    ok(c6)
    novo = guid(c6, "Laje")
    assert len(c6.cena.at) == 1, c6.cena.at
    lote, rem, tid = c6.cena.at[0]
    assert tid == threading.main_thread().ident, "cena.atualizar só na thread da tela"
    assert novo in gl(lote) and novo in c6.cena.guids
    assert np.allclose(lote.deslocamento, DESL), "lote com o deslocamento da cena, não recalculado"
    assert c6.lotes == [] and c6.enq == [], "parcial não relê o arquivo nem mexe na câmera"
    assert w._produtos_3d.get(novo, ("",))[0] == "IfcSlab" and novo in v._caixas
    assert _aguardar(lambda: _vis_tem(w, novo, "IfcSlab"), 10), "peça e categoria nova nos mapas da visibilidade"
    assert b_ in w.controle_visibilidade.vis.ocultos() and b_ in c6.cena.ocultos, "oculto do usuário sobrevive à remontagem"
    assert v.guids_selecionados() == (a_,), "seleção sobrevive à peça nova"
    v.definir_selecao((novo,))
    assert v.guids_selecionados() == (novo,), "peça nova selecionável"
    assert _aguardar(lambda: bool(w.painel_modelo.modelo_arvore().indices_para_guids([novo])), 10), "peça nova na árvore"


def test_02_mover_manda_os_afetados_do_motor_e_mantem_selecao_e_oculto(c6):
    w, v = c6.w, c6.w.viewport_3d
    a_, b_ = guid(c6, "A"), guid(c6, "B")
    c6.sel("A")
    v.definir_ocultos([b_])
    r = passo(c6, mover("A", "B"))
    ok(c6)
    af = af_de(c6, r)
    assert {a_, b_} <= af.refazer
    assert len(c6.cena.at) == 1
    lote, rem, _ = c6.cena.at[0]
    assert gl(lote) == set(af.refazer) and set(rem) == set(af.remover)
    assert v.guids_selecionados() == (a_,), "seleção fica"
    assert b_ in c6.cena.ocultos, "oculto continua oculto depois de voltar no lote"
    assert c6.lotes == [] and c6.enq == []


def test_03_apagar_desfazer_e_refazer_igual_a_carga_inteira(c6):
    w = c6.w
    inicial = set(c6.cena.guids)
    passo(c6, laje)
    ok(c6)
    novo, b_ = guid(c6, "Laje"), guid(c6, "B")
    w.apagar_guids([b_])
    ok(c6)
    assert b_ not in c6.cena.guids and b_ in c6.cena.at[-1][1]
    w.action_desfazer.trigger()
    ok(c6)
    assert b_ in c6.cena.guids, "Ctrl+Z do apagar devolve a peça pelo parcial"
    w.action_desfazer.trigger()
    ok(c6)
    with w.projeto.sessao.ler() as a:
        assert c6.cena.guids == inicial == set(com_malha(a)), "desfazer tudo = carga inteira do mesmo arquivo"
    assert novo not in w._produtos_3d or novo in w.viewport_3d.escondidos()
    w.action_refazer.trigger()
    ok(c6)
    assert novo in c6.cena.guids and c6.lotes == [] and c6.enq == []


def test_04_sem_mudanca_ou_guid_inexistente_nao_chama_a_cena(c6):
    from openbim_app.transacao import Resumo
    w = c6.w
    for r in (None, Resumo((), (), (), (), (), ()), Resumo(("0" * 22,), (), (), (), (), ()),
              Resumo((), (), (), (("pastas", 1),), (), ())):
        w._aplicar_resumo(r)
        ok(c6)
    w._aplicar_resumo()
    ok(c6)
    assert c6.cena.at == [] and c6.lotes == []


def test_05_renomear_e_cota_de_nivel(c6, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    from openbim_app import niveis as N
    w = c6.w
    a_ = guid(c6, "A")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("A2", True))
    w.renomear_guid(a_)
    ok(c6)
    assert c6.lotes == [] and len(c6.cena.at) == 1 and a_ in gl(c6.cena.at[0][0]), "renomear: parcial, sem recarga"
    pr, ter = w.projeto, guid(c6, "Terreo")

    def posicao(f):  # o modelo do S01 nasce com o nível sem posição: dá uma (nível não tem malha: sem parcial)
        s = f.by_guid(ter)
        s.ObjectPlacement, s.Elevation = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint((0.0, 0.0, 0.0)))), 0.0
    passo(c6, posicao)
    ok(c6)
    n = len(c6.cena.at)
    r = N.aplicar(pr.sessao, pr.historico, [N.MudarCota(ter, 1.0, False)])
    w._aplicar_resumo(r)
    ok(c6)
    assert _aguardar(lambda: bool(c6.lotes), 10), "cota de nível: recarga de hoje"
    assert len(c6.cena.at) == n, "passo que recarrega não manda parcial"
