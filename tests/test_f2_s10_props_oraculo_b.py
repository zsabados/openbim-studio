# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-B (Opus; só o Opus edita): trocar o tipo pelo motor de propriedades e mudar a espessura no tipo com portas.
Campo novo `tipo` (GlobalId) em `propriedades_edicao`: todas as classes, em lote só da mesma classe (senão o campo não aparece).
Porta ou janela que não cabe com o tipo novo: mesmas regras de PrecisaContinuar (peitoril; depois desliza na parede; depois altura).
Nome da peça só acompanha o tipo se ainda era o nome do tipo antigo (hoje porta, janela e rodapé sempre perdem o nome dado).
`tipo` vale nas 8 classes (rodapé inclusive). Peça travada: não edita, com motivo. Tipo inexistente, de outra classe ou sem medida: recusa.
Tipo mais alto que a parede: o tipo rebaixado leva material e dados do tipo PEDIDO, que fica intacto.
Duas esquadrias trocadas no mesmo lote: cada uma se confere com a medida NOVA da outra. Sem espaço nem empurrando: PropriedadeInvalida.
`paredes.editar_tipo` e `editar_tipo_camadas` (decisão 4 do PO): parede com porta ou janela legível deixa de contar como travada
(vão vazio ou estranho continua travado, e só essas paredes vão em `.lista`)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import edicao as ED, esquadrias as ES, estrutura as ET, forros as FO, paredes as PA, pisos as PI, rodapes as RO
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import M, _faixa, _tipo, _wc
from test_f2_s04c_oraculo import A, B, _abrir, _corpo, _eixo, _igual, _n0, _rels, _une, _w
from test_f2_s07b_rodape_oraculo import _manchas
from test_f2_s10_props_oraculo import ESQ, esquadria, geo, ler, mudar, pe, pilar, piso, recusa, tipo_esq, um_passo, viga
from test_f2_s10_props_oraculo_a2 import dar, le, rodape


def _largura_vao(x, p):  # profundidade do vão: atravessa a parede
    op = x.f.by_guid(p).FillsVoids[0].RelatingOpeningElement
    return op.Representation.Representations[0].Items[0].SweptArea.YDim / x.k


