# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4a (Opus; só o Opus edita): topo preso, `_Lado.obter/ids`, níveis que recalculam o topo e apagar nível.
Regras: spec F2-S04 §2.4, §3.1, §3.3 e §3.4; decisões 2, 9, 13 e 18. Invertidas e apagar parede: c4b (importa daqui).
Hoje falha: `_Lado` sem `obter` (AttributeError), `criar(topo_preso=True)` recusa, `mudar` não existe, `previa` sem `lateral`.
API fixada (metros na API; unidade do arquivo por dentro):
  transacao._Lado.obter(c, i) -> cópia do objeto ou None; _Lado.ids(c) -> lista ordenada. Só leitura: não vira operação
      (`t.lado.ops` igual); outro nome fora de criar/alterar/apagar/obter/ids continua AttributeError.
  Registro (coleção "paredes", id = estado_projeto.codificar_guid_id(GlobalId da parede), só com topo preso):
      {"versao": 1, "topo_nivel": GlobalId do nível de cima, "invertida": bool}. Sem registro = altura fixa.
  paredes.criar(sessao, historico, geo, topo_preso=True, *, fabrica) -> guid  topo = nível imediatamente acima do nível base
      (por cota, niveis.ler_niveis); Depth = round(cota(topo) - cota da base da parede, 6) na unidade do arquivo (geo.altura
      validada como antes mas não usada); registro no MESMO passo "Criar parede". Sem nível acima: ParedeInvalida, nada muda.
  paredes.mudar(sessao, historico, guid, *, topo_preso=None, ...)  o C4 faz só `topo_preso` (o resto é do C2). Rótulo
      "Editar parede". True: como em criar; False: apaga o registro e mantém o Depth atual. Já no estado pedido: nada, sem
      passo. Recusa (ParedeInvalida, nada muda, sem passo): guid inexistente, parede travada (reconhecer_editavel; ex.: com
      vão), True sem nível acima do nível base.
  paredes.recalcular_topos(f, lado) -> list[GlobalId invertidas]  chamada no fim de niveis.aplicar, na mesma transação:
      altura = cota(topo_nivel) - cota da base da parede no mundo (= cota(nível base) + base); grava o Depth só se mudou;
      topo_nivel ou parede que não existe mais: registro apagado (vira fixa, Depth fica). Invertidas: c4b.
  niveis.Previa = namedtuple("Previa", "movidos transferidos apagados invertidas soltas", defaults=((), ()))  (os oráculos
      S03 seguem comparando com 3 campos). invertidas / soltas: tupla de (GlobalId, Name) em ordem de GlobalId.
      soltas = paredes que deixam de acompanhar o nível (o topo é apagado pelo plano e a parede fica).
  niveis.previa(arquivo, plano, lateral=None)  lateral: objeto com obter/ids (Lateral ou _Lado); sem ele, as duas vazias.
      Não muda nada. niveis.aplicar: assinatura igual; 1 passo "Editar níveis" com o recalculo.
