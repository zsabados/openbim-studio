import random, threading, time
import numpy as np, pytest
from PySide6.QtWidgets import QApplication
from s05_conteudo_aux import _limpa  # noqa
from test_f2_v2d_b2_oraculo import cx
from test_f2_v2d_b3_oraculo import *  # noqa
from test_f2_v2d_b3_oraculo import _aguardar, _pastas_isoladas  # noqa
from openbim_app.planta2d import corte_ligacao as CL


def segurar(t):
    solta, pego = threading.Event(), threading.Event()
    def f():
        with t.w.projeto.sessao.escrever():
            pego.set(); solta.wait(20)
    threading.Thread(target=f, daemon=True).start()
    assert pego.wait(5)
    return solta


@pytest.mark.parametrize("esconde", [False, True])
def test_ocupado(corte, monkeypatch, erros, esconde):
    t, lig = corte, corte.lig
    monkeypatch.setattr(CL, "ESPERA_LER", .1)
    monkeypatch.setattr(CL.materiais, "materiais_das_pecas", lambda a, gs: {g: "M" for g in gs})
    solta = segurar(t)
    trocar(t, {t.A: A2_})
    esperar(1.5)
    assert lig.simplificada() and np.allclose(lig.camada.peca(t.A).caixa, (4, 5, 8, 7.8), atol=1e-4)
    assert not any(len(c) > 1 for c in t.s.chamadas)
    b = t.w.abas
    if esconde:
        b.barra.setCurrentIndex(0); esperar(.8)
    solta.set()
    if esconde:
        esperar(.8); assert lig.simplificada()
        b.barra.setCurrentIndex(b.indice_da_vista(t.gid))
    completa(lig)
    assert {lig.material_de(g) for g in (t.A, t.B, t.K)} == {"M"}
    assert erros == []


def test_folga(corte, erros):
    t, lig = corte, corte.lig
    n = []
    orig = lig._pedir_quadro
    lig._pedir_quadro = lambda: (n.append(1), orig())
    import dataclasses; l = malhas({t.A: A2_}); l = dataclasses.replace(l, deslocamento=np.asarray(l.deslocamento, float) + 1e-10)
    t.v.atualizar_pecas(l, [t.A]); assert n == []
    completa(lig); vista(lig, t.A, ret(4, 5, 8, 7.8))
    novo = np.array(DESL, float) + (1., 0, 0)
    t.v._adaptador.deslocamento = novo
    t.v.atualizar_pecas(malhas({t.A: A_, t.B: B_, t.K: K_}, novo), [t.A, t.B, t.K])
    assert n and lig.simplificada(); completa(lig)
    assert lig.quadro().origem[0] == pytest.approx(-2 - novo[0]); vista(lig, t.A, ret(2, 5, 6, 7.8))


def test_primeiro_lote_antes_do_deslocamento(base, erros):
    """Ordem do adaptador real: pecas_mudaram sai antes de o adaptador gravar o deslocamento."""
    t = base; a = peca(t)
    certo = t.v._adaptador.deslocamento; t.v._adaptador.deslocamento = np.zeros(3)
    lig = nova_ligacao(t, t.gid); assert _aguardar(lig.pronta, 10)
    carregar(t, {a: A_}); t.v._adaptador.deslocamento = np.array(DESL, float)
    completa(lig); vista(lig, a, ret(2, 5, 6, 7.8)); assert erros == []


@pytest.mark.parametrize("sem", range(6))
def test_acaso(corte, sem, erros):
    t, lig, r = corte, corte.lig, random.Random(sem)
    gs = [t.A, t.B, t.K] + [peca(t) for _ in range(4)]
    orig = CL.calcular
    def lento(m, *a, **k):
        time.sleep(r.choice((0, .05, .4))); return orig(m, *a, **k)
    CL.calcular = lento
    try:
        for _ in range(25):
            op, g = r.random(), r.choice(gs)
            if op < .55:
                x, y = r.uniform(-4, 6), r.uniform(-1, 6)
                trocar(t, {g: cx(x, x + 3, y, y + .4, 0, r.uniform(1, 4))})
            elif op < .7: trocar(t, {}, [g])
            elif op < .85: t.v.definir_ocultos(tuple(r.sample(gs, 2)) if r.random() < .6 else ())
            else:
                b = t.w.abas.barra; b.setCurrentIndex(0)
                if r.random() < .5: b.setCurrentIndex(t.w.abas.indice_da_vista(t.gid))
            esperar(r.choice((0, .02, .35)))
        t.w.abas.barra.setCurrentIndex(t.w.abas.indice_da_vista(t.gid))
        completa(lig); esperar(.8)
    finally: CL.calcular = orig
    from openbim_app.planta2d import corte2d, leve
    esc = t.v.escondidos()
    vivos = {g: t.v.geometria_peca(g, 10**6) for g in t.v._caixas if g not in esc}
    certo = {g: d for g, d in corte2d.preparar_corte({g: leve.Malha(v, q, None, None) for g, (v, q) in vivos.items()}, lig.quadro(), {}).items() if d}
    assert {g for g in lig.camada.guids() if g not in esc} == set(certo)
    for g, d in certo.items():
        p = lig.camada._p[g]
        assert np.array_equal(p["segs"], d["segs"]) and np.array_equal(p["ar"], d["ar"])
    assert erros == [] and not lig.ocupada()


def test_material_do_tipo(base, erros):
    """Troca so o material do tipo da parede: a hachura/material do corte tem de acompanhar."""
    from openbim_app import paredes as P
    from openbim_app.transacao import Resumo
    t = base; pr = t.w.projeto
    a = parede_unida(t, (0., -2.), (0., 2.))
    assert _aguardar(lambda: a in t.v._caixas, 15)
    lig = abrir_corte(t)
    antes = lig.material_de(a)
    with pr.sessao.ler() as f:
        import ifcopenshell.util.element as E
        tp = E.get_type(f.by_guid(a)); tg, nome = tp.GlobalId, tp.Name
    P.editar_tipo(pr.sessao, pr.historico, tg, nome, .15, "Concreto armado")
    r = pr.historico.ultimo_resumo
    print("RESUMO", r, a, tg)
    t.w._aplicar_resumo(r); esperar(2.5); completa(lig)
    print("MAT", antes, lig.material_de(a))
    assert lig.material_de(a) != antes
