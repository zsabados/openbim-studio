# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-AJ-C2D (T3): o desenho 2D do corte fica preso ao prédio. Quem implementa não edita este arquivo.
Fonte: decisão do PO (29/12), que substitui a do V07 sobre o desenho 2D em `mover_corte` e `inverter_corte`.

CONTRATO
`app/openbim_app/vistas_ifc.py`, mesmas assinaturas e recusas do V07. Ponto do desenho na vista: (a, b), em metros; `u` é o eixo da linha NO MUNDO
(`ler_quadro(...).u`, unitário), `d` o vetor de `mover_corte`, `janela` a de `ler_quadro`:
  mover_corte     a' = a - d.u ; b' = b. De lado, o desenho não sai do lugar no mundo (na folha anda junto com as paredes). Para frente ou para
                  trás, (a, b) fica e o desenho vai com o plano do corte. Oblíquo: cada parte do vetor faz a sua.
  esticar_corte   nada muda, nem na vista nem no mundo (como no V07).
  inverter_corte  a' = umin + umax - a ; b' = b. No mundo, nenhum ponto se move; na folha, espelha.
  Mudam os PONTOS da polilinha. `desenho2d.ler_desenhos` (o que a tela desenha) não lê a `ObjectPlacement` do desenho: compensar por ela deixa a
  tela errada. Por isso cada caso confere as duas leituras: na vista e no mundo.
  Ordem dos pontos, fecho da área, tipo, contorno e estilo ficam. O ângulo da hachura é do tipo: não espelha.
  Desenho que passa para fora da janela do corte continua no arquivo.
  Vale para os desenhos DELE (`desenho2d.desenhos_da_vista`). Os de outra vista não se mexem, nem dividindo com os dele a posição, os pontos ou a
  representação (IFC de fora); dois desenhos do mesmo corte que dividem isso andam uma vez só.
  Desenho nosso com geometria ilegível não impede a ação nem a correção dos outros.
  Um passo de desfazer; nada solto no arquivo; nenhum erro novo no validador.
Fora do contrato: anotação sem o pset `OBIM_Drawing2D`; desenho com posição própria diferente da identidade em relação à vista.

