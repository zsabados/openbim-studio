# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C10b, parte a (sonnet; so o autor do oraculo edita): mover arrastando na aba da planta.
Contrato fixado aqui (b: MM com numero, porta sozinha, Delete na planta, peca de outro nivel):
  VistaPlanta (planta2d/vista.py): aperto do botao esquerdo sobre peca JA SELECIONADA + movimento > LIMITE_ARRASTO_PX
  (3 px) = arrasto de mover. Ponto base = snap sob o cursor no aperto (planta2d.snaps2d, prioridade do C3), senao o ponto
  do aperto. Durante o arrasto comandos_desenho() traz o fantasma: comandos de tipo "fantasma" (ou "mover") com os contornos
  das pecas selecionadas transladados por (destino com snap - base), em px de tela; o destino usa snaps (Shift trava H/V).
  Soltar grava UM passo "Mover" pela mesma via do MM (paredes.mover, ou edicao.mover quando houver) e _aplicar_resumo;
  a selecao continua a mesma e o dependente da parede (janela) anda junto. Esc durante o arrasto cancela: nenhum passo,
  o fantasma some e o soltar seguinte nao grava. Arrasto comecado no vazio continua a caixa do C6 (nada se move).
Hoje: vermelho no primeiro caso (o C6 faz `return  # mover peca e do C10b` no release: nada anda e nao ha fantasma)."""
import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from openbim_app.planta2d import snaps2d
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, abrir, erros, ligar_cena, parede  # noqa: F401  (fixtures)
from test_f2_v2d_c9_oraculo import K, SEM, clicar_mundo, digitar, enquadrar, esperar, geos, mover_mouse, pos, tecla  # noqa: F401

TOL_PX = 1.5
FANTASMA = ("fantasma", "mover")


class _Pacote:
    pass


def janela_na_parede(t, parede_guid, x, y, z=1.0):
    """Vao + janela hospedados na parede (dependente que anda junto), por ifcopenshell.api, num passo do historico."""
    import ifcopenshell.api
    api = ifcopenshell.api.run
    pr = t.w.projeto
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    with pr.sessao.escrever(espera=0.2) as esc, pr.historico.transacao(esc, rotulo="Janela") as tr:
        f = tr.ifc
        vao = api("root.create_entity", f, ifc_class="IfcOpeningElement", name="Vão")
        api("feature.add_feature", f, feature=vao, element=f.by_guid(parede_guid))
        jan = api("root.create_entity", f, ifc_class="IfcWindow", name="J1")
        api("geometry.edit_object_placement", f, product=jan, matrix=m, is_si=True)
        api("feature.add_filling", f, opening=vao, element=jan)
    return jan.GlobalId


@pytest.fixture
def cena(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        t = _Pacote()
        t.w, t.v = w, w.viewport_3d
        t.v._adaptador.deslocamento = np.array(DESL)
        t.v._eixos_desl = np.array(DESL)  # como no app real: 3D e planta com o mesmo deslocamento
        with w.projeto.sessao.ler() as a:
            t.vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
            t.niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
        ligar_cena(t, monkeypatch)
        t.avisos = []
        t.v.aviso_estado.connect(lambda txt, ms: t.avisos.append(txt))
        t.A = parede(t, (0.0, 0.0), (4.0, 0.0))  # arrastada
        t.B = parede(t, (6.0, 0.0), (10.0, 0.0))  # alvo do snap, 2,00 m a direita
        t.D = parede(t, (0.0, 5.0), (4.0, 5.0))  # com a janela (dependente)
        t.C = parede(t, (0.0, -3.0), (4.0, -3.0), base=-3.0, nivel="Cobertura")  # outro nivel: cai na faixa do Terreo
        t.J = janela_na_parede(t, t.D, 1.0, 5.0)
        assert w.aguardar_3d(15.0)
        t.lig = abrir(t, "Planta Térreo")
        esperar(t, t.lig)
        assert {t.A, t.B, t.C, t.D} <= set(t.lig.camada.guids()) and {t.A, t.B, t.C, t.D} <= set(t.v._caixas)
        yield t


# --- ajudas de arrasto (eventos proprios: QTest.mouseMove nao entrega repetido no mesmo pixel) ---
def _evento(lig, tipo, x, y, botoes, mods=SEM):
    p = QPointF(pos(lig, x, y))
    QApplication.sendEvent(lig.widget, QMouseEvent(tipo, p, lig.widget.mapToGlobal(p), Qt.MouseButton.LeftButton, botoes, mods))
    QApplication.processEvents()


def apertar(lig, x, y, mods=SEM):
    _evento(lig, QEvent.Type.MouseButtonPress, x, y, Qt.MouseButton.LeftButton, mods)


def arrastar(lig, x, y, mods=SEM):
    _evento(lig, QEvent.Type.MouseMove, x, y, Qt.MouseButton.LeftButton, mods)


def soltar(lig, x, y, mods=SEM):
    _evento(lig, QEvent.Type.MouseButtonRelease, x, y, Qt.MouseButton.NoButton, mods)


def local(p):  # mundo -> local da cena (a vista desenha em local)
    return (float(p[0]) - DESL[0], float(p[1]) - DESL[1])


def eixo(t, g):
    geo = geos(t, [g])[0]
    return np.asarray(geo.p1, float), np.asarray(geo.p2, float)


def passos(t):
    return len(t.w.projeto.historico._lh)


def pos_peca(t, guid):  # origem do posicionamento da peca no mundo, em metros
    import ifcopenshell.util.placement as UP
    import ifcopenshell.util.unit as UU
    with t.w.projeto.sessao.ler() as a:
        return UP.get_local_placement(a.by_guid(guid).ObjectPlacement)[:3, 3] * UU.calculate_unit_scale(a)


def fantasmas(lig):
    return [c for c in lig.widget.comandos_desenho() if c.tipo in FANTASMA]


def _sobre(a, b, p, q, tol=TOL_PX):
    """Os dois pontos (px) caem em cima do segmento a-b."""
    a, b, u = np.asarray(a, float), np.asarray(b, float), np.asarray(b, float) - np.asarray(a, float)
    l2 = float(u @ u)
    for v in (np.asarray(p, float), np.asarray(q, float)):
        k = float((v - a) @ u) / l2 if l2 > 1e-12 else -1.0
        if k < -1e-3 or k > 1.001 or np.hypot(*(v - (a + min(k, 1.0) * u))) > tol:
            return False
    return True


def contorno(p):
    """Lados do contorno da peca na camada leve (anel fechado do corte, senao segmentos/arestas), em metros locais."""
    if len(p.aneis):
        return [((anel[i][0], anel[i][1]), (anel[(i + 1) % len(anel)][0], anel[(i + 1) % len(anel)][1]))
                for anel in p.aneis for i in range(len(anel))]
    lados = p.segmentos if len(p.segmentos) else p.arestas
    return [((x0, y0), (x1, y1)) for x0, y0, x1, y1 in lados]


def confere_fantasma(lig, guid, vx, vy):
    """O fantasma e o contorno da peca transladado: todo lado do contorno aparece deslocado (px de tela)."""
    cmds = [np.asarray(c.pontos, float).reshape(2, 2) for c in fantasmas(lig)]
    lados = contorno(lig.camada.peca(guid))
    assert len(cmds) >= 4 and lados, "fantasma do arrasto na planta"
    for a, b in lados:
        A = lig.widget.mundo_para_tela(a[0] + vx, a[1] + vy)
        B = lig.widget.mundo_para_tela(b[0] + vx, b[1] + vy)
        assert any(_sobre(A, B, *c) for c in cmds), f"lado {(a, b)} transladado por {(vx, vy)} fora do fantasma"


def snap_esperado(lig, x, y):
    """Ponto do snap do C3 sob o cursor (mesma prioridade que a vista usa)."""
    pecas = {g: lig.camada.peca(g) for g in lig.camada.guids()}
    cands = snaps2d.candidatos(pecas, (x, y), lig.widget.metros_por_px(), None, set(lig.widget.escondidos()))
    return cands[0].ponto if cands else (x, y)


def test_01_arrastar_parede_selecionada_2m_com_snap_no_ponto_final(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 20.0)
    clicar_mundo(lig, -8.0, 20.0)  # clique na planta seleciona A
    assert t.v.guids_selecionados() == (t.A,)
    a1, a2 = eixo(t, t.A)
    (b1, _), caixa0, n0 = eixo(t, t.B), lig.camada.peca(t.A).caixa, passos(t)
    px = lig.widget.metros_por_px()
    base, fim = local(a2), local(b1)  # ponto final de A e ponto final inicial de B (2,00 m a direita)
    press, dest = (base[0] - 8 * px, base[1] - px), (fim[0] + 6 * px, fim[1] - px)  # aperto no corpo, fora das alcas
    sb, sd = snap_esperado(lig, *press), snap_esperado(lig, *dest)
    for s, c, p in ((sb, press, base), (sd, dest, fim)):  # ponto final (canto) da ponta da parede, nao o pixel do mouse
        assert abs(s[0] - p[0]) < 1e-6 and abs(s[1] - p[1]) <= 0.08, (s, p)
        assert np.hypot(c[0] - s[0], c[1] - s[1]) > 1e-3, "o snap vem da geometria, nao do pixel"
    vx, vy = sd[0] - sb[0], sd[1] - sb[1]
    assert np.hypot(vx, vy) == pytest.approx(2.0, abs=1e-9), "arrasto de 2,00 m"
    apertar(lig, *press)
    arrastar(lig, *dest)
    confere_fantasma(lig, t.A, vx, vy)  # fantasma transladado durante o arrasto
    soltar(lig, *dest)
    esperar(t, lig)
    p1, p2 = eixo(t, t.A)
    assert np.allclose(p1, a1 + (vx, vy), atol=1e-6), (p1, a1, (vx, vy))
    assert np.allclose(p2, a2 + (vx, vy), atol=1e-6) and np.allclose(p2, b1, atol=1e-6), "o ponto final no da outra parede"
    assert np.allclose(np.subtract(lig.camada.peca(t.A).caixa[:2], caixa0[:2]), (vx, vy), atol=1e-4), "a planta mostra o destino"
    assert passos(t) == n0 + 1 and t.w.projeto.historico.rotulo_desfazer == "Mover", "um passo so"
    assert lig.widget.selecionados() == (t.A,) == t.v.guids_selecionados(), "a peca arrastada continua selecionada"
    t.w.desfazer_global()
    esperar(t, lig)
    assert np.allclose(eixo(t, t.A)[0], a1, atol=1e-6), "Ctrl+Z volta o passo unico"
    assert erros == []


def test_02_arrasto_comecado_no_vazio_vira_caixa_e_nao_move(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 20.0)
    clicar_mundo(lig, -5.0, 20.0)  # vazio entre A e B: limpa a selecao
    assert t.v.guids_selecionados() == ()
    (b1, b2), a1, n0 = eixo(t, t.B), eixo(t, t.A)[0], passos(t)
    (x0, y0), (x1, y1) = local(b1), local(b2)
    apertar(lig, x0 - 1.0, y0 - 0.5)  # esquerda -> direita: so o que esta inteiro dentro
    arrastar(lig, x0 - 0.5, y0)
    assert lig.widget.caixa_ativa() is not None and fantasmas(lig) == [], "no vazio e caixa, nao mover"
    arrastar(lig, x1 + 1.0, y1 + 0.5)
    soltar(lig, x1 + 1.0, y1 + 0.5)
    esperar(t, lig)
    assert lig.widget.selecionados() == (t.B,) == t.v.guids_selecionados(), "a caixa de selecao pegou a parede B"
    assert passos(t) == n0, "arrasto no vazio nao entra no historico"
    assert np.allclose(eixo(t, t.B)[0], b1, atol=1e-9) and np.allclose(eixo(t, t.A)[0], a1, atol=1e-9), "nada se moveu"
    assert erros == []


def test_03_esc_no_meio_do_arrasto_nao_grava_nada(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 20.0)
    clicar_mundo(lig, -8.0, 20.0)
    assert t.v.guids_selecionados() == (t.A,)
    a1, a2 = eixo(t, t.A)
    n0, rot0 = passos(t), t.w.projeto.historico.rotulo_desfazer
    px = lig.widget.metros_por_px()
    base, fim = local(a2), local(eixo(t, t.B)[0])
    dest = (fim[0] + 6 * px, fim[1])
    apertar(lig, base[0] - 8 * px, base[1] + px)  # no corpo, fora das alcas
    arrastar(lig, *dest)
    assert fantasmas(lig), "o arrasto comecou: fantasma na tela"
    tecla(lig, K.Key_Escape)
    assert fantasmas(lig) == [], "Esc cancela o arrasto e o fantasma some"
    soltar(lig, *dest)
    esperar(t, lig)
    assert np.allclose(eixo(t, t.A)[0], a1, atol=1e-9) and np.allclose(eixo(t, t.A)[1], a2, atol=1e-9), "nada se moveu"
    assert passos(t) == n0 and t.w.projeto.historico.rotulo_desfazer == rot0, "nada gravado no historico"
    assert lig.widget.selecionados() == (t.A,), "a selecao nao muda ao cancelar"
    assert erros == []
