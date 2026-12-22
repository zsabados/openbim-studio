# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b rodape E (acompanhar): quina de 45, vizinha quase alinhada, nivel apagado, alinhar porta, ponta solta. Mede a geometria."""
import math

import pytest
import s05_conteudo_aux as R
from openbim_app import edicao, niveis as N, paredes as PA, pisos
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07b_rodape_oraculo import H, RETO, _comodo, _manchas, _niveis, _porta, _ro, _z
from test_f2_s07b_rodape_oraculo_b import _confere, _um_passo
from test_f2_s07b_rodape_oraculo_d import confere_volta, por_rodapes, sala_chanfrada


@pytest.mark.parametrize("onde", ["dentro", "fora"])
@pytest.mark.parametrize("esp", [0.10, 0.25])
def test_inclinada_muda_de_espessura_e_a_quina_fecha(novo, esp, onde):
    x, n0, tipos, ws = sala_chanfrada(novo, 0.15)
    gs = por_rodapes(x, n0, ws, onde)
    antes = x.foto()
    PA.mudar(x.s, x.h, ws[1], tipo=tipos[esp])
    confere_volta(x, gs, [0.15, esp, 0.15, 0.15, 0.15], onde)
    _um_passo(x, antes)


def _duas_paredes(novo):
    """Parede de 15 cm de x=0 a 3 e vizinha de 25 cm subindo da ponta; rodape de dentro e de fora da primeira."""
    RO = _ro()
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    a, b = (PA.criar(x.s, x.h, PA.Geo(n0, p, q, 0.0, 2.8, e, "eixo", PA.criar_tipo(x.s, x.h, f"Alv {e}", e, "Alvenaria")))
            for p, q, e in (((0.0, 0.0), (3.0, 0.0), 0.15), ((3.0, 0.0), (3.0, 3.0), 0.25)))
    dentro, fora = (RO.criar(x.s, x.h, (RO.face_da_parede(f, a, (1.0, y)),), fabrica=RETO)[0] for y in (1.0, -1.0))
    return x, b, dentro, fora


@pytest.mark.parametrize("graus", [3.0, 1.0, 0.1, 0.0, -0.1, -1.0, -3.0])
def test_vizinha_quase_alinhada_nao_encurta_nem_some(novo, graus):
    x, b, dentro, fora = _duas_paredes(novo)
    _confere(x, dentro, [(0.0, 2.875)])
    _confere(x, fora, [(0.0, 3.14)])
    r = math.radians(graus)
    edicao.mover_pontas(x.s, x.h, b, (3.0, 0.0), (3.0 + 3.0 * math.cos(r), 3.0 * math.sin(r)))
    for g in (dentro, fora):  # as faces so se cruzariam longe: o rodape acaba perto da ponta da parede (ate 1 espessura)
        assert x.f.by_guid(g).Representation is not None
        [m] = _manchas(x.f, g)
        assert m[0] == pytest.approx(0.0, abs=2e-5) and m[2] == pytest.approx(3.0, abs=0.25)
    edicao.mover_pontas(x.s, x.h, b, (3.0, 0.0), (3.0, 3.0))  # voltou: a parede nunca deixou de tocar, a quina fecha de novo
    _confere(x, dentro, [(0.0, 2.875)])
    _confere(x, fora, [(0.0, 3.14)])


def test_nivel_apagado_com_destino_mantem_a_altura(novo):
    RO = _ro()
    f = casa()
    x = novo(f)
    n0, n1 = (n.GlobalId for n in _niveis(f)[:2])
    cota = pisos.U.get_local_placement(f.by_guid(n1).ObjectPlacement)[2, 3] / x.k
    assert cota > 1.0
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    q = ((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0))
    ws = [PA.criar(x.s, x.h, PA.Geo(n1, a, b, 0.0, 2.8, 0.15, "eixo", tp)) for a, b in zip(q, q[1:] + q[:1])]
    p = {RO.ler(f, g).parede: g for g in RO.criar(x.s, x.h, RO.faces_do_comodo(f, n1, (1.5, 1.5)), fabrica=RETO)}
    po = _porta(x, ws[0], 1.5)

    def no_lugar(*mais):
        for g in (*p.values(), *mais):
            assert _z(f, g) == pytest.approx((cota, cota + H), abs=1e-6)

    no_lugar()
    N.aplicar(x.s, x.h, [N.Apagar(n1, n0)])  # paredes, porta e rodapes passam ao Terreo sem sair do lugar
    no_lugar()
    _confere(x, p[ws[0]], [(0.075, 1.1), (1.9, 2.925)])
    antes = x.foto()
    PA.mover(x.s, x.h, [ws[1]], (-0.5, 0.0, 0.0))
    no_lugar()
    _confere(x, p[ws[0]], [(0.075, 1.1), (1.9, 2.425)])  # a porta continua cortando
    _um_passo(x, antes)
    g2 = RO.dividir(x.s, x.h, p[ws[2]], (1.5, 2.8))
    no_lugar(g2)
    RO.editar_tipo(x.s, x.h, RO.ler(f, g2).tipo, espessura=0.02)
    no_lugar(g2)
    edicao.apagar(x.s, x.h, [po])
    no_lugar(g2)
    _confere(x, p[ws[0]], [(0.075, 2.925)])


def test_alinhar_porta_leva_a_abertura(novo):
    RO, x, n0, ws, p = _comodo(novo)
    po = _porta(x, ws[0], 1.5)
    antes = x.foto()
    edicao.alinhar(x.s, x.h, po, (2.0, 0.0))
    _confere(x, p[ws[0]], [(0.075, 1.6), (2.4, 2.925)])
    _um_passo(x, antes)


def test_ponta_solta_que_ganha_parede_fecha_a_quina(novo):
    RO = _ro()
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    w = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 0.0), (3.0, 0.0), 0.0, 2.8, 0.15, "eixo", tp))
    dentro, fora = (RO.criar(x.s, x.h, (RO.face_da_parede(f, w, (1.0, y)),), fabrica=RETO)[0] for y in (1.0, -1.0))
    antes = x.foto()
    for x0, d, o in ((3.0, (0.0, 2.925), (0.0, 3.09)), (0.0, (0.075, 2.925), (-0.09, 3.09))):  # no fim e depois no comeco
        PA.criar(x.s, x.h, PA.Geo(n0, (x0, 0.0), (x0, 3.0), 0.0, 2.8, 0.15, "eixo", tp))
        _confere(x, dentro, [d])
        _confere(x, fora, [o])
        if x0:
            _um_passo(x, antes)
            PA.criar(x.s, x.h, PA.Geo(n0, (x0, 0.0), (x0, 3.0), 0.0, 2.8, 0.15, "eixo", tp))


def test_limpar_vinculos_tira_o_registro_do_rodape(novo):
    RO, x, n0, ws, p = _comodo(novo)
    g, outro = p[ws[0]], p[ws[2]]
    antes = x.foto()
    with x.s.escrever(espera=0.2) as esc, x.h.transacao(esc, rotulo="teste") as t:
        pisos.limpar_vinculos(t.lado, [g])
        restam = {r[1] for r in pisos.registros(t.lado, "rodapes")}
    assert restam == set(p.values()) - {g} and outro in restam
    assert R.diferencas(x.foto(), antes) != []