Conta à mão: origem da vista = ponta E de `CRIADO` (V07), u = direita de quem olha; mundo = E + a.u, altura = b - 0,5."""
from collections import Counter

import ifcopenshell.util.unit as UU
import pytest
import s06_t04_aux as A
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v02_oraculo import UNIDADES, _abrir, _arquivo, _ida_e_volta, _passo, _reabrir
from test_f2_s13_v07_oraculo import (
    CORTES, CRIADO, ESTICADO, ESTICADO_INVERTIDO, ESTICAR, INVERTER, INVERTIDO, MOVER, MOVIDO, _confere, _criar, _erros, _no_mundo, _partilhar,
    _quase, _soltos)

from openbim_app import desenho2d, vistas_ifc as V

B = (1.0, 1.0, 3.0)  # b dos três pontos; no mundo, z = 0,5 0,5 2,5
PONTOS = [(1.0, 1.0), (3.0, 1.0), (2.0, 3.0)]
MUNDO = {  # E + a.u, a = 1, 3, 2
    "norte": [(3, 5), (5, 5), (4, 5)],
    "sul": [(6, 5), (4, 5), (5, 5)],
    "leste": [(3, 5), (3, 3), (3, 4)],
    "oeste": [(3, 2), (3, 4), (3, 3)],
    "obliquo": [(1.6, 2.8), (2.8, 4.4), (2.2, 3.6)],
}
MOVIDO_A = {  # d = (1,5; -2,25); d.u = 1,5  -1,5  2,25  -2,25  -0,9
    "norte": (-0.5, 1.5, 0.5),
    "sul": (2.5, 4.5, 3.5),
    "leste": (-1.25, 0.75, -0.25),
    "oeste": (3.25, 5.25, 4.25),
    "obliquo": (1.9, 3.9, 2.9),
}
MOVIDO_MUNDO = {  # só a parte de d perpendicular à linha; no oblíquo (2,04; -1,53)
    "norte": [(3, 2.75), (5, 2.75), (4, 2.75)],
    "sul": [(6, 2.75), (4, 2.75), (5, 2.75)],
    "leste": [(4.5, 5), (4.5, 3), (4.5, 4)],
    "oeste": [(4.5, 2), (4.5, 4), (4.5, 3)],
    "obliquo": [(3.64, 1.27), (4.84, 2.87), (4.24, 2.07)],
}
A0 = (1.0, 3.0, 2.0)
# ação: (função, a' por corte, mundo por corte, linha por corte, janela)
ACOES = {
    "mover": (MOVER, MOVIDO_A, MOVIDO_MUNDO, MOVIDO, (0, 5)),
    "esticar": (ESTICAR, dict.fromkeys(CORTES, A0), MUNDO, ESTICADO, (-1, 7)),
    "inverter": (INVERTER, dict.fromkeys(CORTES, (4.0, 2.0, 3.0)), MUNDO, INVERTIDO, (0, 5)),
}
CLASSES = ("linha", "area")


@pytest.fixture(params=[(e, u) for e in A.ESQUEMAS for u in UNIDADES], ids="-".join)
def f(request):
    return _arquivo(*request.param)


def _desenhar(c, vista, classe="linha"):
    if classe == "linha":
        return desenho2d.criar_linha(c.s, c.h, vista, PONTOS, "tracejada")
    return desenho2d.criar_area(c.s, c.h, vista, PONTOS, "linhas_45", "grossa")


def _estilos(f, d):
    """Estilos de cada item do desenho, pelo id: não são refeitos nem perdidos."""
    itens = [e for e in f.traverse(f.by_guid(d).Representation) if e.is_a() in ("IfcPolyline", "IfcAnnotationFillArea")]
    return [(e.is_a(), [tuple(x.id() for x in s.Styles[0].Styles) if s.Styles[0].is_a("IfcPresentationStyleAssignment")
                        else tuple(x.id() for x in s.Styles) for s in f.get_inverse(e) if s.is_a("IfcStyledItem")]) for e in itens]


def _confere_2d(f, vista, d, a, mundo, classe="linha", b=B, z0=-0.5):
    """O mesmo desenho na vista (o que a tela lê) e no mundo (o que outro programa lê)."""
    (x,) = [x for x in desenho2d.ler_desenhos(f, vista) if x.guid == d]
    assert list(x.pontos) == [_quase(p) for p in zip(a, b)], "na vista"
    assert (x.classe, x.tipo, x.contorno) == (("linha", "tracejada", None) if classe == "linha" else ("area", "linhas_45", "grossa"))
    pontos = [(*p, y + z0) for p, y in zip(mundo, b)]
    if classe == "area":
        pontos.append(pontos[0])  # o fecho, que `ler_desenhos` não mostra
    assert _no_mundo(f, d) == [_quase(p) for p in pontos], "no mundo"


def _confere_parado(f, vista, d, classe="linha"):  # desenho no corte norte, como foi criado
    _confere_2d(f, vista, d, A0, MUNDO["norte"], classe)


# ---------- a regra ----------
@pytest.mark.parametrize("classe", CLASSES)
@pytest.mark.parametrize("nome", CORTES)
@pytest.mark.parametrize("acao", ACOES)
def test_desenho_preso_ao_predio(f, acao, nome, classe, tmp_path):
    fn, a, mundo, linha, janela = ACOES[acao]
    gid, c = _criar(f, nome), _abrir(f)
    d = _desenhar(c, gid, classe)
    _confere_2d(f, gid, d, A0, MUNDO[nome], classe)
    estilos, erros, soltos = _estilos(f, d), _erros(f), _soltos(f)
    _ida_e_volta(c, lambda: _passo(c, fn, gid))
    _confere(f, gid, linha[nome], janela)
    _confere_2d(f, gid, d, a[nome], mundo[nome], classe)
    assert _estilos(f, d) == estilos and all(s for _, s in estilos)
    assert _erros(f) - erros == Counter(), "erro novo no validador"
    assert _soltos(f) <= soltos, "ficou entidade solta"
    _confere_2d(_reabrir(f, tmp_path), gid, d, a[nome], mundo[nome], classe)


@pytest.mark.parametrize("classe", CLASSES)
@pytest.mark.parametrize("nome, vetor, a, passo", [
    ("norte", (2, 0), (-1, 1, 0), (0, 0)), ("norte", (0, 1.5), A0, (0, 1.5)),
    ("leste", (0, -2), (-1, 1, 0), (0, 0)), ("leste", (1.5, 0), A0, (1.5, 0)),
    ("obliquo", (1.2, 1.6), (-1, 1, 0), (0, 0)), ("obliquo", (-1.6, 1.2), A0, (-1.6, 1.2))],
    ids=["norte-lado", "norte-frente", "leste-lado", "leste-frente", "obliquo-lado", "obliquo-frente"])
def test_so_de_lado_e_so_para_frente(f, nome, vetor, a, passo, classe):
    """2 m para o lado: na vista a - 2, no mundo parado. Para frente: na vista parado, no mundo vai com o corte."""
    gid, c = _criar(f, nome), _abrir(f)
    d = _desenhar(c, gid, classe)
    _passo(c, V.mover_corte, gid, vetor)
    _confere_2d(f, gid, d, a, [(x + passo[0], y + passo[1]) for x, y in MUNDO[nome]], classe)


@pytest.mark.parametrize("nome", CORTES)
def test_inverter_com_janela_torta(f, nome):
    """Pontas em -1 e 7: a' = 6 - a."""
    gid, c = _criar(f, nome), _abrir(f)
    d = _desenhar(c, gid, "area")
    _passo(c, ESTICAR, gid)
    _passo(c, INVERTER, gid)
    _confere(f, gid, ESTICADO_INVERTIDO[nome], (-1, 7))
    _confere_2d(f, gid, d, (5, 3, 4), MUNDO[nome], "area")


