# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mover parede estica as vizinhas: casos de parede estragada, fora do oráculo."""
import ifcopenshell.api.root

from openbim_app import paredes as PA
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _eixo, _w


def test_movida_com_vao_vazio_ainda_estica(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    with x.s.escrever() as esc, x.h.transacao(esc):
        f = esc.arquivo
        op = ifcopenshell.api.root.create_entity(f, ifc_class="IfcOpeningElement")
        f.createIfcRelVoidsElement(ifcopenshell.guid.new(), None, None, None, f.by_guid(a), op)
    PA.mover(x.s, x.h, [a], (0.0, 1.0, 0.0))
    _eixo(x, b, (4, 1), (4, -3))


def test_parede_estragada_no_nivel_nao_impede_mover(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    lixo = _w(x, ((10.0, 10.0), (13.0, 10.0)))
    with x.s.escrever() as esc, x.h.transacao(esc):
        f = esc.arquivo
        reps = f.by_guid(lixo).Representation.Representations
        next(r for r in reps if r.RepresentationIdentifier == "Axis").Items = ()
    assert PA.mover(x.s, x.h, [a], (0.0, 1.0, 0.0)) is not None
    _eixo(x, b, (4, 1), (4, -3))
