# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C11, parte b (emenda do REV-C11-particle, itens 2, 3, 4, 6, 7 e 8): o que faltava no contrato de Medir.
Contrato (spec §7.5; decisao do lider no REV-C11 §1: escolher Medir na coluna sempre arma a medicao):
  (1) duplo clique nao apaga a medida pronta (o 3D preserva: medicao.Medicao.duplo_clique so conclui caminho na soma);
  (2) trocar de aba com a medicao armada nao arma a parede: barra nao aparece, o clique na aba nova e o de volta na planta
      nao criam parede e a medicao continua armada; (3) medidor do 3D armado e a aba da planta na frente: a coluna fica em
      Medir COM a medicao da planta armada (nada de coluna marcada sem ferramenta);
  (4) a previa do rodape acompanha o cursor depois do primeiro ponto (o 2o ponto so entra no clique); (5) sair pela coluna
      (Selecionar) limpa o rodape; (6) a letra P pega o pe da face mais perto do PONTO INICIAL, nao do cursor.
Antes da emenda: (1) pontos [], rodape ''; (2) coluna Parede e uma parede gravada; (3) coluna Medir sem ferramenta."""
from PySide6.QtWidgets import QApplication

from test_f2_v2d_c11_oraculo import (K, abrir, armar_medicao, clicar_mundo, conferir, enquadrar, ferramenta_3d,  # noqa: F401
                                     mover_mouse, parede_local, rodape, tecla)
from test_f2_v2d_c11_oraculo import janela11  # noqa: F401  (fixture)
from test_f2_v2d_c9_oraculo import duplo_clique_mundo


def medida(lig):
    assert lig.ferramenta is not None and hasattr(lig.ferramenta.desenho, "med"), "medicao da planta armada"
    return lig.ferramenta.desenho.med


def paredes_do_modelo(t):
    with t.w.projeto.sessao.ler() as a:
        return {p.GlobalId for p in a.by_type("IfcWall")}


def conferir_par(t):
    """A coluna nunca fica marcada numa ferramenta sem nada armado (decisao do lider)."""
    coluna, armadas = t.w.coluna_ferramentas.ferramenta(), [lig.ferramenta for lig in t.w._ligacoes.values() if lig.ferramenta]
    if coluna == "parede":
        assert armadas or t.v.parede_ativa(), "coluna Parede sem ferramenta armada"
    if coluna == "medir":
        assert armadas or ferramenta_3d(t) == "medir", "coluna Medir sem ferramenta armada"


def test_01_duplo_clique_depois_da_medida_pronta_nao_apaga_a_medida(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    parede_local(t, (0.0, 3.15), (4.0, 3.15))
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    tecla(lig, K.Key_E)
    clicar_mundo(lig, 0.075, -0.05)
    tecla(lig, K.Key_E)
    duplo_clique_mundo(lig, 0.075, 3.10)  # habito de fechar no 2o ponto: o 1o clique conclui, o duplo clique nao apaga
    conferir(rodape(t.w), "3,15", "m")
    assert len(medida(lig).pontos) == 2, "o duplo clique nao apaga a medida pronta"
    mover_mouse(lig, 3.0, 3.0)  # concluida, a previa nao mexe mais no rodape
    conferir(rodape(t.w), "3,15", "m")
    assert len(medida(lig).pontos) == 2 and t.paredes == [], "medir nao cria parede"


def test_02_trocar_de_aba_com_a_medicao_armada_nao_arma_parede(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    antes, i1 = paredes_do_modelo(t), t.w.abas.indice_ativo()
    cob = abrir(t, "Planta Cobertura")  # troca de aba com a medicao armada
    assert not t.w.barra_parede_visivel(), "trocar de aba com Medir armado nao mostra a barra de parede"
    assert not t.v.parede_ativa() and t.w.coluna_ferramentas.ferramenta() != "parede", "a parede nao entra pela aba"
    conferir_par(t)
    clicar_mundo(cob, 1.0, 1.0)
    clicar_mundo(cob, 4.0, 1.0)
    assert t.paredes == [] and paredes_do_modelo(t) == antes, "clicar na aba nova nao cria parede"
    t.w.abas.barra.setCurrentIndex(i1)
    QApplication.processEvents()
    assert t.w.ligacao_ativa() is lig
    assert t.w.coluna_ferramentas.ferramenta() == "medir" and lig.ferramenta is not None, "a medicao continua armada"
    assert lig.ferramenta.espera_ponto() and not t.w.barra_parede_visivel()
    conferir_par(t)
    clicar_mundo(lig, 1.0, 1.0)
    clicar_mundo(lig, 4.0, 1.0)
    assert t.paredes == [] and paredes_do_modelo(t) == antes, "de volta na planta o clique nao cria parede"
    assert len(medida(lig).pontos) == 2, "os cliques sao da medicao"


def test_03_medidor_do_3d_armado_e_a_aba_da_planta_na_frente_arma_a_medicao_da_planta(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    lig = abrir(t, "Planta Térreo")
    antes = paredes_do_modelo(t)
    t.w.coluna_ferramentas.definir_medir_disponivel(True)  # cena falsa: como no app com o motor pronto
    t.w.abas.barra.setCurrentIndex(t.w.abas.indice_3d())
    QApplication.processEvents()
    t.w.coluna_ferramentas.escolher_ferramenta("medir")
    QApplication.processEvents()
    assert ferramenta_3d(t) == "medir" and t.w.coluna_ferramentas.ferramenta() == "medir", "medidor do 3D armado"
    t.w.abas.barra.setCurrentIndex(t.w.abas.indice_da_vista(lig.gid))  # abre a aba da planta com Medir marcado
    QApplication.processEvents()
    assert t.w.coluna_ferramentas.ferramenta() == "medir"
    assert lig.ferramenta is not None and lig.ferramenta.espera_ponto(), "a coluna Medir tem a medicao da planta armada"
    conferir_par(t)
    clicar_mundo(lig, 1.0, 1.0)
    assert len(medida(lig).pontos) == 1, "o clique entra na medicao da planta"
    assert t.v._medicao_ctrl._med.pontos == [], "o medidor do 3D nao recebe os cliques da planta"
    clicar_mundo(lig, 4.0, 1.0)
    assert t.paredes == [] and paredes_do_modelo(t) == antes, "medir nao cria parede"


def test_04_previa_do_rodape_durante_o_hover(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    clicar_mundo(lig, 0.5, 0.5)  # longe da parede: ponto sem snap
    assert len(medida(lig).pontos) == 1
    mover_mouse(lig, 1.5, 0.5)  # 1 m a direita: a previa sai no rodape antes do 2o clique
    conferir(rodape(t.w), "1,00", "m", eixo="ΔX", delta="1,00")
    assert "ΔY 0,00" in rodape(t.w), rodape(t.w)
    assert len(medida(lig).pontos) == 1, "previa nao e ponto"


def test_05_sair_da_medicao_pela_coluna_limpa_o_rodape(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    parede_local(t, (0.0, 3.15), (4.0, 3.15))
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    tecla(lig, K.Key_E)  # letra do snap: so ponto final no proximo clique
    clicar_mundo(lig, 0.075, -0.05)
    tecla(lig, K.Key_E)
    clicar_mundo(lig, 0.075, 3.10)
    conferir(rodape(t.w), "3,15", "m")
    assert t.w.barra_estado._medida.isVisible()
    t.w.coluna_ferramentas.escolher_ferramenta("selecionar")  # saida pelo clique na coluna, sem Esc
    QApplication.processEvents()
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar" and lig.ferramenta is None
    assert rodape(t.w) == "" and not t.w.barra_estado._medida.isVisible(), "sair pela coluna limpa o rodape"
    assert ferramenta_3d(t) == "selecionar" and not t.v.parede_ativa()


def test_06_letra_p_pega_o_pe_da_face_mais_perto_do_ponto_inicial(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (0.0, 4.0))  # parede no eixo y: faces em x = -0,075 e x = +0,075
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    enquadrar(lig, -0.2, 1.5)
    clicar_mundo(lig, -0.425, 1.5)  # ponto inicial colado na face de x = -0,075
    assert len(medida(lig).pontos) == 1
    tecla(lig, K.Key_P)
    mover_mouse(lig, 0.025, 1.5)  # o cursor esta mais perto da face de x = +0,075
    snap = lig.ferramenta._snap
    assert snap is not None and snap.tipo == "perpendicular", "as duas faces estao no raio: P acha o pe"
    assert snap.ponto[0] < 0, "o pe e da face mais perto do inicio, nao da mais perto do cursor"
    clicar_mundo(lig, 0.025, 1.5)
    conferir(rodape(t.w), "0,35", "m", eixo="ΔX", delta="0,35")
    assert "ΔY 0,00" in rodape(t.w), rodape(t.w)