@pytest.mark.parametrize("nome", CORTES)
def test_ida_e_volta_do_corte_devolve_o_desenho(f, nome):
    gid, c = _criar(f, nome), _abrir(f)
    ds = {k: _desenhar(c, gid, k) for k in CLASSES}
    for ida, volta in ((MOVER, lambda f, g: V.mover_corte(f, g, (-1.5, 2.25))), (INVERTER, INVERTER)):
        _passo(c, ida, gid)
        _passo(c, volta, gid)
        for classe, d in ds.items():
            _confere_2d(f, gid, d, A0, MUNDO[nome], classe)


def test_em_sequencia_e_editar_depois(f):
    """Norte: esticar (-1, 7); inverter -> origem x 8, u = -x, a = 5 3 4; mover (1,5; -2,25) -> origem 9,5, d.u = -1,5, a = 6,5 4,5 5,5."""
    gid, c = _criar(f), _abrir(f)
    d = _desenhar(c, gid)
    for fn in (ESTICAR, INVERTER, MOVER):
        _passo(c, fn, gid)
    _confere_2d(f, gid, d, (6.5, 4.5, 5.5), MOVIDO_MUNDO["norte"])
    desenho2d.mover_vertice(c.s, c.h, d, 0, (5.5, 1.0))
    _confere_2d(f, gid, d, (5.5, 4.5, 5.5), [(4, 2.75), (5, 2.75), (4, 2.75)])


# ---------- posição da vista feita por outro programa ----------
@pytest.mark.parametrize("acao, a, mundo", [
    ("mover", (3.25, 5.25, 4.25), [(6.5, 23), (6.5, 25), (6.5, 24)]),
    ("esticar", A0, [(5, 23), (5, 25), (5, 24)]),
    ("inverter", (4, 2, 3), [(5, 23), (5, 25), (5, 24)])], ids=ACOES)
def test_posicao_pendurada_em_outra_girada(f, acao, a, mundo):
    """Pai em (10, 20) girado 90 graus: norte vira (5,22)-(5,27), u = +y no mundo; d.u = -2,25 (e não 1,5, que é o u do arquivo)."""
    k = 1 / UU.calculate_unit_scale(f)
    pai = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint((10 * k, 20 * k, 0.0)), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection((0.0, 1.0, 0.0))))
    gid = _criar(f)
    f.by_guid(gid).ObjectPlacement.PlacementRelTo = pai
    c = _abrir(f)
    ds = {x: _desenhar(c, gid, x) for x in CLASSES}
    _ida_e_volta(c, lambda: _passo(c, ACOES[acao][0], gid))
    for classe, d in ds.items():
        _confere_2d(f, gid, d, a, mundo, classe)


