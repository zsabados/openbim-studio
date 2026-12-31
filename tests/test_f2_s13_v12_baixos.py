# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13: itens baixos das revisões (V01-V05 e V11)."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v03_editar_vistas import arvore, clicar, tecla
from test_f2_s13_v04_painel_vista import TERREO, abrir, ev, nomes, pv
from test_f2_s13_v11_vista3d import CAM, abrir_salva, grupos, igual, salvar
from test_f2_v2d_c7_oraculo import _pastas_isoladas, janela7, parede  # noqa: F401  (fixtures)
from openbim_app.camera_3d import EstadoCamera

OUTRA = EstadoCamera((0.0, 0.0, 0.0), 3.0, 0.0, 0.0)


def pendente(t, m):
    salvar(t)
    t.v.aplicar_camera(OUTRA)
    m.setattr(t.w, "abertura_em_curso", lambda: True)
    t.w._primeiro_lote_3d = t.w._vp_pronto = False
    abrir_salva(t, "Vista 3D")


def test_ir_a_planta_antes_do_primeiro_desenho_solta_a_vista(janela7, monkeypatch):
    t = janela7
    with monkeypatch.context() as m:
        pendente(t, m)
        abrir(t, TERREO)
        t.w._ao_primeiro_lote()
        ev()
        t.w.abas.barra.setCurrentIndex(0)
        ev()
        assert t.w.vistas_3d.gid is None and not pv(t).isVisible()


def test_clicar_na_aba_3d_cancela_a_vista_pendente(janela7, monkeypatch):
    t = janela7
    with monkeypatch.context() as m:
        pendente(t, m)
        barra = t.w.abas.barra
        QTest.mouseClick(barra, Qt.MouseButton.LeftButton, pos=barra.tabRect(0).center())
        t.w._ao_primeiro_lote()
        ev()
        igual(t, OUTRA)


def test_fechar_o_projeto_limpa_o_painel_da_vista(janela7):
    t = janela7
    salvar(t)
    t.w._fechar_projeto_atual()
    ev()
    assert not pv(t).isVisible() and t.w.vistas_3d.gid is None


def test_gravar_pendente_leva_o_nome_do_campo_aberto_na_lista(janela7):
    t = janela7
    clicar(t, TERREO)
    tecla(t, Qt.Key.Key_F2)
    arvore(t).findChild(QLineEdit).setText("Planta nova")
    assert t.w._gravar_campo_pendente()  # Ctrl+S e fechar passam por aqui
    ev()
    assert "Planta nova" in nomes(t)
    clicar(t, "Planta nova")
    tecla(t, Qt.Key.Key_F2)
    campo = arvore(t).indexWidget(arvore(t).currentIndex())
    campo.setText("Planta Cobertura")  # repetido
    assert not t.w._gravar_campo_pendente() and campo.isVisible() and campo.text() == "Planta Cobertura"


def test_editar_apagar_com_a_vista_clicada_apaga_a_vista_e_nao_a_peca(janela7, monkeypatch):
    t = janela7
    monkeypatch.setattr(t.w, "_confirmar_apagar_vista", lambda *a: True)  # apagar vista sempre pergunta
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    salvar(t)
    t.v._definir_sel((g,))  # offscreen a peça não tem malha: entra direto
    ev()
    clicar(t, "Vista 3D")
    t.w._atualizar_menu_editar()
    t.w.action_apagar.trigger()
    ev()
    assert "3D" not in grupos(t) and t.v.guids_selecionados() == (g,)
    with t.w.projeto.sessao.ler() as a:
        assert a.by_guid(g)
    salvar(t)
    clicar(t, "Vista 3D")
    QTest.mouseClick(t.v._superficies[0], Qt.MouseButton.LeftButton)
    t.v._definir_sel((g,))  # offscreen a peça não tem malha: entra direto
    ev()
    t.w._atualizar_menu_editar()
    t.w.action_apagar.trigger()
    ev()
    assert "3D" in grupos(t)
    with t.w.projeto.sessao.ler() as a:
        assert not a.by_type("IfcWall")
