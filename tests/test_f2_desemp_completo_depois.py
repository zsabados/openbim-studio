# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP corte C: ao abrir a planta, o desenho completo so e pedido depois que a planta leve chegou."""
import pytest

from test_f2_v2d_c7_oraculo import abrir, ligar_cena, parede
from test_f2_v2d_c8c_oraculo import _pastas_isoladas, erros, janela8  # noqa: F401


@pytest.fixture
def cena_com_paredes(janela8, monkeypatch):
    t = janela8
    ligar_cena(t, monkeypatch)
    t.A = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert t.w.aguardar_3d(15.0) and t.A in t.cena.malhas
    t.no_pedido = []  # o que a camada leve tinha quando o completo foi pedido
    original = t.ger.pedir

    def pedir(*a, **kw):
        lig = t.w.ligacao_planta(a[2])
        t.no_pedido.append(set() if lig is None else set(lig.camada.guids()))  # None: pedido de dentro do __init__
        return original(*a, **kw)
    monkeypatch.setattr(t.ger, "pedir", pedir)
    return t


def test_completo_so_depois_da_leve(cena_com_paredes, erros):
    t = cena_com_paredes
    abrir(t)
    assert len(t.no_pedido) == 1 and t.A in t.no_pedido[0]
    assert erros == []


@pytest.mark.parametrize("onde", ["_trabalho", "_carga_inicial"])
def test_leve_que_falha_nao_segura_o_completo(cena_com_paredes, monkeypatch, onde):
    from openbim_app.planta2d.ligacao import LigacaoPlanta
    t = cena_com_paredes

    def quebra(*a, **kw):
        raise RuntimeError("leve quebrada")
    if onde == "_trabalho":
        monkeypatch.setattr(LigacaoPlanta, onde, quebra)
        t.w.abrir_planta(t.vistas["Planta Térreo"])
        lig = t.w.ligacao_planta(t.vistas["Planta Térreo"]["gid"])
    else:
        original = LigacaoPlanta._trabalho

        def so_a_primeira(lig, obter, gl, gp, desl):
            if lig.pronta():
                quebra()
            return original(lig, obter, gl, gp, desl)
        monkeypatch.setattr(LigacaoPlanta, "_trabalho", so_a_primeira)
        t.w.abrir_planta(t.vistas["Planta Térreo"])
        lig = t.w.ligacao_planta(t.vistas["Planta Térreo"]["gid"])
    assert lig.aguardar(15.0)
    assert len(t.no_pedido) == 1
    assert not lig.ocupada()


def test_fechar_no_meio_nao_pede_nem_deixa_pendencia(cena_com_paredes, erros):
    t = cena_com_paredes
    gid = t.vistas["Planta Térreo"]["gid"]
    t.w.abrir_planta(t.vistas["Planta Térreo"])
    lig = t.w.ligacao_planta(gid)
    lig.fechar()
    assert lig.aguardar(15.0) and t.no_pedido == []
    assert erros == []