@ESQ
def test_tipo_em_lote_com_porta(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    p = esquadria(x, a, 2.0)
    t = PA.criar_tipo(x.s, x.h, "Parede 25 cm", 0.25, "Alvenaria")
    antes = x.foto()
    mudar(x, (a, b), tipo=t)
    assert [geo(x, g).tipo for g in (a, b)] == [t, t] and geo(x, a).espessura == pytest.approx(0.25, abs=1e-6)
    _eixo(x, a, *A)
    assert _corpo(x, a).bounds[3] - _corpo(x, a).bounds[1] == pytest.approx(0.25, abs=1e-6)
    assert ES.ler(x.f, p).pos_m == pytest.approx(2.0, abs=1e-6) and _largura_vao(x, p) >= 0.25
    um_passo(x, antes)


def test_tipo_misturado_mostra_varios_e_classes_diferentes_nao_tem(novo):  # noqa: F811
    x = _abrir(novo)
    a, b, c = _w(x, A), _w(x, B, esp=0.10), pilar(x)
    assert ler(x, a, b)["tipo"] == pe().Campo(pe().VARIOS, True, "") and "tipo" not in ler(x, a, c)
    assert ler(x, a)["tipo"].valor == geo(x, a).tipo
    recusa(x, pe().PropriedadeInvalida, c, tipo=geo(x, a).tipo)


@ESQ
def test_porta_maior_desliza_para_caber(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    p = esquadria(x, _w(x, A), 3.58)  # 80: vai de 3,18 a 3,98
    t = tipo_esq(x, ES.FABRICA_PORTAS[2])  # 90
    assert [q.guid for q in recusa(x, pe().PrecisaContinuar, p, tipo=t).problemas] == [p]
    antes = x.foto()
    mudar(x, p, tipo=t, continuar=True)
    d = ES.ler(x.f, p)
    assert d.tipo == t and (d.pos_m, d.largura) == pytest.approx((3.54, 0.9), abs=1e-6)  # 1 cm da ponta
    um_passo(x, antes)


def test_pilar_troca_secao(novo):  # noqa: F811
    x = _abrir(novo)
    c = pilar(x)
    t = ET.criar_tipo_pilar(x.s, x.h, "Pilar 30x30", "retangular", "Concreto", largura=0.3, profundidade=0.3)
    antes = x.foto()
    mudar(x, c, tipo=t)
    assert ET.ler_pilar(x.f, c).profundidade == pytest.approx(0.3) and ET.ler_pilar(x.f, c).largura == pytest.approx(0.3)
    um_passo(x, antes)


@pytest.mark.parametrize("motor", ["esquadrias", "propriedades"])
def test_nome_dado_pelo_usuario_nao_se_perde(novo, motor):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p, q = esquadria(x, a, 1.0), esquadria(x, a, 3.0)
    ED.renomear(x.s, x.h, p, "Porta da sala")
    t = tipo_esq(x, ES.FABRICA_PORTAS[0])
    for g in (p, q):
        ES.mudar(x.s, x.h, g, tipo=t) if motor == "esquadrias" else mudar(x, g, tipo=t)
    assert x.f.by_guid(p).Name == "Porta da sala" and x.f.by_guid(q).Name == "Porta 70x210"


@ESQ
def test_espessura_no_tipo_muda_parede_com_porta(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    p, t = esquadria(x, a, 2.0), geo(x, a).tipo
    antes = x.foto()
    assert PA.editar_tipo(x.s, x.h, t, "Parede 20 cm", 0.20, "Alvenaria") is not None  # não levanta TipoComTravadas
    assert [geo(x, g).espessura for g in (a, b)] == pytest.approx([0.2, 0.2], abs=1e-6)
    assert [geo(x, g).tipo for g in (a, b)] == [t, t] and len(x.f.by_type("IfcWallType")) == 1
    assert _largura_vao(x, p) >= 0.20 and ES.ler(x.f, p).pos_m == pytest.approx(2.0, abs=1e-6)
    um_passo(x, antes)


# --- editar o tipo da parede com portas ---
NOVAS = (("Gesso", 0.01, "acabamento"), ("Bloco", 0.19, "estrutura"), ("Reboco", 0.05, "acabamento"))


def _igual_esq(a, b):  # lugar, medidas, lado e dobradiça
    assert a[:2] == b[:2] and a[6:] == b[6:] and a[2:6] == pytest.approx(b[2:6], abs=1e-6)


@ESQ
@pytest.mark.parametrize("inv", [False, True])
def test_camadas_no_tipo_muda_parede_com_porta(novo, esq, un, k, inv):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    t = _tipo(x)
    a = _wc(x, A, t, "nucleo_direita", inv)
    p = esquadria(x, a, 1.0)
    d, antes = ES.ler(x.f, p), x.foto()
    assert PA.editar_tipo_camadas(x.s, x.h, t, camadas=NOVAS) is not None
    assert (geo(x, a).tipo, geo(x, a).linha, geo(x, a).invertida) == (t, "nucleo_direita", inv)
    y = -0.05 if inv else -0.01  # o que fica à direita do núcleo
    _igual(_corpo(x, a), _faixa(*A, y, y + 0.25))
    _eixo(x, a, *A)
    _igual_esq(ES.ler(x.f, p), d)
    assert _largura_vao(x, p) >= 0.25 and len(x.f.by_type("IfcWallType")) == 1
    um_passo(x, antes)


def _estraga(x, fn):
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="estraga"):
        fn(esc.arquivo)


def _vao_vazio(x, w):
    def fn(f):
        PA._rel(f, "IfcRelVoidsElement", RelatingBuildingElement=f.by_guid(w), RelatedOpeningElement=PA._rel(f, "IfcOpeningElement", Name="v"))
    _estraga(x, fn)


def _vao_redondo(x, w):
    p = esquadria(x, w, 2.0)

    def fn(f):
        sol = f.by_guid(p).FillsVoids[0].RelatingOpeningElement.Representation.Representations[0].Items[0]
        velho = sol.SweptArea
        eixo = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0)))
        sol.SweptArea = f.createIfcCircleProfileDef("AREA", None, eixo, 0.4 * x.k)
        ES._limpar_velhos(f, [velho])
    _estraga(x, fn)


