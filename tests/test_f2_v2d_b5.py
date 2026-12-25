# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B5: Vista > Cortes > Novo corte na planta (2 cliques a linha, 3º o lado, profundidade digitada)."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from openbim_app import estado_projeto as ep, vistas_ifc
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A_, B_, _aguardar, _pastas_isoladas, base, carregar, completa, erros, janela7, peca)

PLANTA = "Planta Térreo"


@pytest.fixture
def planta(base):
    t = base
    t.avisos = []
    t.v.aviso_estado.connect(lambda m, _ms: t.avisos.append(m))
    t.A, t.B = peca(t), peca(t)
    carregar(t, {t.A: A_, t.B: B_})
    t.w.abrir_planta(t.vistas[PLANTA])
    t.lig = t.w.ligacao_ativa()
    assert _aguardar(t.lig.pronta, 15.0)
    t.lig.widget.enquadrar()
    QApplication.processEvents()
    t.antes = cortes(t)
    return t


def cortes(t):
    with t.w.projeto.sessao.ler() as f:
        return [v for v in vistas_ifc.listar_vistas(f) if v["tipo"] == "CORTE"]


def novos(t):
    return [v for v in cortes(t) if v not in t.antes]


def quadro(t, vista):
    with t.w.projeto.sessao.ler() as f:
        return vistas_ifc.ler_quadro(f, vista["gid"])


def ponto(t, x, y):
    """Metros do mundo -> pixel na planta."""
    dx, dy = t.lig._desl_3d()[:2]
    wg = t.lig.widget
    wg._centro, wg._mpp = (1.0 - dx, 2.0 - dy), 0.05
    px, py = wg.mundo_para_tela(x - dx, y - dy)
    return QPoint(round(px), round(py))


def clicar(t, x, y, mods=Qt.KeyboardModifier.NoModifier):
    p = ponto(t, x, y)
    QTest.mouseMove(t.lig.widget, p)
    QTest.mouseClick(t.lig.widget, Qt.MouseButton.LeftButton, mods, p)


def novo(t):
    t.w._atualizar_menu_plantas("CORTE")
    next(a for a in t.w.menu_cortes.actions() if a.text() == "Novo corte").trigger()
    for tipo in ("final", "meio", "intersecao", "perpendicular"):
        t.lig.widget.definir_snap_habilitado(tipo, False)


def campo(t):
    eds = [e for e in t.lig.widget.findChildren(QLineEdit, "campo_profundidade") if not e.isHidden()]
    return eds[0] if eds else None


def linha(t, p1=(-2.0, 0.0), p2=(4.0, 0.0), lado=(0.0, 3.0)):
    novo(t)
    for p in (p1, p2, lado):
        clicar(t, *p)
    ed = campo(t)
    assert ed is not None
    return ed


def digitar(ed, texto):
    ed.selectAll()
    QTest.keyClick(ed, Qt.Key.Key_Delete)
    QTest.keyClicks(ed, texto)


def enter(ed):
    QTest.keyClick(ed, Qt.Key.Key_Return)
    QApplication.processEvents()


def test_novo_corte_fica_no_menu_sem_corte(janela7):
    janela7.w._atualizar_menu_plantas("CORTE")
    m = janela7.w.menu_cortes
    assert m.isEnabled() and [a.text() for a in m.actions()] == ["Novo corte"]


@pytest.mark.parametrize("p1,p2,lado,w", [
    ((-2., 0.), (4., 0.), (0., 3.), (0, -1, 0)), ((4., 0.), (-2., 0.), (0., 3.), (0, -1, 0)),
    ((-2., 3.), (4., 3.), (0., 0.), (0, 1, 0)), ((0., -1.), (0., 5.), (3., 1.), (-1, 0, 0)),
    ((2., 5.), (2., -1.), (-1., 1.), (1, 0, 0))])
