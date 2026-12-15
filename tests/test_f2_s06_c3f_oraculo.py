# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C3 parte f (lote Opus REV5, S06-C3 médio 1 e baixo 2). API: docstring de c3a.
Médio 1 (spec §5: valores pedidos iguais aos atuais -> None): pedir o MESMO tipo que a peça já tem (tipo = `ler_*().tipo`)
  não é mudança, nem quando a peça está girada em relação ao perfil do tipo, nem quando difere do tipo dentro da tolerância
  de R13. Devolve None, sem passo, arquivo igual (a seção não deita, o fundo da viga não anda, a planta do pilar não gira).
  Casos: viga c3d (usa o perfil girado do tipo, IFC4), viga v3 (importada com perfil próprio girado, IFC4 e IFC2X3), viga
  0,3 mm fora do tipo, pilar com perfil próprio girado em IFC2X3 (em IFC4 essa montagem já é travada por R13: fora).
  Mesmo tipo junto com outro campo (viga): só o outro campo muda (a seção lida fica). Guarda: trocar para tipo DIFERENTE continua
  gravando 1 passo com a seção do tipo novo; voltar ao tipo de antes também grava.
Baixo 2: mudar_viga/mudar_pilar(tipo=T) com T IFC4 de Position do perfil malformada (Location nula): EstruturaInvalida, sem
  passo, arquivo igual (como criar_* em c3e); a peça continua "editavel" e aceita a edição seguinte."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, geop, geov, valido
from test_f2_s06_c3a_oraculo import abrir, caixa, corpo, ida_e_volta, igual, intacto, passo, pilar, sem_passo
from test_f2_s06_c3b_oraculo import viga
from test_f2_s06_c3d_oraculo import UN, _deslocar, _perfil_tipo, _tipo
from test_f2_s06_c3e_oraculo import _girar_corpo, _z

# (modo, esquema): c3d só existe em IFC4 (IFC2X3 não tem perfil no tipo)
MODOS = [("c3d", "IFC4"), ("v3", "IFC4"), ("v3", "IFC2X3"), ("tol", "IFC4"), ("tol", "IFC2X3")]


def _montar_viga(E, m, modo):
    if modo == "c3d":
        gid = viga(m)
        _deslocar(m, _tipo(m, m.f.by_guid(gid)), giro=(0.0, 1.0))
        return gid
    tv = E.criar_tipo_viga(m.s, m.h, "V", 0.40, 0.20, "Aço")
    gid = E.criar_viga(m.s, m.h, geov(m, "Cobertura", largura=0.40, altura=0.20, tipo=tv))
    if modo == "v3":
        _girar_corpo(m, gid, (0.0, 1.0))
        return gid
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar") as tx:  # 0,3 mm mais larga que o tipo (dentro de R13)
        f = tx.ifc
        corpo(f.by_guid(gid)).SweptArea = f.createIfcRectangleProfileDef("AREA", "V", f.createIfcAxis2Placement2D(
            f.createIfcCartesianPoint((0.0, 0.0))), 0.4003 * m.k, 0.2 * m.k)
    return gid


def _ler_montagem(E, m, gid, modo):
    assert E.reconhecer_editavel_viga(m.f, gid) == ("editavel", None), f"montagem {modo}"
    g0 = E.ler_viga(m.f, gid)
    esperado = {"c3d": None, "v3": (0.20, 0.40), "tol": (0.4003, 0.20)}[modo]
    if esperado:
        assert (g0.largura, g0.altura) == pytest.approx(esperado, abs=1e-6), f"montagem {modo}: {g0}"
    return g0


@pytest.mark.parametrize("modo,esquema", MODOS)
@pytest.mark.parametrize("unidade", UN)
def test_viga_mesmo_tipo_sem_passo(novo, modo, esquema, unidade):
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = _montar_viga(E, m, modo)
    g0 = _ler_montagem(E, m, gid, modo)
    z0 = _z(m.f.by_guid(gid))
    sem_passo(m, E.mudar_viga, gid, tipo=g0.tipo)
    sem_passo(m, E.mudar_viga, gid, tipo=g0.tipo, deslocamento=g0.deslocamento, nivel=g0.nivel)
    igual(E.ler_viga(m.f, gid), g0)
    assert _z(m.f.by_guid(gid)) == pytest.approx(z0, abs=1e-6), "fundo ou topo andou"


@pytest.mark.parametrize("modo,esquema", MODOS)
@pytest.mark.parametrize("unidade", UN)
def test_viga_mesmo_tipo_com_outro_campo(novo, modo, esquema, unidade):
    """Mesmo tipo + deslocamento: 1 passo, só o deslocamento muda; topo e fundo andam só o pedido."""
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = _montar_viga(E, m, modo)
    g0 = _ler_montagem(E, m, gid, modo)
    beam, z0 = m.f.by_guid(gid), _z(m.f.by_guid(gid))
    antes, depois, _ = passo(m, E.mudar_viga, gid, "Editar viga", tipo=g0.tipo, deslocamento=g0.deslocamento - 0.1)
    g1 = g0._replace(deslocamento=g0.deslocamento - 0.1)
    igual(E.ler_viga(m.f, gid), g1)
    caixa(m, beam, g1)
    assert _z(beam) == pytest.approx((z0[0] - 0.1, z0[1] - 0.1), abs=1e-5), "seção deitou"
    ida_e_volta(m, antes, depois)
    valido(m.f)