Escolhas deste oráculo (spec não fixa): escolher o topo é `mudar(topo_preso=...)` (nome da spec §3.1) e `criar(topo_preso=True)`;
"Desistir" = não chamar aplicar; topo em parede travada é recusado (forma não editável, decisões 10 e 11)."""
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, mover, nivel
from test_f2_s04_c1_oraculo import _pa, geo, rep
from test_f2_s04_c3a_oraculo import raiz

ESQ = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")]
NOME = "Parede 15 cm"


def _nv():
    import openbim_app.niveis as N
    return N


@pytest.fixture
def novo():  # como o do S03-C2, com o lateral à mão (m.lat)
    R.exigir()
    abertos = []

    def abrir(esquema="IFC4", unidade="MILLIMETRE"):
        from openbim_app.lateral import Lateral
        from openbim_app.sessao_modelo import SessaoModelo
        from openbim_app.transacao import Historico
        f = casa(esquema, unidade)
        for p in (f.by_type("IfcPerson") if esquema == "IFC2X3" else ()):
            p.FamilyName = p.FamilyName or "u"  # express_rules no 2X3 (como o S06-C1a)
        s, lat = SessaoModelo(f), Lateral()
        m = SimpleNamespace(f=f, s=s, lat=lat, h=Historico(s, lat), k=1000 if unidade == "MILLIMETRE" else 1, foto=lambda: R.foto(f, lat))
        abertos.append(m)
        return m
    yield abrir
    for x in abertos:
        x.h.encerrar()


def valido(f):
    import ifcopenshell.validate as VAL
    log = VAL.json_logger()
    VAL.validate(f, log, express_rules=True)
    assert not (e := [x for x in log.statements if x.get("level") != "info"]), e[:5]


def parede(m, nome="Térreo", preso=False, **kw):
    return _pa().criar(m.s, m.h, geo(m, nome, **kw), preso, fabrica=(NOME, "Alvenaria"))


def cod(g):
    from openbim_app.estado_projeto import codificar_guid_id
    return codificar_guid_id(g)


def reg(m, g):
    return m.lat.obter("paredes", cod(g))


def REG(m, topo, inv=False):
    return {"versao": 1, "topo_nivel": nivel(m.f, topo).GlobalId, "invertida": inv}


def alt(m, g):  # Depth na unidade do arquivo
    return rep(m.f.by_guid(g), "Body").Items[0].Depth


def passos(m):
    return len(m.h._lh)


def um_passo(m, antes, rotulo):  # Ctrl+Z volta IFC e lateral juntos, num passo; Ctrl+Y refaz
    depois, n = m.foto(), passos(m)
    assert m.h.rotulo_desfazer == rotulo
    assert mover(m, True) is not None and passos(m) == n - 1 and R.diferencas(antes, m.foto()) == [], "não é 1 passo"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"


def nada(m, antes, n):
    assert R.diferencas(antes, m.foto()) == [] and passos(m) == n, "recusa/sem mudança não muda nem cria passo"


def aplicar(m, *ops):
    return _nv().aplicar(m.s, m.h, list(ops))


def test_lado_obter_e_ids(novo):
    m = novo()
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="x") as t:
        assert t.lado.ids("paredes") == [] and t.lado.obter("paredes", "a") is None
        t.lado.criar("paredes", "b", {"v": 1})
        t.lado.criar("paredes", "a", {"v": 2})
        n = len(t.lado.ops)
        t.lado.obter("paredes", "b")["v"] = 9
        assert t.lado.obter("paredes", "b") == {"v": 1}, "obter devolve cópia"
        assert t.lado.ids("paredes") == ["a", "b"] and t.lado.ids("outra") == [] and len(t.lado.ops) == n, "ler não vira operação"
        for x in ("repor", "_repor", "colecoes"):
            with pytest.raises(AttributeError):
                getattr(t.lado, x)
    assert m.lat.ids("paredes") == ["a", "b"] and mover(m, True) is not None and m.lat.ids("paredes") == []


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_criar_com_topo_preso(novo, esquema, unidade):
    P, m = _pa(), novo(esquema, unidade)
    k, antes = m.k, m.foto()
    g = parede(m, preso=True, base=0.5)
    um_passo(m, antes, "Criar parede")
    assert alt(m, g) == pytest.approx(2.5 * k, abs=1e-6 * k) and P.ler(m.f, g).altura == pytest.approx(2.5, abs=1e-6)
    assert m.lat.ids("paredes") == [cod(g)] and reg(m, g) == REG(m, "Cobertura")
    assert reg(m, parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))) is None and len(m.lat.ids("paredes")) == 1, "fixa: sem registro"
    valido(m.f)
    antes, n = m.foto(), passos(m)
    with pytest.raises(P.ParedeInvalida):
        parede(m, "Cobertura", preso=True)  # último nível (decisão 13)
    nada(m, antes, n)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mudar_topo(novo, esquema, unidade):
    P, m = _pa(), novo(esquema, unidade)
    k, g, c, v = m.k, parede(m), parede(m, "Cobertura"), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="vão"):  # v vira travada (abertura)
        w = m.f.by_guid(v)
        op = raiz(m.f, "IfcOpeningElement", Name="vão", ObjectPlacement=m.f.createIfcLocalPlacement(
            w.ObjectPlacement, m.f.createIfcAxis2Placement3D(m.f.createIfcCartesianPoint((1.0 * k, 0.0, 0.0)))))
        raiz(m.f, "IfcRelVoidsElement", RelatingBuildingElement=w, RelatedOpeningElement=op)
    antes = m.foto()
    P.mudar(m.s, m.h, g, topo_preso=True)
    um_passo(m, antes, "Editar parede")
    assert alt(m, g) == pytest.approx(3.0 * k, abs=1e-6 * k) and reg(m, g) == REG(m, "Cobertura")
    antes, n = m.foto(), passos(m)
    P.mudar(m.s, m.h, g, topo_preso=True)  # já preso
    nada(m, antes, n)
    for x in (c, v, "0" * 22):  # último nível; travada; inexistente
        with pytest.raises(P.ParedeInvalida):
            P.mudar(m.s, m.h, x, topo_preso=True)
    nada(m, antes, n)
    P.mudar(m.s, m.h, g, topo_preso=False)
    um_passo(m, antes, "Editar parede")
    assert reg(m, g) is None and alt(m, g) == pytest.approx(3.0 * k, abs=1e-6 * k), "volta a fixa e mantém o Depth"
    antes, n = m.foto(), passos(m)
    P.mudar(m.s, m.h, g, topo_preso=False)
    nada(m, antes, n)
    valido(m.f)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_niveis_recalculam_o_topo(novo, esquema, unidade):
    N, m = _nv(), novo(esquema, unidade)
    k, g, h = m.k, parede(m, preso=True), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    c, t = nivel(m.f, "Cobertura").GlobalId, nivel(m.f, "Térreo").GlobalId
    antes = m.foto()
    r = aplicar(m, N.MudarCota(c, 3.5 * k, False))
    um_passo(m, antes, "Editar níveis")
    assert alt(m, g) == pytest.approx(3.5 * k, abs=1e-6 * k) and alt(m, h) == pytest.approx(2.8 * k, abs=1e-6 * k) and g in r.alterados
    plano = [N.Inserir(t, True, "Mezanino", 1.5 * k), N.Renomear(c, "Telhado")]
    assert N.previa(m.f, plano, lateral=m.lat)[3:] == ((), ())
    antes = m.foto()
    r = aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert reg(m, g) == REG(m, "Telhado") and g not in r.alterados, "inserir e renomear não mudam o vínculo nem o Depth (decisão 18)"
    antes = m.foto()
    aplicar(m, N.MudarCota(t, -1.0 * k, False))  # a base desce só ela: a parede estica
    um_passo(m, antes, "Editar níveis")
    assert alt(m, g) == pytest.approx(4.5 * k, abs=1e-6 * k) and alt(m, h) == pytest.approx(2.8 * k, abs=1e-6 * k)
    aplicar(m, N.MudarCota(t, 0.0, True))  # tudo sobe junto: altura igual
    assert alt(m, g) == pytest.approx(4.5 * k, abs=1e-6 * k) and _pa().ler(m.f, g).altura == pytest.approx(4.5, abs=1e-6)
    valido(m.f)


@pytest.mark.parametrize("modo", ["apagar junto", "mover para"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_apagar_nivel_do_topo_ou_da_base(novo, esquema, unidade, modo):  # §3.3
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, c, t = m.k, nivel(m.f, "Cobertura").GlobalId, nivel(m.f, "Térreo").GlobalId
    aplicar(m, N.Inserir(c, True, "Ático", 6.0 * k))
    a, b, x = parede(m, "Cobertura", preso=True), parede(m, preso=True), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    plano = [N.Apagar(c, t if modo == "mover para" else None)]
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    assert pv.soltas == ((b, NOME),) and pv.invertidas == (), "a prévia avisa quem deixa de acompanhar"
    assert N.previa(m.f, plano)[3:] == ((), ())
    nada(m, antes, n)
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert reg(m, b) is None and alt(m, b) == pytest.approx(3.0 * k, abs=1e-6 * k), "topo apagado: vira fixa com o Depth"
    assert reg(m, x) is None and alt(m, x) == pytest.approx(2.8 * k, abs=1e-6 * k)
    if modo == "apagar junto":
        assert m.lat.ids("paredes") == [] and not any(w.GlobalId == a for w in m.f.by_type("IfcWall")), "registro sai com a parede"
    else:
        ga = P.ler(m.f, a)
        assert (ga.nivel, ga.base) == (t, pytest.approx(3.0, abs=1e-6)) and reg(m, a) == REG(m, "Ático"), "base = diferença de cota"
        assert m.lat.ids("paredes") == [cod(a)] and alt(m, a) == pytest.approx(3.0 * k, abs=1e-6 * k)
        aplicar(m, N.MudarCota(nivel(m.f, "Ático").GlobalId, 7.0 * k, False))
        assert alt(m, a) == pytest.approx(4.0 * k, abs=1e-6 * k), "topo continua preso"
    valido(m.f)
