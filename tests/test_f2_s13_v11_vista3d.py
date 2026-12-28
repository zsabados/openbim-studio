# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V11: vista 3D salva no navegador e no painel."""
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import openbim_app.vistas_ifc as V
from openbim_app.camera_3d import EstadoCamera
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v04_painel_vista import TERREO, abrir, escrever, ev, passo, pv, vista
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, janela7  # noqa: F401  (fixtures)

CAM = EstadoCamera((1.0, 2.0, 0.5), 12.0, 30.0, 25.0)


def pp(t):
    return t.w.painel_propriedades


def igual(t, cam):
    a = t.v.estado_camera()
    np.testing.assert_allclose([*a.alvo, a.distancia, a.azimute, a.elevacao],
                               [*cam.alvo, cam.distancia, cam.azimute, cam.elevacao], atol=1e-3)


def grupos(t):
    a = t.w.painel_modelo.painel_vistas.arvore
    return [a.topLevelItem(i).text(0) for i in range(a.topLevelItemCount())]


def salvar(t, cam=CAM):
    t.v.aplicar_camera(cam)
    pp(t).btn_salvar_3d.click()
    ev()
    return pv(t).gid


def abrir_salva(t, nome):
    t.w.abrir_planta(vista(t, nome))
    ev()


def test_aba_3d_salva_e_a_vista_entra_no_navegador(janela7):
    t = janela7
    ev()
    assert pp(t).lbl_titulo.text() == "3D" and pp(t).btn_salvar_3d.isVisible() and "3D" not in grupos(t)
    gid = salvar(t)
    assert "3D" in grupos(t) and vista(t, "Vista 3D")["gid"] == gid
    with t.w.projeto.sessao.ler() as a:  # gravada no mundo: cena + deslocamento
        np.testing.assert_allclose(V.ler_camera(a, gid).alvo, np.add(CAM.alvo, DESL), atol=1e-3)
    assert pv(t).edt_nome.text() == "Vista 3D" and pv(t).btn_atualizar_3d.isVisible()
    assert not pv(t).cmb_escala.isVisible() and not pp(t).btn_salvar_3d.isVisible()
    assert t.w.painel_modelo.painel_vistas.arvore.ativa == gid
    t.w.desfazer_global()
    ev()
    assert "3D" not in grupos(t) and pp(t).btn_salvar_3d.isVisible()


def test_abre_da_planta_vai_ao_3d_sem_aba_nova(janela7):
    t = janela7
    salvar(t)
    abrir(t, TERREO)
    assert pv(t).cmb_escala.isVisible() and not pv(t).btn_atualizar_3d.isVisible()
    t.v.aplicar_camera(EstadoCamera((0.0, 0.0, 0.0), 3.0, 0.0, 0.0))
    abas = t.w.abas.barra.count()
    abrir_salva(t, "Vista 3D")
    assert t.w.abas.aba_3d_ativa() and t.w.abas.barra.count() == abas
    igual(t, CAM)
    assert pp(t).lbl_titulo.text() == "Vista 3D"


def test_atualizar_com_o_angulo_atual_e_clicar_na_aba_3d_solta_a_vista(janela7):
    t = janela7
    gid = salvar(t)
    novo = EstadoCamera((3.0, 1.0, 1.0), 8.0, -45.0, 40.0)
    t.v.aplicar_camera(novo)
    antes = passo(t)
    pv(t).btn_atualizar_3d.click()
    ev()
    assert passo(t) is not antes
    with t.w.projeto.sessao.ler() as a:
        assert V.ler_camera(a, gid).azimute == pytest.approx(-45.0)
    barra = t.w.abas.barra
    QTest.mouseClick(barra, Qt.MouseButton.LeftButton, pos=barra.tabRect(0).center())
    ev()
    assert pp(t).lbl_titulo.text() == "3D" and pp(t).btn_salvar_3d.isVisible()
    salvar(t)
    assert vista(t, "Vista 3D (2)")


