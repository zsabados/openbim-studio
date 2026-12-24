# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C2: copiar mantém o tipo gravado que este programa não conhece (arquivo de versão mais nova)."""
import openbim_app.desenho2d as D
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s11_c1_oraculo import area, montar


def test_copia_tipo_desconhecido(novo):  # noqa: F811
    c = montar(novo)
    g = area(c, c.p1)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        next(p for p in c.f.by_type("IfcPropertySingleValue") if p.Name == "Type" and p.NominalValue.wrappedValue == "solido"
             ).NominalValue = c.f.createIfcLabel("xadrez")
        ps = next(p for p in c.f.by_type("IfcPropertySet") if p.Name == D.PSET)
        ps.HasProperties = (*ps.HasProperties, c.f.create_entity("IfcPropertySingleValue", Name="Versao", NominalValue=c.f.createIfcInteger(2)))
    [n] = D.copiar_desenhos(c.m.s, c.m.h, [g], (1.0, 0.0))
    ps = D.UE.get_psets(c.f.by_guid(n))[D.PSET]
    assert (ps["Type"], ps["Versao"]) == ("xadrez", 2)