@pytest.mark.parametrize("camadas", [False, True])
def test_so_vao_vazio_ou_estranho_trava_o_tipo(novo, camadas):  # noqa: F811
    x = _abrir(novo)
    a, b, c = (_w(x, ((0.0, y), (4.0, y))) for y in (0.0, 5.0, 10.0))
    p, t = esquadria(x, a, 2.0), geo(x, a).tipo
    _vao_vazio(x, b)
    _vao_redondo(x, c)

    def editar(**kw):
        if camadas:
            return PA.editar_tipo_camadas(x.s, x.h, t, camadas=(("Alvenaria", 0.20, "estrutura"),), **kw)
        return PA.editar_tipo(x.s, x.h, t, "Parede 20 cm", 0.20, "Alvenaria", **kw)

    antes, corpos = x.foto(), [_corpo(x, g) for g in (b, c)]
    with pytest.raises(PA.TipoComTravadas) as e:
        editar()
    assert e.value.lista == tuple(sorted((b, c))) and x.foto() == antes
    editar(continuar_travadas=True)
    assert geo(x, a).tipo == t and geo(x, a).espessura == pytest.approx(0.20, abs=1e-6)
    assert ES.ler(x.f, p).pos_m == pytest.approx(2.0, abs=1e-6)
    for g, corpo in zip((b, c), corpos):
        assert ES.UE.get_type(x.f.by_guid(g)).GlobalId != t
        _igual(_corpo(x, g), corpo, "travada fica")


@ESQ
@pytest.mark.parametrize("via", ["editar_tipo", "camadas", "painel"])
def test_engrossar_leva_canto_rodape_e_portas(novo, esq, un, k, via):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    ps = [esquadria(x, a, 2.0), esquadria(x, a, 3.59)]  # a 2ª já está a 1 cm da ponta: espessura não a tira do lugar
    r = rodape(x, a)
    rels, ds, t = _rels(x), [ES.ler(x.f, p) for p in ps], geo(x, a).tipo
    novo_t = None if via != "painel" else PA.criar_tipo(x.s, x.h, "Parede 20 cm", 0.20, "Alvenaria")
    antes = x.foto()
    if via == "camadas":
        PA.editar_tipo_camadas(x.s, x.h, t, camadas=(("Alvenaria", 0.20, "estrutura"),))
    elif via == "editar_tipo":
        PA.editar_tipo(x.s, x.h, t, "Parede 20 cm", 0.20, "Alvenaria")
    else:
        mudar(x, (a, b), tipo=novo_t)
    _une(x, (a, b), [(0, .1), (4.1, .1), (4.1, -3), (3.9, -3), (3.9, -.1), (0, -.1)])
    assert _rels(x) == rels
    for p, d in zip(ps, ds):
        _igual_esq(ES.ler(x.f, p), d)
    assert _manchas(x.f, r) == [pytest.approx(m, abs=2e-5) for m in ((0.0, -.115, 1.6, -.1), (2.4, -.115, 3.19, -.1))]
    um_passo(x, antes)


# --- trocar o tipo pelo painel, classe por classe ---
def _forro(x):
    t = FO.criar_tipo(x.s, x.h, "Gesso", (("Gesso", 0.0125, "acabamento"),))
    return FO.criar(x.s, x.h, FO.GeoForro(_n0(x.f), PI.ler(x.f, piso(x)).regioes, 2.5, t))


def _alt_rodape(x, g):
    t = ES.UE.get_type(x.f.by_guid(g)).GlobalId
    return next(y.altura for y in RO.listar_tipos(x.f) if y.guid == t)


