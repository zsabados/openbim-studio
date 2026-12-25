# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B6b: mover (lados e altura) e apagar na tela do corte, pelos dois caminhos (arrasto e MM)."""
import math

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import edicao as ED, esquadrias as ES, propriedades_edicao as PE
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A_, _aguardar, _pastas_isoladas, base, carregar, completa, cx, erros, gravar, janela7, novo_corte, peca)
from test_f2_v2d_b4 import abrir
from test_f2_v2d_c7_oraculo import parede

CORTES = {0: ((-2., 0.), (8., 0.), (0., 5.)), 90: ((0., -2.), (0., 8.), (-5., 0.)), 180: ((8., 0.), (-2., 0.), (0., -5.)),
          30: ((0., 0.), (8.660254, 5.), (-2.5, 4.330127))}
CASOS = ((0.7, 0.0), (0.0, 0.4), (0.7, 0.4))


def montar(t, angulo=0):
    t.w.coluna_ferramentas.definir_medir_disponivel(True)
    if angulo:
        def refazer(f):  # o corte do `base` e o de 0 grau: troca pelo do angulo pedido
            from openbim_app import vistas_ifc as V
            p1, p2, lado = CORTES[angulo]
            return V.criar_corte(f, "Corte A", p1, p2, lado, 30.0, (-5.0, 8.0))
        f_gid = gravar(t, refazer)[0]
        t.gid = f_gid
    t.g = parede(t, (1.0, 1.0), (4.0, 1.0))
    carregar(t, {t.g: A_})
    t.avisos = []
    t.v.aviso_estado.connect(lambda m, _ms: t.avisos.append(m))
    if angulo:
        t.w.abrir_planta({"gid": t.gid, "nome": "Corte A", "tipo": "CORTE", "escala": None})
        QApplication.processEvents()
        t.lig = t.w.ligacao_ativa()
        assert _aguardar(t.lig.pronta, 15.0)
        completa(t.lig)
    else:
        t.lig = abrir(t)
    t.v.definir_selecao((t.g,))
    return t


def onde(t, g=None):
    """(x, y, z) do primeiro ponto do eixo e a base da parede."""
    pr = t.w.projeto
    with pr.sessao.ler() as f:
        geo = ED._ler_parede(f, g or t.g, ES)[0]
    return (*geo.p1[:2], geo.base)


U = {0: (1.0, 0.0), 90: (0.0, 1.0), 180: (-1.0, 0.0), 30: (0.8660254, 0.5)}


def esperado(antes, angulo, du, dv):
    u = U[angulo]
    return (antes[0] + du * u[0], antes[1] + du * u[1], antes[2] + dv)


def pelo_arrasto(t, du, dv):
    t.w._mover_arrastado((t.g,), (du, dv))


def pelo_mm(t, du, dv):
    assert t.w._iniciar_mover((t.g,))
    f = t.lig.ferramenta
    f.mouse_clicar(2.0, 6.0)
    d, ang = math.hypot(du, dv), math.degrees(math.atan2(dv, du)) % 360
    for tecla, txt in [(0, c) for c in f"{d:.6f}"] + [(Qt.Key_Tab, "")] + [(0, c) for c in f"{ang:.6f}"] + [(Qt.Key_Return, "")]:
        f.tecla(tecla, txt)


@pytest.mark.parametrize("angulo", list(CORTES))
@pytest.mark.parametrize("caminho", (pelo_arrasto, pelo_mm), ids=("arrasto", "mm"))
def test_mover_grava_no_mundo_num_passo(base, angulo, caminho):
    t = montar(base, angulo)
    for du, dv in CASOS:
        t.v.definir_selecao((t.g,))
        antes, n = onde(t), len(t.w.projeto.historico._lh)
        caminho(t, du, dv)
        assert onde(t) == pytest.approx(esperado(antes, angulo, du, dv), abs=1e-5), (du, dv, t.avisos)
        assert len(t.w.projeto.historico._lh) == n + 1
        if not dv:
            assert onde(t)[2] == antes[2], "so lados: z exato"


def px(t, u, v):
    return QPoint(*map(round, t.lig.widget.mundo_para_tela(u, v)))


def arrastar(t, p, q, mods=Qt.KeyboardModifier.NoModifier):
    wg, pedidos = t.lig.widget, []
    wg.mover_pedido.connect(lambda _g, v: pedidos.append(v))
    QTest.mousePress(wg, Qt.MouseButton.LeftButton, mods, p)
    QTest.mouseMove(wg, q)
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    ev = QMouseEvent(QEvent.Type.MouseMove, q, wg.mapToGlobal(q), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, mods)
    QApplication.sendEvent(wg, ev)
    QTest.mouseRelease(wg, Qt.MouseButton.LeftButton, mods, q)
    return pedidos[-1]


