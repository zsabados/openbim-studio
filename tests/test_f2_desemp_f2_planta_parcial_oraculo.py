# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP F2: parcial com motor_pecas != [], cache de pegadas por guid,
copia reduzida minima, sem extracao dupla em pecas_sem_linha e fila dinamica."""
import threading
import time

import ifcopenshell.api
import numpy as np
import pytest

import obim_geometria.componentes as C
import obim_geometria.desenho as D
import obim_geometria.faixas as F
import obim_geometria.local as L
import obim_geometria.silhueta as S
import s06_t07_aux as S7
from openbim_app import edicao as ED, paredes as PA
from openbim_app.desenho import reduzido
from openbim_app.desenho.planta import gerar_planta
from openbim_app.planta2d import completo
from openbim_app.vistas_ifc import criar_vista
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_desemp_mover_oraculo_b import _andar_movel, assentar, casa, conferir, do_zero, na_tela  # noqa: F401
from test_f2_desemp_planta_oraculo import Ajudantes, Casa, OP, _girar, _iguais, _lido, rapida
from test_f2_v2d_c7_oraculo import _pastas_isoladas, erros, janela7  # noqa: F401

TELA = {"pesados": "silhueta", "componentes": True, "motor_visivel": True, "sem_projecao": True, "por_peca": True}


def _mover_el(el, dx, dy):
    loc = el.ObjectPlacement.RelativePlacement.Location
    x, y, z = loc.Coordinates
    loc.Coordinates = (x + dx, y + dy, z)


def _mesclar(antes_grupos, p):
    novos = completo.ler(p.svg).grupos
    fora = set(p.so_guids or ()) | set(p.motor_removidos or ())
    return {**{g: x for g, x in antes_grupos.items() if g not in fora}, **novos}


def _mesclar_pegadas(peg, p):
    novo = dict(peg)
    for g in p.pegadas_removidas:
        novo.pop(g, None)
    if p.pegadas_atualizadas:
        novo.update(p.pegadas_atualizadas)
    return novo


def _resumo_grupos(grupos):
    from test_f2_desemp_planta_oraculo import ESQUADRIAS, _segs
    return {
        g: (x.classe, _segs(x.corte), _segs(x.vista), _segs(x.hachura), x.tracos is not None, _segs(x.tracos))
        for g, x in grupos.items() if x.classe not in ESQUADRIAS
    }


def _cena_motor():
    f, (pav, _) = S7.estrutura("IFC4")
    w = S7.caixa(f, "IfcWall", "Parede", 0.0, 0.0, 0.0, 4.0, 0.25, 2.8)
    w_longe = S7.caixa(f, "IfcWall", "Longe", 30.0, 30.0, 0.0, 3.0, 0.25, 2.8)
    livre = S7.caixa(f, "IfcFurniture", "Livre", 10.0, 0.0, 0.0, 0.8, 0.6, 0.7)
    barrada = S7.caixa(f, "IfcFurniture", "Barrada", 1.0, 0.25, 0.0, 0.8, 0.6, 0.7)
    mureta = S7.caixa(f, "IfcFurniture", "Mureta", 15.0, 0.0, 0.0, 1.0, 0.4, 1.20)
    # Corrente: diagonal muro_a tem caixa 2D que envolve banco (sem toca-lo); laje liga muro_a ate banco
    muro_a = _girar(S7.caixa(f, "IfcWall", "MuroA", 20.0, 0.0, 0.0, 6.0, 0.25, 2.8), 45)
    laje = S7.caixa(f, "IfcSlab", "LajeCorr", 20.0, 0.0, 0.0, 4.0, 0.6, 0.1)
    banco = S7.caixa(f, "IfcFurniture", "BancoCorr", 23.0, 0.6, 0.0, 0.6, 0.5, 0.6)
    S7.conter(f, pav, w, w_longe, livre, barrada, mureta, muro_a, laje, banco)
    gid = criar_vista(f, "P", "PLANTA", origem=(0.0, 0.0, 1.2))
    S7.conter(f, pav, f.by_guid(gid))
    return f, gid, {
        "w": w, "longe": w_longe, "livre": livre, "barrada": barrada,
        "mureta": mureta, "muro_a": muro_a, "laje": laje, "banco": banco,
    }


def test_01_parcial_com_motor_pecas_barrada_livre_corrente_mureta_e_sequencia(monkeypatch):
    f, gid, e = _cena_motor()
    reduzidos = []
    orig_tr = reduzido.texto_reduzido

    def espiar_tr(ifc, ids, *a, **kw):
        reduzidos.append(list(ids))
        return orig_tr(ifc, ids, *a, **kw)

    monkeypatch.setattr(reduzido, "texto_reduzido", espiar_tr)

    p0 = gerar_planta(f, gid, **TELA)
    assert p0.pegadas is not None
    assert {e["livre"].id(), e["mureta"].id()} <= set(p0.motor_pecas)
    assert e["barrada"].id() not in p0.motor_pecas
    assert e["banco"].id() not in p0.motor_pecas
    grupos = completo.ler(p0.svg).grupos
    peg, motor = p0.pegadas, p0.motor_pecas

    def passo(tocadas, checar_reduzido=True):
        nonlocal grupos, peg, motor
        antes_len = len(reduzidos)
        pp = gerar_planta(f, gid, so_guids=[x.GlobalId for x in tocadas],
                          pegadas_cache=peg, motor_pecas_anterior=motor, **TELA)
        assert pp.so_guids is not None
        assert len(reduzidos) == antes_len + 1
        ids_pp = reduzidos[antes_len]
        if checar_reduzido:
            assert e["longe"].id() not in ids_pp, "copia reduzida minima nao inclui parede longe"
        grupos = _mesclar(grupos, pp)
        peg = _mesclar_pegadas(peg, pp)
        motor = pp.motor_pecas
        ref = gerar_planta(f, gid, **TELA)
        _iguais(_resumo_grupos(grupos), _resumo_grupos(completo.ler(ref.svg).grupos))
        assert set(motor) == set(ref.motor_pecas)
        return pp, ids_pp

    # 1) Peca baixa livre passa a ser barrada apos mover para encostar na parede
    _mover_el(e["livre"], -8.0, 0.25)
    passo([e["livre"]])
    assert e["livre"].id() not in motor and e["livre"].GlobalId not in grupos

    # 2) Peca baixa barrada fica livre apos afastar da parede
    _mover_el(e["barrada"], 0.0, 5.0)
    passo([e["barrada"]])
    assert e["barrada"].id() in motor and e["barrada"].GlobalId in grupos

    # 3) Mureta no corte (1.20): livre (motor) -> barrada pela parede (HLR) -> livre (motor)
    _mover_el(e["mureta"], -13.0, 0.25)
    passo([e["mureta"]])
    assert e["mureta"].id() not in motor and e["mureta"].GlobalId in grupos
    _mover_el(e["mureta"], 13.0, -0.25)
    passo([e["mureta"]])
    assert e["mureta"].id() in motor and e["mureta"].GlobalId in grupos

    # 4) Corrente distante: afastar muro_a libera banco que estava barrado via laje
    _mover_el(e["muro_a"], 0.0, 10.0)
    passo([e["muro_a"]])
    assert e["banco"].id() in motor and e["banco"].GlobalId in grupos

    # 5) Mover outra peca (parede longe) em sequencia mantendo motor_pecas != []
    _mover_el(e["longe"], 1.0, 0.0)
    _, ids_pp5 = passo([e["longe"]], checar_reduzido=False)
    assert ids_pp5 == [e["longe"].id()]

    # 6) Mover parede longe para encostar na mureta (mureta nao esta em so_guids!)
    _mover_el(e["longe"], -15.0, -30.0)  # longe agora toca mureta em (15..18, 0..0.25)
    _, ids_pp6 = passo([e["longe"]], checar_reduzido=False)
    assert set(ids_pp6) == {e["longe"].id(), e["mureta"].id()}
    assert e["mureta"].id() not in motor and e["mureta"].GlobalId in grupos


def test_02_ligacao_real_mantem_parcial_com_motor_pecas_e_cache_lru(casa):  # noqa: F811
    t = casa
    # Desencosta M para motor_pecas ficar nao-vazio
    _andar_movel(t, t.M, 8.0, 0.0)
    assentar(t)
    assert t.lig._base is not None and t.lig._pegadas is not None
    assert t.lig._motor_pecas, "pre-condicao: motor_pecas nao-vazio"
    assert t.M in na_tela(t)
    t.calculadas.clear()

    # Passo seguinte com motor_pecas != [] deve ser PARCIAL (sem recalcular Z)
    ED.mover(t.pr.sessao, t.pr.historico, [t.N], (0.5, 0.0, 0.0))
    t.fazer(None)
    assentar(t)
    assert t.Z not in t.calculadas, "parcial com motor_pecas != [] nao pode recalcular parede longe"
    assert t.lig._base is not None and t.lig._pegadas is not None
    conferir(t)

    # Reencostar M na parede X: M sai do motor e do completo
    _andar_movel(t, t.M, -8.0, 0.0)
    assentar(t)
    assert t.Z not in t.calculadas
    assert t.M not in na_tela(t)
    conferir(t)

    # Reabrir aba deve usar cache LRU preservando _pegadas e _base
    gid = t.lig.gid
    idx = t.w.abas.indice_da_vista(gid)
    assert t.w.fechar_aba(idx)
    from test_f2_v2d_c7_oraculo import abrir
    lig2 = t.lig = abrir(t)
    assert lig2._base is not None and lig2._pegadas is not None
    assert not lig2.simplificada()


def test_03_pecas_sem_linha_sem_extracao_dupla_e_sem_reabertura(monkeypatch, tmp_path):
    f, gid, _e = _cena_motor()
    arq = tmp_path / "m.ifc"
    f.write(str(arq))

    chamadas_formas = []
    orig_formas = S.formas_do_mundo

    def espiar_formas(ifc, els, *a, **kw):
        chamadas_formas.extend(el.id() for el in els)
        return orig_formas(ifc, els, *a, **kw)

    monkeypatch.setattr(S, "formas_do_mundo", espiar_formas)
    ids = [el.id() for el in f.by_type("IfcProduct") if getattr(el, "Representation", None) and not el.is_a("IfcAnnotation")]
    C.pecas_sem_linha(f, ids, 1.2)
    assert len(chamadas_formas) == len(set(chamadas_formas)), f"extracao dupla detectada: {chamadas_formas}"

    aberturas = []
    orig_abrir = D._abrir_ifc

    def espiar_abrir(*a, **kw):
        aberturas.append(a[0])
        return orig_abrir(*a, **kw)

    monkeypatch.setattr(D, "_abrir_ifc", espiar_abrir)
    elementos = [[el.id(), el.GlobalId] for el in f.by_type("IfcProduct")
                 if getattr(el, "Representation", None) and not el.is_a("IfcAnnotation")]
    pav = f.by_type("IfcBuildingStorey")[0]
    D.processar({
        "protocolo": 1, "op": "desenho", "arquivo": str(arq),
        "elementos": elementos,
        "vista": {"tipo": "PLANTA", "guid": gid, "altura_corte_m": 1.2, "escala": 1.0, "pavimento": pav.GlobalId},
        "motor_visivel": True, "sem_projecao": True, "so_ids": [elementos[0][0]],
    })
    assert len(aberturas) == 1, f"so_ids reabriu IFC {len(aberturas)}x"


def test_04_fila_dinamica_deterministica_e_retry(monkeypatch):
    c = Casa("baixo")
    ref_p, _, _ = rapida(monkeypatch, c.f, c.gid, Ajudantes(), **OP)

    # Desbalanceamento intencional: primeira peca demora mais, outra falha 1x
    pausas = {c.n["parede"].GlobalId: 0.12}
    class AjDin(Ajudantes):
        def _um(self, q, gs):
            for g in gs:
                if g in pausas:
                    time.sleep(pausas[g])
            return super()._um(q, gs)

    aj = AjDin(ruins={c.n["armario"].GlobalId: 1})
    p, _r, _ = rapida(monkeypatch, c.f, c.gid, aj, **OP)
    assert all(len(gs) == 1 for gs in aj.pedidos)
    assert 1 <= aj.pico <= 2
    assert not p.incompleta
    assert p.svg == ref_p.svg or _resumo_grupos(completo.ler(p.svg).grupos) == _resumo_grupos(completo.ler(ref_p.svg).grupos)
    _iguais(_lido(p.svg), _lido(ref_p.svg), c.nome)
