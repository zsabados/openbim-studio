# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C3 parte e (reespecificação depois da 2a reprovação; lote Opus REV4b, S06-C3 alto 1, médio 2, baixo 3).
API: docstring de c3a. Regra fixada para o perfil de VIGA (criar_viga, mudar_viga, trocar tipo), qualquer esquema:
  - A seção do tipo é (XDim, YDim) cru = (largura, altura) no mundo. A Position do perfil do tipo (deslocamento ou giro)
      nunca passa para a peça criada ou trocada para esse tipo.
  - O giro é escolhido pela PEÇA: com (w, h) = (largura, altura) no mundo e (X, Y) = (XDim, YDim) do perfil do tipo
      (só IFC4 com IfcRectangleProfileDef; senão vale o caso 3), comparando em unidade do arquivo (w*k) com a tolerância
      de R13 (0,5 mm):
      1. (w, h) bate (X, Y): sem giro. Tipo com Position identidade e medidas iguais a 1e-6 m: reusa o perfil do tipo
         (como hoje); senão perfil próprio, Location (0,0), sem RefDirection, XDim = w, YDim = h.
      2. senão, (w, h) bate (Y, X): perfil próprio, Location (0,0), RefDirection (0,1), XDim = h, YDim = w.
      3. senão: perfil próprio, Location (0,0), sem RefDirection, XDim = w, YDim = h.
    solid.Position segue (0, -h*k/2, 0) (Convenção B). Assim R13 continua batendo e o mundo fica igual ao pedido.
  - Tipo IFC4 com Position do perfil malformada (Location nula etc.: `_ler_perfil_pilar` devolve None): criar_pilar e
      criar_viga recusam com EstruturaInvalida, sem passo e sem mexer no arquivo.
  Pilar: sem mudança (c3d já cobre)."""
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _verts, geop, geov, valido
from test_f2_s06_c3a_oraculo import abrir, caixa, corpo, ida_e_volta, igual, intacto, passo
from test_f2_s06_c3b_oraculo import conv_b, viga
from test_f2_s06_c3d_oraculo import UN, _deslocar, _editavel, _perfil_tipo, _seguidas, _tipo

GIROS = [(0.0, 1.0), (1.0, 1.0)]  # tipo girado 90 e 45 graus (com Location deslocada, como em _deslocar)


def _z(e):
    z = _verts(e)[:, 2]
    return z.min(), z.max()


def _desl_seguidas(m, gid, g0):
    """3 mudar_viga(deslocamento) seguidos: só o pedido muda; topo e fundo andam só o pedido; seção não deita nem trava."""
    E, beam = _es(), m.f.by_guid(gid)
    z0 = _z(beam)

    def z_anda(g):
        d = g.deslocamento - g0.deslocamento
        assert _z(beam) == pytest.approx((z0[0] + d, z0[1] + d), abs=1e-5), "topo e fundo não andaram só o pedido (seção deitou?)"
        conv_b(m, beam, g)
    _seguidas(m, E.mudar_viga, gid, "Editar viga", g0, beam,
              [dict(deslocamento=g0.deslocamento - 0.1), dict(deslocamento=g0.deslocamento + 0.2), dict(deslocamento=g0.deslocamento)],
              E.ler_viga, z_anda)


@pytest.mark.parametrize("giro", GIROS)
@pytest.mark.parametrize("unidade", UN)
def test_criar_com_tipo_girado_depois_mudar(novo, unidade, giro):
    """Alto 1 (sonda v1): nasce com o pedido e mudar não ganha o giro do tipo (90: largura/altura trocadas; 45: torção)."""
    E, m = _es(), abrir(novo, "IFC4", unidade)
    tv = E.criar_tipo_viga(m.s, m.h, "V gir", 0.20, 0.40, "Aço")
    _deslocar(m, tv, giro=giro)
    g = geov(m, "Cobertura", tipo=tv)
    gid = E.criar_viga(m.s, m.h, g)
    beam = m.f.by_guid(gid)
    igual(E.ler_viga(m.f, gid), g)
    caixa(m, beam, g)
    conv_b(m, beam, g)
    _desl_seguidas(m, gid, g)


@pytest.mark.parametrize("giro", GIROS)
@pytest.mark.parametrize("unidade", UN)
def test_trocar_para_tipo_girado(novo, unidade, giro):
    """Alto 1 (sonda v2): trocar para tipo girado: seção = (XDim, YDim) do tipo em pé; topo parado, fundo vai ao novo."""
    E, m = _es(), abrir(novo, "IFC4", unidade)
    gid = viga(m)
    beam, g0 = m.f.by_guid(gid), E.ler_viga(m.f, gid)
    tv = E.criar_tipo_viga(m.s, m.h, "V gir", 0.25, 0.50, "Aço")
    _deslocar(m, tv, giro=giro)
    topo = _z(beam)[1]
    antes, depois, _ = passo(m, E.mudar_viga, gid, "Editar viga", tipo=tv)
    g = g0._replace(tipo=tv, largura=0.25, altura=0.50)
    igual(E.ler_viga(m.f, gid), g)
    caixa(m, beam, g)
    conv_b(m, beam, g)
    assert _z(beam) == pytest.approx((topo - 0.50, topo), abs=1e-5), "trocar o tipo mexeu no topo ou deitou a seção"
    valido(m.f)
    ida_e_volta(m, antes, depois)
    _desl_seguidas(m, gid, g)


def _girar_corpo(m, gid, rd):
    """Importado: corpo da peça trocado por perfil próprio XDim .40, YDim .20 girado (XDim na vertical: no mundo .20 x .40)."""
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar") as tx:
        f = tx.ifc
        ex = corpo(f.by_guid(gid))
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", "V", f.createIfcAxis2Placement2D(
            f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcDirection(rd)), 0.40 * m.k, 0.20 * m.k)
        ex.Position = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, -0.20 * m.k, 0.0)))


@pytest.mark.parametrize("rd", [(0.0, 1.0), (0.0, -1.0)])
@pytest.mark.parametrize("unidade", UN)
def test_importada_perfil_proprio_girado_tipo_identidade(novo, unidade, rd):
    """Médio 2 (sonda v3): tipo identidade .40 x .20; peça girada no mundo .20 x .40; mudar deslocamento mantém a seção."""
    E, m = _es(), abrir(novo, "IFC4", unidade)
    tv = E.criar_tipo_viga(m.s, m.h, "V", 0.40, 0.20, "Aço")
    gid = E.criar_viga(m.s, m.h, geov(m, "Cobertura", largura=0.40, altura=0.20, tipo=tv))
    _girar_corpo(m, gid, rd)
    _editavel(E, m, gid, viga_=True)
    g0 = E.ler_viga(m.f, gid)
    assert (g0.largura, g0.altura) == pytest.approx((0.20, 0.40), abs=1e-6), f"montagem: leitura da peça girada {g0}"
    _desl_seguidas(m, gid, g0)


@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("unidade", UN)
def test_criar_com_tipo_location_nula_recusa(novo, unidade, cls):
    """Baixo 3 (sonda c1): Position do perfil do tipo com Location nula: EstruturaInvalida, sem passo, arquivo igual."""
    E, m = _es(), abrir(novo, "IFC4", unidade)
    tp = (E.criar_tipo_pilar(m.s, m.h, "P", "retangular", "Aço", largura=0.25, profundidade=0.40) if cls == "pilar"
          else E.criar_tipo_viga(m.s, m.h, "V", 0.20, 0.40, "Aço"))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar") as tx:
        pos = tx.ifc.createIfcAxis2Placement2D(tx.ifc.createIfcCartesianPoint((0.0, 0.0)))
        _perfil_tipo(tx.ifc, tx.ifc.by_guid(tp)).Position = pos
        pos.Location = None
    g = geop(m, "Cobertura", tipo=tp) if cls == "pilar" else geov(m, "Cobertura", tipo=tp)
    antes, n = m.foto(), len(m.h._lh)
    with pytest.raises(E.EstruturaInvalida):
        (E.criar_pilar if cls == "pilar" else E.criar_viga)(m.s, m.h, g)
    intacto(m, antes, n)


@pytest.mark.parametrize("identidade", ["sem", "explicita"])
@pytest.mark.parametrize("unidade", UN)
def test_guarda_viga_tipo_identidade_usa_perfil_do_tipo(novo, unidade, identidade):
    """Guarda: tipo com Position identidade e mesmas medidas: mudar e criar seguem no próprio perfil do tipo (como hoje)."""
    E, m = _es(), abrir(novo, "IFC4", unidade)
    gid = viga(m)
    beam = m.f.by_guid(gid)
    tg = _tipo(m, beam)
    _deslocar(m, tg, identidade=identidade)
    _desl_seguidas(m, gid, E.ler_viga(m.f, gid))
    pt = _perfil_tipo(m.f, m.f.by_guid(tg))
    assert corpo(beam).SweptArea == pt, "Position identidade: a viga segue no perfil do tipo"
    g = geov(m, "Cobertura", p1=(5., 5.), p2=(8., 5.), tipo=tg)
    nv = E.criar_viga(m.s, m.h, g)
    assert corpo(m.f.by_guid(nv)).SweptArea == pt
    igual(E.ler_viga(m.f, nv), g)


@pytest.mark.parametrize("unidade", UN)
def test_guarda_viga_com_perfil_girado_do_tipo(novo, unidade):
    """Guarda (c3d): peça que usa o próprio perfil girado 90 do tipo (lida em pé, seção trocada) continua igual ao mudar."""
    E, m = _es(), abrir(novo, "IFC4", unidade)
    gid = viga(m)
    _deslocar(m, _tipo(m, m.f.by_guid(gid)), giro=(0.0, 1.0))
    g0 = E.ler_viga(m.f, gid)
    assert numpy.allclose((g0.largura, g0.altura), (0.40, 0.20), atol=1e-6), f"montagem: {g0}"
    _desl_seguidas(m, gid, g0)
