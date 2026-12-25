# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP mureta (so o autor do oraculo edita): peca baixa com o topo na altura do corte. Depois de mover, o desenho
parcial somado ao anterior e IGUAL ao inteiro do zero. Achado 1 de docs/state/reports/F2-DESEMP/revisao-opus-planta-junta.md.

Contas (metros). Parede: x 0 a 5, y 0 a 0,25, topo 3,00. Corte: piso 0,00 + 1,20 = 1,20 (com o piso em 12,50: 13,70).
Mureta de 1,00 x 0,40: nasce em x 1,00, y 0,25 (face na face da parede) e anda 1,50 em x: x 2,50 a 3,50, y 0,25 a 0,65.
Topo 1,20 toca o plano: contorno fechado, 1,00 + 0,40 + 1,00 + 0,40 = 2,80 de linha. Topo 1,21 passa do plano: o mesmo contorno.
Topos 1,195 (5 mm abaixo) e 1,18 (2 cm abaixo) nao chegam ao plano: sem linha."""
import ifcopenshell.api
import numpy as np
import pytest

import obim_geometria.local as L
import s06_t07_aux as X
import s06_t07b_aux as B
from openbim_app.desenho.planta import gerar_planta
from openbim_app.planta2d import completo
from s05_conteudo_aux import _limpa  # noqa: F401  (autouse)

RETANGULO = [((2.5, 0.25), (2.5, 0.65)), ((2.5, 0.25), (3.5, 0.25)), ((2.5, 0.65), (3.5, 0.65)), ((3.5, 0.25), (3.5, 0.65))]
OPCOES = {"pesados": "silhueta", "componentes": True, "motor_visivel": True, "sem_projecao": True}  # as da tela


def _segs(polis):
    """Segmentos sem ordem nem sentido, em 0,1 mm."""
    saida = []
    for p in polis:
        p = (np.round(np.asarray(p, float), 4) + 0.0).tolist()
        saida += [tuple(sorted((tuple(a), tuple(b)))) for a, b in zip(p, p[1:])]
    return sorted(saida)


class Casa:
    def __init__(self, pasta, topo, base, k):
        self.f, pavs, self.g = B.modelo("IFC4", base=base, k=k, n_pav=1, n_moveis=0, vaos=())
        # baixa e solta: com ela nunca ha parcial
        ifcopenshell.api.run("root.remove_product", self.f, product=self.f.by_guid(self.g["Xb0"]))
        self.k, self.arquivo = k, pasta / "m.ifc"
        self.m = X.caixa(self.f, "IfcFurniture", "Mureta", 1.0 * k, 0.25 * k, base * k, 1.0 * k, 0.4 * k, topo * k)
        X.conter(self.f, pavs[0], self.m)
        self.vista = B.planta(self.f, pavs[0])

    def mover(self, dx, dy):
        loc = self.m.ObjectPlacement.RelativePlacement.Location
        x, y, z = loc.Coordinates
        loc.Coordinates = (x + dx * self.k, y + dy * self.k, z)

    def gerar(self, **op):
        self.f.write(str(self.arquivo))
        p = gerar_planta(self.f, self.vista, caminho_ifc=self.arquivo, executor=L.executar, **OPCOES, **op)
        assert not p.incompleta
        return p, {g: (_segs(x.corte), _segs(x.vista)) for g, x in completo.ler(p.svg).grupos.items()}

    def passo(self, dx, dy):
        """(parcial, tela depois do parcial, inteiro do zero). Tela: troca so o que o parcial refez; sem prova, tudo."""
        _p, antes = self.gerar()
        self.mover(dx, dy)
        p, novo = self.gerar(so_guids=[self.m.GlobalId])
        tela = novo if p.so_guids is None else {**{g: v for g, v in antes.items() if g not in p.so_guids}, **novo}
        return p, tela, self.gerar()[1]


@pytest.mark.parametrize("base, k", [(0.0, 1.0), (12.5, 1000.0)], ids=["metro", "milimetro no alto"])
@pytest.mark.parametrize("topo, cortada", [(1.20, True), (1.195, False), (1.18, False), (1.21, True)],
                         ids=["no corte", "5 mm abaixo", "2 cm abaixo", "1 cm acima"])
def test_1_mureta_encostada_na_parede_parcial_igual_ao_inteiro(tmp_path, topo, cortada, base, k):
    c = Casa(tmp_path, topo, base, k)
    p, tela, inteiro = c.passo(1.5, 0.0)
    esperado = (RETANGULO, []) if cortada else None
    assert inteiro.get(c.m.GlobalId) == esperado, "referencia: o inteiro bate com a conta a mao"
    assert c.g["P0"] in inteiro, "referencia: a parede sai cortada"
    assert p.so_guids is not None and set(p.selecao.ids) <= {c.m.id()}, "a parede barra a mureta: tem de continuar parcial"
    assert tela.get(c.m.GlobalId) == esperado, "a mureta refeita no parcial"
    assert tela == inteiro


@pytest.mark.parametrize("topo", [1.20, 1.195, 1.18], ids=["no corte", "5 mm abaixo", "2 cm abaixo"])
def test_2_guarda_mureta_solta_continua_precisando_de_prova(tmp_path, topo):
    """Longe da parede (2 m), quem desenha a mureta no inteiro e o motor rapido: a prova nao pode ser dispensada perto do corte."""
    c = Casa(tmp_path, topo, 0.0, 1.0)
    p, tela, inteiro = c.passo(1.5, 2.0)
    assert p.so_guids is None and c.m.id() in p.motor_pecas, "sem prova: inteiro, com o motor"
    assert tela == inteiro