@pytest.mark.parametrize("acao, a, mundo", [
    ("mover", (1.9, 3.9, 2.9), [(5.14, 3.27), (6.34, 4.87), (5.74, 4.07)]),
    ("esticar", A0, [(3.1, 4.8), (4.3, 6.4), (3.7, 5.6)]),
    ("inverter", (-1, -3, -2), [(3.1, 4.8), (4.3, 6.4), (3.7, 5.6)])], ids=ACOES)
def test_corte_de_fora_com_bloco_centrado(f, acao, a, mundo):
    """Oblíquo, origem no meio (2,5; 4; 2,75), janela -2,5 a 2,5 (soma zero: a' = -a), direções não unitárias no arquivo."""
    k, gid = 1 / UU.calculate_unit_scale(f), _criar(f, "obliquo")
    eixo = f.by_guid(gid).ObjectPlacement.RelativePlacement
    eixo.Location.Coordinates = (2.5 * k, 4.0 * k, 2.75 * k)
    eixo.Axis.DirectionRatios, eixo.RefDirection.DirectionRatios = (4.0, -3.0, 0.0), (3.0, 4.0, 0.0)
    V._bloco(f.by_guid(gid)).Position.Location.Coordinates = (-2.5 * k, -3.25 * k, -2.5 * k)
    c = _abrir(f)
    d = _desenhar(c, gid)
    _passo(c, ACOES[acao][0], gid)
    _confere_2d(f, gid, d, a, mundo, z0=2.75)


# ---------- quem anda e quem fica ----------
@pytest.mark.parametrize("acao", ACOES)
def test_desenho_de_outra_vista_fica(f, acao):
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    planta = V.criar_planta_do_pavimento(f, f.by_type("IfcBuildingStorey")[0], "Planta")
    c = _abrir(f)
    da, db, dp = (_desenhar(c, g, "area") for g in (a, b, planta))
    antes = desenho2d.ler_desenhos(f, planta), _no_mundo(f, dp)
    _passo(c, ACOES[acao][0], b)
    _confere_2d(f, b, db, ACOES[acao][1]["norte"], ACOES[acao][2]["norte"], "area")
    _confere_parado(f, a, da, "area")
    assert (desenho2d.ler_desenhos(f, planta), _no_mundo(f, dp)) == antes


@pytest.mark.parametrize("classe", CLASSES)
@pytest.mark.parametrize("acao", ACOES)
def test_desenho_copiado_no_mesmo_corte(f, acao, classe):
    """A cópia do programa (1 m para o lado, 0,5 m para cima) divide a posição e o estilo com o original."""
    gid, c = _criar(f), _abrir(f)
    d = _desenhar(c, gid, classe)
    (n,) = desenho2d.copiar_desenhos(c.s, c.h, [d], (1.0, 0.5))
    fn, a, mundo, *_ = ACOES[acao]
    _ida_e_volta(c, lambda: _passo(c, fn, gid))
    _confere_2d(f, gid, d, a["norte"], mundo["norte"], classe)
    lado = -1 if acao == "inverter" else 1
    _confere_2d(f, gid, n, [x + lado for x in a["norte"]], [(x + 1, y) for x, y in mundo["norte"]], classe, b=(1.5, 1.5, 3.5))


def _dividir(f, d1, d2, oque):  # d2 passa a usar os pontos ou a representação de d1
    a, b = f.by_guid(d1), f.by_guid(d2)
    if oque == "representacao":
        velha, b.Representation = b.Representation, a.Representation
        for s in [s for e in f.traverse(velha) for s in f.get_inverse(e) if s.is_a("IfcStyledItem")]:
            desenho2d._tirar_estilo(f, s)
        V.UE.remove_deep2(f, velha)
        return
    la, lb = (next(e for e in f.traverse(x.Representation) if e.is_a("IfcPolyline")) for x in (a, b))
    velhos, lb.Points = set(lb.Points), la.Points
    for p in velhos:
        f.remove(p)


