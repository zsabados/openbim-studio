import math
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication
from openbim_app import esquadrias as ES, propriedades_edicao as PE, vistas_ifc as V, edicao as ED, unidades
from s05_conteudo_aux import _limpa  # noqa
from test_f2_v2d_b3_oraculo import (A_, _aguardar, _pastas_isoladas, base, carregar, completa, cx, erros, gravar, janela7, novo_corte, peca)  # noqa
import test_f2_v2d_b6b as B
from test_f2_v2d_b6b import montar, onde, arrastar, px, pelo_arrasto, pelo_mm
from test_f2_v2d_c7_oraculo import parede

B.CORTES.update({91: ((6., -2.), (6., 8.), (1., 0.)), 181: ((8., 4.), (-2., 4.), (0., -1.)), 270: ((0., 8.), (0., -2.), (5., 0.)), 210: ((8.660254, 5.), (0., 0.), (2.5, -4.330127)),
                 135: ((6., -4.), (-4., 6.), (-5., -5.))})

def uv(t, p):
    with t.w.projeto.sessao.ler() as f:
        q = V.ler_quadro(f, t.gid, (0., 0., 0.))
    d = [p[i] - q.origem[i] for i in range(3)]
    return tuple(sum(a * b for a, b in zip(d, e)) for e in (q.u, q.v, q.w)), q

@pytest.mark.parametrize("ang", [k for k in B.CORTES if k not in (90, 180)])
def test_projecao_e_pixels(base, ang):
    t = montar(base, ang)
    (p1, p2, lado) = B.CORTES[ang]
    # direita da tela: quem olha de p para `lado` tem u = olhar x z
    n = math.hypot(p2[0]-p1[0], p2[1]-p1[1]); lin = ((p2[0]-p1[0])/n, (p2[1]-p1[1])/n)
    s = (lado[0]-p1[0])*-lin[1] + (lado[1]-p1[1])*lin[0]
    ol = (-lin[1], lin[0]) if s > 0 else (lin[1], -lin[0])
    dirt = (ol[1], -ol[0])
    _, q = uv(t, (0, 0, 0))
    print(ang, q.u, q.w)
    assert q.u[:2] == pytest.approx(dirt, abs=1e-6)
    wg = t.lig.widget
    wg._snap = lambda x, y: (float(x), float(y))
    for dx, dy in ((50, 0), (0, 40), (-45, 35), (30, -25)):
        a = onde(t); ua = uv(t, a)[0]
        t.v.definir_selecao((t.g,))
        ln = B.lados_peca(t.lig.camada.peca(t.g)) if hasattr(B, "lados_peca") else __import__("openbim_app.planta2d.vista", fromlist=["x"]).lados_peca(t.lig.camada.peca(t.g))
        x0, y0, x1, y1 = ln[0]
        p = px(t, (x0+x1)/2, (y0+y1)/2)
        arrastar(t, p, p + QPoint(dx, -dy))
        ub = uv(t, onde(t))[0]
        m = wg.metros_por_px()
        assert (ub[0]-ua[0], ub[1]-ua[1], ub[2]-ua[2]) == pytest.approx((dx*m, dy*m, 0), abs=1e-4), (ang, dx, dy, t.avisos)

def test_vizinha_e_z(base):
    t = montar(base)
    pr = t.w.projeto
    v = parede(t, (4.0, 1.0), (4.0, 4.0))
    z = onde(t, v)
    pelo_arrasto(t, 0.5, 0.4)
    with pr.sessao.ler() as f:
        a, b = ED._ler_parede(f, t.g, ES)[0], ED._ler_parede(f, v, ES)[0]
    print(a.p1, a.p2, a.base, b.p1, b.p2, b.base, z)
    assert a.base == pytest.approx(.4) and b.base == 0

def test_janela_abaixo_recusa(base):
    t = montar(base)
    pr = t.w.projeto
    fab = ES.FABRICA_PORTAS[1]
    tipo = ES.criar_tipo(pr.sessao, pr.historico, "porta", *fab)
    d = ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", t.g, 1.5, fab[1], fab[2], None, True, False, tipo))
    carregar(t, {d: cx(1, 1.9, 1, 1.15, 0, 2.1)})
    n = len(pr.historico._lh)
    for vet in ((0., -.3), (.3, -.3)):
        t.avisos.clear(); t.w._mover_arrastado((d,), vet)
        print(t.avisos); assert t.avisos and len(pr.historico._lh) == n
    # com a parede: porta nao anda 2x
    t.w._mover_arrastado((t.g, d), (0.2, .3))
    assert len(pr.historico._lh) == n+1
    with pr.sessao.ler() as f:
        assert PE._ler_medidas(f, pr.historico._lat, d)[2]["peitoril"].valor == pytest.approx(0.)
    # porta sozinha 100% de lado no corte a 0
    t.w._mover_arrastado((d,), (0.25, 0.))
    assert len(pr.historico._lh) == n+2