CLASSES = {  # peça, tipo novo, medida lida da peça, valor esperado
    "parede": (lambda x: _w(x, A), lambda x: PA.criar_tipo(x.s, x.h, "P25", 0.25, "Tijolo"), lambda x, g: geo(x, g).espessura, 0.25),
    "pilar": (pilar, lambda x: ET.criar_tipo_pilar(x.s, x.h, "PC30", "circular", "Concreto", diametro=0.3),
              lambda x, g: ET.ler_pilar(x.f, g).diametro, 0.3),
    "viga": (viga, lambda x: ET.criar_tipo_viga(x.s, x.h, "V20x50", 0.2, 0.5, "Concreto"), lambda x, g: ET.ler_viga(x.f, g).altura, 0.5),
    "piso": (piso, lambda x: PI.criar_tipo(x.s, x.h, "Laje 15", (("Concreto", 0.15, "estrutura"),)),
             lambda x, g: ler(x, g)["espessura"].valor, 0.15),
    "forro": (_forro, lambda x: FO.criar_tipo(x.s, x.h, "Forro 3", (("Madeira", 0.03, "acabamento"),)),
              lambda x, g: ler(x, g)["espessura"].valor, 0.03),
    "porta": (lambda x: esquadria(x, _w(x, A), 2.0), lambda x: tipo_esq(x, ES.FABRICA_PORTAS[2]), lambda x, g: ES.ler(x.f, g).largura, 0.9),
    "janela": (lambda x: esquadria(x, _w(x, A), 2.0, ES.FABRICA_JANELAS[1], 1.0), lambda x: tipo_esq(x, ES.FABRICA_JANELAS[0]),
               lambda x, g: ES.ler(x.f, g).largura, 0.6),
    "rodape": (lambda x: rodape(x, _w(x, A)), lambda x: RO.criar_tipo(x.s, x.h, "Alto", "reto", 0.15, 0.02, 0.0, "Madeira"), _alt_rodape, 0.15),
}


@ESQ
@pytest.mark.parametrize("classe", CLASSES)
def test_cada_classe_troca_de_tipo(novo, esq, un, k, classe):  # noqa: F811
    cria, tipo, medida, valor = CLASSES[classe]
    x = _abrir(novo, esq, un, k)
    g = cria(x)
    t, t0 = tipo(x), ES.UE.get_type(x.f.by_guid(g)).GlobalId
    assert ler(x, g)["tipo"] == pe().Campo(t0, True, "")
    antes = x.foto()
    assert mudar(x, g, tipo=t) is not None
    e = x.f.by_guid(g)
    assert ler(x, g)["tipo"].valor == ES.UE.get_type(e).GlobalId == t
    assert medida(x, g) == pytest.approx(valor, abs=1e-6)
    assert e.Name == ES.UE.get_type(e).Name, "nome automático acompanha"
    um_passo(x, antes)
    assert mudar(x, g, tipo=t) is None
    ED.renomear(x.s, x.h, g, "Minha peça")
    mudar(x, g, tipo=t0)
    assert x.f.by_guid(g).Name == "Minha peça"


@pytest.mark.parametrize("classe", ["rodape", "pilar", "viga"])
def test_nome_dado_tambem_fica_pela_funcao_da_classe(novo, classe):  # noqa: F811
    x = _abrir(novo)
    g, t = CLASSES[classe][0](x), CLASSES[classe][1](x)
    ED.renomear(x.s, x.h, g, "Minha peça")
    if classe == "rodape":
        RO.mudar(x.s, x.h, [g], tipo=t)
    else:
        (ET.mudar_pilar if classe == "pilar" else ET.mudar_viga)(x.s, x.h, g, tipo=t)
    assert x.f.by_guid(g).Name == "Minha peça"


@pytest.mark.parametrize("simples", [False, True])
def test_parede_invertida_com_porta_troca_de_tipo(novo, simples):  # noqa: F811
    x = _abrir(novo)
    a = _wc(x, A, _tipo(x), "nucleo_direita", True)
    p = esquadria(x, a, 1.0)
    d = ES.ler(x.f, p)
    t = PA.criar_tipo(x.s, x.h, "P15", 0.15, "Alvenaria") if simples else _tipo(x, NOVAS, "Externa 25")
    antes = x.foto()
    mudar(x, a, tipo=t)
    assert geo(x, a).tipo == t and geo(x, a).invertida == (not simples), "1 camada não tem sentido"
    _igual(_corpo(x, a), _faixa(*A, 0.0, 0.15) if simples else _faixa(*A, -0.05, 0.20))
    _igual_esq(ES.ler(x.f, p), d)
    um_passo(x, antes)


