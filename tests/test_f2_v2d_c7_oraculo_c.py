# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C7, parte c (Opus; so o autor do oraculo edita): corridas (lote durante o corte, passo durante o corte,
aba fechada durante o corte, limpeza), duas abas do mesmo nivel, filtro de faixa em todo lote, malha vazia, 1 parcial por passo.
Contrato: docs/state/reports/F2-V2D/C7-api-oraculo.md. O corte e travado no espiao de leve.cortar_malha_no_plano (fora da trava
da sessao: travar dentro do ler() prenderia o escrever do passo). Hoje: falha em w.ligacao_planta (AttributeError)."""
import numpy as np
import shiboken6
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from test_f2_v2d_c2_oraculo import _caixa
from test_f2_v2d_c7_oraculo import (  # noqa: F401  (fixtures)
    TOL, _aguardar, ligar_cena, _pastas_isoladas, abrir, com_cena, desenhados, erros, janela7, mover, parede)
from test_f2_v2d_c7_oraculo_b import com_cena_v, corte_igual, espioes, lote, vigiar  # noqa: F401  (fixtures)


def travar(s, *chamadas):
    """Trava o proximo corte no fundo, faz as chamadas (na tela) e devolve o Event que solta."""
    import threading
    s.parar, s.entrou = threading.Event(), threading.Event()
    for f in chamadas:
        f()
    assert _aguardar(s.entrou.is_set, 15.0), "o corte do lote nao comecou no fundo"
    return s.parar


def caixa_em(x, y=20.0):  # caixa 1 x 0,5 m cortada pelo plano (z local -4..0; z_c local -1,8)
    return _caixa(x, y, -4.0, x + 1.0, y + 0.5, 0.0)


def test_01_lote_novo_durante_o_corte_vence_o_velho(com_cena_v, erros):
    t, s, lig = com_cena_v, com_cena_v.s, com_cena_v.lig
    solta = travar(s, lambda: t.v.atualizar_pecas(lote({t.A: caixa_em(0.0)}), [t.A]))
    t.v.atualizar_pecas(lote({t.A: caixa_em(5.0)}), [t.A])
    _aguardar(lambda: False, 0.5)  # sem ordem, o lote 2 acabaria e seria aplicado aqui, antes do 1
    solta.set()
    assert lig.aguardar(15.0)
    assert np.allclose(lig.camada.peca(t.A).caixa, (5.0, 20.0, 6.0, 20.5), atol=TOL), "aplicado na ordem dos pedidos"
    assert erros == []


def test_02_passo_com_cena_nao_descarta_o_corte_do_lote(com_cena_v, erros):
    t, s, lig = com_cena_v, com_cena_v.s, com_cena_v.lig
    solta = travar(s, lambda: t.v.atualizar_pecas(lote({t.A: caixa_em(0.0)}), [t.A]))
    mover(t, [t.B], 1.0)  # Resumo novo com o corte de A em voo (escrever passa: o corte esta fora da trava)
    solta.set()
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert np.allclose(lig.camada.peca(t.A).caixa, (0.0, 20.0, 1.0, 20.5), atol=TOL), "lote nao some por causa do passo"
    corte_igual(lig, t.B, (1.0, 3.0), (5.0, 3.0))
    assert erros == []


def test_03_aba_fechada_durante_o_corte(com_cena_v, erros):
    t, s, lig, w = com_cena_v, com_cena_v.s, com_cena_v.lig, com_cena_v.w
    widget, gid = lig.widget, lig.gid
    reg = vigiar(lig)
    solta = travar(s, lambda: t.v.atualizar_pecas(lote({t.A: caixa_em(0.0)}), [t.A]))
    assert w.fechar_aba(w.abas.indice_da_vista(gid))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    assert not shiboken6.isValid(widget) and w.ligacao_planta(gid) is None and not lig.aberta()
    n, saidas = len(reg), s.saidas
    solta.set()
    assert _aguardar(lambda: s.saidas > saidas, 15.0)
    _aguardar(lambda: False, 0.5)  # deixa o resultado atrasado chegar
    t.v.atualizar_pecas(lote({t.B: caixa_em(9.0)}), [t.B])  # 3D segue; a ligacao fechada nao escuta
    _aguardar(lambda: False, 0.5)
    assert len(reg) == n, "resultado atrasado nao toca a camada da aba fechada"
    assert erros == [], "nada de excecao (widget destruido, sinal de objeto apagado)"
    assert t.w.abrir_planta(t.vistas["Planta Térreo"]) and abrir(t).aberta(), "reabrir cria ligacao nova"


def test_04_duas_abas_do_mesmo_nivel(com_cena_v, erros):
    import ifcopenshell.api
    from openbim_app import vistas_ifc as V
    t, w, lig1 = com_cena_v, com_cena_v.w, com_cena_v.lig
    pr = w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        f = tx.ifc
        gid2 = V.criar_vista(f, "Planta Térreo B", "PLANTA")
        ifcopenshell.api.run("spatial.assign_container", f, products=[f.by_guid(gid2)], relating_structure=f.by_guid(t.niveis["Térreo"]))
    t.vistas["Planta Térreo B"] = {"gid": gid2, "nome": "Planta Térreo B"}
    lig2 = abrir(t, "Planta Térreo B", "Térreo")
    assert lig2 is not lig1 and lig1.aberta() and lig2.camada.nivel == lig1.camada.nivel == t.niveis["Térreo"]
    n = w.abas.pilha.count()
    w.abrir_planta(t.vistas["Planta Térreo"])  # reabrir a vista aberta: so ativa, mesma ligacao e mesma pagina
    assert w.ligacao_planta(lig1.gid) is lig1 and w.ligacao_ativa() is lig1 and w.abas.pilha.count() == n and lig1.aberta()
    assert lig2.camada.z_c == lig1.camada.z_c and {t.A, t.B} <= set(lig2.camada.guids())
    c = parede(t, (0.0, 6.0), (4.0, 6.0))
    assert w.aguardar_3d(15.0) and lig1.aguardar(15.0) and lig2.aguardar(15.0)
    corte_igual(lig1, c, (0.0, 6.0), (4.0, 6.0))
    corte_igual(lig2, c, (0.0, 6.0), (4.0, 6.0))
    t.v.definir_selecao((c,))
    assert lig1.widget.selecionados() == lig2.widget.selecionados() == (c,)
    assert w.fechar_aba(w.abas.indice_da_vista(lig1.gid))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    d = parede(t, (0.0, 9.0), (4.0, 9.0))
    assert w.aguardar_3d(15.0) and lig2.aguardar(15.0) and lig2.aberta()
    corte_igual(lig2, d, (0.0, 9.0), (4.0, 9.0))
    assert erros == []


def _faixa(t, sufixo, y):
    """Paredes em volta da faixa do Terreo [0, 3) (cotas do mundo)."""
    return {
        "N" + sufixo: parede(t, (0.0, y), (4.0, y)),  # Terreo, cortada
        "H" + sufixo: parede(t, (0.0, y + 1), (4.0, y + 1), base=3.3, altura=0.5),  # Terreo, acima da faixa
        "C" + sufixo: parede(t, (0.0, y + 2), (4.0, y + 2), nivel="Cobertura"),  # Cobertura, fora da faixa
        "X" + sufixo: parede(t, (0.0, y + 3), (4.0, y + 3), base=-2.5, altura=3.0, nivel="Cobertura"),  # cruza o corte
        "L" + sufixo: parede(t, (0.0, y + 4), (4.0, y + 4), base=-0.2, altura=0.2),  # encosta na base
    }


def _confere_faixa(lig, p, s):
    assert len(lig.camada.peca(p["N" + s]).aneis) == 1
    assert lig.camada.peca(p["H" + s]) is None, "Terreo acima da faixa fica fora (filtro da faixa, nao do leve)"
    assert lig.camada.peca(p["C" + s]) is None
    x = lig.camada.peca(p["X" + s])
    assert x is not None and x.outro_nivel and len(x.aneis) == 1, "outro nivel cortado pelo plano entra esmaecido"
    lo = lig.camada.peca(p["L" + s])
    assert lo is not None and len(lo.arestas) and not len(lo.segmentos), "laje encostada na base entra (vista)"


def test_05_faixa_no_abrir_e_em_todo_lote(janela7, monkeypatch, erros):
    t = janela7
    ligar_cena(t, monkeypatch)
    p = _faixa(t, "1", 6.0)
    assert t.w.aguardar_3d(15.0)
    lig = abrir(t)
    assert p["H1"] not in t.cena.pedidos and p["C1"] not in t.cena.pedidos, "malha so de quem cruza a faixa (§6.2)"
    assert {p["N1"], p["X1"], p["L1"]} <= set(t.cena.pedidos)
    _confere_faixa(lig, p, "1")
    p.update(_faixa(t, "2", 12.0))  # depois de aberta: chegam por lote parcial
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    _confere_faixa(lig, p, "2")
    _confere_faixa(lig, p, "1")
    assert erros == []


def test_06_malha_ausente_ou_vazia_vira_retangulo_da_caixa(janela7, monkeypatch):
    from openbim_app.planta2d import leve
    t = janela7
    ligar_cena(t, monkeypatch)
    n, e1, e2 = (parede(t, (0.0, y), (4.0, y)) for y in (0.0, 3.0, 6.0))
    assert t.w.aguardar_3d(15.0)
    t.cena.trocar = {e1: None, e2: (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int64))}  # acima do limite / vazia
    recebidas, adicionar0 = [], leve.CamadaLeve.adicionar
    monkeypatch.setattr(leve.CamadaLeve, "adicionar", lambda self, m: (recebidas.extend(m.values()), adicionar0(self, m))[1])
    lig = abrir(t)
    corte_igual(lig, n, (0.0, 0.0), (4.0, 0.0))
    for g in (e1, e2):
        p, (mn, mx) = lig.camada.peca(g), t.v._caixas[g]
        assert p is not None and p.provisoria and len(p.arestas) == 4, f"{g}: retangulo provisorio da caixa do 3D"
        assert np.allclose(p.caixa, (mn[0], mn[1], mx[0], mx[1]), atol=TOL)
    for m in recebidas:
        assert (m.verts is not None and len(m.verts)) or m.caixa is not None, "Malha sem vertices e sem caixa e erro do chamador"


def test_07_limpeza_descarta_o_corte_em_voo_e_deslocamento_novo_refaz_o_corte(com_cena_v, erros):
    t, s, lig = com_cena_v, com_cena_v.s, com_cena_v.lig
    solta = travar(s, lambda: t.v.atualizar_pecas(lote({t.A: caixa_em(0.0)}), [t.A]))
    t.v.limpar()  # recarga inteira: cena vazia
    QApplication.processEvents()
    assert lig.camada.guids() == [], "planta esvazia junto com a cena"
    solta.set()
    assert lig.aguardar(15.0) and lig.camada.guids() == [], "corte de antes da limpeza descartado"
    novo = (10.0, -20.0, 0.0)  # a recarga pode mudar o deslocamento
    t.v._adaptador.deslocamento = np.array(novo)
    t.v.adicionar_lote(lote({t.A: _caixa(0.0, 0.0, 0.0, 4.0, 0.15, 2.8)}, novo))
    assert lig.aguardar(15.0)
    assert abs(lig.camada.z_c - 1.2) < 1e-6, "z_c refeito com o deslocamento do lote"
    assert len(lig.camada.peca(t.A).aneis) == 1, "z [0; 2,8] local cruza o corte em 1,2"
    assert erros == []


def test_08_com_cena_um_parcial_so_por_passo(com_cena_v):
    t, s, lig = com_cena_v, com_cena_v.s, com_cena_v.lig
    s.lotes.clear()
    c = parede(t, (0.0, 6.0), (4.0, 6.0))
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert len(s.lotes) == 1, "com obimcore a planta usa o lote do 3D, sem parcial proprio"
    corte_igual(lig, c, (0.0, 6.0), (4.0, 6.0))


def test_09_nivel_refeito_pelo_passo(com_cena_v):
    import ifcopenshell.api
    t, lig, pr = com_cena_v, com_cena_v.lig, com_cena_v.w.projeto
    assert not lig.camada.peca(t.A).outro_nivel
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:  # A passa a ser do nivel de cima
        f = tx.ifc
        ifcopenshell.api.run("spatial.assign_container", f, products=[f.by_guid(t.A)], relating_structure=f.by_guid(t.niveis["Cobertura"]))
    t.w._aplicar_resumo(tx.resumo)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    p = lig.camada.peca(t.A)
    assert p is not None and p.nivel == t.niveis["Cobertura"] and p.outro_nivel, "nivel relido para as pecas do passo"
    assert not lig.camada.peca(t.B).outro_nivel
