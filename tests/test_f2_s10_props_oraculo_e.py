# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-E (Opus; só o Opus edita): textos da peça e lista de tipos do projeto.
Campos `nome` (Name), `descricao` (Description) e `observacoes` em `propriedades_edicao`; valem também em peça travada e em lote misto.
Observações: propriedade `Observacoes` (IfcText) no Pset próprio `OBIM_Observacoes`; texto vazio apaga o Pset. Descrição vazia = None.
nome: 1 a 255 caracteres, sem espaços nas pontas; vazio recusa. Nome repetido em peça pode.
Módulo novo `openbim_app.tipos_projeto`:
  TipoProjeto(guid, classe, nome, usos)   classe: parede, porta, janela, piso, forro, rodape, pilar, viga
  listar(arquivo) -> [TipoProjeto]        ordem: classe como acima, depois nome; usos = peças do tipo
  duplicar(sessao, historico, guid) -> guid novo   nome "X (cópia)", "X (cópia 2)"...; mesmo material, medidas e Psets; sem peças
  renomear(sessao, historico, guid, nome) -> Resumo | None   repetido na mesma classe ou vazio: TipoInvalido(ValueError)"""
import ifcopenshell.util.element as UE
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import esquadrias as ES, estrutura as ET, forros as FO, paredes as PA, pisos as PI, rodapes as RO
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _w
from test_f2_s10_props_oraculo import ESQ, esquadria, geo, ler, mudar, pe, pilar, piso, recusa, um_passo


def _tp():
    from openbim_app import tipos_projeto
    return tipos_projeto


@ESQ
def test_textos_em_lote_um_passo(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, c = _w(x, A), pilar(x)
    assert (ler(x, a)["descricao"].valor, ler(x, a)["observacoes"].valor) == ("", "")
    antes = x.foto()
    mudar(x, (a, c), nome=" Fachada ", descricao="Pintar", observacoes="Ver com o cliente")
    for g in (a, c):
        e = x.f.by_guid(g)
        assert (e.Name, e.Description) == ("Fachada", "Pintar")
        assert UE.get_psets(e)["OBIM_Observacoes"]["Observacoes"] == "Ver com o cliente"
    assert ler(x, a, c)["observacoes"].valor == "Ver com o cliente"
    um_passo(x, antes)
    mudar(x, a, observacoes="Só esta")  # a outra não muda junto
    assert ler(x, c)["observacoes"].valor == "Ver com o cliente" and ler(x, a, c)["observacoes"].valor is pe().VARIOS
    mudar(x, (a, c), descricao="", observacoes="")
    assert x.f.by_guid(a).Description is None and "OBIM_Observacoes" not in UE.get_psets(x.f.by_guid(a))
    assert not [p for p in x.f.by_type("IfcPropertySet") if p.Name == "OBIM_Observacoes"]


def test_nome_vazio_recusa_e_travada_aceita_texto(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    recusa(x, pe().PropriedadeInvalida, a, nome="  ")
    recusa(x, pe().PropriedadeInvalida, a, nome="x" * 256)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="estraga"):
        op = PA._rel(x.f, "IfcOpeningElement", Name="v")
        PA._rel(x.f, "IfcRelVoidsElement", RelatingBuildingElement=x.f.by_guid(a), RelatedOpeningElement=op)
    assert ler(x, a)["nome"].editavel and not ler(x, a)["altura"].editavel
    mudar(x, a, nome="Muro")
    assert x.f.by_guid(a).Name == "Muro"


def _projeto(novo, *v):
    x = _abrir(novo, *v)
    a, _b = _w(x, A), _w(x, B)
    esquadria(x, a, 1.0), esquadria(x, a, 3.0, ES.FABRICA_JANELAS[0])
    pilar(x), piso(x)
    ET.criar_tipo_viga(x.s, x.h, "Viga 15x40", 0.15, 0.4, "Concreto")
    FO.criar_tipo(x.s, x.h, "Gesso", (("Gesso", 0.0125, "acabamento"),))
    RO.criar(x.s, x.h, [RO.face_da_parede(x.f, a, (2.0, 1.0))], fabrica=RO.TIPOS_FABRICA[1])
    return x, a


@ESQ
def test_listar_duplicar_todas_as_classes(novo, esq, un, k):  # noqa: F811
    T = _tp()
    x, a = _projeto(novo, esq, un, k)
    ts = T.listar(x.f)
    assert [(t.classe, t.usos) for t in ts] == [("parede", 2), ("porta", 1), ("janela", 1), ("piso", 1), ("forro", 0),
                                               ("rodape", 1), ("pilar", 1), ("viga", 0)]
    antes = x.foto()
    c = T.duplicar(x.s, x.h, ts[0].guid)
    um_passo(x, antes)
    assert PA._esp(x.f, x.f.by_guid(c)) == pytest.approx(0.15) and geo(x, a).tipo == ts[0].guid
    novos = {t.classe: T.duplicar(x.s, x.h, t.guid) for t in ts}
    depois = {t.guid: t for t in T.listar(x.f)}
    for t in ts:
        d = depois[novos[t.classe]]
        assert d.classe == t.classe and d.usos == 0 and d.nome == f"{t.nome} (cópia{' 2' if t.classe == 'parede' else ''})"
    for cat, lista in (("porta", ES.listar_tipos(x.f, "porta")), ("janela", ES.listar_tipos(x.f, "janela")),
                       ("piso", PI.listar_tipos(x.f)), ("forro", FO.listar_tipos(x.f)),
                       ("pilar", ET.listar_tipos_pilar(x.f)), ("viga", ET.listar_tipos_viga(x.f))):
        orig, cop = (next(t for t in lista if t.guid == g) for g in (next(t.guid for t in ts if t.classe == cat), novos[cat]))
        ini = 3 if cat in ("porta", "janela") else 2
        assert tuple(orig)[ini:] == tuple(cop)[ini:] and cop.editavel, cat


@ESQ
def test_editar_a_copia_nao_mexe_no_original(novo, esq, un, k):  # noqa: F811
    T = _tp()
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    t = geo(x, a).tipo
    c = T.duplicar(x.s, x.h, t)
    PA.editar_tipo(x.s, x.h, c, "Parede 30 cm", 0.30, "Tijolo")
    assert PA._esp(x.f, x.f.by_guid(t)) == pytest.approx(0.15) and PA._esp(x.f, x.f.by_guid(c)) == pytest.approx(0.30)
    assert PA._camada(x.f.by_guid(t))[1].Material.Name == "Alvenaria" and geo(x, a).espessura == pytest.approx(0.15)


def test_renomear(novo):  # noqa: F811
    T = _tp()
    x = _abrir(novo)
    a = _w(x, A)
    p = esquadria(x, a, 2.0)
    t = geo(x, a).tipo
    antes = x.foto()
    T.renomear(x.s, x.h, t, " Externa ")
    assert x.f.by_guid(t).Name == "Externa"
    um_passo(x, antes)
    assert T.renomear(x.s, x.h, t, "Externa") is None
    T.renomear(x.s, x.h, ES.ler(x.f, p).tipo, "Externa")  # outra classe: pode
    c = T.duplicar(x.s, x.h, t)
    for ruim in ("Externa", "", "  ", "x" * 256):
        with pytest.raises(T.TipoInvalido):
            T.renomear(x.s, x.h, c, ruim)
    with pytest.raises(T.TipoInvalido):
        T.duplicar(x.s, x.h, a)
