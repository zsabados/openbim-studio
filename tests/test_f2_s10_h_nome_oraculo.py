# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-H (Opus; só o Opus edita). Regra do PO (2026-12-23): renomear o tipo renomeia as peças que têm o nome do tipo,
em todos os editores (parede, porta, janela, piso) e na janela "Editar tipo de porta/janela"; peça com nome próprio não muda.
Tudo num passo só (um desfazer volta tipo, peças e vãos). O vão "Vão <nome do tipo>" acompanha, como em `tipos_projeto.renomear`."""
import pytest
from PySide6.QtWidgets import QApplication
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import esquadrias as ES, paredes as PA, pisos as PI
from openbim_app.dialogo_tipo_esquadria import DialogoTipoEsquadria
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, ESQ as ESQUEMAS, _abrir, _w
from test_f2_s10_props_oraculo import esquadria, mudar, piso, um_passo

ESQ = pytest.mark.parametrize("esq,un,k", ESQUEMAS)
CAT = pytest.mark.parametrize("fab", [ES.FABRICA_PORTAS[1], ES.FABRICA_JANELAS[1]], ids=["porta", "janela"])


def _nomes(x, *gs):
    return [x.f.by_guid(g).Name for g in gs]


def _vaos(x, *gs):
    return [x.f.by_guid(g).FillsVoids[0].RelatingOpeningElement.Name for g in gs]


def _tipo(x, g):
    e = x.f.by_guid(g)
    [t] = [r.RelatingType for r in x.f.by_type("IfcRelDefinesByType") if e in r.RelatedObjects]
    return t.GlobalId


def _tres(x, fab):
    """Duas peças do tipo (a 2ª com nome próprio) e uma de outro tipo."""
    a, b = _w(x, A), _w(x, B)
    outra = next(f for f in (ES.FABRICA_PORTAS if fab in ES.FABRICA_PORTAS else ES.FABRICA_JANELAS) if f[0] != fab[0])
    p, q, r = esquadria(x, a, 1.0, fab), esquadria(x, a, 3.0, fab), esquadria(x, b, 1.5, outra)
    mudar(x, q, nome="Entrada")
    assert _nomes(x, p, q, r) == [fab[0], "Entrada", outra[0]]
    return p, q, r


@ESQ
@CAT
@pytest.mark.parametrize("medida", [{}, {"largura": 0.9}], ids=["so_nome", "nome_e_largura"])
def test_porta_e_janela(novo, esq, un, k, fab, medida):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    p, q, r = _tres(x, fab)
    t, antes = _tipo(x, p), x.foto()
    [nome_r], (vao_q, vao_r) = _nomes(x, r), _vaos(x, q, r)
    assert ES.editar_tipo(x.s, x.h, t, nome="Tipo novo", **medida) is not None
    assert _nomes(x, t, p, q) == ["Tipo novo", "Tipo novo", "Entrada"]
    assert _nomes(x, r) == [nome_r] and _vaos(x, r) == [vao_r], "peça de outro tipo não muda"
    assert _vaos(x, p) == ["Vão Tipo novo"]
    assert _vaos(x, q) == ["Vão Tipo novo" if vao_q == f"Vão {fab[0]}" else vao_q]
    if medida:
        assert [ES.ler(x.f, g).largura for g in (p, q)] == pytest.approx([0.9, 0.9], abs=1e-6)
    um_passo(x, antes)


@CAT
def test_so_medida_nao_mexe_em_nome(novo, fab):  # noqa: F811
    x = _abrir(novo)
    p, q, r = _tres(x, fab)
    antes = _nomes(x, p, q, r), _vaos(x, p, q, r)
    ES.editar_tipo(x.s, x.h, _tipo(x, p), largura=0.9)
    assert (_nomes(x, p, q, r), _vaos(x, p, q, r)) == antes


@CAT
@pytest.mark.parametrize("esq,un,k", [ESQUEMAS[0], ESQUEMAS[3]])
def test_janela_editar_tipo(novo, esq, un, k, fab):  # noqa: F811
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    x = _abrir(novo, esq, un, k)
    p, q, _ = _tres(x, fab)
    t, antes = _tipo(x, p), x.foto()
    d = DialogoTipoEsquadria(x.s, x.h, "porta" if fab in ES.FABRICA_PORTAS else "janela", ("m", 1.0, 2), tipo=t,
                             avisar=pytest.fail, confirmar=lambda _l: pytest.fail("nada travado"))
    d.edt_nome.setText("Tipo novo")
    assert d.ok() is True and d.resumo is not None
    assert _nomes(x, t, p, q) == ["Tipo novo", "Tipo novo", "Entrada"]
    um_passo(x, antes)


@ESQ
@pytest.mark.parametrize("editor", ["simples", "camadas"])
def test_parede(novo, esq, un, k, editor):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, ((0.0, 5.0), (4.0, 5.0)))
    c = _w(x, ((0.0, 9.0), (4.0, 9.0)), esp=0.2)
    mudar(x, b, nome="Muro")
    t, antes = _tipo(x, a), x.foto()
    assert _tipo(x, b) == t != _tipo(x, c)
    if editor == "simples":
        PA.editar_tipo(x.s, x.h, t, "Externa", 0.15, "Alvenaria")
    else:
        PA.editar_tipo_camadas(x.s, x.h, t, nome="Externa")
    assert _nomes(x, t, a, b, c) == ["Externa", "Externa", "Muro", "Parede 20 cm"]
    um_passo(x, antes)


@ESQ
def test_piso(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = piso(x)
    t = _tipo(x, a)
    reg = PI.Regiao(((30.0, 0.0), (34.0, 0.0), (34.0, 3.0), (30.0, 3.0)), ())
    b = PI.criar(x.s, x.h, PI.GeoPiso(PI.ler(x.f, a).nivel, (reg,), 0.0, t, False))
    mudar(x, b, nome="Deck")
    antes = x.foto()
    PI.editar_tipo(x.s, x.h, t, nome="Porcelanato")
    assert _nomes(x, t, a, b) == ["Porcelanato", "Porcelanato", "Deck"]
    um_passo(x, antes)
