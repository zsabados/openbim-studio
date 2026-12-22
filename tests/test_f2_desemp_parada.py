# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP: completo que chega antes dos materiais: a hachura e calculada no fundo, nunca na thread da tela."""
import threading

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_c8c_oraculo import _pastas_isoladas, com_cena, erros, janela8, svg_de  # noqa: F401
from test_f2_v2d_c8c_oraculo_b import _octogono


def test_materiais_depois_do_completo_nao_calculam_hachura_na_tela(com_cena, monkeypatch, erros):
    from openbim_app.planta2d import vista
    t, lig, ger = com_cena, com_cena.lig, com_cena.ger
    original, na_tela = vista._hachura_do_grupo, []

    def espiao(*a):
        na_tela.append(threading.current_thread() is threading.main_thread())
        return original(*a)
    monkeypatch.setattr(vista, "_hachura_do_grupo", espiao)
    lig.materiais.clear()  # o completo chega antes da carga dos materiais
    (p0,) = ger.da_vista(lig.gid)
    ger.responder(p0, svg_de(lig))
    assert lig.aguardar(15.0)
    mat = ("Concreto", "concrete", [], None)
    lig.materiais.update({t.A: mat, t.B: mat})
    lig._trocar()  # o que aplicar() faz quando a carga chega
    assert lig.aguardar(15.0)
    for g in (t.A, t.B):
        e = lig.widget._hach_comp[g]
        assert e[1] == mat and e[3] is not None, "hachura final com o material certo"
    assert na_tela and not any(na_tela), "hachura calculada na thread da tela"
    assert erros == []


def _completo_sem_materiais(t, monkeypatch, erro_em=None, n=40):
    """Completo com n pecas so dele, chegado antes dos materiais. Devolve (guids, guids calculados)."""
    from openbim_app.planta2d import vista
    lig, ger = t.lig, t.ger
    gs = [f"Z{i:021d}" for i in range(n)]
    original, calculados = vista._hachura_do_grupo, []

    def espiao(grupo, mat, esc):
        calculados.append(grupo.guid)
        if grupo.guid == erro_em:
            raise ValueError("peca ruim (simulada)")
        return original(grupo, mat, esc)
    monkeypatch.setattr(vista, "_hachura_do_grupo", espiao)
    lig.materiais.clear()
    (p0,) = ger.da_vista(lig.gid)
    ger.responder(p0, svg_de(lig, extra="".join(_octogono(g, 20.0 + i * 1.5, 0.0) for i, g in enumerate(gs))))
    assert lig.aguardar(15.0)
    return gs, calculados


def test_varios_lotes_na_fila_nao_recalculam_tudo(com_cena, monkeypatch, erros):
    lig = com_cena.lig
    gs, calculados = _completo_sem_materiais(com_cena, monkeypatch)
    solta = threading.Event()
    lig._submeter(lambda: solta.wait(10.0) and None)  # segura o fundo: os lotes se acumulam
    for g in gs[:6]:  # cada lote traz um material e troca, como aplicar()
        lig.materiais[g] = ("Concreto", "concrete", [], None)
        lig._trocar()
    solta.set()
    assert lig.aguardar(15.0)
    assert set(gs) <= set(lig.widget._hach_comp)
    assert len(calculados) <= len(lig.widget._hach_comp) + 6, f"{len(calculados)} calculos"
    assert erros == []


def test_peca_com_erro_nao_tira_a_hachura_das_outras(com_cena, monkeypatch, erros):
    lig = com_cena.lig
    ruim = f"Z{3:021d}"
    gs, _ = _completo_sem_materiais(com_cena, monkeypatch, erro_em=ruim)
    lig.materiais[com_cena.A] = None
    lig._trocar()
    assert lig.aguardar(15.0)
    assert lig.widget._hach_comp[ruim][3] is None
    assert all(lig.widget._hach_comp[g][3] is not None for g in gs if g != ruim)
    assert erros == []
