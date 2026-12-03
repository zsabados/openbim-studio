# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S03-N1: arvore do modelo (`openbim_app.arvore_modelo`).

Oraculo: modelos sinteticos pequenos montados com `ifcopenshell` (criacao direta de entidades e relacoes; a API exige usuario no IFC2X3) (IFC2X3 e IFC4) e a arvore esperada escrita a mao,
campo a campo (tipo, nome, classe, contagem, ordem). Invariantes gerais (contagem = elementos abaixo; GlobalId dos nos)
sao conferidos por um percorredor independente, escrito aqui.

Pontos de leitura do cartao fixados por este teste (o implementador deve seguir):
- IfcSpace ligado ao pavimento por IfcRelAggregates (sem conteiner) fica no pavimento; IfcSpace solto vai a `sem_pavimento`.
- Modelo sem IfcProject: raiz projeto vazia (contagem 0, sem filhos), mesmo que existam produtos.
- `filtrar_classes(raiz, None)` devolve arvore igual a recebida (nenhum ramo vazio some).
- A posicao do no `sem_pavimento` entre os filhos da raiz nao e fixada (o teste procura por tipo).
- Casos com `OBIM_IFC_REF`: parte agregada a elemento (regra 5) nao entra na soma esperada.

Mutantes que este teste deve matar:
 1. nao ordenar pavimentos por elevacao (ou por nome no empate; sem elevacao nao vai por ultimo);
 2. listar IfcOpeningElement (contido ou solto);
 3. contar/listar parte agregada (IfcBuildingElementPart sob elemento, com ou sem conteiner);
 4. ignorar IfcSpace (ou IfcAnnotation) como elemento;
 5. elemento em IfcSpace nao subir ate o pavimento (vai a sem_pavimento ou se perde);
 6. filtro que nao recalcula contagem (pavimento, edificio, terreno, raiz);
 7. filtro que deixa ramo vazio, ou que remove a raiz;
 8. filtro que muda a arvore original;
 9. GlobalId repetido contado 2x (arvore ou guids_do_no);
10. ordem de categorias/elementos fora do pedido (nome vazio nao vira nome da classe, sem desempate por GlobalId);
11. Site ou Building ausente gerando no vazio inventado;
12. construir_arvore alterando o modelo (hash do arquivo muda);
13. importar PySide6/obimcore; arvore quadratica (5 mil elementos em mais de 1 s).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from n1_apoio import *  # noqa: F403,E402
from n1_apoio import _m  # noqa: E402


# ---------------------------------------------------------------- testes
@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_hierarquia_completa_ordem_e_contagens(esquema):
    raiz = _m().construir_arvore(modelo_completo(esquema))
    assert (raiz.tipo, raiz.nome, raiz.classe, raiz.contagem) == ("projeto", "Casa Teste", None, 13)
    terrenos, sem = divide(raiz)
    assert terrenos == ESPERADO_TERRENOS
    assert sem == [ESPERADO_SEM_PAV]
    confere_contagens(raiz)


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_guids_dos_nos_e_sem_guid_em_categoria(esquema):
    f = modelo_completo(esquema)
    raiz = _m().construir_arvore(f)
    for n in percorre(raiz):
        if n.tipo in ("categoria", "sem_pavimento"):
            assert n.guid is None
        else:
            e = f.by_guid(n.guid)
            if n.tipo == "elemento":
                assert e.is_a(n.classe) and (e.Name or e.is_a()) == n.nome
            else:
                assert e.is_a({"projeto": "IfcProject", "terreno": "IfcSite", "edificio": "IfcBuilding",
                               "pavimento": "IfcBuildingStorey"}[n.tipo]) and e.Name == n.nome
        assert (n.classe is not None) == (n.tipo in ("categoria", "elemento"))
    guids = [n.guid for n in elementos(raiz)]
    assert len(guids) == len(set(guids)) == 13


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_abertura_parte_e_conteineres_fora(esquema):
    nomes = {n.nome for n in elementos(_m().construir_arvore(modelo_completo(esquema)))}
    assert not nomes & {"Vao", "Vao solto", "Parte sem conteiner", "Parte com conteiner"}
    assert {"Sala", "Sala solta", "Cota"} <= nomes  # IfcSpace e IfcAnnotation contam


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_elemento_em_space_sobe_ao_pavimento(esquema):
    raiz = _m().construir_arvore(modelo_completo(esquema))
    terreo = [n for n in percorre(raiz) if n.tipo == "pavimento" and n.nome == "Terreo"][0]
    assert "Parede na sala" in [e.nome for e in elementos(terreo)]
    sem = [n for n in raiz.filhos if n.tipo == "sem_pavimento"][0]
    assert "Parede na sala" not in [e.nome for e in elementos(sem)]


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_ordem_empates_e_nome_vazio(esquema):
    f, proj = novo(esquema)
    s, b = ent(f, "IfcSite", "S"), ent(f, "IfcBuilding", "B")
    agrega(f, proj, s), agrega(f, s, b)
    p = pav(f, b, "P", 0.0)
    g = lambda n: ifcopenshell.guid.compress("%032x" % n)  # noqa: E731
    gs = [g(7), g(3), g(11)]
    for gid in gs:
        contem(f, p, ent(f, "IfcWall", "Igual", gid))
    contem(f, p, ent(f, "IfcWall", None, g(5)))
    contem(f, p, ent(f, "IfcBeam", "Viga"))
    cats = [x for x in percorre(_m().construir_arvore(f)) if x.tipo == "categoria"]
    assert [c.nome for c in cats] == ["IfcBeam", "IfcWall"]
    assert [e.nome for e in cats[1].filhos] == ["IfcWall", "Igual", "Igual", "Igual"]
    assert [e.guid for e in cats[1].filhos[1:]] == sorted(gs)
