# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S05-UI2: C12 (PainelPiso), C13 (DialogoTipoPiso), C14 (dividir/juntar/mover D3), C15 (hachura)."""
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import edicao, pisos
from openbim_app.desenho import estilo
from openbim_app.dialogo_tipo_piso import DialogoTipoPiso
from openbim_app.main_window import precisa_confirmar_destravar_piso
from openbim_app.painel_piso import PainelPiso
from openbim_app.planta2d import leve, piso_ferramenta, piso_opcoes, vista
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import LAJE, PISO, _caixa, _casa_2_comodos, _niveis
from test_f2_s05_ui1_oraculo import _WidgetFalso, _caixa_malha


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_c13_dialogo_tipo_piso_camadas_e_travadas(app, novo):
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    # Criar tipo novo: tela vem cima->baixo (Ceramica, Argamassa, Concreto); IFC grava baixo->cima
    d = DialogoTipoPiso(x.s, x.h, ("m", 1.0, 2))
    assert d.valido
    assert [m for m, _, _ in d.camadas_tela()] == ["Cerâmica", "Argamassa", "Concreto"]
    d.edt_nome.setText("Piso Teste")
    d.adicionar_camada("Manta", 0.005, "acabamento")
    d.mover_camada(3, -3)  # sobe Manta para o topo
    d.remover_camada(0)  # remove Manta
    assert [m for m, _, _ in d.camadas_tela()] == ["Cerâmica", "Argamassa", "Concreto"]
    assert d.ok() and d.guid_tipo is not None
    with x.s.ler() as arq:
        cs = pisos._camadas_tp(arq, arq.by_guid(d.guid_tipo), 1000.0)
    assert [c.material for c in cs] == ["Concreto", "Argamassa", "Cerâmica"]

    # Editar tipo com piso travado: cancelar nao altera; confirmar continua
    n0 = _niveis(x.f)[0].GlobalId
    g_p = pisos.criar(x.s, x.h, pisos.GeoPiso(n0, (pisos.Regiao(((0, 0), (3, 0), (3, 3), (0, 3)), ()),), 0.0, d.guid_tipo, False))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="travar"):
        esc.arquivo.by_guid(g_p).Representation.Representations[0].Items[0].Depth = 150.0  # trava pelo tipo != extrusao
    confirmados = []
    d_canc = DialogoTipoPiso(x.s, x.h, ("m", 1.0, 2), tipo=d.guid_tipo, confirmar=lambda lista: (confirmados.append(lista), False)[1])
    d_canc._linhas[0][2].setText("0,02")
    assert d_canc.ok() is False and confirmados
    d_ok = DialogoTipoPiso(x.s, x.h, ("m", 1.0, 2), tipo=d.guid_tipo, confirmar=lambda _lista: True)
    d_ok._linhas[0][2].setText("0,02")
    assert d_ok.ok() is True
    valido(x.f)


def test_c12_painel_piso_editavel_solto_e_travado(app, novo):
    x, n0, tp_w, ws = _casa_2_comodos(novo)
    tp = pisos.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    rg, lig = pisos.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    g = pisos.criar(x.s, x.h, pisos.GeoPiso(n0, (rg,), 0.0, tp, False), vinculo=pisos.Vinculo("face_interna", lig, ()))
    furo = ((1.0, 1.0), (1.6, 1.0), (1.6, 1.6), (1.0, 1.6))
    pisos.mudar(x.s, x.h, g, furos=((furo,),))

    p = PainelPiso()
    assert p.mostrar(g, x.s, x.h, ("m", 1.0, 2))
    assert "Vinculado" in p.lbl_contorno.text()
    assert p.btn_tirar_furos.isEnabled()
    p.edt_topo.setText("-0,05")
    p._topo_enter()
    p.ck_solo.setChecked(True)
    p._aplicar(solo=True)
    p._tirar_furos()
    geo = pisos.ler(x.f, g)
    assert geo.deslocamento == pytest.approx(-0.05) and geo.solo is True and geo.regioes[0].furos == ()
    assert not p.btn_tirar_furos.isEnabled()

    # D2: apagar parede ligada -> painel mostra Solto
    edicao.apagar(x.s, x.h, [ws[3]])
    p.mostrar(g, x.s, x.h, ("m", 1.0, 2))
    assert "Solto" in p.lbl_contorno.text()

    # Piso travado -> controles desabilitados e motivo
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="travar"):
        esc.arquivo.by_guid(g).Representation.Representations[0].Items[0].Depth = 150.0
    p.mostrar(g, x.s, x.h, ("m", 1.0, 2))
    assert not p.edt_topo.isEnabled() and "travado" in p.lbl_motivo.text().lower()
    valido(x.f)


def test_c14_dividir_ferramenta_e_confirmacao_d3(app, novo):
    x, n0, tp_w, ws = _casa_2_comodos(novo)
    tp = pisos.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    rg, lig = pisos.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    g = pisos.criar(x.s, x.h, pisos.GeoPiso(n0, (rg,), 0.0, tp, False), vinculo=pisos.Vinculo("face_interna", lig, ()))

    # D3: mover piso vinculado sozinho pede confirmacao; junto com todas as paredes nao pede
    assert precisa_confirmar_destravar_piso(x.h, [g], []) == [g]
    assert precisa_confirmar_destravar_piso(x.h, [g], lig[:-1]) == [g]
    assert precisa_confirmar_destravar_piso(x.h, [g], lig) == []

    # FerramentaPiso2D.iniciar_dividir: 2 cliques dividem o piso
    ns = piso_opcoes.ler_niveis_validos(x.s)
    b = piso_opcoes.BarraOpcoesPiso()
    b.recarregar(ns, [], "m")
    b.travar_nivel(n0)
    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    w_lig = SimpleNamespace(camada=cam, widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    ferr = piso_ferramenta.FerramentaPiso2D(w_lig, x.s, x.h, b, on_criado=criados.append)
    ferr.iniciar_dividir(g)
    ferr.mouse_clicar(1.5, -1.0)
    ferr.mouse_clicar(1.5, 4.0)
    assert len(criados) == 1
    slabs = x.f.by_type("IfcSlab")
    assert len(slabs) == 2
    valido(x.f)


def test_c15_hachura_corte_e_planta(app):
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><g class="IfcSlab cut" id="1"><path d="M0,0 L1,0 L1,1 L0,1 L0,0"/></g></svg>'
    estilizado = estilo.aplicar_estilo(svg, "1:100")
    assert 'id="hachura-piso"' in estilizado and ".IfcSlab.cut path" in estilizado

    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.adicionar({"piso": _caixa_malha(0, 0, -0.10, 4, 3, 0.0, "n0", eh_piso=True)})
    vp = vista.VistaPlanta(cam)
    vp.resize(400, 300)
    cmds = vp.comandos_desenho()
    tipos = [c.tipo for c in cmds]
    assert "hachura" in tipos and "vista" in tipos
    assert tipos.index("hachura") < tipos.index("vista")