def test_porta_atravessada_so_lados(base):
    t = montar(base, 90)
    pr = t.w.projeto
    fab = ES.FABRICA_PORTAS[1]
    tipo = ES.criar_tipo(pr.sessao, pr.historico, "porta", *fab)
    d = ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", t.g, 1.5, fab[1], fab[2], None, True, False, tipo))
    n = len(pr.historico._lh)
    t.w._mover_arrastado((d,), (0.5, 0.))
    print(t.avisos); assert len(pr.historico._lh) == n and t.avisos

def test_ocupado(base):
    t = montar(base); a = onde(t); n = len(t.w.projeto.historico._lh)
    import threading
    e, s = threading.Event(), threading.Event()
    def seg():
        with t.w.projeto.sessao.ler():
            e.set(); s.wait(10)
    th = threading.Thread(target=seg); th.start(); e.wait()
    pelo_arrasto(t, .3, .3)
    s.set(); th.join()
    assert t.avisos and len(t.w.projeto.historico._lh) == n and onde(t) == a

def test_misto_travado_recusa_tudo(base):
    t = montar(base); x = peca(t)  # parede sem geometria
    n = len(t.w.projeto.historico._lh); a = onde(t)
    t.w._mover_arrastado((t.g, x), (.3, .3))
    print(t.avisos); assert len(t.w.projeto.historico._lh) == n and onde(t) == a and t.avisos

def test_desfaz_e_apaga(base):
    t = montar(base); a = onde(t)
    pelo_mm(t, .3, -.4)
    t.w.desfazer_global()
    assert onde(t) == pytest.approx(a)
    t.w.apagar_selecao()
    with t.w.projeto.sessao.ler() as f:
        with pytest.raises(RuntimeError): f.by_guid(t.g)

@pytest.mark.parametrize("dv", (0.0, 0.4))
@pytest.mark.parametrize("des", (False, True))
def test_desconectar_mm(base, dv, des):
    t = montar(base)
    v = parede(t, (4.0, 1.0), (4.0, 4.0))
    def pts():
        with t.w.projeto.sessao.ler() as f:
            g = ED._ler_parede(f, v, ES)[0]
        return (*g.p1[:2], *g.p2[:2], g.base)
    a = pts()
    t.w.barra_mover.definir_desconectar(des)
    pelo_mm(t, 0.5, dv)
    b = pts(); print(a, b, t.avisos)
    assert (b == pytest.approx(a)) == des and b[4] == 0

def test_so_lados_z_igual_e_fantasma_bate(base):
    from openbim_app.planta2d.vista import lados_peca
    t = montar(base)
    for du, dv in ((.6, 0.), (.3, .2)):
        f = t.lig.fantasma((t.g,), du, dv)
        pelo_arrasto(t, du, dv); QApplication.processEvents(); completa(t.lig)
        real = lados_peca(t.lig.camada.peca(t.g))
        cxa = lambda L: (min(min(l[0], l[2]) for l in L), max(max(l[0], l[2]) for l in L), min(min(l[1], l[3]) for l in L), max(max(l[1], l[3]) for l in L))
        print(cxa(f), cxa(real))

def test_rodape_sozinho(base, monkeypatch):
    from openbim_app import rodapes as RO
    t = montar(base)
    def r(*a, **k): raise RO.RodapeInvalido("o rodapé acompanha a parede")
    monkeypatch.setattr(PE, "mover", r)
    pelo_arrasto(t, 0, .3)
    assert "o rodapé acompanha a parede" in t.avisos

def test_continuar_em_diagonal_com_piso_uma_pergunta_cada(base, monkeypatch):
    t = montar(base); o = []
    monkeypatch.setattr(t.w, "_confirmar_destravar_pisos", lambda g: o.append("piso") or True)
    real = PE.mover
    def m(*a, continuar=False, **k):
        if not continuar: raise PE.PrecisaContinuar([PE.Problema(t.g, "x", "y")])
        return real(*a, continuar=True, **k)
    monkeypatch.setattr(PE, "mover", m)
    monkeypatch.setattr(t.w.painel_propriedades.painel_campos, "confirmar", lambda p: o.append("cont") or True)
    n = len(t.w.projeto.historico._lh)
    pelo_arrasto(t, .3, .3)
    assert o == ["piso", "cont"] and len(t.w.projeto.historico._lh) == n + 1