@pytest.mark.parametrize("dx,dy,reto", [(60, 5, "u"), (60, 6, None), (5, 60, "v"), (6, 60, None)])
def test_arrasto_ate_5_px_grava_um_eixo(base, dx, dy, reto):
    t = montar(base)
    t.lig.widget._snap = lambda x, y: (float(x), float(y))  # sem ima de peca
    p = px(t, 4.0, 6.0)
    du, dv = arrastar(t, p, p + QPoint(dx, -dy))
    assert (du == 0.0, dv == 0.0) == (reto == "v", reto == "u")


def test_shift_grava_um_eixo_so(base):
    t = montar(base)
    p = px(t, 4.0, 6.0)
    antes = onde(t)
    du, dv = arrastar(t, p, p + QPoint(60, -30), Qt.KeyboardModifier.ShiftModifier)
    assert du and dv == 0.0 and onde(t)[2] == antes[2]


def test_fantasma_presa_so_a_base_anda_e_dialogo(base, monkeypatch):
    t = montar(base)
    n1 = t.niveis[[n for n in t.niveis if n != "Térreo"][0]]
    from openbim_app import paredes as PA
    from openbim_app.estado_projeto import codificar_guid_id
    pr = t.w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="prende") as tx:
        tx.lado.criar("paredes", codificar_guid_id(t.g), PA._registro(n1))
    linhas = t.lig.fantasma((t.g,), 1.0, 0.5)
    ys, orig = [y for li in linhas for y in (li[1], li[3])], t.lig.camada.peca(t.g)
    assert orig is not None
    from openbim_app.planta2d.vista import lados_peca
    antes = [y for li in lados_peca(orig) for y in (li[1], li[3])]
    assert max(ys) == pytest.approx(max(antes)) and min(ys) == pytest.approx(min(antes) + 0.5)

    def recusa(*_a, continuar=False, **_k):
        if not continuar:
            raise PE.PrecisaContinuar([PE.Problema(t.g, "Parede", "porta não cabe")])
        chamadas.append(continuar)
    chamadas = []
    monkeypatch.setattr(PE, "mover", recusa)
    dlg = t.w.painel_propriedades.painel_campos
    monkeypatch.setattr(dlg, "confirmar", lambda _p: False)
    pelo_arrasto(t, 0.0, 0.5)
    assert not chamadas
    monkeypatch.setattr(dlg, "confirmar", lambda _p: True)
    pelo_arrasto(t, 0.0, 0.5)
    assert chamadas == [True]


def test_piso_preso_so_pergunta_ao_andar_para_os_lados(base, monkeypatch):
    t = montar(base)
    perguntas = []
    monkeypatch.setattr(t.w, "_confirmar_destravar_pisos", lambda g: perguntas.append(g) or False)
    antes = onde(t)
    pelo_arrasto(t, 0.0, 0.3)
    assert not perguntas and onde(t)[2] == pytest.approx(antes[2] + 0.3)
    antes = onde(t)
    pelo_arrasto(t, 0.3, 0.0)
    assert perguntas and onde(t) == antes


def test_movel_fica_e_avisa(base):
    t = montar(base)
    m = peca(t, "IfcFurniture", nivel="Térreo")
    antes = onde(t)
    t.w._mover_arrastado((t.g, m), (0.0, 0.3))
    assert onde(t)[2] == pytest.approx(antes[2] + 0.3) and "Móvel, escada e telhado não se movem." in t.avisos
    n = len(t.w.projeto.historico._lh)
    t.w._mover_arrastado((m,), (0.5, 0.3))
    assert len(t.w.projeto.historico._lh) == n and "Móvel, escada e telhado não se movem." in t.avisos[-1]


def test_porta_em_parede_atravessada_so_sobe_e_avisa(base):
    t = montar(base, 90)
    pr = t.w.projeto
    fab = ES.FABRICA_PORTAS[1]
    tipo = ES.criar_tipo(pr.sessao, pr.historico, "porta", *fab)
    d = ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", t.g, 1.5, fab[1], fab[2], None, True, False, tipo))
    carregar(t, {d: cx(1, 1.9, 1, 1.15, 0, 2.1)})
    n = len(pr.historico._lh)
    t.w._mover_arrastado((d,), (0.5, 0.2))
    assert any("atravessada" in a for a in t.avisos), t.avisos
    assert len(pr.historico._lh) == n + 1
    with pr.sessao.ler() as f:
        assert PE._ler_medidas(f, pr.historico._lat, d)[2]["peitoril"].valor == pytest.approx(0.2)


