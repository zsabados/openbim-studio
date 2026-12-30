# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP: teto de 500 pecas da planta parcial (ADR-004 regra 9, emenda 1, estendida pelo PO em 30/12/2026).

Ate 500 pecas a triangular, a janela pode calcular a forma delas para montar a copia minima. Acima disso nao chama
`ifcopenshell.geom`: a copia leva o pavimento e o processo auxiliar faz a conta. O desenho e o mesmo nos dois lados.
Conta toda peca que a conta triangularia: a mexida, a ausente do cache de pegadas e a que mudou de id."""
import ifcopenshell.geom
import ifcopenshell.guid
import pytest

import s06_t07_aux as S7
from openbim_app.desenho import reduzido
from openbim_app.desenho.planta import gerar_planta
from openbim_app.planta2d import completo
from openbim_app.vistas_ifc import criar_vista

TELA = {"pesados": "silhueta", "componentes": True, "motor_visivel": True, "sem_projecao": True, "por_peca": True}
TETO, BAIXAS = 500, 505


@pytest.fixture(scope="module")
def cena():
    """505 muretas com vao (o vao obriga a passar pelo ifcopenshell.geom; baixas, nao vao ao motor lento) e 3 paredes altas."""
    f, (pav, _) = S7.estrutura("IFC4")
    baixas = []
    for k in range(BAIXAS):
        x, y = (k % 30) * 3.0, (k // 30) * 3.0
        w = S7.caixa(f, "IfcWall", f"Mureta {k}", x, y, 0.0, 2.0, 0.2, 0.7)
        vao = S7.caixa(f, "IfcOpeningElement", f"Vao {k}", x + 0.5, y - 0.1, 0.2, 0.6, 0.4, 0.3)
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=w, RelatedOpeningElement=vao)
        baixas.append(w)
    altas = [S7.caixa(f, "IfcWall", f"Alta {k}", -20.0, k * 5.0, 0.0, 3.0, 0.2, 2.8) for k in range(3)]
    S7.conter(f, pav, *baixas, *altas)
    gid = criar_vista(f, "P", "PLANTA", origem=(0.0, 0.0, 1.2))
    S7.conter(f, pav, f.by_guid(gid))
    inteiro = gerar_planta(f, gid, **TELA)
    assert {w.GlobalId for w in (*baixas, *altas)} <= set(inteiro.pegadas), "pre-condicao: cache de pegadas cheio"
    return f, gid, [w.GlobalId for w in baixas], [w.GlobalId for w in altas], inteiro


@pytest.fixture
def espiao(monkeypatch):
    """Pecas triangularizadas neste processo (o da janela; o auxiliar e outro processo) e pecas que foram na copia."""
    na_janela, copias = [], []
    iterador, forma, texto = ifcopenshell.geom.iterator, ifcopenshell.geom.create_shape, reduzido.texto_reduzido

    def iterator(*a, **k):
        na_janela.append(len(k.get("include") or ()))
        return iterador(*a, **k)

    def create_shape(*a, **k):
        na_janela.append(1)
        return forma(*a, **k)

    def texto_reduzido(ifc, ids, *a, **k):
        ids = list(ids)
        copias.append({ifc.by_id(i).GlobalId for i in ids})
        return texto(ifc, ids, *a, **k)
    monkeypatch.setattr(ifcopenshell.geom, "iterator", iterator)
    monkeypatch.setattr(ifcopenshell.geom, "create_shape", create_shape)
    monkeypatch.setattr(reduzido, "texto_reduzido", texto_reduzido)
    return na_janela, copias


def _linhas(svg):
    return {g: (x.classe, [p.tolist() for p in x.corte or ()], [p.tolist() for p in x.vista or ()])
            for g, x in completo.ler(svg).grupos.items()}


def _parcial(cena, mexidas, pegadas):
    f, gid, _b, _a, inteiro = cena
    return gerar_planta(f, gid, so_guids=mexidas, pegadas_cache=pegadas, motor_pecas_anterior=inteiro.motor_pecas, **TELA)


def _conferir_desenho(cena, p, alta):
    """Continua parcial e a parede alta mexida sai igual a do desenho inteiro."""
    assert p.so_guids is not None and alta in p.so_guids and not p.incompleta
    assert _linhas(p.svg)[alta] == _linhas(cena[4].svg)[alta]


def _acima_do_teto(cena, espiao, mexidas, pegadas):
    na_janela, copias = espiao
    _f, _gid, baixas, altas, _i = cena
    p = _parcial(cena, mexidas, pegadas)
    assert na_janela == [], f"acima de {TETO} a janela nao calcula geometria; calculou {na_janela}"
    assert len(copias) == 1 and copias[0] >= {*baixas, *altas}, "a copia leva o pavimento todo"
    _conferir_desenho(cena, p, altas[0])


def test_1_mais_de_500_mexidas_nao_calcula_na_janela(cena, espiao):
    _f, _gid, baixas, altas, inteiro = cena
    _acima_do_teto(cena, espiao, [altas[0], *baixas[:TETO]], dict(inteiro.pegadas))


@pytest.mark.parametrize("motivo", ["ausentes do cache", "id mudou"])
def test_2_uma_mexida_e_mais_500_a_triangular_nao_calcula_na_janela(cena, espiao, motivo):
    _f, _gid, baixas, altas, inteiro = cena
    pegadas = dict(inteiro.pegadas)
    for n, g in enumerate(baixas[:TETO]):  # com a mexida, 501
        if motivo == "id mudou":
            pegadas[g] = [*pegadas[g][:4], 9_000_000 + n]
        else:
            del pegadas[g]
    _acima_do_teto(cena, espiao, [altas[0]], pegadas)


def test_3_guarda_ate_500_segue_com_a_copia_minima(cena, espiao):
    """O teto nao pode desligar o ganho: com exatas 500 a copia continua sem as pecas que ninguem mexeu."""
    na_janela, copias = espiao
    _f, _gid, baixas, altas, inteiro = cena
    p = _parcial(cena, [altas[0], *baixas[:TETO - 1]], dict(inteiro.pegadas))
    assert sum(na_janela) <= TETO and len(copias) == 1
    assert altas[0] in copias[0] and not copias[0] & {altas[1], altas[2], *baixas[TETO:]}
    _conferir_desenho(cena, p, altas[0])