def test_cria_abre_a_aba_e_desfaz_em_um_passo(planta, p1, p2, lado, w):
    t = planta
    rev = t.w.projeto.historico.revisao
    ed = linha(t, p1, p2, lado)
    assert ed.selectedText() == ed.text()
    QTest.keyClicks(ed, "2,50")  # o valor proposto está selecionado: digitar substitui
    enter(ed)
    (v,) = novos(t)
    q = quadro(t, v)
    assert q.w == pytest.approx(w, abs=1e-6) and q.profundidade == pytest.approx(2.5)
    assert q.janela[1] - q.janela[0] == pytest.approx(6.0, abs=0.06)
    assert t.w.ligacao_ativa().gid == v["gid"] and t.w.ligacao_ativa()._tipo == "CORTE"
    assert t.lig.ferramenta is None and t.w.projeto.historico.revisao != rev
    with t.w.projeto.sessao.escrever() as esc:
        t.w.projeto.historico.desfazer(esc)
    assert not novos(t) and cortes(t) == t.antes


def test_altura_e_profundidade_propostas_e_nomes(planta):
    t = planta
    ed = linha(t)  # B termina em y 3,2: o prédio acaba 3,2 m adiante da linha
    proposto = ed.text()
    assert float(proposto.replace(",", ".")) == pytest.approx(3.2, abs=0.03)
    enter(ed)
    q = quadro(t, novos(t)[0])
    z = [c[i][2] + t.lig._desl_3d()[2] for c in t.v._caixas.values() for i in (0, 1)]
    assert (q.origem[2] + q.janela[2], q.origem[2] + q.janela[3]) == pytest.approx((min(z) - 5, max(z) + 5))
    t.w.abrir_planta(t.vistas[PLANTA])
    ed = linha(t)
    assert ed.text() == proposto  # a última usada
    digitar(ed, "1,5")
    enter(ed)
    t.w.abrir_planta(t.vistas[PLANTA])
    ed = linha(t)
    assert ed.text() == "1,50"
    enter(ed)
    nomes = [v["nome"] for v in novos(t)]
    assert len(set(nomes)) == 3 and len({v["nome"] for v in cortes(t)}) == len(cortes(t))


def test_letras_do_nome():
    from openbim_app.main_window import _letras
    assert [_letras(i) for i in (1, 26, 27, 52, 53)] == ["A", "Z", "AA", "AZ", "BA"]


@pytest.mark.parametrize("unidade,texto", [("m", "2,50"), ("m", "2.50"), ("cm", "250"), ("mm", "2500")])
def test_unidade_do_projeto(planta, unidade, texto):
    t = planta
    pr = t.w.projeto
    mapa = {"unidade_comprimento": unidade, "unidade_area": None, "unidade_volume": None,
            "casas": dict.fromkeys(("comprimento", "area", "volume"))}
    with pr.sessao.escrever() as esc:
        ep.definir_unidades(pr.historico, esc, pr.lateral, mapa)
    assert t.w._prefs_unidades()["unidade_comprimento"] == unidade
    ed = linha(t)
    digitar(ed, texto)
    enter(ed)
    assert quadro(t, novos(t)[0]).profundidade == pytest.approx(2.5)


@pytest.mark.parametrize("texto", ["", "0", "-1", "abc"])
def test_invalido_fica_vermelho_e_nao_cria(planta, texto):
    t = planta
    ed = linha(t)
    digitar(ed, texto)
    assert "#C00000" in ed.styleSheet() and t.lig.ferramenta.cartao_info()[1]
    rev = t.w.projeto.historico.revisao
    enter(ed)
    assert not novos(t) and campo(t) is ed and t.w.projeto.historico.revisao == rev


def test_peca_dentro_da_profundidade_aparece_e_fora_nao(planta):
    t = planta
    for prof, ve in (("3,1", True), ("2,9", False)):  # B começa em y = 3,0
        t.w.abrir_planta(t.vistas[PLANTA])
        ed = linha(t, (1.0, 0.0), (8.0, 0.0))
        digitar(ed, prof)
        enter(ed)
        lig = t.w.ligacao_ativa()
        assert _aguardar(lig.pronta, 15.0)
        completa(lig)
        assert (t.B in lig.camada.guids()) is ve, prof


def test_faixa_segue_o_texto(planta):
    t = planta
    ed = linha(t)
    digitar(ed, "3")
    ys = {round(y - (t.lig.ferramenta.linha[0][1]), 6) for _t, s in t.lig.ferramenta.guias() for y in (s[1], s[3])}
    assert ys == {0.0, 3.0}


