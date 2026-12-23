# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10-H: renomear o tipo leva as peças que ainda têm o nome do tipo (revisao-opus-b)."""
import pytest

from openbim_app import esquadrias as ES, estrutura as ET, paredes as PA, pisos as PI, rodapes as RO, tipos_projeto as TP
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, _abrir, _w
from test_f2_s10_props_oraculo import ESQ, esquadria, geo, mudar, pilar, piso, um_passo


def _vao(x, p):
    return x.f.by_guid(p).FillsVoids[0].RelatingOpeningElement.Name


@ESQ
def test_renomear_na_lista_todas_as_classes(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    pecas = [a, esquadria(x, a, 2.0), pilar(x), piso(x)]
    pecas = [getattr(p, "guid", p) for p in pecas]
    for i, g in enumerate(pecas):
        e = x.f.by_guid(g)
        tp = next(r.RelatingType for r in x.f.by_type("IfcRelDefinesByType") if e in r.RelatedObjects)
        assert e.Name == tp.Name
        antes = x.foto()
        TP.renomear(x.s, x.h, tp.GlobalId, f"Novo {i}")
        assert x.f.by_guid(g).Name == f"Novo {i}"
        um_passo(x, antes)
    assert _vao(x, pecas[1]) == "Vão Novo 1"


def test_nome_dado_fica_e_editores_de_tipo_tambem_levam(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, ((0, 5), (4, 5)))
    mudar(x, b, nome="Muro")
    t = geo(x, a).tipo
    PA.editar_tipo_camadas(x.s, x.h, t, nome="Externa")
    assert [x.f.by_guid(g).Name for g in (a, b)] == ["Externa", "Muro"]
    PA.editar_tipo(x.s, x.h, t, "Interna", 0.15, "Alvenaria")
    assert [x.f.by_guid(g).Name for g in (a, b)] == ["Interna", "Muro"]
    c = pilar(x)
    ET.editar_tipo_pilar(x.s, x.h, ET.ler_pilar(x.f, c).tipo, nome="P1")
    assert x.f.by_guid(c).Name == "P1"


def test_rodape_e_piso_guardam_o_nome_dado(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    RO.criar(x.s, x.h, [RO.face_da_parede(x.f, a, (2.0, 1.0))], fabrica=RO.TIPOS_FABRICA[1])
    [r] = x.f.by_type("IfcCovering")
    r = r.GlobalId
    mudar(x, r, nome="Rodapé da sala")
    [tr] = [t for t in TP.listar(x.f) if t.classe == "rodape"]
    RO.editar_tipo(x.s, x.h, tr.guid, nome="Reto alto")
    assert x.f.by_guid(r).Name == "Rodapé da sala"
    mudar(x, r, nome="Reto alto")
    RO.editar_tipo(x.s, x.h, tr.guid, nome="Reto baixo")
    assert x.f.by_guid(r).Name == "Reto baixo"
    c = piso(x)
    t0 = next(t.RelatingType for t in x.f.by_type("IfcRelDefinesByType") if x.f.by_guid(c) in t.RelatedObjects)
    d = PI.criar(x.s, x.h, PI.GeoPiso(PI.ler(x.f, c).nivel, (PI.Regiao(((30.0, 0.0), (34.0, 0.0), (34.0, 3.0), (30.0, 3.0)), ()),),
                                      0.0, t0.GlobalId, False))
    mudar(x, d, nome="Deck")
    t = next(r.RelatingType for r in x.f.by_type("IfcRelDefinesByType") if x.f.by_guid(c) in r.RelatedObjects)
    PI.editar_tipo(x.s, x.h, t.GlobalId, nome="Porcelanato")
    assert [x.f.by_guid(g).Name for g in (c, d)] == ["Porcelanato", "Deck"]