def test_topo_preso_continua_preso(novo):  # noqa: F811
    x = _abrir(novo)
    a, c = _w(x, A), pilar(x)
    PA.mudar(x.s, x.h, a, topo_preso=True)
    ET.mudar_pilar(x.s, x.h, c, topo_preso=True)
    esquadria(x, a, 2.0)
    for g, classe in ((a, "parede"), (c, "pilar")):
        antes = ler(x, g)["altura"]
        assert not antes.editavel
        mudar(x, g, tipo=CLASSES[classe][1](x))
        assert ler(x, g)["altura"] == pe().Campo(pytest.approx(antes.valor, abs=1e-6), False, antes.motivo)


def test_tipo_e_altura_no_mesmo_passo(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p, t = esquadria(x, a, 2.0), CLASSES["parede"][1](x)
    recusa(x, pe().PrecisaContinuar, a, tipo=t, altura=2.0)
    antes = x.foto()
    mudar(x, a, tipo=t, altura=2.0, continuar=True)
    assert (geo(x, a).espessura, geo(x, a).altura, ES.ler(x.f, p).altura) == pytest.approx((0.25, 2.0, 2.0), abs=1e-6)
    um_passo(x, antes)


# --- porta ou janela que não cabe com o tipo novo ---
@pytest.mark.parametrize("seg", [A, A[::-1]], ids=["direta", "ao_contrario"])
@pytest.mark.parametrize("p0,q0,p1,q1", [(3.58, 2.70, 3.54, 2.68), (0.42, 1.23, 0.46, 1.32)], ids=["fim", "inicio"])
def test_porta_maior_empurra_a_do_lado(novo, seg, p0, q0, p1, q1):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, seg)
    p, q, t = esquadria(x, a, p0), esquadria(x, a, q0), tipo_esq(x, ES.FABRICA_PORTAS[2])
    assert p in [y.guid for y in recusa(x, pe().PrecisaContinuar, p, tipo=t).problemas]
    antes = x.foto()
    mudar(x, p, tipo=t, continuar=True)
    dp, dq = ES.ler(x.f, p), ES.ler(x.f, q)
    assert (dp.pos_m, dp.largura, dq.pos_m, dq.largura) == pytest.approx((p1, 0.9, q1, 0.8), abs=1e-6)
    um_passo(x, antes)


