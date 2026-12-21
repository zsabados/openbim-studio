# SPDX-License-Identifier: AGPL-3.0-or-later
"""Revisao F2: rodape em coordenada do modelo, tipo recusado, cache de esquadria, carga inicial da planta e MM."""
import contextlib
import re
from types import SimpleNamespace as N

import pytest

from openbim_app import edicao, esquadrias as ES, paredes as PA
from openbim_app.painel_esquadria import PainelEsquadria
from openbim_app.planta2d import esquadria_ferramenta as EF, esquadria_opcoes, ligacao as L
from test_f2_bugs_po import DX, DY, _casa_com_porta, _lig, app  # noqa: F401
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07_m1_oraculo import _n0, _parede
from test_f2_v2d_c10b_oraculo import cena, enquadrar, erros, local, mover_mouse  # noqa: F401
from test_f2_v2d_c7_oraculo import _pastas_isoladas  # noqa: F401


def test_rodape_mostra_coordenada_do_modelo(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 20.0)
    mover_mouse(lig, *local((2.0, 2.0)))
    x, y = (float(v.replace(",", ".")) for v in re.findall(r"-?\d+,\d+", t.w.barra_estado._xy.text()))
    assert (x, y) == pytest.approx((2.0, 2.0), abs=0.3)


def test_tipo_recusado_volta_ao_atual_e_editar_tipo_so_com_tipo(app, novo, monkeypatch):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, _ = _parede(x, (0.0, 0.0), (0.85, 0.0))  # so cabe a porta de 70
    g = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 0.425, 0.7, 2.1, 0.0, True, True, None),
                 fabrica=("Porta 70x210", "Madeira"))
    p = PainelEsquadria()
    assert p.mostrar(g, x.s, x.h, ("m", 1.0, 2)) and p.btn_editar_tipo.isEnabled()
    i = p.cmb_tipo.findText("Porta 90x210")
    p.cmb_tipo.setCurrentIndex(i)
    assert not p.btn_editar_tipo.isEnabled(), "item de fabrica ainda nao e um tipo do modelo"
    p.cmb_tipo.activated.emit(i)
    assert p.cmb_tipo.currentText() == "Porta 70x210" and p.lbl_aviso.text() and p.btn_editar_tipo.isEnabled()


def test_paredes_da_esquadria_seguem_o_deslocamento(app, novo):
    x, _, _ = _casa_com_porta(novo)
    lig = _lig(_n0(x.f))
    barra = esquadria_opcoes.BarraOpcoesEsquadria()
    barra.recarregar("porta", esquadria_opcoes.ler_tipos(x.s, "porta"), "m")
    f = EF.FerramentaEsquadria2D(lig, x.s, x.h, barra)
    antes = f._paredes_cacheadas()[0]["ox"]
    lig._params = (*lig._params[:3], (DX + 5.0, DY, 0.0), None)
    assert f._paredes_cacheadas()[0]["ox"] == pytest.approx(antes - 5.0)


def _carga(monkeypatch, pecas, faixa, ref):
    """pecas: guid -> (z0, z1, nivel, classe). Devolve os guids cuja malha a carga inicial pede."""
    pedidos = set()
    arq = N(by_guid=lambda g: N(is_a=lambda c, g=g: pecas[g][3] == c))
    monkeypatch.setattr(L, "niveis_das_pecas", lambda a, gs: {g: pecas[g][2] for g in gs})
    s = N(_v=N(_caixas={g: ((0, 0, p[0]), (1, 1, p[1])) for g, p in pecas.items()},
               geometria_peca=lambda g, m: pedidos.add(g)),
          _pr=N(sessao=N(ler=lambda espera=None: contextlib.nullcontext(arq))),
          _params=("n", 0, faixa, (0, 0, 0), ref), _gl=0, _submeter=lambda fn: None)
    s._fora_da_faixa = lambda c: L.LigacaoPlanta._fora_da_faixa(s, c)
    L.LigacaoPlanta._carga_inicial(s)
    return pedidos


def test_carga_pede_o_nivel_da_vista_e_viga_erguida_sem_alargar_a_faixa(monkeypatch):
    pecas = {
        "laje_rebaixada": (2.65, 2.80, "n", "IfcSlab"),  # meio nivel: abaixo da faixa (3,6) e da vizinha (2.9,3)
        "outro_baixo": (2.2, 2.6, "s", "IfcWall"),
        "viga_de_baixo": (-3.4, -3.0, "s", "IfcBeam"),
        "viga_erguida": (6.2, 6.6, "c", "IfcBeam"),
        "parede_de_cima": (6.0, 8.8, "c", "IfcWall"),
        "meu_acima": (6.3, 6.8, "n", "IfcWall"),
    }
    assert _carga(monkeypatch, pecas, (3.0, 6.0), ("b", (2.9, 3.0))) == {"laje_rebaixada", "viga_erguida"}


@pytest.mark.parametrize("desconectar", [False, True])
def test_mm_usa_paredes_mover_so_com_parede_e_sem_desconectar(monkeypatch, desconectar):
    from openbim_app.main_window import MainWindow
    chamou = []
    monkeypatch.setattr(PA, "mover", lambda *a, **k: chamou.append("paredes"))
    monkeypatch.setattr(edicao, "mover", lambda *a, **k: chamou.append("edicao"))
    arq = N(by_guid=lambda g: N(is_a=lambda c, g=g: (g == "P") == (c == "IfcWall")))
    sessao = N(ler=lambda espera=None: contextlib.nullcontext(arq))
    for guids in (("P",), ("P", "PORTA")):
        s = N(projeto=N(sessao=sessao, historico=None), _confirmar_destravar_pisos=lambda g: True)
        MainWindow._mover_paredes(s, guids, (1.0, 0.0, 0.0), desconectar=desconectar)
    assert chamou == (["edicao", "edicao"] if desconectar else ["paredes", "edicao"])
