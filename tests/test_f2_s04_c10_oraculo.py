# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C10 (sonnet): mover paredes na tela, MM e "Mover" no botao direito (spec F2-S04 §4.4, decisoes 6, 10, 11). Hoje: AttributeError.
CONTRATO (so parede_controle.py e main_window.py; nada em painel_3d.py). `openbim_app.viewport.parede_controle`: vetor_mover(base, destino) ->
  (dx, dy, 0.0). DesenhoMover(DesenhoParede)(cota=0.0, simbolo="m"): sem encadear; o ponto guarda o z que veio e a distancia (fantasma e
  digitada) e HORIZONTAL; `vetores_pedidos` = vetor_mover do confirmado (clique 2 ou Enter), esvaziado por `paredes_pedidas.clear()`.
  ControladorParede.iniciar_mover(guids, executar, simbolo="m") -> bool: liga como a parede (aviso "...base...", depois "Clique o destino");
  cliques, Shift, digitos, Enter, Esc e cartao como no C7b. Confirmar = `executar((dx, dy, 0.0))` (metros) UMA vez e a ferramenta termina
  (ferramenta_mudou("selecionar")); Esc: texto, base, sai. Fantasma (so depois da base), COR_FANTASMA, espaco da cena: 12 arestas da caixa de
  cada guid (`painel._caixas`) deslocada pelo vetor atual + 1 segmento base->cursor; nada na posicao original.
