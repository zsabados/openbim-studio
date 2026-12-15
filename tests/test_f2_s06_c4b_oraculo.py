# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C4 parte b (tipo com peças travadas e peças importadas editáveis; spec §5 decisões 14 e 19 da S04, §7 T7).
API e escolhas gerais: docstring de c4a. Aqui:
  Seção mudada num tipo com peça travada (reconhecer_editavel_* = "travada") e continuar_travadas=False: TipoComTravadas
      (subclasse de EstruturaInvalida) ANTES de abrir a transação: arquivo intacto, sem passo, h._quebrado falso.
      `.travadas` = tupla de (guid, nome, nivel_guid, motivo), uma por travada: Name da peça, GlobalId do nível que a contém,
      motivo de reconhecer_editavel_*. Nome/material sem seção NÃO avisa: passo normal, a travada fica no tipo e igual.
  continuar_travadas=True: 1 passo. Nasce 1 tipo cópia "<nome antigo> (seção antiga)" (com acento, como a spec; nome já usado
      na mesma classe: " (seção antiga) 2", depois " 3"...; nome longo: o nome antigo é cortado para caber em 255) com a seção e o
      material ANTIGOS (listar_tipos_*: editavel=True). Toda travada passa à cópia e fica igual: mesmos vértices no mundo e mesmo
      motivo; IFC4: o Usage dela aponta o IfcMaterialProfileSet da cópia. O tipo original fica com a seção nova e só com as
      editáveis, regravadas. Sem travada: nenhuma cópia. Desfazer/Refazer exatos em 1 passo; validate 0 erros.
  Peça importada editável (Convenção A, perfil girado 90/180, extrusão para baixo, posição em cadeia): após editar a seção do
      tipo, ler_* devolve o Geo de antes só com a seção nova (largura no plano, altura na vertical: viga não deita, topo fica;
      pilar mantém centro, base, altura e giro) e a caixa de create_shape no mundo bate."""
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _sem_edit_placement, _verts, geop, geov, valido  # noqa: F401
from test_f2_s06_c2a2_oraculo import TODOS as PILARES
from test_f2_s06_c2a_oraculo import ESQ as ESQ2, H, _r4_r7, montar
from test_f2_s06_c2b2_oraculo import TODOS as VIGAS
from test_f2_s06_c2b_oraculo import BH, BW, montar_viga
from test_f2_s06_c4a_oraculo import ROT, abrir, caixa, ida_e_volta, igual, intacto, ler, listado, mats, passo, tipo_de

SUF = " (seção antiga)"
TRAV_P = ["R4_partes", "R5_abertura", "R6_mapeado", "R7_Clipping", "R10_incl_02rad", "R7_sem_rep"]
TRAV_V = ["R5_abertura", "R6_mapeado", "R7_Clipping", "R10_incl_02rad", "R11_roll_45"]
EDIT_P = ["R14_pl_absoluto", "R14_pl_intermediario", "R9_ext_baixo"]
EDIT_V = ["R10_conv_a", "R11_roll_90", "R11_roll_solid_180", "R9_ext_neg_z", "R14_pl_intermediario"]
NOVA = {"pilar": dict(largura=0.30, profundidade=0.55), "viga": dict(largura=0.25, altura=0.60)}


class _Bomba(BaseException):
    """BaseException: não é engolida pelo `except Exception` do motor."""


def verts(e):
    try:
        return _verts(e)
    except Exception:  # noqa: BLE001  corpo que o create_shape não monta: sem conferência de vértices
        return None


def rec(f, g):
    E = _es()
    return (E.reconhecer_editavel_viga if f.by_guid(g).is_a("IfcBeam") else E.reconhecer_editavel_pilar)(f, g)


def montar_cls(novo, cls, caso, esquema, unidade):  # peça do caso + 1 editável do mesmo tipo no Térreo
    E = _es()
    if cls == "viga":
        m, alvo, _ = montar_viga(novo, caso, esquema, unidade, VIGAS)
        T = tipo_de(m.f, alvo).GlobalId
        ed = E.criar_viga(m.s, m.h, geov(m, "Térreo", p1=(0., 0.), p2=(0., 4.), largura=BW, altura=BH, tipo=T))
        return m, alvo, T, ed, E.editar_tipo_viga
    m, alvo, _ = montar(novo, caso, esquema, unidade, PILARES)
    T = tipo_de(m.f, alvo).GlobalId
    ed = E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(-3., 1.), altura=H, tipo=T))
    return m, alvo, T, ed, E.editar_tipo_pilar


def recusa_travadas(m, fn, T, esperadas, monkeypatch, **kw):
    E, antes, n = _es(), m.foto(), len(m.h._lh)

    def bomba(*a, **k):
        raise _Bomba("transação aberta antes do aviso de travadas")
    with monkeypatch.context() as mp:
        mp.setattr(m.h, "transacao", bomba)
        with pytest.raises(E.TipoComTravadas) as exc:
            fn(m.s, m.h, T, **kw)
    assert isinstance(exc.value, E.EstruturaInvalida)
    intacto(m, antes, n)
    assert isinstance(exc.value.travadas, tuple) and all(isinstance(t, tuple) and len(t) == 4 for t in exc.value.travadas)
    assert set(exc.value.travadas) == esperadas, exc.value.travadas
    with pytest.raises(E.TipoComTravadas):  # continuar_travadas=False explícito: igual
        fn(m.s, m.h, T, continuar_travadas=False, **kw)
    intacto(m, antes, n)


@pytest.mark.parametrize("cls,caso,esquema,unidade", [pytest.param(c, x, e, u, id=f"{c}-{x}-{e}") for c, casos, tab in (
    ("pilar", TRAV_P, PILARES), ("viga", TRAV_V, VIGAS)) for x in casos for e, u in ESQ2 if tab[x][-1] in (False, e, u)])
def test_travada_avisa_e_vai_para_copia(novo, monkeypatch, cls, caso, esquema, unidade):
    m, alvo, T, ed, fn = montar_cls(novo, cls, caso, esquema, unidade)
    f, g = m.f, alvo.GlobalId
    r0, t0, ge, v0 = rec(f, g), listado(m, cls, T), ler(f, ed), verts(alvo)
    assert r0.estado == "travada" and rec(f, ed) == ("editavel", None), "montagem"
    cont = next(r.RelatingStructure.GlobalId for r in alvo.ContainedInStructure)
    recusa_travadas(m, fn, T, {(g, alvo.Name, cont, r0.motivo)}, monkeypatch, **NOVA[cls])
    n_tipos = len(f.by_type("IfcBeamType" if cls == "viga" else "IfcColumnType"))
    antes, depois, _ = passo(m, fn, T, ROT[cls], nome="Novo", material="Aço")  # sem seção: não avisa, não copia
    assert tipo_de(f, alvo).GlobalId == T and rec(f, g) == r0 and len(f.by_type("IfcBeamType" if cls == "viga" else "IfcColumnType")) == n_tipos
    ida_e_volta(m, antes, depois)
    from test_f2_s03_c2_oraculo import mover
    mover(m, True)
    antes, depois, r = passo(m, fn, T, ROT[cls], continuar_travadas=True, **NOVA[cls])
    cp = tipo_de(f, alvo)
    assert cp.GlobalId != T and cp.Name == t0.nome + SUF, cp.Name
    assert len(f.by_type("IfcBeamType" if cls == "viga" else "IfcColumnType")) == n_tipos + 1
    assert listado(m, cls, cp.GlobalId) == t0._replace(guid=cp.GlobalId, nome=t0.nome + SUF), "cópia sem a seção ou o material antigos"
    assert listado(m, cls, T) == t0._replace(**NOVA[cls])
    assert rec(f, g) == r0, "a travada mudou de estado ou de motivo"
    if v0 is not None:
        assert numpy.allclose(verts(alvo), v0, atol=1e-6), "a travada mudou de forma"
    if esquema == "IFC4":
        [cps] = mats(cp)
        assert all(u.ForProfileSet == cps for u in mats(alvo) if u.is_a("IfcMaterialProfileSetUsage")), "Usage da travada não segue a cópia"
    assert tipo_de(f, f.by_guid(ed)).GlobalId == T and ed in r.alterados
    g1 = ge._replace(**NOVA[cls])
    igual(ler(f, ed), g1)
    caixa(m, f.by_guid(ed), g1)
    ida_e_volta(m, antes, depois)
    if caso in ("R4_partes", "R5_abertura", "R7_Clipping", "R10_incl_02rad"):
        valido(f)
    n = len(m.h._lh)
    passo(m, fn, T, ROT[cls], **{k: v * 1.2 for k, v in NOVA[cls].items()})  # sem travadas no tipo: sem aviso, sem cópia nova
    assert len(m.h._lh) == n + 1 and len(f.by_type("IfcBeamType" if cls == "viga" else "IfcColumnType")) == n_tipos + 1


@pytest.mark.parametrize("cls,caso,esquema,unidade", [pytest.param(c, x, e, u, id=f"{c}-{x}-{e}") for c, casos, tab in (
    ("pilar", EDIT_P, PILARES), ("viga", EDIT_V, VIGAS)) for x in casos for e, u in ESQ2 if tab[x][-1] in (False, e, u)])
def test_importada_editavel_nao_deita(novo, cls, caso, esquema, unidade):
    m, alvo, T, ed, fn = montar_cls(novo, cls, caso, esquema, unidade)
    g = alvo.GlobalId
    assert rec(m.f, g) == ("editavel", None), "montagem"
    g0 = ler(m.f, g)
    antes, depois, r = passo(m, fn, T, ROT[cls], **NOVA[cls])
    assert g in r.alterados and rec(m.f, g) == ("editavel", None)
    g1 = g0._replace(**NOVA[cls])
    igual(ler(m.f, g), g1)
    caixa(m, alvo, g1)
    ida_e_volta(m, antes, depois)
    valido(m.f)


def _travar(m, gid):
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        _r4_r7(m, m.f.by_guid(gid), m.k, "abertura")


NOMES = {"um": ("P", ["P" + SUF], "P" + SUF + " 2"), "dois": ("P", ["P" + SUF, "P" + SUF + " 2"], "P" + SUF + " 3"),
         "outra_classe": ("P", [], "P" + SUF), "longo": ("N" * 250, [], "N" * (255 - len(SUF)) + SUF),
         "longo_um": ("N" * 255, ["N" * (255 - len(SUF)) + SUF], "N" * (255 - len(SUF) - 2) + SUF + " 2")}


@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("caso", list(NOMES))
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_nome_da_copia(novo, esquema, unidade, caso, cls):
    E, m = _es(), abrir(novo, esquema, unidade)
    nome, ocupados, esperado = NOMES[caso]
    if cls == "viga":
        nt = lambda n: E.criar_tipo_viga(m.s, m.h, n, BW, BH, "Concreto")  # noqa: E731
        T = nt(nome)
        gs = [E.criar_viga(m.s, m.h, geov(m, "Térreo", p1=(0., y), p2=(4., y), largura=BW, altura=BH, tipo=T)) for y in (0., 3.)]
        fn, outra = E.editar_tipo_viga, lambda n: E.criar_tipo_pilar(m.s, m.h, n, "retangular", "Aço", largura=.3, profundidade=.3)  # noqa: E731
    else:
        nt = lambda n: E.criar_tipo_pilar(m.s, m.h, n, "retangular", "Concreto", largura=.25, profundidade=.40)  # noqa: E731
        T = nt(nome)
        gs = [E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(x, 0.), tipo=T)) for x in (0., 3.)]
        fn, outra = E.editar_tipo_pilar, lambda n: E.criar_tipo_viga(m.s, m.h, n, .2, .4, "Aço")  # noqa: E731
    for n in ocupados:
        nt(n)
    if caso == "outra_classe":
        outra("P" + SUF)
    _travar(m, gs[0])
    passo(m, fn, T, ROT[cls], continuar_travadas=True, **NOVA[cls])
    cp = tipo_de(m.f, m.f.by_guid(gs[0]))
    assert cp.Name == esperado and len(cp.Name) <= 255, (len(cp.Name), cp.Name[-30:])
    assert tipo_de(m.f, m.f.by_guid(gs[1])).GlobalId == T and m.f.by_guid(T).Name == nome
    valido(m.f)