def test_esc_volta_uma_etapa_por_vez(planta):
    t = planta
    rev = t.w.projeto.historico.revisao
    ed = linha(t)
    f = t.lig.ferramenta
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert campo(t) is None and f.linha is not None and f.lado is None
    for confere in (lambda: f.linha is None and f.desenho._inicio is not None,
                    lambda: f.desenho._inicio is None and f.ativa(),
                    lambda: not f.ativa() and t.lig.ferramenta is None):
        QTest.keyClick(t.lig.widget, Qt.Key.Key_Escape)
        assert confere()
    assert t.w.projeto.historico.revisao == rev and not novos(t)


def test_shift_trava_e_lado_na_linha_nao_vale(planta):
    t = planta
    novo(t)
    clicar(t, -2.0, 0.0)
    clicar(t, 4.0, 0.4, Qt.KeyboardModifier.ShiftModifier)
    f = t.lig.ferramenta
    assert f.linha[0][1] == pytest.approx(f.linha[1][1])
    clicar(t, 1.0, 0.0)
    assert f.lado is None and campo(t) is None


def test_selecionar_e_trocar_de_aba_desarmam(planta):
    t = planta
    for sair in (lambda: t.w._ferramenta_escolhida("selecionar"), lambda: t.w.abas.barra.setCurrentIndex(0)):
        t.w.abrir_planta(t.vistas[PLANTA])
        linha(t)
        sair()
        QApplication.processEvents()
        assert t.lig.ferramenta is None and campo(t) is None


def test_recusa_fora_da_planta_e_sem_edicao(planta, monkeypatch):
    t = planta
    t.w.abas.barra.setCurrentIndex(0)
    assert not t.w.novo_corte()
    assert "Abra uma planta para criar um corte." in t.avisos
    t.w.abrir_planta(t.vistas[PLANTA])
    monkeypatch.setattr(t.w, "_edicao_ligada", lambda: False)
    assert not t.w.novo_corte() and t.lig.ferramenta is None
    assert "Ligue a edição para criar cortes." in t.avisos


def test_modelo_ocupado_mantem_o_campo(planta, monkeypatch):
    from openbim_app.sessao_modelo import ModeloOcupado
    t = planta
    ed = linha(t)

    def ocupado(*a, **k):
        raise ModeloOcupado("x")
    monkeypatch.setattr(t.w.projeto.sessao, "escrever", ocupado)
    enter(ed)
    assert campo(t) is ed and not novos(t)


def test_falha_de_leitura_depois_de_gravar_nao_duplica(planta, monkeypatch):
    from openbim_app.sessao_modelo import ModeloOcupado
    t = planta
    ed = linha(t)
    ler = t.w.projeto.sessao.ler

    def ocupado(*a, **k):
        raise ModeloOcupado("x")
    with monkeypatch.context() as m:
        m.setattr(t.w.projeto.sessao, "ler", ocupado)
        enter(ed)
    assert t.w.projeto.sessao.ler == ler
    assert len(novos(t)) == (0 if campo(t) is ed else 1)


def test_fechar_a_aba_e_zoom_com_o_campo_aberto(planta):
    t = planta
    ed = linha(t)
    antes, f, wg = ed.pos(), t.lig.ferramenta, t.lig.widget
    wg.arrastar(30, 0)
    assert ed.pos() != antes
    assert t.w.fechar_aba(t.w.abas.indice_ativo())
    QApplication.processEvents()
    assert not f.ativa() and not novos(t)


def test_medir_no_3d_desarma(planta, monkeypatch):
    t = planta
    pedidas = []
    monkeypatch.setattr(t.v, "definir_ferramenta", pedidas.append, raising=False)
    t.w.abas.barra.setCurrentIndex(0)
    pedidas.clear()
    t.w.novo_corte()
    assert pedidas[-1] == "selecionar"


def test_bloco_solto_avisa(planta):
    t = planta
    ed = linha(t)
    enter(ed)
    (v,) = novos(t)
    t.w.fechar_aba(t.w.abas.indice_ativo())
    with t.w.projeto.sessao.escrever() as esc:
        with t.w.projeto.historico.transacao(esc, rotulo="solta") as _:
            a = esc.arquivo.by_guid(v["gid"])
            forma = a.Representation.Representations[0]
            forma.Items = [forma.Items[0].TreeRootExpression]
    t.w.abrir_planta(v)
    aviso = "Não dá para abrir este corte: o volume dele veio de outro programa."
    assert _aguardar(lambda: aviso in t.avisos, 15.0)