@pytest.mark.parametrize("oque", ["pontos", "representacao"])
@pytest.mark.parametrize("onde", ["mesmo-corte", "outro-corte"])
@pytest.mark.parametrize("classe", CLASSES)
@pytest.mark.parametrize("acao", ACOES)
def test_geometria_dividida_entre_desenhos(f, acao, classe, onde, oque):
    """IFC de fora. No mesmo corte, os dois andam uma vez só; em cortes diferentes, só o do corte editado."""
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    c = _abrir(f)
    vistas = (b, b) if onde == "mesmo-corte" else (a, b)
    ds = [_desenhar(c, g, classe) for g in vistas]
    _passo(c, _dividir, *ds, oque)
    for g, d in zip(vistas, ds):
        _confere_parado(f, g, d, classe)
    estilos, soltos, erros = [_estilos(f, d) for d in ds], _soltos(f), _erros(f)
    fn, xs, mundo, *_ = ACOES[acao]
    _ida_e_volta(c, lambda: _passo(c, fn, b))
    for g, d in zip(vistas, ds):
        if g == b:
            _confere_2d(f, g, d, xs["norte"], mundo["norte"], classe)
        else:
            _confere_parado(f, g, d, classe)
    assert [_estilos(f, d) for d in ds] == estilos
    assert _soltos(f) <= soltos, "ficou entidade solta"
    assert _erros(f) - erros == Counter(), "erro novo no validador"


def _pendurar(f, desenhos, lugar, como):
    for d in map(f.by_guid, desenhos):
        if como == "direto":
            velha, d.ObjectPlacement = d.ObjectPlacement, lugar
            V.UE.remove_deep2(f, velha)
        elif como == "intermediaria":
            eixo = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
            d.ObjectPlacement.PlacementRelTo = f.createIfcLocalPlacement(lugar, eixo)


@pytest.mark.parametrize("como", ["do-programa", "direto", "intermediaria"])
@pytest.mark.parametrize("acao", ACOES)
def test_lugar_partilhado(f, acao, como):
    """Casos do V07 com a regra nova: AA e BB usam a mesma `ObjectPlacement`; o desenho de BB segue BB, o de AA fica."""
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    _partilhar(f, a, b, "lugar")
    c = _abrir(f)
    da, db = (_desenhar(c, g) for g in (a, b))
    _passo(c, _pendurar, (da, db), f.by_guid(a).ObjectPlacement, como)
    for g, d in ((a, da), (b, db)):
        _confere_parado(f, g, d)
    soltos = _soltos(f)
    fn, xs, mundo, linha, janela = ACOES[acao]
    _ida_e_volta(c, lambda: _passo(c, fn, b))
    _confere_2d(f, b, db, xs["norte"], mundo["norte"])
    _confere_parado(f, a, da)
    _confere(f, b, linha["norte"], janela)
    _confere(f, a, CRIADO["norte"], (0, 5))
    assert _soltos(f) <= soltos, "ficou entidade solta"


@pytest.mark.parametrize("acao", ACOES)
def test_vista_pendurada_no_corte(f, acao):
    """BB pende da posição de AA (identidade). Editar AA corrige só o desenho de AA, e o arquivo segue válido."""
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    lb = f.by_guid(b).ObjectPlacement
    velha, lb.PlacementRelTo = lb.RelativePlacement, f.by_guid(a).ObjectPlacement
    lb.RelativePlacement = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
    V.UE.remove_deep2(f, velha)
    c = _abrir(f)
    da, db = (_desenhar(c, g) for g in (a, b))
    erros, soltos = _erros(f), _soltos(f)
    fn, xs, mundo, linha, janela = ACOES[acao]
    _ida_e_volta(c, lambda: _passo(c, fn, a))
    _confere(f, a, linha["norte"], janela)
    _confere(f, b, CRIADO["norte"], (0, 5))
    _confere_2d(f, a, da, xs["norte"], mundo["norte"])
    _confere_parado(f, b, db)
    assert _erros(f) - erros == Counter(), "erro novo no validador"
    assert _soltos(f) <= soltos, "ficou entidade solta"


@pytest.mark.parametrize("acao", ACOES)
def test_desenho_ilegivel_nao_impede(f, acao):
    gid, c = _criar(f), _abrir(f)
    ruim, bom = _desenhar(c, gid), _desenhar(c, gid)
    _passo(c, lambda f: setattr(f.by_guid(ruim), "Representation", None))
    fn, xs, mundo, linha, janela = ACOES[acao]
    _ida_e_volta(c, lambda: _passo(c, fn, gid))
    _confere(f, gid, linha["norte"], janela)
    _confere_2d(f, gid, bom, xs["norte"], mundo["norte"])
    assert f.by_guid(ruim).Representation is None
