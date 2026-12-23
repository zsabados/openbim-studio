# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C3: IFC2X3 de outro programa com a própria ocorrência de estilo como item: apagar a vista não pode quebrar."""
import openbim_app.vistas_ifc as V
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover, novo  # noqa: F401  (fixture)
from test_f2_s11_c1_oraculo import area, forma, montar


def test_ocorrencia_como_item(novo):  # noqa: F811
    c = montar(novo, "IFC2X3")
    g = area(c, c.cob)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        d, _, fa = forma(c.f, g)
        d.Representation.Representations[0].Items = [next(i for i in c.f.get_inverse(fa) if i.is_a("IfcStyledItem"))]
    antes = c.m.foto()
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        V.apagar_vista(c.f, c.cob)
    assert not c.f.by_type("IfcAnnotationFillArea") and not c.f.by_type("IfcAnnotationFillAreaOccurrence")
    mover(c.m, True)
    assert R.diferencas(antes, c.m.foto()) == []
