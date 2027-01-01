# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-AJ-MOV: peca de outro pavimento que chega depois do pedido do completo, e peca agregada (lance de escada)."""
from types import SimpleNamespace

import ifcopenshell.api
import pytest

import s06_t07_aux as S7
import test_f2_aj_mov_oraculo as O
import test_f2_s13_v09_oraculo as V9
from openbim_app import paredes as PA
from openbim_app.planta2d.ligacao import LigacaoPlanta
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_aj_mov_oraculo import _ligado, casa  # noqa: F401
from test_f2_v2d_c7_oraculo import _pastas_isoladas, erros, janela7  # noqa: F401


def test_atrasada_com_pedido_em_voo_pede_inteiro_de_novo(casa):  # noqa: F811
    t = casa
    if t.modo != "completo":
        pytest.skip("um modo basta")
    t.montar_cena("Térreo", ["movel"])
    lig = t.lig
    lig._base = None
    lig._cache_completo().clear()
    lig.pedir_completo()
    assert lig._chave is not None
    lig._pedir_atrasadas(SimpleNamespace(preparado={"atrasada": {"outro": True, "nivel": "x"}}, refs=()))
    assert lig._chave is None and lig._base is None and lig._timer.isActive() and "atrasada" in lig._devendo
    V9.assentar(t)


def test_lance_de_escada_de_outro_pavimento(casa):  # noqa: F811
    t = casa
    if t.modo != "completo":
        pytest.skip("o agrupamento so importa ao motor do completo")

    def fn(f):
        k, saida = PA._k(f), {}
        for nome, nivel, y in (("lance", "Térreo", 0.0), ("lance@", "Cobertura", O.DY)):
            voo = S7.caixa(f, "IfcStairFlight", nome, 30.0 * k, y * k, 0.0, 1.0 * k, 2.0 * k, 0.8 * k)
            escada = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcStair", name="E" + nome)
            ifcopenshell.api.run("aggregate.assign_object", f, relating_object=escada, products=[voo])
            S7.conter(f, f.by_guid(t.niveis[nivel]), escada)
            saida[nome] = voo.GlobalId
        return saida
    t.montar_cena("Térreo", ["movel"])
    t.g.update(V9.bruto(t, fn))
    V9.assentar(t)
    assert {"lance", "lance@"} <= set(V9.visto(t))
    O.igual_a_gemea(t, "lance")


@pytest.mark.parametrize("cls", ["IfcBuildingElementProxy", "IfcFurniture", "IfcSlab"])
def test_filho_fora_da_faixa_nao_entra_por_causa_do_pai_visivel(casa, cls):  # noqa: F811
    """Revisao Opus, item 1: guarda-corpo do Terreo na faixa da Cobertura, com um filho agregado abaixo do piso e outro acima do corte."""
    t = casa
    if t.modo == "leve":
        pytest.skip("o defeito e da selecao do completo e do motor rapido")
    O.criar(t, "Cobertura", ["parede", "movel"])
    z0 = O.cota(t, "Cobertura")

    def fn(f):
        k = PA._k(f)
        pai = S7.caixa(f, "IfcRailing", "pai", 30 * k, 0.0, z0 * k, k, k, 0.9 * k)
        filhos = {n: S7.caixa(f, cls, n, x * k, 0.0, (z0 + z) * k, k, k, 0.5 * k)
                  for n, x, z in (("baixo", 32, -2), ("alto", 34, 5))}
        ifcopenshell.api.run("aggregate.assign_object", f, relating_object=pai, products=list(filhos.values()))
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), pai)
        return {"pai": pai.GlobalId, **{n: e.GlobalId for n, e in filhos.items()}}
    t.g.update(V9.bruto(t, fn))
    assert t.w.aguardar_3d(15.0)
    t.lig = O.abrir(t, "Planta Cobertura")
    V9.assentar(t)
    pintados = {c.guid for c in t.lig.widget.comandos_desenho()}
    assert t.g["pai"] in pintados and not pintados & {t.g["baixo"], t.g["alto"]}


def test_desenho_guardado_sem_a_atrasada_nao_volta(casa, monkeypatch):  # noqa: F811
    """Revisao Opus, item 2: a aba fecha antes de o 3D entregar a peca; reaberta na mesma revisao, ela entra no completo."""
    t = casa
    if t.modo == "leve":
        pytest.skip("sem completo nao ha desenho guardado")
    t.montar_cena("Térreo", ["movel"])
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(t.lig.gid))
    t.w._cache_completo.clear()
    original = LigacaoPlanta._visiveis_3d
    with monkeypatch.context() as m:  # a caixa da peca ainda nao chegou
        m.setattr(LigacaoPlanta, "_visiveis_3d", lambda lig: original(lig) - {t.g["movel@"]})
        t.lig = O.abrir(t)
        V9.assentar(t)
    assert t.w.fechar_aba(t.w.abas.indice_da_vista(t.lig.gid))
    t.lig = O.abrir(t)
    V9.assentar(t)
    assert t.g["movel@"] in t.lig.widget._completo or t.g["movel@"] in t.lig._hibrido
    O.igual_a_gemea(t, "movel")
