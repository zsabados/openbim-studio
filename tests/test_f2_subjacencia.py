# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subjacencia na planta (PO, 24/12): padrao Nenhum; mostra de baixo ate o nivel escolhido, em cinza; o cursor gruda mas nao
seleciona; cada planta grava a sua escolha."""
import ifcopenshell.api
import numpy as np
from PySide6.QtWidgets import QApplication, QComboBox

from test_f2_v2d_c7_oraculo import abrir, parede
from test_f2_v2d_c8c_oraculo import _abrir_e_esperar, _pastas_isoladas, completo_de, erros, janela8, retangulo_svg, svg_de  # noqa: F401
from test_f2_v4_c14_oraculo_a import TUDO, _ref, _subsolo, t14  # noqa: F401  (fixture)


def _tres_niveis(t):
    _subsolo(t)
    s = parede(t, (0.0, 20.0), (4.0, 20.0), nivel="Subsolo")
    r = parede(t, (0.0, 6.0), (4.0, 6.0))
    alta = parede(t, (0.0, 11.0), (4.0, 11.0), altura=5.0)  # do Terreo, cruza o corte da Cobertura
    assert t.w.aguardar_3d(15.0)
    return s, r, alta


def _escolher(t, lig, nivel):
    lig.definir_subjacencia(None if nivel is None else t.niveis[nivel])
    assert lig.aguardar(15.0)


def test_padrao_nenhum_e_ate_o_nivel_escolhido(t14, erros):
    t = t14
    s, r, alta = _tres_niveis(t)
    lig = abrir(t, "Planta Cobertura")
    assert lig.subjacencia() is None and not lig.camada.niveis_referencia
    assert lig.camada.peca(r) is None and lig.camada.peca(s) is None
    assert r not in t.cena.pedidos and s not in t.cena.pedidos, "Nenhum: nem pede a malha"
    assert [n for _, n in lig.niveis_abaixo()] == ["Térreo", "Subsolo"]
    _escolher(t, lig, "Térreo")
    _ref(lig, r, t.niveis["Térreo"])
    assert lig.camada.peca(s) is None and s not in t.cena.pedidos
    _escolher(t, lig, "Subsolo")
    _ref(lig, r, t.niveis["Térreo"])
    _ref(lig, s, t.niveis["Subsolo"])
    _escolher(t, lig, "Térreo")
    assert lig.camada.peca(s) is None and lig.camada.peca(r) is not None
    _escolher(t, lig, None)
    assert lig.camada.peca(r) is None and r not in set(lig.camada.consultar_caixa(*TUDO))
    assert lig.camada.peca(alta) is not None, "o que o corte do nivel atravessa continua"
    assert erros == []


def test_referencia_gruda_mas_nao_seleciona(t14, erros):
    from openbim_app.planta2d import selecao2d, snaps2d
    t = t14
    _s, r, alta = _tres_niveis(t)
    lig = abrir(t, "Planta Cobertura")
    _escolher(t, lig, "Térreo")
    cam = lig.camada
    x0, y0, x1, y1 = cam.peca(r).caixa
    assert selecao2d.candidatos(cam, (x0 + x1) / 2, y0, 0.02) == []
    assert r not in selecao2d.caixa(cam, (x0 - 1, y0 - 1), (x1 + 1, y1 + 1))
    assert snaps2d.candidatos({r: cam.peca(r)}, (x1, y1), 0.02), "o ima ainda pega a referencia"
    assert r in set(cam.consultar_caixa(x0, y0, x1, y1))
    a0, b0, a1, b1 = cam.peca(alta).caixa
    assert [c.guid for c in selecao2d.candidatos(cam, (a0 + a1) / 2, b0, 0.02)] == [alta], "cortada: seleciona"
    assert erros == []


def test_cada_planta_grava_a_sua(t14, tmp_path, erros):
    from openbim_app import obim_zip, vistas_ifc as V
    t, w = t14, t14.w
    _s, r, _alta = _tres_niveis(t)
    lig = abrir(t, "Planta Cobertura")
    pr = w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        gid2 = V.criar_vista(tx.ifc, "Planta Cobertura B", "PLANTA")
        ifcopenshell.api.run("spatial.assign_container", tx.ifc, products=[tx.ifc.by_guid(gid2)],
                             relating_structure=tx.ifc.by_guid(t.niveis["Cobertura"]))
    t.vistas["Planta Cobertura B"] = {"gid": gid2, "nome": "Planta Cobertura B"}
    lig_b = abrir(t, "Planta Cobertura B", "Cobertura")
    passos = len(pr.historico._lh)
    _escolher(t, lig, "Subsolo")
    _escolher(t, lig_b, "Térreo")
    assert len(pr.historico._lh) == passos, "opcao de vista: fora do desfazer"
    assert w.fechar_aba(w.abas.indice_da_vista(gid2))
    QApplication.processEvents()
    lig_b2 = abrir(t, "Planta Cobertura B", "Cobertura")
    assert lig_b2.subjacencia() == t.niveis["Térreo"] and lig.subjacencia() == t.niveis["Subsolo"]
    _ref(lig_b2, r, t.niveis["Térreo"])
    assert w.salvar_projeto()
    lat = obim_zip.ler(tmp_path / "obra" / "Casa.obim").lateral
    assert lat.obter("subjacencia", "atual") == {lig.gid: t.niveis["Subsolo"], gid2: t.niveis["Térreo"]}
    _abrir_e_esperar(w, tmp_path / "obra" / "Casa.ifc")  # reabre o projeto do disco
    lig = abrir(t, "Planta Cobertura")
    assert lig.subjacencia() == t.niveis["Subsolo"]
    _ref(lig, r, t.niveis["Térreo"])
    assert erros == []


def test_controle_no_painel_camadas(t14, erros):
    t, w = t14, t14.w
    _tres_niveis(t)
    lig = abrir(t, "Planta Cobertura")
    w._abrir_camadas()
    combo = w.controle_visibilidade._popover.findChild(QComboBox, "combo_subjacencia")
    assert [combo.itemText(i) for i in range(combo.count())] == ["Nenhum", "Térreo", "Subsolo"]
    assert combo.currentIndex() == 0
    combo.setCurrentIndex(2)
    combo.activated.emit(2)
    assert lig.aguardar(15.0) and lig.subjacencia() == t.niveis["Subsolo"]
    w.abas.barra.setCurrentIndex(w.abas.indice_3d())
    QApplication.processEvents()
    w._abrir_camadas()
    assert w.controle_visibilidade._popover.findChild(QComboBox, "combo_subjacencia") is None, "no 3D nao ha"
    assert erros == []


def test_modelo_ocupado_avisa_e_a_lista_volta(t14, monkeypatch, erros):
    from openbim_app.sessao_modelo import ModeloOcupado
    t, w = t14, t14.w
    _tres_niveis(t)
    lig = abrir(t, "Planta Cobertura")
    w._abrir_camadas()
    combo = w.controle_visibilidade._popover.findChild(QComboBox, "combo_subjacencia")
    avisos = []

    def ocupado(**_):
        raise ModeloOcupado("ocupado")
    with monkeypatch.context() as m:
        m.setattr(w.projeto.sessao, "escrever", ocupado)
        m.setattr(w, "_avisar_edicao", avisos.append)
        combo.setCurrentIndex(1)
        combo.activated.emit(1)
    assert combo.currentIndex() == 0 and avisos and lig.subjacencia() is None


def test_escolher_nao_derruba_nem_pede_o_desenho_completo(t14, erros):
    t = t14
    _s, r, _alta = _tres_niveis(t)
    p = parede(t, (0.0, 0.0), (4.0, 0.0), nivel="Cobertura")
    assert t.w.aguardar_3d(15.0)
    lig = abrir(t, "Planta Cobertura")
    (pedido,) = t.ger.da_vista(lig.gid)
    t.ger.responder(pedido, svg_de(lig, [p, _alta]))
    assert lig.aguardar(15.0) and completo_de(lig, p) and completo_de(lig, _alta)
    for nivel in ("Térreo", None):
        _escolher(t, lig, nivel)
        assert len(t.ger.pedidos) == 1 and completo_de(lig, p) and completo_de(lig, r) == []
        assert (lig.camada.peca(r) is None) is (nivel is None)
    assert completo_de(lig, _alta), "a parede de baixo cortada volta a ter o desenho completo"
    assert erros == []


def test_alinhar_aceita_a_subjacencia_so_como_referencia(t14, erros):
    from openbim_app.planta2d.edicao_ferramentas import FerramentaAlinhar2D
    t, w = t14, t14.w
    _s, r, _alta = _tres_niveis(t)
    p = parede(t, (0.0, 8.0), (4.0, 8.0), nivel="Cobertura")
    assert t.w.aguardar_3d(15.0)
    lig = abrir(t, "Planta Cobertura")
    _escolher(t, lig, "Térreo")
    f = FerramentaAlinhar2D(lig, w.projeto.sessao, w.projeto.historico, on_aplicado=w._aplicar_resumo)
    x0, y0, x1, _y1 = lig.camada.peca(r).caixa
    px0, py0, px1, _py1 = lig.camada.peca(p).caixa
    guid, face = f._sob_cursor((x0 + x1) / 2, y0)
    assert guid == r and face is not None
    f.mouse_clicar((x0 + x1) / 2, y0)
    assert f._sob_cursor((x0 + x1) / 2, y0) == (None, None), "o alvo nunca e da subjacencia"
    caixa_r, passos = lig.camada.peca(r).caixa, len(w.projeto.historico._lh)
    f.mouse_clicar((px0 + px1) / 2, py0)
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert len(w.projeto.historico._lh) == passos + 1
    assert abs(lig.camada.peca(p).caixa[1] - y0) < 1e-3, "a face da peca encostou na referencia"
    assert np.allclose(lig.camada.peca(r).caixa, caixa_r), "a de baixo nao muda"
    assert erros == []
