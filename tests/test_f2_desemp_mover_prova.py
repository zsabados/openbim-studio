# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP mover, prova no filho: peca pesada mexida num parcial volta refinavel (sem `so_ids` nem `motor_visivel`)."""
import ifcopenshell.api
from s05_conteudo_aux import _limpa  # noqa: F401  (autouse)
from s06_t18a_aux import modelo_denso

import obim_geometria.local as L
from openbim_app.desenho.planta import gerar_planta
from openbim_app.desenho.refino import refinar_pesados


def test_peca_pesada_mexida_no_parcial_refina(tmp_path):
    f, g, v, mov, _p = modelo_denso(24)
    ifcopenshell.api.run("root.remove_product", f, product=f.by_guid(g["Xb0"]))  # baixa e solta: sem ela a prova passa
    arquivo = tmp_path / "m.ifc"
    f.write(str(arquivo))
    p = gerar_planta(f, v, caminho_ifc=arquivo, executor=L.executar, motor_visivel=True, pesados="silhueta",
                     limiar_pesado=50, so_guids=[mov.GlobalId])
    assert p.so_guids is not None, "tem de ser parcial"
    assert p.selecao.ids == (mov.id(),) and [d["guid"] for d in p.pesados] == [mov.GlobalId]
    assert "so_ids" not in p.pedido and "motor_visivel" not in p.pedido
    assert p.pedido["elementos"] == [[mov.id(), mov.GlobalId]] and p.motor_pecas == ()
    pedidos = []

    def executar(ped):
        pedidos.append(ped)
        return L.executar(ped)

    r = refinar_pesados(f, p.pedido, {"ok": True, "svg": p.svg, "pesados": [dict(d) for d in p.pesados]}, executor=executar)
    assert r["refinadas"] == [mov.GlobalId] and r["falhas_refino"] == [] and all("so_ids" not in q for q in pedidos)
