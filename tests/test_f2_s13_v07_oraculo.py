# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S13-V07 (T3): mover, esticar e inverter o corte, no IFC. Quem implementa não edita este arquivo.
Fontes: decisão 1 do PO (27/12), decisão do PO de 29/12 (desenho 2D preso ao prédio; casos completos em `test_f2_aj_c2d_oraculo.py`),
spec F2-VISTAS §2.4 e §3 (armadilhas 3, 4 e 5), ADR-003.

CONTRATO
`app/openbim_app/vistas_ifc.py` (recebem o `ifcopenshell.file`; escrever só dentro de `Historico.transacao`, que é de quem chama):
  mover_corte(ifc, gid, vetor) -> None
      vetor = (dx, dy) em METROS, nos eixos do MUNDO (mesmo que a vista penda de uma posição girada). Altura, lado, janela e profundidade
      ficam. O desenho 2D fica preso ao prédio: de lado não sai do lugar no mundo (na vista, a' = a - vetor.u); para frente vai com o plano.
  esticar_corte(ifc, gid, umin, umax) -> None
      Pontas novas da linha em METROS ao longo de `u`, a partir da origem da vista: os dois primeiros números de `ler_quadro(...).janela`.
      Muda só `Position.Location.x` e `XLength` do bloco; a posição da vista não muda, por isso o desenho 2D fica parado.
      umax - umin >= 0.10 m (0,10 exato vale, com folga de arredondamento); menos, ou pontas trocadas: ValueError.
  inverter_corte(ifc, gid) -> None
      u e w trocam de sinal, v fica; origem nova = origem + u * (umin + umax): a linha fica no mesmo lugar e a janela não muda.
      O desenho 2D não sai do lugar no mundo; na vista, espelha (a' = umin + umax - a).
  Mover e inverter mudam a MESMA `ObjectPlacement` (os desenhos penduram nela), salvo se outra vista também a usa.
  Entidade que serve a outra vista (volume, posição, ponto, eixo; IFC de fora) é copiada antes de mudar: a outra não sai do lugar. Se a própria
  `ObjectPlacement` serve a duas vistas, o corte ganha a sua e só os desenhos DELE (`desenho2d.desenhos_da_vista`) passam para ela.
  Nada fica solto no arquivo.
Recusas, antes de mudar qualquer coisa: gid que não é vista -> `VistaInexistente`; vista que não é corte, corte girado ou inclinado
(`QuadroCorte.vertical` falso), número não finito ou em quantidade errada -> ValueError.

Conta à mão: corte criado por p1-p2 olhando para `lado`; a ponta E é a da esquerda de quem olha, a D a da direita. Todos têm 5 m."""
from collections import Counter

import ifcopenshell.util.placement as UP
import ifcopenshell.util.unit as UU
import pytest
import s05_conteudo_aux as R
import s06_t04_aux as A
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v02_oraculo import UNIDADES, _abrir, _arquivo, _classes, _ida_e_volta, _passo, _reabrir

from openbim_app import desenho2d, vistas_ifc as V

PROF, ALTURA = 2.5, (-0.5, 6.0)
VETOR = (1.5, -2.25)
CORTES = {  # nome: (p1, p2, lado)
    "norte": ((2, 5), (7, 5), (4, 9)),
    "sul": ((2, 5), (7, 5), (4, 1)),
    "leste": ((3, 1), (3, 6), (9, 2)),
    "oeste": ((3, 1), (3, 6), (0, 2)),
    "obliquo": ((1, 2), (4, 6), (0, 9)),
}
# (ponta E, ponta D, olhar)
CRIADO = {
    "norte": ((2, 5), (7, 5), (0, 1)),
    "sul": ((7, 5), (2, 5), (0, -1)),
    "leste": ((3, 6), (3, 1), (1, 0)),
    "oeste": ((3, 1), (3, 6), (-1, 0)),
    "obliquo": ((1, 2), (4, 6), (-0.8, 0.6)),
}
MOVIDO = {  # + (1,5; -2,25)
    "norte": ((3.5, 2.75), (8.5, 2.75), (0, 1)),
    "sul": ((8.5, 2.75), (3.5, 2.75), (0, -1)),
    "leste": ((4.5, 3.75), (4.5, -1.25), (1, 0)),
    "oeste": ((4.5, -1.25), (4.5, 3.75), (-1, 0)),
    "obliquo": ((2.5, -0.25), (5.5, 3.75), (-0.8, 0.6)),
}
ESTICADO = {  # pontas em -1 e 7: 1 m a mais na E, 2 m a mais na D
    "norte": ((1, 5), (9, 5), (0, 1)),
    "sul": ((8, 5), (0, 5), (0, -1)),
    "leste": ((3, 7), (3, -1), (1, 0)),
    "oeste": ((3, 0), (3, 8), (-1, 0)),
    "obliquo": ((0.4, 1.2), (5.2, 7.6), (-0.8, 0.6)),
}
INVERTIDO = {  # a mesma linha, E e D trocadas, olhar contrário
    "norte": ((7, 5), (2, 5), (0, -1)),
    "sul": ((2, 5), (7, 5), (0, 1)),
    "leste": ((3, 1), (3, 6), (-1, 0)),
    "oeste": ((3, 6), (3, 1), (1, 0)),
    "obliquo": ((4, 6), (1, 2), (0.8, -0.6)),
}
ESTICADO_INVERTIDO = {  # janela torta (-1, 7): só acerta quem soma umin + umax
    "norte": ((9, 5), (1, 5), (0, -1)),
    "sul": ((0, 5), (8, 5), (0, 1)),
    "leste": ((3, -1), (3, 7), (-1, 0)),
    "oeste": ((3, 8), (3, 0), (1, 0)),
    "obliquo": ((5.2, 7.6), (0.4, 1.2), (0.8, -0.6)),
}
# Chamadas adiadas: hoje falha cada teste por falta da função, não a coleta.
MOVER = lambda f, g: V.mover_corte(f, g, VETOR)  # noqa: E731
ESTICAR = lambda f, g: V.esticar_corte(f, g, -1.0, 7.0)  # noqa: E731
INVERTER = lambda f, g: V.inverter_corte(f, g)  # noqa: E731
ACOES = {"mover": (MOVER, MOVIDO, (0, 5)), "esticar": (ESTICAR, ESTICADO, (-1, 7)), "inverter": (INVERTER, INVERTIDO, (0, 5))}


@pytest.fixture(params=[(e, u) for e in A.ESQUEMAS for u in UNIDADES], ids="-".join)
def f(request):
    return _arquivo(*request.param)


def _criar(f, nome="norte", titulo="Corte AA"):
    return V.criar_corte(f, titulo, *CORTES[nome], PROF, ALTURA)


def _quase(v):
    return pytest.approx(v, abs=1e-6)


def _confere(f, gid, linha, janela, v=(0, 6.5), z=-0.5):
    """Linha, olhar, altura e profundidade no mundo, em metros."""
    q = V.ler_quadro(f, gid)
    e, d = (tuple(q.origem[i] + q.u[i] * s for i in range(2)) for s in q.janela[:2])
    assert (e, d) == (_quase(linha[0]), _quase(linha[1]))
    assert (-q.w[0], -q.w[1], q.w[2]) == _quase((*linha[2], 0))
    assert q.v == _quase((0, 0, 1)) and q.vertical
    assert q.u == _quase((linha[2][1], -linha[2][0], 0)), "u é a direita de quem olha"
    assert q.janela == _quase((*janela, *v)) and q.origem[2] == _quase(z)
    assert q.profundidade == _quase(PROF)
    bloco, k = V._bloco(f.by_guid(gid)), UU.calculate_unit_scale(f)
    assert bloco.Position.Location.Coordinates[2] * k == _quase(-PROF), "o volume fica à frente da linha"


def _soltos(f):  # pontos, eixos e volumes que ninguém usa
    classes = ("IfcCartesianPoint", "IfcDirection", "IfcPlacement", "IfcObjectPlacement", "IfcCsgPrimitive3D", "IfcCsgSolid",
               "IfcRepresentation", "IfcProductRepresentation")
    return sum(not f.get_inverse(e) for c in classes for e in f.by_type(c))


# ---------- a linha ----------
@pytest.mark.parametrize("nome", CORTES)
def test_corte_criado_e_a_base_da_conta(f, nome):  # passa hoje: confere a tabela de partida
    _confere(f, _criar(f, nome), CRIADO[nome], (0, 5))


@pytest.mark.parametrize("nome", CORTES)
@pytest.mark.parametrize("acao", ACOES)
def test_linha_esperada_e_desfazer(f, acao, nome, tmp_path):
    gid = _criar(f, nome)
    c, (fn, tabela, janela) = _abrir(f), ACOES[acao]
    classes, lugar = _classes(f), f.by_guid(gid).ObjectPlacement.id()
    assert _ida_e_volta(c, lambda: _passo(c, fn, gid)) is None
    _confere(f, gid, tabela[nome], janela)
    assert _classes(f) == classes, "sobrou ou faltou entidade"
    assert f.by_guid(gid).ObjectPlacement.id() == lugar, "a ObjectPlacement é a mesma"
    _confere(_reabrir(f, tmp_path), gid, tabela[nome], janela)


@pytest.mark.parametrize("nome", CORTES)
def test_inverter_com_janela_torta_e_inverter_de_novo(f, nome):
    gid = _criar(f, nome)
    ESTICAR(f, gid)
    INVERTER(f, gid)
    _confere(f, gid, ESTICADO_INVERTIDO[nome], (-1, 7))
    INVERTER(f, gid)
    _confere(f, gid, ESTICADO[nome], (-1, 7))


def test_em_sequencia(f):
    """Norte: mover -> E (3,5; 2,75); inverter -> origem (8,5; 2,75), u = -x; pontas 1 e 4 -> x 7,5 e 4,5; mover (0, 1) -> y 3,75."""
    gid = _criar(f)
    MOVER(f, gid)
    INVERTER(f, gid)
    V.esticar_corte(f, gid, 1, 4)
    V.mover_corte(f, gid, (0, 1))
    _confere(f, gid, ((7.5, 3.75), (4.5, 3.75), (0, -1)), (1, 4))


def test_grava_na_unidade_do_arquivo(f):
    k = 1 / UU.calculate_unit_scale(f)
    gid = _criar(f)
    ESTICAR(f, gid)
    MOVER(f, gid)
    a = f.by_guid(gid)
    assert a.ObjectPlacement.RelativePlacement.Location.Coordinates == pytest.approx((3.5 * k, 2.75 * k, -0.5 * k))
    bloco = V._bloco(a)
    assert bloco.Position.Location.Coordinates == pytest.approx((-1 * k, 0, -2.5 * k))
    assert (bloco.XLength, bloco.YLength, bloco.ZLength) == pytest.approx((8 * k, 6.5 * k, 2.5 * k))


def test_posicao_pendurada_em_outra_girada(f):
    """Pai em (10, 20) girado 90 graus: (x, y) local -> (10 - y, 20 + x). Norte (2,5)-(7,5) -> (5,22)-(5,27), olhando para -x."""
    k = 1 / UU.calculate_unit_scale(f)
    eixo = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((10 * k, 20 * k, 0.0)), f.createIfcDirection((0.0, 0.0, 1.0)),
                                       f.createIfcDirection((0.0, 1.0, 0.0)))
    pai = f.createIfcLocalPlacement(None, eixo)
    esperado = {"mover": ((6.5, 19.75), (6.5, 24.75), (-1, 0)), "esticar": ((5, 21), (5, 29), (-1, 0)),
                "inverter": ((5, 27), (5, 22), (1, 0))}
    for acao, linha in esperado.items():
        gid = _criar(f, titulo=acao)
        f.by_guid(gid).ObjectPlacement.PlacementRelTo = pai
        _confere(f, gid, ((5, 22), (5, 27), (-1, 0)), (0, 5))
        ACOES[acao][0](f, gid)
        _confere(f, gid, linha, ACOES[acao][2])
        assert f.by_guid(gid).ObjectPlacement.PlacementRelTo == pai
    assert tuple(eixo.Location.Coordinates) == pytest.approx((10 * k, 20 * k, 0)), "o pai não se mexe"


def test_corte_de_fora_com_bloco_centrado(f):
    """Oblíquo com a origem no meio (2,5; 4; 2,75), bloco de -2,5 a 2,5 e de -3,25 a 3,25, direções não unitárias."""
    k, cv = 1 / UU.calculate_unit_scale(f), {"v": (-3.25, 3.25), "z": 2.75}
    for acoes, linha, janela in (
            ((), CRIADO["obliquo"], (-2.5, 2.5)), ((MOVER,), MOVIDO["obliquo"], (-2.5, 2.5)),
            ((INVERTER,), INVERTIDO["obliquo"], (-2.5, 2.5)),
            ((ESTICAR,), ((1.9, 3.2), (6.7, 9.6), (-0.8, 0.6)), (-1, 7)),
            ((ESTICAR, INVERTER), ((6.7, 9.6), (1.9, 3.2), (0.8, -0.6)), (-1, 7))):
        gid = _criar(f, "obliquo", f"Corte {len(f.by_type('IfcAnnotation'))}")
        eixo = f.by_guid(gid).ObjectPlacement.RelativePlacement
        eixo.Location.Coordinates = (2.5 * k, 4.0 * k, 2.75 * k)
        eixo.Axis.DirectionRatios, eixo.RefDirection.DirectionRatios = (4.0, -3.0, 0.0), (3.0, 4.0, 0.0)
        V._bloco(f.by_guid(gid)).Position.Location.Coordinates = (-2.5 * k, -3.25 * k, -2.5 * k)
        for fn in acoes:
            fn(f, gid)
        _confere(f, gid, linha, janela, **cv)


# ---------- desenho 2D ----------
PONTOS = [(1.0, 1.0), (2.0, 3.0)]  # no corte norte: (3; 5; 0,5) e (4; 5; 2,5) no mundo
DESENHO = (PONTOS, [(3, 5, 0.5), (4, 5, 2.5)])  # (na vista, no mundo)
DESENHO_DEPOIS = {
    "mover": ([(-0.5, 1), (0.5, 3)], [(3, 2.75, 0.5), (4, 2.75, 2.5)]),  # vetor.u = 1,5; só o -2,25 leva o desenho
    "esticar": DESENHO,
    "inverter": ([(4, 1), (3, 3)], DESENHO[1]),  # a' = 5 - a
}


def _no_mundo(f, gid):
    d, k = f.by_guid(gid), UU.calculate_unit_scale(f)
    m = UP.get_local_placement(d.ObjectPlacement)
    nos = f.traverse(d.Representation)
    (linha,) = [e for e in nos if e.is_a("IfcPolyline")]
    return [tuple(float(x) * k for x in (m @ (*p.Coordinates[:2], 0.0, 1.0))[:3]) for p in linha.Points]


def _confere_desenho(f, vista, gid, esperado):
    """As duas leituras: só o mundo não acusa, no inverter, um desenho que ficou preso à posição antiga."""
    (x,) = [x for x in desenho2d.ler_desenhos(f, vista) if x.guid == gid]
    assert (x.classe, x.tipo, x.contorno) == ("linha", "media", None)
    assert list(x.pontos) == [_quase(p) for p in esperado[0]], "na vista"
    assert _no_mundo(f, gid) == [_quase(p) for p in esperado[1]], "no mundo"


@pytest.mark.parametrize("acao", ACOES)
def test_desenho_2d(f, acao):
    gid = _criar(f)
    c = _abrir(f)
    d = desenho2d.criar_linha(c.s, c.h, gid, PONTOS, "media")
    _confere_desenho(f, gid, d, DESENHO)
    _ida_e_volta(c, lambda: _passo(c, ACOES[acao][0], gid))
    _confere_desenho(f, gid, d, DESENHO_DEPOIS[acao])


# ---------- partilhado com outro corte (IFC de fora) ----------
def _partilhar(f, de, para, oque):
    """`para` passa a usar a entidade de `de`; o que sobrou de `para` sai do arquivo."""
    a, b = f.by_guid(de), f.by_guid(para)
    ra, rb = a.Representation, b.Representation
    fa, fb = ra.Representations[0], rb.Representations[0]
    sa, sb = fa.Items[0], fb.Items[0]
    ba, bb = sa.TreeRootExpression, sb.TreeRootExpression
    pa, pb = a.ObjectPlacement, b.ObjectPlacement
    dono, attr, valor = {
        "representacao": (b, "Representation", ra), "forma": (rb, "Representations", [fa]), "solido": (fb, "Items", [sa]),
        "bloco": (sb, "TreeRootExpression", ba), "posicao_bloco": (bb, "Position", ba.Position),
        "ponto_bloco": (bb.Position, "Location", ba.Position.Location),
        "posicao": (pb, "RelativePlacement", pa.RelativePlacement),
        "ponto": (pb.RelativePlacement, "Location", pa.RelativePlacement.Location),
        "eixo_w": (pb.RelativePlacement, "Axis", pa.RelativePlacement.Axis),
        "eixo_u": (pb.RelativePlacement, "RefDirection", pa.RelativePlacement.RefDirection),
        "lugar": (b, "ObjectPlacement", pa),
    }[oque]
    velho = getattr(dono, attr)
    setattr(dono, attr, valor)
    for e in velho if isinstance(velho, tuple) else (velho,):
        V.UE.remove_deep2(f, e)


PARTILHAS = ("representacao", "forma", "solido", "bloco", "posicao_bloco", "ponto_bloco", "posicao", "ponto", "eixo_w", "eixo_u", "lugar")


@pytest.mark.parametrize("oque", PARTILHAS)
@pytest.mark.parametrize("acao", ACOES)
def test_o_outro_corte_nao_sai_do_lugar(f, acao, oque):
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    _partilhar(f, a, b, oque)
    for g in (a, b):
        _confere(f, g, CRIADO["norte"], (0, 5))
    c, (fn, tabela, janela) = _abrir(f), ACOES[acao]
    soltos = _soltos(f)
    _ida_e_volta(c, lambda: _passo(c, fn, b))
    _confere(f, b, tabela["norte"], janela)
    _confere(f, a, CRIADO["norte"], (0, 5))
    assert _soltos(f) <= soltos, "ficou entidade solta"
    _passo(c, fn, a)  # e o que ficou com o original também se edita
    _confere(f, a, tabela["norte"], janela)
    _confere(f, b, tabela["norte"], janela)


@pytest.mark.parametrize("acao", ACOES)
def test_lugar_partilhado_cada_desenho_segue_o_seu_corte(f, acao):
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    _partilhar(f, a, b, "lugar")
    c = _abrir(f)
    da, db = (desenho2d.criar_linha(c.s, c.h, g, PONTOS, "media") for g in (a, b))
    _ida_e_volta(c, lambda: _passo(c, ACOES[acao][0], b))
    _confere_desenho(f, b, db, DESENHO_DEPOIS[acao])
    _confere_desenho(f, a, da, DESENHO)
    _confere(f, a, CRIADO["norte"], (0, 5))


@pytest.mark.parametrize("como", ["direto", "intermediaria"])
@pytest.mark.parametrize("acao", ACOES)
def test_lugar_partilhado_desenho_de_fora_segue_o_seu_corte(f, acao, como):
    """O desenho de BB usa a própria posição partilhada, ou pende dela por uma intermediária (identidade): vai com BB, o de AA fica."""
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    _partilhar(f, a, b, "lugar")
    c = _abrir(f)
    da, db = (desenho2d.criar_linha(c.s, c.h, g, PONTOS, "media") for g in (a, b))
    lugar = f.by_guid(a).ObjectPlacement
    with c.s.escrever() as esc, c.h.transacao(esc):
        for d in map(f.by_guid, (da, db)):
            if como == "direto":
                velha, d.ObjectPlacement = d.ObjectPlacement, lugar
                V.UE.remove_deep2(f, velha)
            else:
                eixo = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
                d.ObjectPlacement.PlacementRelTo = f.createIfcLocalPlacement(lugar, eixo)
    for g, d in ((a, da), (b, db)):
        _confere_desenho(f, g, d, DESENHO)
    soltos = _soltos(f)
    _ida_e_volta(c, lambda: _passo(c, ACOES[acao][0], b))
    _confere_desenho(f, b, db, DESENHO_DEPOIS[acao])
    _confere_desenho(f, a, da, DESENHO)
    _confere(f, b, ACOES[acao][1]["norte"], ACOES[acao][2])
    _confere(f, a, CRIADO["norte"], (0, 5))
    assert _soltos(f) <= soltos, "ficou entidade solta"


def _erros(f):  # por classe e atributo: o número das entidades muda
    import ifcopenshell.validate
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    return Counter((s.get("type"), str(s.get("attribute"))) for s in log.statements)


@pytest.mark.parametrize("acao", ACOES)
def test_vista_pendurada_no_corte_fica_e_o_arquivo_segue_valido(f, acao):
    """BB pende da posição de AA (identidade). Editar AA não leva BB; no IFC2X3 toda posição precisa de um produto (`PlacesObject` [1:1])."""
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    lb, velha = f.by_guid(b).ObjectPlacement, f.by_guid(b).ObjectPlacement.RelativePlacement
    lb.PlacementRelTo = f.by_guid(a).ObjectPlacement
    lb.RelativePlacement = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
    V.UE.remove_deep2(f, velha)
    c = _abrir(f)
    da, db = (desenho2d.criar_linha(c.s, c.h, g, PONTOS, "media") for g in (a, b))
    _confere(f, b, CRIADO["norte"], (0, 5))
    erros, soltos = _erros(f), _soltos(f)
    _ida_e_volta(c, lambda: _passo(c, ACOES[acao][0], a))
    _confere(f, a, ACOES[acao][1]["norte"], ACOES[acao][2])
    _confere(f, b, CRIADO["norte"], (0, 5))
    _confere_desenho(f, a, da, DESENHO_DEPOIS[acao])
    _confere_desenho(f, b, db, DESENHO)
    assert _erros(f) - erros == Counter(), "erro novo no validador"
    assert _soltos(f) <= soltos, "ficou entidade solta"


# ---------- recusas ----------
def _recusa(f, erro, fn, *args):  # sem transação: quem limpa não é o desfazer, a função confere antes de mexer
    antes = R.foto(f)
    with pytest.raises(erro):
        fn(f, *args)
    assert R.diferencas(antes, R.foto(f)) == []


def _girar_bloco(f, a):
    V._bloco(a).Position.RefDirection = f.createIfcDirection((0.0, 1.0, 0.0))
    V._bloco(a).Position.Axis = f.createIfcDirection((0.0, 0.0, 1.0))


def _bloco_de_ponta_cabeca(f, a):
    V._bloco(a).Position.Axis = f.createIfcDirection((0.0, 0.0, -1.0))
    V._bloco(a).Position.RefDirection = f.createIfcDirection((1.0, 0.0, 0.0))


def _inclinar(f, a):
    a.ObjectPlacement.RelativePlacement.Axis = f.createIfcDirection((0.0, -0.8, 0.6))


@pytest.mark.parametrize("estragar", [_girar_bloco, _bloco_de_ponta_cabeca, _inclinar])
@pytest.mark.parametrize("acao", ACOES)
def test_corte_girado_recusa(f, acao, estragar):
    gid = _criar(f)
    estragar(f, f.by_guid(gid))
    assert not V.ler_quadro(f, gid).vertical
    _recusa(f, ValueError, ACOES[acao][0], gid)


@pytest.mark.parametrize("acao", ACOES)
def test_so_corte(f, acao):
    planta = V.criar_planta_do_pavimento(f, f.by_type("IfcBuildingStorey")[0], "Planta")
    _recusa(f, ValueError, ACOES[acao][0], planta)
    _recusa(f, V.VistaInexistente, ACOES[acao][0], "0" * 22)
    _recusa(f, V.VistaInexistente, ACOES[acao][0], f.by_type("IfcBuildingStorey")[0].GlobalId)


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize("vetor", [(NAN, 0), (0, INF), (1,), (1, 2, 3), ("a", 0), None])
def test_mover_recusa_vetor(f, vetor):
    _recusa(f, ValueError, V.mover_corte, _criar(f), vetor)


@pytest.mark.parametrize("pontas", [(0, 0), (3, 1), (2, 2.09), (NAN, 5), (0, INF), (-INF, 5), ("a", 5), (None, 5)])
def test_esticar_recusa_pontas(f, pontas):
    _recusa(f, ValueError, V.esticar_corte, _criar(f), *pontas)


@pytest.mark.parametrize("pontas", [(2, 2.1), (4.9, 5), (-3, -2.9)])  # 0,10 m: 2,1 - 2 dá 0,1000000000000000888 e 5 - 4,9 dá 0,0999999999999996
def test_esticar_aceita_o_minimo(f, pontas):
    gid = _criar(f)
    V.esticar_corte(f, gid, *pontas)
    _confere(f, gid, ((2 + pontas[0], 5), (2 + pontas[1], 5), (0, 1)), pontas)
