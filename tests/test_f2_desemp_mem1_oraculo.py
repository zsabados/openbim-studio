# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-DESEMP-MEM1 (Opus; só o Opus edita): pavimento que só ganhou ou perdeu vista não refaz as peças no 3D.
Antes da correção, `afetados` marca todas as peças do pavimento quando a planta nasce (relação nova cita o pavimento) e,
acima de TETO_PECAS, o 3D inteiro recarrega. Edição do próprio pavimento (nome, cota, posição) continua refazendo.
O pavimento segue em Resumo.alterados; Resumo montado à mão, sem a origem da mudança, refaz (test_f2_s04_c6a_oraculo)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c6a_oraculo import ESQ, caixa, cena, com_malha

from openbim_app import niveis as N, vistas_ifc as V
from openbim_app.viewport import atualizacao_3d as A

esquemas = pytest.mark.parametrize("esq,un", ESQ, ids=["ifc4_mm", "ifc2x3_m"])


def passo(m, fazer):
    with m.s.escrever() as esc, m.h.transacao(esc) as t:
        fazer(esc.arquivo)
    return t.resumo


def ida_e_volta(m, resumo):  # (nome, Afetados, Resumo) do passo, do desfazer e do refazer, cada um no estado em que o 3D o recebe
    yield "fazer", A.afetados(m.f, resumo), resumo
    for nome in ("desfazer", "refazer"):
        with m.s.escrever() as esc:
            r = getattr(m.h, nome)(esc)
        yield nome, A.afetados(m.f, r), r


def planta(m, tipo="PLANTA"):
    return lambda f: V.criar_planta_do_pavimento(f, f.by_guid(m.t), "Vista nova", tipo=tipo)


def confere_nada(m, resumo):
    for nome, af, r in ida_e_volta(m, resumo):
        assert m.t in r.alterados, nome  # o Resumo não perde o pavimento
        assert af.refazer == frozenset(), (nome, sorted(m.f.by_guid(g).Name or g for g in af.refazer))
        assert not af.remover & com_malha(m.f), nome


def confere_refaz(m, resumo, pecas):
    for nome, af, _r in ida_e_volta(m, resumo):
        assert af.refazer == pecas and pecas <= af.remover, nome


@esquemas
@pytest.mark.parametrize("tipo", ["PLANTA", "FORRO"])
def test_criar_vista_nao_refaz(novo, esq, un, tipo):  # noqa: F811
    m = cena(novo, esq, un)
    confere_nada(m, passo(m, planta(m, tipo)))


@esquemas
def test_apagar_vista_nao_refaz(novo, esq, un):  # noqa: F811
    m = cena(novo, esq, un)
    gids = []
    passo(m, lambda f: gids.append(planta(m)(f)))
    confere_nada(m, passo(m, lambda f: V.apagar_vista(f, gids[0])))


def test_criar_vista_em_pavimento_grande_fica_abaixo_do_teto(novo):  # noqa: F811
    import ifcopenshell.guid
    m = cena(novo, "IFC4", "MILLIMETRE")

    def encher(f):
        n = f.by_guid(m.t)
        rep = caixa(f, 1000, "IfcBuildingElementProxy", n.ObjectPlacement, (0, 0, 0), 1, 1, 1).Representation
        for _ in range(A.TETO_PECAS):
            f.create_entity("IfcBuildingElementProxy", GlobalId=ifcopenshell.guid.new(), Representation=rep,
                            ObjectPlacement=f.createIfcLocalPlacement(n.ObjectPlacement, None))
    passo(m, encher)
    for nome, af, _r in ida_e_volta(m, passo(m, planta(m))):
        assert not A.passa_do_teto(af), (nome, len(af.refazer))


@esquemas
def test_nome_do_pavimento_continua_refazendo(novo, esq, un):  # noqa: F811
    m = cena(novo, esq, un)
    confere_refaz(m, N.aplicar(m.s, m.h, [N.Renomear(m.t, "Outro")]), {m.a, m.a2, m.porta})


@esquemas
def test_cota_do_pavimento_continua_refazendo(novo, esq, un):  # noqa: F811
    m = cena(novo, esq, un)
    confere_refaz(m, N.aplicar(m.s, m.h, [N.MudarCota(m.c, 3.5 * m.k, False)]), {m.b})


@esquemas
@pytest.mark.parametrize("mudar", ["Name", "Elevation", "posicao"])
def test_vista_e_pavimento_no_mesmo_passo_refaz(novo, esq, un, mudar):  # noqa: F811
    m = cena(novo, esq, un)

    def fazer(f):
        planta(m)(f)
        n = f.by_guid(m.t)
        if mudar == "Name":
            n.Name = "Outro"
        elif mudar == "Elevation":
            n.Elevation = 0.5 * m.k
        else:
            n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(
                f.createIfcCartesianPoint((0.0, 0.0, 0.5 * m.k)))
    confere_refaz(m, passo(m, fazer), {m.a, m.a2, m.porta})


@esquemas
def test_vista_e_peca_no_mesmo_passo_refaz_so_a_peca(novo, esq, un):  # noqa: F811
    m = cena(novo, esq, un)

    def fazer(f):
        planta(m)(f)
        q = f.by_guid(m.a).ObjectPlacement.RelativePlacement.Location
        q.Coordinates = (q.Coordinates[0] + m.k, *q.Coordinates[1:])
    confere_refaz(m, passo(m, fazer), {m.a, m.porta})