def test_apagar_some_na_hora(base):
    t = montar(base)
    t.w.apagar_selecao()
    QApplication.processEvents()
    assert _aguardar(lambda: t.g not in t.lig.camada.guids() or t.g in t.lig.widget.escondidos(), 10.0)


def test_corte_inclinado_nao_move(base):
    t = montar(base)
    t.lig._q = t.lig._q._replace(vertical=False)
    n = len(t.w.projeto.historico._lh)
    pelo_arrasto(t, 0.5, 0.2)
    assert len(t.w.projeto.historico._lh) == n and "Este corte não permite mover." in t.avisos


def test_aperto_perto_do_canto_arrasta_de_lado_sem_subir(base):
    t = montar(base)
    p = px(t, 3.0, 5.0) + QPoint(0, -7)  # sobre a borda, 7 px acima do canto: o ima pega o canto
    assert t.lig.widget._snap(*t.lig.widget.tela_para_mundo(p.x(), p.y())) == pytest.approx((3.0, 5.0))
    du, dv = arrastar(t, p, p + QPoint(60, 0))
    assert du and dv == 0.0


@pytest.mark.parametrize("dx,dy,reto", [(60, 5, "u"), (60, 6, None), (5, 60, "v"), (6, 60, None), (60, 30, "shift")])
def test_mm_por_clique_5_px_e_shift(base, dx, dy, reto):
    t = montar(base)
    assert t.w._iniciar_mover((t.g,))
    f, mpp = t.lig.ferramenta, t.lig.widget.metros_por_px()
    f.snaps.ativos = ()  # sem ima: so o desvio do cursor
    antes, shift = onde(t), reto == "shift"
    f.mouse_clicar(2.0, 6.0)
    f.mouse_mover(2.0 + dx * mpp, 6.0 + dy * mpp, shift)
    assert "Lados" in f.cartao_info()[0] and "Altura" in f.cartao_info()[0]
    f.mouse_clicar(2.0 + dx * mpp, 6.0 + dy * mpp, shift)
    x, _y, z = onde(t)
    assert (x == antes[0], z == antes[2]) == (reto == "v", reto in ("u", "shift"))


def test_mm_sem_selecao_e_mistura_com_movel(base):
    t = montar(base)
    m = peca(t, "IfcFurniture", nivel="Térreo")
    t.v.definir_selecao(())
    assert t.w._iniciar_mover(())
    assert t.lig.ferramenta is not None
    t.lig.ferramenta.parar()
    t.v.definir_selecao((t.g, m))
    antes = onde(t)
    assert t.w._iniciar_mover((t.g, m))
    f = t.lig.ferramenta
    f.mouse_clicar(2.0, 6.0)
    for tecla, txt in [(0, "1"), (Qt.Key_Tab, ""), (0, "9"), (0, "0"), (Qt.Key_Return, "")]:
        f.tecla(tecla, txt)
    assert onde(t)[2] == pytest.approx(antes[2] + 1.0) and "Móvel, escada e telhado não se movem." in t.avisos[-1]


def test_cancelar_e_continuar_de_verdade(base, monkeypatch):
    t = montar(base)
    from openbim_app import paredes as PA
    from openbim_app.estado_projeto import codificar_guid_id
    pr = t.w.projeto
    n1 = t.niveis[[n for n in t.niveis if n != "Térreo"][0]]
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc, rotulo="prende") as tx:
        tx.lado.criar("paredes", codificar_guid_id(t.g), PA._registro(n1))
    PE.mudar(pr.sessao, pr.historico, [t.g], deslocamento=0.1)  # o motor acerta a altura pelo nivel
    PE.mudar(pr.sessao, pr.historico, [t.g], deslocamento=0.0)
    fab = ES.FABRICA_PORTAS[1]
    tipo = ES.criar_tipo(pr.sessao, pr.historico, "porta", *fab)
    ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", t.g, 1.5, fab[1], fab[2], None, True, False, tipo))
    with pr.sessao.ler() as f:
        altura = ED._ler_parede(f, t.g, ES)[0].altura
    dv, dlg = altura - fab[2] + 0.3, t.w.painel_propriedades.painel_campos  # a porta deixa de caber
    pedidos, n, antes = [], len(pr.historico._lh), onde(t)
    monkeypatch.setattr(dlg, "confirmar", lambda p: pedidos.append(p) or False)
    pelo_arrasto(t, 0.0, dv)
    assert pedidos and len(pr.historico._lh) == n and onde(t) == antes, t.avisos
    monkeypatch.setattr(dlg, "confirmar", lambda _p: True)
    pelo_arrasto(t, 0.0, dv)
    assert len(pr.historico._lh) == n + 1 and onde(t)[2] == pytest.approx(dv), t.avisos
