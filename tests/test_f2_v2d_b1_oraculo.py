# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-B1 (Opus; só o autor do oráculo edita): criar corte no IFC, mudar a profundidade e ler o quadro.
API em `openbim_app.vistas_ifc` (sem Qt), tudo em METROS no mundo do IFC, qualquer que seja a unidade do arquivo:
  criar_corte(ifc, nome, p1, p2, lado, profundidade, altura) -> GlobalId; p1, p2, lado = (x, y); altura = (z baixo, z cima).
     `lado` é o ponto do 3º clique: o corte OLHA PARA o lado dele (w aponta para o oposto). A distância não importa e
     trocar p1 e p2 não muda nada.
  mudar_profundidade(ifc, gid, profundidade) -> None
  ler_quadro(ifc, gid, deslocamento=(0, 0, 0)) -> QuadroCorte(origem, u, v, w, janela, profundidade, vertical)
     origem = ObjectPlacement menos o deslocamento da cena (não o canto do bloco: gerar_corte e desenho2d medem dali);
     janela = (umin, umax, vmin, vmax), que leva o x, y da Position do bloco; visível: -profundidade <= w <= 0.
Regra: w contrário ao olhar, v = +z, u = v x w; origem na ponta de menor u; Position do IfcBlock em (0, 0, -profundidade).
Recusa = ValueError sem gravar nada (testada fora de transação, para o desfazer não esconder escrita pela metade)."""
import math

import pytest
import s05_conteudo_aux as R
import s06_t04_aux as A
import s06_t07_aux as X
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover, novo  # noqa: F401  (fixture)
from test_f2_s11_c1_oraculo import erros

import openbim_app.vistas_ifc as V

C30, S30 = math.cos(math.radians(30)), 0.5
NAN, INF = math.nan, math.inf
ALT, PROF = (-5., 8.), 2.5
P30 = (1 + 4 * C30, 4.)  # (1, 2) + 4 m a 30°
# nome: (p1, p2, lado, origem xy, u, w), à mão. Olhando +y a direita é +x; +x é -y; -y é -x; -x é +y.
CASOS = {
    "+y": ((1., 2.), (5., 2.), (-30., 2.01), (1., 2.), (1., 0.), (0., -1.)),  # lado perto da reta e além da ponta
    "-y": ((1., 2.), (5., 2.), (3., -9.), (5., 2.), (-1., 0.), (0., 1.)),
    "+x": ((3., 1.), (3., 5.), (9., 80.), (3., 5.), (0., -1.), (-1., 0.)),
    "-x": ((3., 1.), (3., 5.), (-9., 3.), (3., 1.), (0., 1.), (1., 0.)),
    "30": ((1., 2.), P30, (1., 9.), (1., 2.), (C30, S30), (S30, -C30)),
    "30 volta": ((1., 2.), P30, (9., 2.), P30, (-C30, -S30), (-S30, C30)),
}
UNIDADES = pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
ESQUEMAS = pytest.mark.parametrize("esquema", A.ESQUEMAS)


def arquivo(esquema="IFC4", k=1000):
    R.exigir()
    f, pavs = X.estrutura(esquema)
    if k == 1000:
        X.em_milimetros(f)  # só a unidade; os números são multiplicados por k em cada caso
    return f, pavs


def criar(f, caso="+y", troca=False, prof=PROF, nome="Corte A"):
    p1, p2, lado = CASOS[caso][:3]
    return V.criar_corte(f, nome, *((p2, p1) if troca else (p1, p2)), lado, prof, ALT)


def bloco(f, gid):
    return f.by_guid(gid).Representation.Representations[0].Items[0].TreeRootExpression


def perto(a, b, tol=1e-6):
    assert tuple(a) == pytest.approx(tuple(b), abs=tol)


def confere(q, origem, u, w, janela=(0., 4., 0., 13.), prof=PROF, v=(0., 0., 1.), vertical=True):
    for lido, certo in ((q.origem, origem), (q.u, u), (q.v, v), (q.w, w), (q.janela, janela)):
        perto(lido, certo)
    assert q.profundidade == pytest.approx(prof) and q.vertical is vertical


def importado(f, k, origem=(1., 2., 0.), eixo=(0., -1., 0.), ref=(1., 0., 0.), pos=(-2., -1.5, -5.), pai=None):
    """Corte como outro programa grava: bloco 4 x 3 x 5 centrado no placement."""
    gid = V.criar_vista(f, "Importado", "CORTE", origem=[x * k for x in origem], tamanho=(4 * k, 3 * k, 5 * k))
    pl = f.by_guid(gid).ObjectPlacement
    pl.RelativePlacement.Axis, pl.RelativePlacement.RefDirection = f.createIfcDirection(eixo), f.createIfcDirection(ref)
    pl.PlacementRelTo = pai
    X.deslocar_bloco(f, gid, [x * k for x in pos])
    return gid


@UNIDADES
@ESQUEMAS
@pytest.mark.parametrize("caso", CASOS)
def test_criar_grava_e_le_o_quadro(esquema, k, caso):
    f, _ = arquivo(esquema, k)
    (ox, oy), (ux, uy), (wx, wy) = CASOS[caso][3:]
    for troca in (False, True):
        g = criar(f, caso, troca)
        a, b = f.by_guid(g), bloco(f, g)  # IFC cru, na unidade do arquivo: escrita e leitura erradas juntas não passam
        eixo = a.ObjectPlacement.RelativePlacement
        perto(eixo.Location.Coordinates, (ox * k, oy * k, -5. * k), 1e-6 * k)
        perto(eixo.Axis.DirectionRatios, (wx, wy, 0.))
        perto(eixo.RefDirection.DirectionRatios, (ux, uy, 0.))
        perto((b.XLength, b.YLength, b.ZLength), (4. * k, 13. * k, 2.5 * k), 1e-6 * k)
        perto(b.Position.Location.Coordinates, (0., 0., -2.5 * k), 1e-6 * k)
        antes = R.foto(f)
        confere(V.ler_quadro(f, g), (ox, oy, -5.), (ux, uy, 0.), (wx, wy, 0.))
        confere(V.ler_quadro(f, g, (100., -20., 3.)), (ox - 100, oy + 20, -8.), (ux, uy, 0.), (wx, wy, 0.))
        assert R.diferencas(antes, R.foto(f)) == [], "ler não escreve"


@UNIDADES
def test_longe_da_origem(k):
    f, _ = arquivo("IFC4", k)
    x, y = X.GEO
    g = V.criar_corte(f, "C", (x, y), (x + 4 * C30, y + 2), (x, y + 1), PROF, ALT)
    confere(V.ler_quadro(f, g, (x, y, 0.)), (0., 0., -5.), (C30, S30, 0.), (S30, -C30, 0.))


@UNIDADES
@ESQUEMAS
def test_vista_valida_salva_e_reabre(tmp_path, esquema, k):
    import ifcopenshell
    f, _ = arquivo(esquema, k)
    for e in f.by_type("IfcSpatialStructureElement") if esquema == "IFC2X3" else ():
        e.CompositionType = "ELEMENT"  # obrigatório no 2X3; o auxiliar não preenche
    assert erros(f) == [], "a base do teste nasce limpa"
    g = criar(f, "30")
    V.mudar_profundidade(f, g, 3.25)
    assert erros(f) == []
    d = V.ler_vista(f, g)
    assert (d["gid"], d["nome"], d["tipo"]) == (g, "Corte A", "CORTE") and d["location"]
    assert not f.by_guid(g).ContainedInStructure, "corte não pertence a pavimento"
    assert len([p for p in f.by_type("IfcGroup") if p.ObjectType == "DRAWING"]) == 1
    f.write(str(tmp_path / "Casa.ifc"))
    r = ifcopenshell.open(str(tmp_path / "Casa.ifc"))
    assert V.ler_vista(r, g)["nome"] == "Corte A"
    confere(V.ler_quadro(r, g), (1., 2., -5.), (C30, S30, 0.), (S30, -C30, 0.), prof=3.25)


@UNIDADES
def test_importado(k):
    f, _ = arquivo("IFC4", k)
    jan = (-2., 2., -1.5, 1.5)
    confere(V.ler_quadro(f, importado(f, k)), (1., 2., 0.), (1., 0., 0.), (0., -1., 0.), jan, 5.)
    # pai em (10, 20, 3) girado 90° (x -> +y, y -> -x): (1, 2, 0) vira (8, 21, 3)
    pai = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
        X._pt(f, 10 * k, 20 * k, 3 * k), f.createIfcDirection((0., 0., 1.)), f.createIfcDirection((0., 1., 0.))))
    confere(V.ler_quadro(f, importado(f, k, pai=pai)), (8., 21., 3.), (0., 1., 0.), (1., 0., 0.), jan, 5.)
    # olhar 30° para baixo: w = (0, -cos 30, sen 30), v = w x u = (0, sen 30, cos 30)
    g = importado(f, k, eixo=(0., -C30, S30))
    confere(V.ler_quadro(f, g), (1., 2., 0.), (1., 0., 0.), (0., -C30, S30), jan, 5., (0., S30, C30), False)


@UNIDADES
def test_mudar_profundidade_so_anda_o_fundo(k):
    f, _ = arquivo("IFC4", k)
    g, imp, viz = criar(f), importado(f, k), importado(f, k)
    bloco(f, viz).Position = bloco(f, imp).Position  # dois cortes com a MESMA Position
    outro = importado(f, k, origem=(-2., -1.5, -5.))
    f.by_guid(outro).ObjectPlacement.RelativePlacement.Location = bloco(f, outro).Position.Location  # ponto = o do plano
    q = {x: V.ler_quadro(f, x) for x in (g, imp, viz, outro)}
    for x, p in ((g, 4.), (g, .75), (imp, 7.), (outro, 1.)):
        lados = (bloco(f, x).XLength, bloco(f, x).YLength, *bloco(f, x).Position.Location.Coordinates[:2])
        total = len(list(f))
        V.mudar_profundidade(f, x, p)
        b = bloco(f, x)
        assert x != g or len(list(f)) == total, "a Position antiga, sem uso, sai do arquivo"
        assert (b.XLength, b.YLength, *b.Position.Location.Coordinates[:2]) == lados
        assert (b.ZLength, b.Position.Location.Coordinates[2]) == pytest.approx((p * k, -p * k))
        q[x] = q[x]._replace(profundidade=p)
        for y, c in q.items():
            confere(V.ler_quadro(f, y), c.origem, c.u, c.w, c.janela, c.profundidade)
    perto(bloco(f, viz).Position.Location.Coordinates, (-2. * k, -1.5 * k, -5. * k), 1e-6 * k)


@ESQUEMAS
def test_recusa_sem_gravar(esquema):
    f, pavs = arquivo(esquema)
    planta = V.criar_planta_do_pavimento(f, pavs[0], "Planta")
    g, sem_bloco = criar(f), A.annotation(f, "De fora").GlobalId
    vazio = V.criar_vista(f, "Sem bloco", "CORTE")
    f.by_guid(vazio).Representation = None
    antes = R.foto(f)
    a, b, c = (1., 2.), (5., 2.), (3., 9.)
    ruins = [("C", a, a, c, PROF, ALT), ("C", a, (1.0005, 2.), c, PROF, ALT), ("  ", a, b, c, PROF, ALT),
             ("C", a, b, (3., 2.), PROF, ALT), ("C", a, b, (9., 2.0005), PROF, ALT),  # na reta e no prolongamento
             ("C", a, P30, (1 + 2 * C30, 3.), PROF, ALT),
             *(("C", a, b, c, p, ALT) for p in (0, -1., NAN, INF, None, "abc")),
             *(("C", a, b, c, PROF, z) for z in ((3., 3.), (4., 3.), (NAN, 3.), (0., INF), (0., None))),
             *(("C", *(((n, 2.) if i == j else x) for j, x in enumerate((a, b, c))), PROF, ALT) for i in range(3) for n in (NAN, INF))]
    for args in ruins:
        with pytest.raises(ValueError):
            V.criar_corte(f, *args)
        assert R.diferencas(antes, R.foto(f)) == [], args
    for gid, p in (*((g, p) for p in (0, -1., NAN, INF, None, "abc")), (planta, 2.), (sem_bloco, 2.), (vazio, 2.)):
        with pytest.raises(ValueError):
            V.mudar_profundidade(f, gid, p)
        assert R.diferencas(antes, R.foto(f)) == [], (gid, p)
    for gid in (planta, sem_bloco, vazio):
        with pytest.raises(ValueError):
            V.ler_quadro(f, gid)
    for faz in (lambda x: V.ler_quadro(f, x), lambda x: V.mudar_profundidade(f, x, 2.)):
        with pytest.raises(V.VistaInexistente):
            faz(pavs[0].GlobalId)


@ESQUEMAS
def test_desfazer_em_um_passo(novo, esquema):  # noqa: F811
    m = novo(arquivo(esquema)[0])
    fotos = [m.foto()]

    def passo(faz):
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="Corte") as t:
            r = faz(t.ifc)
        fotos.append(m.foto())
        return r
    g = passo(criar)
    passo(lambda f: V.mudar_profundidade(f, g, 4.))
    for desfazer, alvo in ((True, 1), (True, 0), (False, 1), (False, 2)):
        mover(m, desfazer)
        assert R.diferencas(m.foto(), fotos[alvo]) == []
    assert V.ler_quadro(m.f, g).profundidade == pytest.approx(4.)


@UNIDADES
@pytest.mark.parametrize("esquema", ["IFC2X3", "IFC4"])
def test_gerar_corte_acha_as_pecas(esquema, k):
    from obim_geometria import local
    from openbim_app.desenho import corte
    f, pavs = arquivo(esquema, k)
    # linha y = 2, x de 1 a 5, z de -5 a 8; `perto` e `longe` a 2,4 e 2,6 m do plano
    for nome, x, y in (("cortada", 2., 1.9), ("perto", 2., 4.4), ("longe", 2., 4.6), ("atras", 2., .5), ("ao lado", 5.5, 1.9)):
        X.conter(f, pavs[0], X.caixa(f, "IfcWall", nome, x * k, y * k, 0., 1. * k, .2 * k, 2.8 * k))

    def pecas(g):
        r = corte.gerar_corte(f, g, executor=local.executar)
        assert r.n_paths > 0
        return {f.by_id(i).Name for i in r.selecao.ids}
    g = criar(f)
    assert pecas(g) == {"cortada", "perto"}
    assert pecas(criar(f, "-y", nome="Corte B")) == {"cortada", "atras"}
    V.mudar_profundidade(f, g, 2.7)
    assert pecas(g) == {"cortada", "perto", "longe"}