MainWindow: `_acionar_comando("mover")` (MM) = `_iniciar_mover(selecionados)`; `acao_mover_arvore(guids)` -> QAction "Mover" ou None, ligada em
  `controle_visibilidade.ao_niveis` com a de "Niveis...". Entram so IfcWall; sem parede, sem edicao ou ModeloOcupado: nao inicia e avisa (ms > 0).
  Parede ativa vira Selecionar. Travada tambem move (nao consulta `reconhecer_editavel`). `executar(v)` = `paredes.mover` (chamado pelo modulo;
  ModeloOcupado e ParedeInvalida viram aviso, sem excecao nem passo) + `self._aplicar_resumo(resumo)` (3D, arvore, painel C8a)."""
import numpy as np
import pytest
from PySide6.QtCore import Qt

from openbim_app import paredes, unidades
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.viewport import parede_controle as PC
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f1_s07_n6a_oraculo import GA, SHIFT, _construir, _fechar, qapp  # noqa: F401
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s04_c7b_oraculo import digitar, fant, ponto, tecla, tem
from test_f2_s04_c7c2_oraculo import m, tela  # noqa: F401


def test_vetor_mover_so_horizontal():
    assert PC.vetor_mover((1.0, 2.0, 5.0), (4.0, 6.0, 9.0)) == (3.0, 4.0, 0.0) and PC.vetor_mover((4.0, 6.0, 1.0), (1.0, 2.0, -3.0)) == (-3.0, -4.0, 0.0)

def test_desenho_cliques_shift_distancia_horizontal_e_esc():
    d = PC.DesenhoMover()
    d.clicar((0.0, 0.0, 1.0))
    d.mover((3.0, 1.0, 1.0))
    assert d.fantasma()[2] == pytest.approx(np.hypot(3, 1)) and d.vetores_pedidos == []
    d.ortogonal(True)
    d.clicar((3.0, 1.0, 1.0))  # Shift: preso ao eixo mais proximo
    assert d.vetores_pedidos == [(3.0, 0.0, 0.0)]
    d.paredes_pedidas.clear()
    assert d.vetores_pedidos == [] and d.fantasma() is None  # sem encadear: o proximo clique e uma base nova
    d.ortogonal(False)
    d.clicar((0.0, 0.0, 1.0))
    d.mover((3.0, 4.0, 7.0))  # 3D seria 7,8 m; horizontal e 5 m
    assert d.fantasma()[2] == pytest.approx(5.0)
    d.digitar("2")
    d.enter()
    (v,) = d.vetores_pedidos
    assert v[:2] == pytest.approx((1.2, 1.6)) and v[2] == 0.0
    d.paredes_pedidas.clear()
    d.clicar((0.0, 0.0, 0.0))
    d.mover((3.0, 4.0, 0.0))
    d.digitar("2,5,")
    d.enter()
    assert d.texto_invalido and d.vetores_pedidos == [] and d.esc() == "texto" and d.esc() == "ponto" and d.esc() == "sair"

@pytest.fixture
def pn(qapp, tmp_path, monkeypatch):
    p = _construir(qapp, tmp_path, monkeypatch)  # lote com a peca GA: caixa (0,0,0)-(2,2,2) em p._caixas
    p._cena.pecas = {}  # sem captura: vale raio x plano
    yield p
    _fechar(p)

def ligar(p):
    rec = []
    assert p._parede_ctrl.iniciar_mover((GA,), rec.append) is True
    return rec

def test_dois_cliques_executam_uma_vez_e_terminam(pn):
    rec = ligar(pn)
    assert pn.parede_ativa() and pn._superficies[0].hasMouseTracking() and "base" in pn.avisos[-1][0]
    ponto(pn, 0.5, 0.25, clicar=True)
    assert rec == [] and "Clique o destino" in pn.avisos[-1][0]
    ponto(pn, 3.0, 1.5, clicar=True)
    assert rec == [pytest.approx((2.5, 1.25, 0.0))]
    assert not pn.parede_ativa() and pn.ferramentas == ["selecionar"] and len(fant(pn)) == 0

def test_fantasma_desloca_a_caixa_e_segue_o_cursor(pn):
    ligar(pn)
    ponto(pn, 1.0, 1.0)
    assert len(fant(pn)) == 0  # sem base nao ha fantasma
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 3.0, 1.0)
    f = fant(pn)
    assert len(f) == 13 and tem(f, (3, 1, 0), (5, 1, 0)) and tem(f, (3, 1, 0), (3, 1, 2)) and tem(f, (5, 3, 2), (3, 3, 2))
    assert not tem(f, (0, 0, 0), (2, 0, 0))  # a posicao original nao e desenhada
    assert any(np.allclose(s[:, :2], ((0, 0), (3, 1))) or np.allclose(s[:, :2], ((3, 1), (0, 0))) for s in f)
    ponto(pn, 0.0, 4.0)
    assert tem(fant(pn), (0, 4, 0), (2, 4, 0)) and not tem(fant(pn), (3, 1, 0), (5, 1, 0)) and pn.parede_cartao() == (unidades.formatar(4.0, "m"), False)

def test_shift_e_distancia_digitada(pn):
    rec = ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 3.0, 1.0, mods=SHIFT)
    assert tem(fant(pn), (3, 0, 0), (5, 0, 0))  # Shift: ortogonal no fantasma
    ponto(pn, 3.0, 1.0, mods=SHIFT, clicar=True)
    assert rec == [pytest.approx((3.0, 0.0, 0.0))]
    rec = ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 3.0, 4.0)
    digitar(pn, "2")
    assert pn.parede_cartao() == ("2", False) and tem(fant(pn), (3, 4, 0), (5, 4, 0))  # texto nao muda o fantasma ate o Enter
    tecla(pn, Qt.Key_Return)
    assert rec == [pytest.approx((1.2, 1.6, 0.0))] and not pn.parede_ativa()

def test_esc_enter_e_parar_nao_executam(pn):
    rec = ligar(pn)
    tecla(pn, Qt.Key_Return)  # sem base e sem texto: nada
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 2.0, 0.0)
    digitar(pn, "9")
    tecla(pn, Qt.Key_Escape)  # 1o Esc: so o texto
    assert pn.parede_ativa() and pn.parede_cartao()[0] == unidades.formatar(2.0, "m") and len(fant(pn)) == 13
    tecla(pn, Qt.Key_Escape)  # 2o: a base
    assert pn.parede_ativa() and len(fant(pn)) == 0
    tecla(pn, Qt.Key_Escape)  # 3o: sai
    assert not pn.parede_ativa() and pn.ferramentas == ["selecionar"]
    ligar(pn)
    pn.definir_ferramenta("selecionar")
    assert not pn.parede_ativa() and pn.ferramentas == ["selecionar"] and rec == []

def _nivel(m):
    with m.s.ler() as f: return next(n.GlobalId for n in f.by_type("IfcBuildingStorey") if n.Name == "Térreo")  # noqa: E701

def _parede(m, p1=(0.0, 0.0), p2=(4.0, 0.0)):
    return paredes.criar(m.s, m.h, paredes.Geo(_nivel(m), p1, p2, 0.0, 2.8, 0.15, "eixo", None), fabrica=("Parede 15 cm", "Alvenaria"))

def _pts(m, g):
    with m.s.ler() as f: geo = paredes.ler(f, g)  # noqa: E701
    return tuple(np.round(geo.p1, 6)), tuple(np.round(geo.p2, 6))

class Mov:
    def __init__(self, t):
        self.t, self.w = t, t.w
        self.cap, self.resumos = [], []
        t.mp.setattr(self.w.viewport_3d._parede_ctrl, "iniciar_mover", lambda g, ex, simbolo="m": self.cap.append((tuple(g), ex, simbolo)) or True)
        t.mp.setattr(self.w, "_aplicar_resumo", lambda r=None, **k: self.resumos.append(r))

    def selecionar(self, *guids):
        v = self.w.viewport_3d
        v._caixas.update({g: ((0, 0, 0), (1, 1, 1)) for g in guids})
        v.definir_selecao(tuple(guids))

    avisou = lambda self: any(ms > 0 for _, ms in self.t.avisos)  # noqa: E731
@pytest.fixture
def mv(tela):
    return Mov(tela)

@pytest.mark.parametrize("travada", [False, True])
def test_mm_move_as_paredes_em_um_passo(mv, m, monkeypatch, travada):
    g1, g2 = _parede(m), _parede(m, (0.0, 3.0), (4.0, 3.0))
    if travada:
        monkeypatch.setattr(paredes, "reconhecer_editavel", lambda f, guid: paredes.Reconhecimento("travada", "abertura"))
    mv.selecionar(g1, g2)
    mv.w._acionar_comando("mover")
    [(gs, executar, simbolo)] = mv.cap
    assert set(gs) == {g1, g2} and simbolo == unidades.escolhas(mv.w._prefs_unidades(), m.f)["comprimento"][0]
    antes = m.h.rotulo_desfazer
    executar((2.0, 1.0, 0.0))
    assert _pts(m, g1) == ((2.0, 1.0), (6.0, 1.0)) and _pts(m, g2) == ((2.0, 4.0), (6.0, 4.0))
    assert m.h.rotulo_desfazer == "Mover" and len(mv.resumos) == 1 and {g1, g2} <= set(mv.resumos[0].alterados)
    with m.s.escrever() as esc:
        m.h.desfazer(esc)  # 1 passo desfaz as duas
    assert _pts(m, g1) == ((0.0, 0.0), (4.0, 0.0)) and _pts(m, g2) == ((0.0, 3.0), (4.0, 3.0)) and m.h.rotulo_desfazer == antes

def test_so_parede_e_nao_inicia_sem_parede_ou_edicao(mv, m):
    g, nivel = _parede(m), _nivel(m)
    mv.selecionar(g, nivel)
    mv.w._acionar_comando("mover")
    assert [c[0] for c in mv.cap] == [(g,)]  # o nivel e ignorado
    for sel in ((nivel,), ()):
        mv.cap.clear(), mv.t.avisos.clear()
        mv.selecionar(*sel)
        mv.w._acionar_comando("mover")
        assert mv.cap == [] and mv.avisou(), sel
    mv.cap.clear(), mv.t.avisos.clear()
    mv.selecionar(g)
    mv.t.mp.setattr(mv.w, "_edicao_ligada", lambda: False)
    mv.w._acionar_comando("mover")
    assert mv.cap == [] and mv.avisou()
    mv.t.mp.setattr(mv.w, "_edicao_ligada", lambda: True)
    mv.w._acionar_comando("parede")  # Parede ativa vira Selecionar ao mover
    mv.w._acionar_comando("mover")
    # F2-S09: a coluna ganhou o botao Mover, que fica marcado durante a ferramenta
    assert mv.w.coluna_ferramentas.ferramenta() == "mover" and not mv.t.barra_visivel and len(mv.cap) == 1

def test_botao_direito_mover(mv, m):
    g, nivel, w = _parede(m), _nivel(m), mv.w
    ao = w.controle_visibilidade.ao_niveis
    assert ao((g,)).text() == "Mover" and ao((nivel,)).text() == "Níveis…" and ao((g, nivel)).text() == "Mover"
    assert w.acao_mover_arvore((nivel,)) is None and w.acao_mover_arvore(()) is None
    ao((g,)).trigger()
    assert [c[0] for c in mv.cap] == [(g,)]
    mv.t.mp.setattr(w, "_edicao_ligada", lambda: False)
    assert w.acao_mover_arvore((g,)) is None

@pytest.mark.parametrize("falha", ["ocupado", "invalida", "vetor_com_z"])
def test_recusa_vira_aviso_sem_excecao_e_sem_passo(mv, m, monkeypatch, falha):
    g = _parede(m)
    mv.selecionar(g)
    mv.w._acionar_comando("mover")
    executar, n = mv.cap[0][1], m.h.rotulo_desfazer
    if falha != "vetor_com_z":  # com z o paredes.mover de verdade recusa
        def levanta(*a, **k):
            raise ModeloOcupado("x") if falha == "ocupado" else paredes.ParedeInvalida("posição que não se calcula")
        monkeypatch.setattr(paredes, "mover", levanta)
    executar((1.0, 0.0, 0.5 if falha == "vetor_com_z" else 0.0))
    assert mv.avisou() and mv.resumos == [] and m.h.rotulo_desfazer == n and _pts(m, g) == ((0.0, 0.0), (4.0, 0.0))

def test_apos_mover_selecao_painel_e_resumo_reais(mv, m, monkeypatch):
    g, w = _parede(m), mv.w
    v, setas = w.viewport_3d, []
    monkeypatch.setattr(v, "definir_seta_parede", setas.append)
    monkeypatch.setattr(w, "_aplicar_resumo", type(w)._aplicar_resumo.__get__(w))  # o de verdade (a Tela o trocara)
    monkeypatch.setattr(w, "_produtos_3d", {g: 1})  # a janela so refaz arvore e painel quando ha 3D carregado
    mv.selecionar(g)
    w._ctrl_propriedades.selecao_mudou((g,))
    antes = setas[-1]
    w._acionar_comando("mover")
    mv.cap[0][1]((2.0, 0.0, 0.0))
    assert v.guids_selecionados() == (g,) and setas[-1] is not None and setas[-1][0][0] == pytest.approx(antes[0][0] + 2.0)  # painel C8a refeito
