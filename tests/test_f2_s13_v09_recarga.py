# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V09: estado que sobrevive à recarga da faixa (subjacência desligada e cota do nível mudada)."""
import pytest

import openbim_app.paredes as PA
import openbim_app.vistas_ifc as V
import test_f2_s13_v04_painel_vista as V4
import test_f2_v2d_b3_oraculo as B3
from openbim_app.sessao_modelo import ModeloOcupado
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s13_v01_navegador import ocupado
from test_f2_s13_v09_oraculo import MODOS, assentar, bruto, desfazer, faixa, montar, por_caixas, visto
from test_f2_v2d_c7_oraculo import _aguardar, _pastas_isoladas, abrir, erros, janela7  # noqa: F401


def test_subjacencia_religada_depois_de_mudar_a_faixa(janela7, monkeypatch, erros):  # noqa: F811
    t = montar(janela7, monkeypatch, "leve")
    t.g = por_caixas(t, {"de_baixo": ("IfcWall", 0.0, 2.0)})
    t.g |= por_caixas(t, {"parede": ("IfcWall", 0.0, 2.8)}, "Cobertura", y=5.0)
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t, "Planta Cobertura")
    assentar(t)
    t.lig.definir_subjacencia(t.niveis["Térreo"])
    assentar(t)
    assert set(visto(t)) == {"parede", "de_baixo"}
    t.lig.definir_subjacencia(None)
    assentar(t)
    faixa(t, 1.3, None)
    t.lig.definir_subjacencia(t.niveis["Térreo"])
    assentar(t)
    assert set(visto(t)) == {"parede", "de_baixo"}
    assert erros == []


@pytest.mark.parametrize("fundo", [None, 0.0])
@pytest.mark.parametrize("modo", MODOS)
def test_cota_do_nivel_muda_com_a_aba_aberta(janela7, monkeypatch, erros, modo, fundo):  # noqa: F811
    t = montar(janela7, monkeypatch, modo)
    t.g = por_caixas(t, {"parede": ("IfcWall", 0.0, 2.8), "movel": ("IfcFurniture", 0.0, 0.7),
                         "alta": ("IfcWall", 1.5, 2.8)})
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t)
    assentar(t)
    faixa(t, 1.2, fundo)
    assert set(visto(t)) == {"parede", "movel"}
    # o 3D falso não sabe recarregar tudo: as peças ficam onde estão (cota absoluta) e só o nível sobe
    monkeypatch.setattr(t.w.viewport_3d._adaptador, "abrir", lambda *a, **k: None)

    def subir(f):
        k, n = PA._k(f), f.by_guid(t.niveis["Térreo"])
        n.Elevation = float(n.Elevation or 0.0) + 0.5 * k
        loc = n.ObjectPlacement.RelativePlacement.Location
        x, y, z = loc.Coordinates
        loc.Coordinates = (x, y, z + 0.5 * k)
    bruto(t, subir)
    assentar(t)
    assert set(visto(t)) == {"parede", "movel", "alta"}, "corte absoluto foi de 1,20 para 1,70"
    desfazer(t)
    assert set(visto(t)) == {"parede", "movel"}
    assert erros == []


def test_modelo_ocupado_na_hora_da_recarga(janela7, monkeypatch, erros):  # noqa: F811
    t = montar(janela7, monkeypatch, "leve")
    t.g = por_caixas(t, {"parede": ("IfcWall", 0.0, 2.8), "mureta": ("IfcWall", 0.0, 0.6)})
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t)
    assentar(t)
    trabalho, recarregar, falhas, armado = t.lig._trabalho, t.lig._recarregar, [], []

    def ocupado_uma_vez(*a):
        if armado:
            armado.clear()
            falhas.append(1)
            raise ModeloOcupado
        return trabalho(*a)

    def armar():  # só a leitura pedida pela recarga falha
        monkeypatch.setattr(t.lig, "_recarregar", recarregar)
        armado.append(1)
        recarregar()
    monkeypatch.setattr(t.lig, "_trabalho", ocupado_uma_vez)
    monkeypatch.setattr(t.lig, "_recarregar", armar)
    faixa(t, 1.2, 0.9)
    assert _aguardar(lambda: set(t.lig.camada.guids()) >= {t.g["parede"]}, 5.0), "a planta ficou em branco"
    assentar(t)
    assert falhas and set(visto(t)) == {"parede"} and erros == []


@pytest.mark.parametrize("caso", ["controle", "limpa_antes_da_volta", "ocupado_e_limpa"])
def test_limpeza_do_3d_junto_da_faixa(janela7, monkeypatch, erros, caso):  # noqa: F811
    t = montar(janela7, monkeypatch, "leve")
    t.g = por_caixas(t, {"parede": ("IfcWall", 0.0, 2.8), "mureta": ("IfcWall", 0.0, 0.6), "alta": ("IfcWall", 1.5, 2.8)})
    assert t.w.aguardar_3d(15.0)
    t.lig = lig = abrir(t)
    assentar(t)
    assert set(visto(t)) == {"parede", "mureta"}

    def recarga():  # o que o 3D faz ao reabrir: limpa e reenvia as peças
        from openbim_app.viewport import atualizacao_3d as A3
        with t.pr.sessao.ler(espera=5) as a:
            lote = A3.lote_parcial(a, list(t.g.values()), t.v._adaptador.deslocamento)
        lig._ao_limpar()
        lig._ao_lote(lote, ())
    _, resumo = B3.gravar(t, lambda f: V.mudar_faixa(f, lig.gid, 1.6, 0.9))
    if caso == "ocupado_e_limpa":
        with ocupado(t):
            lig.passo(resumo)
            B3.esperar(0.5)
            lig._ao_limpar()
        recarga()
    else:
        lig.passo(resumo)
        if caso == "limpa_antes_da_volta":
            recarga()
    assentar(t)
    B3.esperar(0.6)
    assentar(t)
    assert set(visto(t)) == {"parede", "alta"} and erros == []


def test_desligar_a_subjacencia_durante_a_recarga(janela7, monkeypatch, erros):  # noqa: F811
    t = montar(janela7, monkeypatch, "leve")
    t.g = por_caixas(t, {"de_baixo": ("IfcWall", 0.0, 2.0)})
    t.g |= por_caixas(t, {"parede": ("IfcWall", 0.0, 2.8)}, "Cobertura", y=5.0)
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t, "Planta Cobertura")
    assentar(t)
    t.lig.definir_subjacencia(t.niveis["Térreo"])
    assentar(t)
    t.lig._recarregar()
    t.lig.definir_subjacencia(None)
    assentar(t)
    assert t.lig.subjacencia() is None and set(visto(t)) == {"parede"} and erros == []


def test_mudar_so_o_corte_mantem_o_fundo_ilegivel_de_fora(janela7):  # noqa: F811
    t = janela7
    V4.abrir(t, V4.TERREO)
    gid = t.vistas[V4.TERREO]["gid"]
    bruto(t, lambda f: V._gravar_props(f, f.by_guid(gid), "OBIM_View", {"BottomHeight": ("IfcLabel", "baixo")}))
    V4.ev()
    V4.escrever(V4.pv(t).edt_corte, "1,5")
    with t.w.projeto.sessao.ler() as a:
        import ifcopenshell.util.element as UE
        ps = UE.get_psets(a.by_guid(gid))["OBIM_View"]
    assert ps["CutHeight"] == 1.5 and ps.get("BottomHeight") == "baixo"
