# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C4 parte c (recusas e rede de editar_tipo_*; spec §3, §5 passo 1). API e escolhas: docstring de c4a.
Recusa = EstruturaInvalida ANTES de abrir `historico.transacao` (nunca outra exceção, nunca HistoricoQuebrado): arquivo intacto,
  sem passo, h._quebrado falso; o histórico segue usável. Recusados: tipo não texto, inexistente ou de outra classe; nome ou
  material vazio, só espaço, > 255, com caractere de controle, U+2028 ou surrogate, não texto; nome de outro tipo da mesma
  classe (com ou sem espaços); medida fora de [0.05, 5.00], NaN, ±Inf, bool, texto, overflow; forma fora de
  "retangular"/"circular"; medida da outra forma (diametro em retangular, largura/profundidade em circular); troca de forma sem
  as medidas da forma nova. Nome igual ao de um tipo da OUTRA classe é aceito.
Tipo sem seção legível (listar_tipos_* editavel=False: IfcMaterialProfileSet com 2 perfis, sem material, OBIM_Secao ausente
  ou com medida em texto) e tipo IFC4 com Position do perfil de Location nula (como c3e/c3f) recusa também só nome/material (escolha mínima: o motor
  não edita tipo que não sabe ler).
Rede: exceção inesperada (RuntimeError, KeyError, ZeroDivisionError) dentro do motor, inclusive na transação (remove_deep2,
  1ª `entidade.Attr = x`, get_local_placement) -> EstruturaInvalida com arquivo intacto, ou passo normal sem a injeção."""
import ifcopenshell
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _sem_edit_placement  # noqa: F401
from test_f2_s06_c2a3_oraculo import _com_limite
from test_f2_s06_c2a_oraculo import ESQ as ESQ2, raiz
from test_f2_s06_c4a_oraculo import ROT, abrir, cena, intacto, mats, passo

NAN, INF = float("nan"), float("inf")
_MIX = next(c for c in ifcopenshell.entity_instance.__mro__ if "__setattr__" in c.__dict__ and c is not object)
TXT_RUIM = ["", "   ", "a" * 256, "a\x00b", "a\x1fb", "a b", "a\ud800", 3, b"x"]
MED_RUIM = [0.049, 5.01, -0.3, 0.0, NAN, INF, -INF, True, "0.3", 1e308 * 10, 10 ** 400]


class _Bomba(BaseException):
    """BaseException: não é engolida pelo `except Exception` do motor."""


def recusa(m, fn, tipo, **kw):
    E, antes, n = _es(), m.foto(), len(m.h._lh)
    with pytest.raises(E.EstruturaInvalida):
        _com_limite(lambda: fn(m.s, m.h, tipo, **kw), 5.0)
    intacto(m, antes, n)


def ruins(cls, forma, T, B, outro, extra):
    kws = [dict(tipo=x) for x in (None, 3, "nao-existe-0000000000x", outro, extra)]
    kws += [{c: v} for c in ("nome", "material") for v in TXT_RUIM] + [dict(nome="B"), dict(nome=" B  ", material="Aço")]
    med = ("largura", "altura") if cls == "viga" else (("diametro",) if forma == "circular" else ("largura", "profundidade"))
    kws += [{c: v} for c in med for v in MED_RUIM] + [dict(nome="Novo", **{med[0]: 9.0})]
    if cls == "pilar":
        kws += [dict(forma=x) for x in ("quadrada", "Circular", 1)]
        kws += ([dict(largura=0.3), dict(profundidade=0.3), dict(forma="retangular", largura=0.3), dict(forma="retangular", largura=.3, profundidade=.3, diametro=.3)]
                if forma == "circular" else
                [dict(diametro=0.3), dict(forma="circular"), dict(forma="circular", diametro=.3, largura=.3), dict(forma="circular", largura=.3, profundidade=.3)])
    return kws


@pytest.mark.parametrize("cls,forma", [("pilar", "retangular"), ("pilar", "circular"), ("viga", "retangular")])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_entradas_recusadas_antes_da_transacao(novo, monkeypatch, esquema, unidade, cls, forma):
    E, m = _es(), abrir(novo, esquema, unidade)
    fn, T, B, ps = cena(m, cls, forma)
    outro = (E.criar_tipo_pilar(m.s, m.h, "X", "retangular", "Aço", largura=.2, profundidade=.2) if cls == "viga"
             else E.criar_tipo_viga(m.s, m.h, "X", .2, .4, "Aço"))
    extra = nivel(m.f, "Térreo").GlobalId

    def bomba(*a, **k):
        raise _Bomba("transação aberta antes de validar")
    for kw in ruins(cls, forma, T, B, outro, extra):
        tipo = kw.pop("tipo", T)
        with monkeypatch.context() as mp:
            mp.setattr(m.h, "transacao", bomba)
            try:
                recusa(m, fn, tipo, **kw)
            except _Bomba:
                pytest.fail(f"abriu a transação antes de recusar {kw}")
            except BaseException as e:
                if isinstance(e, AssertionError):
                    raise AssertionError(f"{kw!r}: {e}") from e
                pytest.fail(f"{kw!r}: exceção crua {e!r}")
    passo(m, fn, T, ROT[cls], nome="X")  # nome de tipo da outra classe vale
    assert m.f.by_guid(T).Name == "X"


def _estragar(m, cls, qual):
    E, f = _es(), m.f
    T = (E.criar_tipo_viga(m.s, m.h, "T", .2, .4, "Concreto") if cls == "viga"
         else E.criar_tipo_pilar(m.s, m.h, "T", "retangular", "Concreto", largura=.25, profundidade=.40))
    tp = f.by_guid(T)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        if qual == "sem_material":
            return raiz(f, "IfcBeamType" if cls == "viga" else "IfcColumnType", Name="Nu", PredefinedType="NOTDEFINED").GlobalId
        if qual == "location_nula":
            pos = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0)))
            mats(tp)[0].MaterialProfiles[0].Profile.Position = pos
            pos.Location = None
        elif qual == "dois_perfis":
            mps = mats(tp)[0]
            mp = mps.MaterialProfiles[0]
            mps.MaterialProfiles = [mp, f.createIfcMaterialProfile("b", None, mp.Material, mp.Profile, None, None)]
        elif qual == "sem_secao":
            tp.HasPropertySets = None
        else:  # medida em texto
            ps = tp.HasPropertySets[0]
            q = next(p for p in ps.HasProperties if p.Name == "Largura")
            q.NominalValue = f.createIfcLabel("25")
    return T


@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("qual,esquema,unidade", [("location_nula", "IFC4", "MILLIMETRE"), ("dois_perfis", "IFC4", "METRE"),
                                                  ("sem_material", "IFC4", "MILLIMETRE"), ("sem_material", "IFC2X3", "METRE"),
                                                  ("sem_secao", "IFC2X3", "METRE"), ("texto", "IFC2X3", "MILLIMETRE")])
def test_tipo_ilegivel_recusa(novo, cls, qual, esquema, unidade):
    E, m = _es(), abrir(novo, esquema, unidade)
    T = _estragar(m, cls, qual)
    lst = E.listar_tipos_viga if cls == "viga" else E.listar_tipos_pilar
    assert qual == "location_nula" or not next(t for t in lst(m.f) if t.guid == T).editavel, "montagem"
    fn = E.editar_tipo_viga if cls == "viga" else E.editar_tipo_pilar
    for kw in (dict(nome="Outro"), dict(material="Aço"), dict(largura=0.3), dict(largura=0.3, continuar_travadas=True)):
        recusa(m, fn, T, **kw)


@pytest.mark.parametrize("exc", [RuntimeError("x"), KeyError("k"), ZeroDivisionError("z")], ids=lambda e: type(e).__name__)
@pytest.mark.parametrize("onde", ["remove_deep2", "escrita_1x", "get_local_placement"])
@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_rede_excecao_inesperada(novo, esquema, unidade, cls, onde, exc):
    from openbim_app import transacao as T
    E, m = _es(), abrir(novo, esquema, unidade)
    fn, tp, _B, _ps = cena(m, cls)
    kw = dict(largura=0.33, material="Aço")
    dono, nome = {"remove_deep2": (UE, "remove_deep2"), "get_local_placement": (U, "get_local_placement"),
                  "escrita_1x": (_MIX, "__setattr__")}[onde]
    orig, vez = getattr(dono, nome), []

    def explode(*a, **k):
        if onde == "escrita_1x" and vez:
            return orig(*a, **k)
        vez.append(1)
        raise exc
    antes, n = m.foto(), len(m.h._lh)
    setattr(dono, nome, explode)
    try:
        r = _com_limite(lambda: fn(m.s, m.h, tp, **kw), 5.0)
    except E.EstruturaInvalida:
        r = None
    except BaseException as e:
        setattr(dono, nome, orig)
        pytest.fail(f"exceção crua escapou: {e!r}")
    finally:
        setattr(dono, nome, orig)
    if r is None:
        intacto(m, antes, n)
    else:
        assert isinstance(r, T.Resumo) and not vez, "a injeção disparou e mesmo assim gravou"
    passo(m, fn, tp, ROT[cls], largura=0.35)
