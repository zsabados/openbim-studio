# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B4: aba, menu Vista > Cortes, recusa de ferramentas no corte e rodape X, Y, Z.
Mover no corte so grava no B6b: aqui arrasto e botao avisam e o arquivo fica igual."""
import math

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QToolButton

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A_, _aguardar, _pastas_isoladas, base, carregar, completa, erros, gravar, janela7, novo_corte, peca)
from test_f2_v2d_c7_oraculo import parede

MOVER = "Mover no corte ainda não está pronto."
RECUSA = "No corte dá para selecionar, mover e apagar. Para desenhar, abra uma planta."
FERRAMENTAS = ("medir", "copiar", "girar", "espelhar", "alinhar", "aparar_estender", "parede", "porta", "janela",
               "piso", "forro", "rodape", "pilar", "viga", "linha", "area")


def menu_cortes(t):
    t.w._atualizar_menu_plantas("CORTE")
    return t.w.menu_cortes


def abrir(t):
    menu_cortes(t).actions()[0].trigger()
    QApplication.processEvents()
    lig = t.w.ligacao_ativa()
    assert lig is not None and _aguardar(lig.pronta, 15.0)
    return completa(lig)


@pytest.fixture
def aba(base):
    t = base
    t.w.coluna_ferramentas.definir_medir_disponivel(True)  # o 3D falso nao mede
    t.A = peca(t)
    carregar(t, {t.A: A_})
    t.avisos = []
    t.v.aviso_estado.connect(lambda m, _ms: t.avisos.append(m))
    t.lig = abrir(t)
    t.rev = t.w.projeto.historico.revisao
    return t


def intacto(t):
    assert t.w.projeto.historico.revisao == t.rev
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar" and t.lig.ferramenta is None
    assert not t.v.parede_ativa()


def test_menu_sem_corte_so_tem_novo_corte(janela7):
    assert [a.text() for a in menu_cortes(janela7).actions()] == ["Novo corte"]


def test_aba_nome_icone_e_uma_por_corte(aba):
    t = aba
    i = t.w.abas.indice_ativo()
    assert t.w.abas.titulo_aba(i) == "Corte A" and t.lig._tipo == "CORTE"
    wg = t.lig.widget  # abre enquadrado: a peca A (u 2..6, v 5..7,8) cabe na tela
    for u, v in ((2.0, 5.0), (6.0, 7.8)):
        x, y = wg.mundo_para_tela(u, v)
        assert 0 <= x <= wg.width() and 0 <= y <= wg.height()
    assert not t.w.abas.barra.tabIcon(i).isNull()
    n = t.w.abas.barra.count()
    assert abrir(t) is t.lig and t.w.abas.barra.count() == n
    assert t.w._linha_subjacencia() is None  # corte nao oferece subjacencia
    assert t.w.fechar_aba(i) and t.w.ligacao_planta(t.gid) is None


@pytest.mark.parametrize("nome", FERRAMENTAS)
def test_ferramenta_recusada_pelo_botao_e_atalho(aba, nome):
    t = aba
    for escolher in (t.w.coluna_ferramentas.escolher_ferramenta, t.w._acionar_comando):
        t.avisos.clear()
        escolher(nome)
        QApplication.processEvents()
        intacto(t)
        assert RECUSA in t.avisos


@pytest.mark.parametrize("nome", ("parede", "piso", "pilar", "viga", "medir", "porta", "janela", "rodape",
                                  "alinhar", "aparar_estender", "mover", "copiar", "girar", "espelhar"))
def test_ferramenta_armada_na_planta_desarma_ao_chegar(aba, nome):
    t, w = aba, aba.w
    w.abrir_planta(t.vistas["Planta Térreo"])
    planta = w.ligacao_ativa()
    assert _aguardar(planta.pronta, 15.0)
    if nome in ("mover", "copiar", "girar", "espelhar"):
        g = parede(t, (0.0, -2.0), (4.0, -2.0))  # parede de verdade, escolhida
        t.v._caixas[g] = ((-10.0, 18.0, -3.0), (-6.0, 18.2, -0.2))
        t.v.definir_selecao((g,))
        t.rev = w.projeto.historico.revisao
    w.coluna_ferramentas.escolher_ferramenta(nome)
    assert planta.ferramenta is not None, "nao armou na planta: o teste nao provaria nada"
    w.abrir_planta({"gid": t.gid, "nome": "Corte A", "tipo": "CORTE", "escala": None})
    assert planta.ferramenta is None
    intacto(t)


def test_atalhos_do_painel_nao_furam_a_recusa(aba):
    t = aba
    laje = peca(t, "IfcSlab", nivel="Térreo")
    t.rev = t.w.projeto.historico.revisao
    for chamada in (t.w._iniciar_furo_piso, t.w._iniciar_dividir_piso, t.w._iniciar_dividir_rodape,
                    lambda g: t.w._pedir_no_forro("iniciar_furo", g)):
        chamada(laje)
        intacto(t)


def test_mover_nao_grava_pelo_botao_arrasto_nem_cota(aba):
    t = aba
    t.v.definir_selecao((t.A,))
    t.w.coluna_ferramentas.escolher_ferramenta("mover")
    intacto(t)
    # arrasto de verdade sobre a peca selecionada (A: u 2..6, v 5..7,8)
    p, q = (QPoint(*map(round, t.lig.widget.mundo_para_tela(u, 6.0))) for u in (4.0, 5.5))
    QTest.mousePress(t.lig.widget, Qt.MouseButton.LeftButton, pos=p)
    QTest.mouseMove(t.lig.widget, q)
    t.avisos.clear()
    QTest.mouseRelease(t.lig.widget, Qt.MouseButton.LeftButton, pos=q)
    assert MOVER in t.avisos  # o arrasto de verdade chegou a janela
    intacto(t)
    t.avisos.clear()
    t.w._mover_arrastado((t.A,), (1.0, 0.5))
    assert MOVER in t.avisos
    intacto(t)


def test_minibarra_e_botao_direito_so_mover_e_apagar(aba):
    t = aba
    t.v.definir_selecao((t.A,))
    QApplication.processEvents()
    t.w._atualizar_barra_selecao()
    visiveis = [b.text() for b in t.w._tb_selecao.findChildren(QToolButton) if not b.isHidden()]
    assert t.w.barra_selecao_visivel() and visiveis == ["Mover"]
    itens, timer = [], QTimer(t.w)

    def fechar_menu():  # o exec do menu bloqueia
        if isinstance(m := QApplication.activePopupWidget(), QMenu):
            itens.extend(x.text() for x in m.actions())
            m.close()
    timer.timeout.connect(fechar_menu)
    timer.start(20)
    t.w._menu_contexto_planta(QPoint(0, 0), (t.A,))
    timer.stop()
    assert itens == ["Mover", "Apagar"]
    w = t.w
    w.abrir_planta(t.vistas["Planta Térreo"])
    planta = w.ligacao_ativa()
    assert _aguardar(planta.pronta, 15.0)
    g = parede(t, (0.0, -2.0), (4.0, -2.0))
    assert _aguardar(lambda: g in planta.camada.guids(), 10.0) or planta.aguardar(10.0)
    t.v.definir_selecao((g,))
    w._atualizar_barra_selecao()
    assert len([b for b in w._tb_selecao.findChildren(QToolButton) if not b.isHidden()]) == 6
    w.abas._ativar(w.abas.indice_da_vista(t.gid))
    t.v.definir_selecao((t.A,))
    t.rev = w.projeto.historico.revisao
    t.w.apagar_selecao()
    QApplication.processEvents()
    assert t.w.projeto.historico.revisao != t.rev
    assert _aguardar(lambda: t.A not in t.lig.camada.guids() or t.A in t.lig.widget.escondidos(), 10.0)


def test_rodape_xyz_do_modelo(aba):
    t = aba  # u = x + 2, v = z + 5; o deslocamento da cena volta a somar
    t.w._xy_da_planta(t.lig, 3.0, 6.0)
    assert t.w.barra_estado._xy.text() == "X 1,00  Y 0,00  Z 1,00"


def test_rodape_xyz_corte_a_30_graus(base):
    t, c, s = base, math.cos(math.pi / 6), math.sin(math.pi / 6)
    t.gid = novo_corte(t, p1=(0., 0.), p2=(8 * c, 8 * s), lado=(-s, c))
    t.w.abrir_planta({"gid": t.gid, "nome": "Corte 30", "tipo": "CORTE", "escala": None})  # o base ja tem outro corte
    lig = t.w.ligacao_ativa()
    assert _aguardar(lig.pronta, 15.0)
    t.w._xy_da_planta(lig, 2.0, 6.0)
    assert t.w.barra_estado._xy.text() == "X 1,73  Y 1,00  Z 1,00"


def test_parede_armada_no_3d_desarma(aba):
    t, w = aba, aba.w
    w.abas._ativar(0)
    w.coluna_ferramentas.escolher_ferramenta("parede")
    armada = t.v.parede_ativa()
    w.abas._ativar(w.abas.indice_da_vista(t.gid))
    intacto(t)
    if not armada:
        pytest.skip("o 3D falso nao arma a parede")


def test_corte_inclinado_de_outro_programa_abre_so_para_ver(base):
    t = base

    def inclinar(f):
        a = f.by_guid(t.gid)
        eixo = a.ObjectPlacement.RelativePlacement
        eixo.Axis = f.create_entity("IfcDirection", DirectionRatios=(0.0, -1.0, 0.3))
        eixo.RefDirection = f.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0, 0.0))
    gravar(t, inclinar)
    avisos = []
    t.v.aviso_estado.connect(lambda m, _ms: avisos.append(m))
    rev = t.w.projeto.historico.revisao
    lig = abrir(t)
    assert not lig.quadro().vertical and "Corte inclinado de outro programa: só dá para ver." in avisos
    assert t.w.projeto.historico.revisao == rev


def test_corte_sem_bloco_abre_vazio(base):
    t = base
    gravar(t, lambda f: setattr(f.by_guid(t.gid), "Representation", None))
    t.w.abrir_planta({"gid": t.gid, "nome": "Corte A", "tipo": "CORTE", "escala": None})
    lig = t.w.ligacao_ativa()
    assert lig.aguardar(15.0) and lig.quadro() is None and lig.camada.guids() == []
    t.w._xy_da_planta(lig, 1.0, 1.0)
    t.w.coluna_ferramentas.escolher_ferramenta("parede")
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar" and lig.ferramenta is None