def test_porta_mais_larga_recorta_o_rodape(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p, r = esquadria(x, a, 2.0), rodape(x, a)
    t = tipo_esq(x, ES.FABRICA_PORTAS[2])
    antes = x.foto()
    mudar(x, p, tipo=t)
    assert [(m[0], m[2]) for m in _manchas(x.f, r)] == [pytest.approx(i, abs=2e-5) for i in ((0.0, 1.55), (2.45, 4.0))]
    um_passo(x, antes)


def test_duas_do_lote_se_conferem_com_a_medida_nova(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p, q = esquadria(x, a, 1.0), esquadria(x, a, 1.87)  # 7 cm entre as de 80; as de 90 se cruzam
    t = tipo_esq(x, ES.FABRICA_PORTAS[2])
    assert {y.guid for y in recusa(x, pe().PrecisaContinuar, (p, q), tipo=t).problemas} <= {p, q}
    antes = x.foto()
    mudar(x, (p, q), tipo=t, continuar=True)  # quem anda não é fixado: só que cabem, na mesma ordem
    dp, dq = ES.ler(x.f, p), ES.ler(x.f, q)
    assert (dp.largura, dq.largura) == pytest.approx((0.9, 0.9), abs=1e-6)
    assert dp.pos_m - 0.45 >= 0.01 - 1e-6 and dq.pos_m + 0.45 <= 3.99 + 1e-6 and dq.pos_m - dp.pos_m >= 0.91 - 1e-6
    um_passo(x, antes)


@pytest.mark.parametrize("comp,pos", [(0.91, (0.455,)), (1.75, (0.42, 1.30))], ids=["parede_curta", "duas_lado_a_lado"])
def test_sem_espaco_recusa_sem_oferecer_continuar(novo, comp, pos):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, ((0.0, 0.0), (comp, 0.0)))
    ps = [esquadria(x, a, y) for y in pos]
    t = tipo_esq(x, ES.FABRICA_PORTAS[2])
    assert ler(x, *ps)["tipo"].editavel
    for c in (False, True):
        assert not isinstance(recusa(x, pe().PropriedadeInvalida, ps, tipo=t, continuar=c), pe().PrecisaContinuar)


def test_janela_mais_alta_baixa_o_peitoril(novo):  # noqa: F811
    x = _abrir(novo)
    j = esquadria(x, _w(x, A), 2.0, ES.FABRICA_JANELAS[1], 1.0)
    t = ES.criar_tipo(x.s, x.h, "janela", "Janela 120x200", 1.2, 2.0, "Alumínio")
    recusa(x, pe().PrecisaContinuar, j, tipo=t)
    mudar(x, j, tipo=t, continuar=True)
    d = ES.ler(x.f, j)
    assert d.tipo == t and (d.pos_m, d.altura, d.peitoril) == pytest.approx((2.0, 2.0, 0.8), abs=1e-6)


@ESQ
def test_tipo_mais_alto_que_a_parede_leva_os_dados_do_pedido(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    p = esquadria(x, _w(x, A), 2.0)
    velho = ES.ler(x.f, p).tipo
    t = ES.criar_tipo(x.s, x.h, "porta", "Alta", 0.9, 3.0, "Vidro")
    dar(x, x.f.by_guid(velho), "SINGLE_SWING_RIGHT", None)
    dar(x, x.f.by_guid(t), "SINGLE_SWING_LEFT", "P90")
    recusa(x, pe().PrecisaContinuar, p, tipo=t)
    antes = x.foto()
    mudar(x, p, tipo=t, continuar=True)
    d = ES.ler(x.f, p)
    tipos = {y.guid: y for y in ES.listar_tipos(x.f, "porta")}
    assert len(tipos) == 3 and d.tipo not in (velho, t)
    assert (d.largura, d.altura, d.peitoril) == pytest.approx((0.9, 2.8, 0.0), abs=1e-6)
    assert tipos[d.tipo].material == "Vidro" and tipos[t].altura == pytest.approx(3.0, abs=1e-6)
    nome, operacao, psets, _ = le(x, p)
    assert operacao == "SINGLE_SWING_LEFT" and "Pset_DoorCommon" in psets and x.f.by_guid(p).Name == nome
    um_passo(x, antes)


# --- recusas ---
def test_tipo_ruim_ou_peca_travada_recusa(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, ((0.0, 5.0), (4.0, 5.0)))
    p, j = esquadria(x, a, 1.0), esquadria(x, a, 3.0, ES.FABRICA_JANELAS[0], 1.0)
    bom = CLASSES["parede"][1](x)
    vazio = []
    _estraga(x, lambda f: vazio.append(PA._rel(f, "IfcWallType", Name="Sem camada", PredefinedType="NOTDEFINED").GlobalId))
    assert ler(x, a)["tipo"].editavel and ler(x, p)["tipo"].editavel
    for g, t in ((a, "nada"), (a, "0" * 22), (a, ""), (a, 5), (a, a), (a, ES.ler(x.f, p).tipo), (a, vazio[0]), (p, bom), (p, ES.ler(x.f, j).tipo)):
        recusa(x, pe().PropriedadeInvalida, g, tipo=t)
    assert "tipo" not in ler(x, p, j)
    _vao_vazio(x, b)
    c = ler(x, b)["tipo"]
    assert not c.editavel and c.motivo and not ler(x, a, b)["tipo"].editavel
    recusa(x, pe().PropriedadeInvalida, (a, b), tipo=bom)