def test_somente_leitura_abre_e_nao_grava(janela7, monkeypatch):
    t = janela7
    salvar(t)
    monkeypatch.setattr(t.w, "_edicao_ligada", lambda: False)
    antes = passo(t)
    t.v.aplicar_camera(EstadoCamera((0.0, 0.0, 0.0), 3.0, 0.0, 0.0))
    abrir_salva(t, "Vista 3D")
    igual(t, CAM)
    assert not pv(t).btn_atualizar_3d.isEnabled() and passo(t) is antes


def test_vista_sem_posicao_avisa_e_nao_quebra(janela7):
    t = janela7
    gid = salvar(t)
    with t.w.projeto.sessao.escrever() as esc, t.w.projeto.historico.transacao(esc, rotulo="x") as tr:
        tr.ifc.by_guid(gid).ObjectPlacement = None
    abrir(t, TERREO)
    avisos = []
    t.v.aviso_estado.connect(lambda m, *_: avisos.append(m))
    abrir_salva(t, "Vista 3D")
    assert not t.w.abas.aba_3d_ativa() and avisos
    t.w._ctrl_propriedades.vista_clicada(gid)
    ev()
    assert pv(t).isVisible() and not pv(t).btn_atualizar_3d.isEnabled() and pv(t).lbl_nota.text()


def test_durante_a_carga_espera_o_primeiro_lote(janela7, monkeypatch):
    t = janela7
    salvar(t)
    outra = EstadoCamera((0.0, 0.0, 0.0), 3.0, 0.0, 0.0)
    t.v.aplicar_camera(outra)
    with monkeypatch.context() as m:  # desfaz antes de a janela fechar
        m.setattr(t.w, "abertura_em_curso", lambda: True)
        t.w._primeiro_lote_3d = t.w._vp_pronto = False
        abrir_salva(t, "Vista 3D")
        igual(t, outra)  # sem o 1o lote o deslocamento da cena ainda não é o dela
        t.w._ao_primeiro_lote()
        ev()
        igual(t, CAM)
        assert t.v.navegou_na_carga()


def test_a_vista_recem_salva_fica_a_vista_na_lista(janela7):
    t = janela7
    t.w.resize(1280, 800)
    gid = salvar(t)
    ev()
    painel = t.w.painel_modelo.painel_vistas
    linha = painel.arvore.visualItemRect(painel._item(gid))
    assert painel.arvore.viewport().rect().contains(linha.center())


def test_vista_apagada_avisa_sem_quebrar(janela7):
    t = janela7
    avisos = []
    t.v.aviso_estado.connect(lambda m, *_: avisos.append(m))
    t.w.abrir_planta({"gid": "0" * 22, "tipo": "3D"})
    assert avisos and t.w.vistas_3d.gid is None


def test_na_recarga_do_3d_nao_grava_e_abre_depois(janela7):
    t = janela7
    salvar(t)
    outra = EstadoCamera((0.0, 0.0, 0.0), 3.0, 0.0, 0.0)
    t.v.aplicar_camera(outra)
    antes = passo(t)
    t.w._vp_pronto = t.w._primeiro_lote_3d = False  # recarga: o deslocamento da cena está zerado
    pv(t).btn_atualizar_3d.click()
    t.w.vistas_3d.salvar()
    abrir_salva(t, "Vista 3D")
    assert passo(t) is antes
    igual(t, outra)
    t.w._ao_primeiro_lote()  # sem vista guardada da recarga: só a pendente
    ev()
    igual(t, CAM)


def test_carga_de_outro_projeto_esquece_a_vista(janela7):
    t = janela7
    t.w.vistas_3d.pendente = salvar(t)
    t.w._preparar_carga_3d(t.w.projeto.caminho, iniciar_viewport=False)
    assert t.w.vistas_3d.gid is None and t.w.vistas_3d.pendente is None