@pytest.mark.parametrize("modo,esquema", MODOS)
@pytest.mark.parametrize("unidade", UN)
def test_guarda_trocar_para_tipo_diferente_grava(novo, modo, esquema, unidade):
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = _montar_viga(E, m, modo)
    g0 = _ler_montagem(E, m, gid, modo)
    beam = m.f.by_guid(gid)
    tv2 = E.criar_tipo_viga(m.s, m.h, "V2", 0.25, 0.50, "Aço")
    antes, depois, _ = passo(m, E.mudar_viga, gid, "Editar viga", tipo=tv2)
    g2 = g0._replace(tipo=tv2, largura=0.25, altura=0.50)
    igual(E.ler_viga(m.f, gid), g2)
    caixa(m, beam, g2)
    ida_e_volta(m, antes, depois)
    passo(m, E.mudar_viga, gid, "Editar viga", tipo=g0.tipo)  # voltar ao tipo antigo é troca de verdade
    assert E.ler_viga(m.f, gid).tipo == g0.tipo
    sem_passo(m, E.mudar_viga, gid, tipo=g0.tipo)
    valido(m.f)


def _pilar_girado(E, m):
    tp = E.criar_tipo_pilar(m.s, m.h, "P", "retangular", "Aço", largura=0.25, profundidade=0.40)
    gid = E.criar_pilar(m.s, m.h, geop(m, "Cobertura", tipo=tp, largura=0.25, profundidade=0.40))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar") as tx:  # importado: perfil próprio .40 x .25 girado 90
        f = tx.ifc
        corpo(f.by_guid(gid)).SweptArea = f.createIfcRectangleProfileDef("AREA", "P", f.createIfcAxis2Placement2D(
            f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcDirection((0.0, 1.0))), 0.40 * m.k, 0.25 * m.k)
    assert E.reconhecer_editavel_pilar(m.f, gid) == ("editavel", None), "montagem pilar girado"
    return gid


@pytest.mark.parametrize("unidade", UN)
def test_pilar_girado_mesmo_tipo_sem_passo_ifc2x3(novo, unidade):
    E, m = _es(), abrir(novo, "IFC2X3", unidade)
    gid = _pilar_girado(E, m)
    g0 = E.ler_pilar(m.f, gid)
    sem_passo(m, E.mudar_pilar, gid, tipo=g0.tipo)
    igual(E.ler_pilar(m.f, gid), g0)  # planta não gira
    # fora daqui: mesmo tipo + altura nesta peça (mudar_pilar(altura=) sozinho já gira a planta; achado à parte)
    tp2 = E.criar_tipo_pilar(m.s, m.h, "P2", "retangular", "Aço", largura=0.30, profundidade=0.30)
    passo(m, E.mudar_pilar, gid, "Editar pilar", tipo=tp2)  # guarda: tipo diferente grava
    valido(m.f)


@pytest.mark.parametrize("cls", ["viga", "pilar"])
@pytest.mark.parametrize("unidade", UN)
def test_mudar_para_tipo_location_nula_recusa(novo, unidade, cls):
    E, m = _es(), abrir(novo, "IFC4", unidade)
    if cls == "viga":
        gid, tp = viga(m), E.criar_tipo_viga(m.s, m.h, "V mal", 0.25, 0.50, "Aço")
        fn, rec, rot, kw = E.mudar_viga, E.reconhecer_editavel_viga, "Editar viga", dict(deslocamento=-0.3)
    else:
        gid = pilar(m)
        tp = E.criar_tipo_pilar(m.s, m.h, "P mal", "retangular", "Aço", largura=0.30, profundidade=0.45)
        fn, rec, rot, kw = E.mudar_pilar, E.reconhecer_editavel_pilar, "Editar pilar", dict(altura=2.1)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar") as tx:
        pos = tx.ifc.createIfcAxis2Placement2D(tx.ifc.createIfcCartesianPoint((0.0, 0.0)))
        _perfil_tipo(tx.ifc, tx.ifc.by_guid(tp)).Position = pos
        pos.Location = None
    antes, n = m.foto(), len(m.h._lh)
    with pytest.raises(E.EstruturaInvalida):
        fn(m.s, m.h, gid, tipo=tp)
    intacto(m, antes, n)
    with pytest.raises(E.EstruturaInvalida):  # junto com outro campo: recusa tudo
        fn(m.s, m.h, gid, tipo=tp, **kw)
    intacto(m, antes, n)
    assert rec(m.f, gid) == ("editavel", None)
    passo(m, fn, gid, rot, **kw)  # continua editável
