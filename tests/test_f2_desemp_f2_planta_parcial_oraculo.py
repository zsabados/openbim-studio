# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP F2: parcial com motor_pecas != [], cache de pegadas por guid,
copia reduzida minima, sem extracao dupla em pecas_sem_linha e fila dinamica."""
import json
import os
import threading
import time
from pathlib import Path

import ifcopenshell.api
import ifcopenshell.guid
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
from test_f2_desemp_mover_oraculo_b import _andar_movel, _corte_alto, assentar, casa, conferir, do_zero, na_tela  # noqa: F401
from test_f2_desemp_planta_oraculo import Ajudantes, Casa, OP, _girar, _iguais, _lido, rapida
from test_f2_v2d_c7_oraculo import _pastas_isoladas, erros, janela7  # noqa: F401

TELA = {"pesados": "silhueta", "componentes": True, "motor_visivel": True, "sem_projecao": True, "por_peca": True}


@pytest.fixture(autouse=True)
def _hibrido_desligado(monkeypatch):
    """Ambiente deste oraculo: moveis no motor completo. O programa com o hibrido ligado: test_f2_desemp_ligado_oraculo.py."""
    monkeypatch.setenv("OBIM_HIBRIDO_MOVEIS", "0")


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


def test_05_ajudante_pecas_real_pipes_erro_e_sem_vazamento_fd(monkeypatch, tmp_path):
    f, gid, e = _cena_motor()
    arq = tmp_path / "aj.ifc"
    f.write(str(arq))
    pav = f.by_type("IfcBuildingStorey")[0]
    base_json = json.dumps({
        "protocolo": 1, "op": "desenho", "arquivo": str(arq),
        "vista": {"tipo": "PLANTA", "guid": gid, "altura_corte_m": 1.2, "escala": 1.0, "pavimento": pav.GlobalId},
        "sem_projecao": True, "threads": 1,
    })

    fds_antes = len(os.listdir("/proc/self/fd")) if Path("/proc/self/fd").is_dir() else 0
    aj = D._AjudantePecas(base_json, 10.0)
    try:
        r1, _ = aj.rodar([e["w"].id(), e["w"].GlobalId])
        assert r1["ok"] and e["w"].GlobalId in r1["svg"]
        # Simula queda do processo filho no pedido seguinte
        monkeypatch.setenv("OBIM_TESTE_AUX_SAIR", "2")
        aj.fechar()
        r_crash, _ = aj.rodar([e["w"].id(), e["w"].GlobalId])
        assert not r_crash.get("ok")
    finally:
        monkeypatch.delenv("OBIM_TESTE_AUX_SAIR", raising=False)
        aj.fechar()

    # Falha ao iniciar nao pode vazar descritor de pipe
    monkeypatch.setenv("OBIM_TESTE_AUX_SAIR", "3")
    try:
        aj_err = D._AjudantePecas(base_json, 5.0)
        r_err, _ = aj_err.rodar([e["w"].id(), e["w"].GlobalId])
        assert not r_err.get("ok")
        aj_err.fechar()
    finally:
        monkeypatch.delenv("OBIM_TESTE_AUX_SAIR", raising=False)

    if Path("/proc/self/fd").is_dir():
        fds_depois = len(os.listdir("/proc/self/fd"))
        assert fds_depois <= fds_antes + 2, f"possivel vazamento de FD: {fds_antes} -> {fds_depois}"

    # Erro em dividir_elementos interrompe fila sem drenar todas as pecas
    chamadas_fila = []

    def rodar_lote_espiao(base, pecas, limite_s=10.0):
        chamadas_fila.extend(pecas)
        time.sleep(0.05)
        return [{"ok": True, "svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>'}], 0.05

    monkeypatch.setattr(D, "_rodar_lote", rodar_lote_espiao)
    monkeypatch.setattr(C, "dividir_elementos", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("erro agrupamento")))
    elementos = [[el.id(), el.GlobalId] for el in (e["w"], e["longe"], e["muro_a"], e["livre"])]
    formas = S.formas_do_mundo(f, [e["w"], e["longe"], e["muro_a"], e["livre"]])
    with pytest.raises(RuntimeError, match="erro agrupamento"):
        D._planta_por_peca(
            {"vista": {"altura_corte_m": 1.2}, "motor_visivel": True},
            {"protocolo": 1, "op": "desenho", "arquivo": str(arq), "vista": {"tipo": "PLANTA", "guid": gid, "altura_corte_m": 1.2, "escala": 1.0, "pavimento": pav.GlobalId}},
            f, formas, elementos,
        )


def test_06_apagar_criar_esvaziar_pavimento_e_id_mudou():
    f, gid, e = _cena_motor()
    pav = f.by_type("IfcBuildingStorey")[0]
    p0 = gerar_planta(f, gid, **TELA)
    grupos = completo.ler(p0.svg).grupos
    peg, motor = p0.pegadas, p0.motor_pecas

    # Criar peca nova
    nova = S7.caixa(f, "IfcFurniture", "Nova", 40.0, 40.0, 0.0, 0.8, 0.6, 0.7)
    S7.conter(f, pav, nova)
    p1 = gerar_planta(f, gid, so_guids=[nova.GlobalId], pegadas_cache=peg, motor_pecas_anterior=motor, **TELA)
    grupos, peg, motor = _mesclar(grupos, p1), _mesclar_pegadas(peg, p1), p1.motor_pecas
    assert nova.id() in motor and nova.GlobalId in peg and nova.GlobalId in grupos

    # Peca removida fora de so_guids (removida direto do IFC, so_guids=[]): sai de grupos, pegadas e motor_pecas
    nova_gid, nova_id = nova.GlobalId, nova.id()
    ifcopenshell.api.run("root.remove_product", f, product=nova)
    p2 = gerar_planta(f, gid, so_guids=[], pegadas_cache=peg, motor_pecas_anterior=motor, **TELA)
    grupos, peg, motor = _mesclar(grupos, p2), _mesclar_pegadas(peg, p2), p2.motor_pecas
    assert nova_gid in (p2.so_guids or ()) and nova_gid in p2.pegadas_removidas
    assert nova_id not in motor and nova_gid not in peg and nova_gid not in grupos

    # id_mudou: simula step_id diferente no cache mantendo mesmo GlobalId
    g_livre = e["livre"].GlobalId
    ent_velha = list(peg[g_livre])
    id_fantasma = 999999
    peg[g_livre] = [*ent_velha[:4], id_fantasma]
    motor_com_fantasma = tuple(id_fantasma if x == e["livre"].id() else x for x in motor)
    p3 = gerar_planta(f, gid, so_guids=[], pegadas_cache=peg, motor_pecas_anterior=motor_com_fantasma, **TELA)
    peg, motor = _mesclar_pegadas(peg, p3), p3.motor_pecas
    assert id_fantasma not in motor and e["livre"].id() in motor
    assert peg[g_livre][4] == e["livre"].id()

    # Esvaziar pavimento (not sel.ids): limpa pegadas e motor_pecas
    for prod in list(f.by_type("IfcElement")):
        if not prod.is_a("IfcAnnotation"):
            ifcopenshell.api.run("root.remove_product", f, product=prod)
    p_vazio = gerar_planta(f, gid, so_guids=[e["w"].GlobalId], pegadas_cache=peg, motor_pecas_anterior=motor, **TELA)
    grupos, peg, motor = _mesclar(grupos, p_vazio), _mesclar_pegadas(peg, p_vazio), p_vazio.motor_pecas
    assert peg == {} and motor == () and grupos == {}


def test_07_reverso_mureta_nao_tocada_e_pesada_no_parcial():
    # Mureta com topo 1.20 inicialmente barrada pela parede longe que esta encostada; afastar parede libera mureta para motor
    f, gid, e = _cena_motor()
    _mover_el(e["longe"], -14.0, -30.0)  # longe (16..19, 0..0.25) encosta em mureta (15..16, 0..0.4)
    p0 = gerar_planta(f, gid, **TELA)
    grupos, peg, motor = completo.ler(p0.svg).grupos, p0.pegadas, p0.motor_pecas
    assert e["mureta"].id() not in motor and e["mureta"].GlobalId in grupos

    _mover_el(e["longe"], 14.0, 30.0)  # afasta parede longe; mureta NAO esta em so_guids!
    pp = gerar_planta(f, gid, so_guids=[e["longe"].GlobalId], pegadas_cache=peg, motor_pecas_anterior=motor, **TELA)
    grupos, peg, motor = _mesclar(grupos, pp), _mesclar_pegadas(peg, pp), pp.motor_pecas
    assert e["mureta"].id() in motor
    ref = gerar_planta(f, gid, **TELA)
    _iguais(_resumo_grupos(grupos), _resumo_grupos(completo.ler(ref.svg).grupos))
    assert set(motor) == set(ref.motor_pecas)

    # Pesada no parcial: retorna em p.pesados
    from test_f2_desemp_planta_oraculo import _malha
    pav = f.by_type("IfcBuildingStorey")[0]
    pes = _malha(f, "Pesada", 25.0, 25.0, 0.0, 0.5, 1.5, n=20)
    S7.conter(f, pav, pes)
    p_full = gerar_planta(f, gid, limiar_pesado=50, **TELA)
    assert any(d["guid"] == pes.GlobalId for d in p_full.pesados)
    _mover_el(pes, 1.0, 0.0)
    p_pes = gerar_planta(f, gid, limiar_pesado=50, so_guids=[pes.GlobalId],
                         pegadas_cache=p_full.pegadas, motor_pecas_anterior=p_full.motor_pecas, **TELA)
    assert p_pes.so_guids is not None and [d["guid"] for d in p_pes.pesados] == [pes.GlobalId]


def test_08_flags_incompatibilidade_e_inval_corte_e_so_guids_vazio(casa, tmp_path):  # noqa: F811
    # 1) so_guids=[] na arvore real nao chama desenho completo
    f, gid, e = _cena_motor()
    p0 = gerar_planta(f, gid, **TELA)
    p_vazio = gerar_planta(f, gid, so_guids=[], pegadas_cache=p0.pegadas, motor_pecas_anterior=p0.motor_pecas, **TELA)
    assert p_vazio.so_guids == () and set(p_vazio.motor_pecas) == set(p0.motor_pecas)

    # 2) moveis_como_caixa=True ou sem_projecao=False com pegadas_cache cai no caminho seguro sem quebrar
    p_cx = gerar_planta(f, gid, pesados="silhueta", componentes=True, motor_visivel=True,
                        sem_projecao=True, moveis_como_caixa=True,
                        so_guids=[e["w"].GlobalId], pegadas_cache=p0.pegadas)
    assert p_cx.so_guids is None or e["w"].GlobalId in p_cx.so_guids

    # 2b) motor_janelas=True em planejar_parcial / ids_reduzido_parcial e processar com pegadas_cache
    from obim_geometria.pecas import ids_reduzido_parcial
    win = S7.caixa(f, "IfcWindow", "Jan", 0.5, 0.0, 0.8, 1.0, 0.25, 1.0)
    S7.conter(f, f.by_type("IfcBuildingStorey")[0], win)
    ids_red = ids_reduzido_parcial(f, [[el.id(), el.GlobalId] for el in (e["w"], win, e["barrada"])],
                                   [e["w"].id()], p0.pegadas, 1.2, motor_visivel=True, motor_janelas=True)
    assert e["w"].id() in ids_red
    ifcopenshell.api.run("root.remove_product", f, product=win)

    # 3) processar(..., so_ids=...) sem pegadas_cache mantem contrato antigo (motor entra -> inteiro)
    arq = tmp_path / "sem_cache.ifc"
    f.write(str(arq))
    elementos = [[el.id(), el.GlobalId] for el in f.by_type("IfcProduct")
                 if getattr(el, "Representation", None) and not el.is_a("IfcAnnotation")]
    pav = f.by_type("IfcBuildingStorey")[0]
    r_leg = D.processar({
        "protocolo": 1, "op": "desenho", "arquivo": str(arq), "elementos": elementos,
        "vista": {"tipo": "PLANTA", "guid": gid, "altura_corte_m": 1.2, "escala": 1.0, "pavimento": pav.GlobalId},
        "motor_visivel": True, "sem_projecao": True, "so_ids": [e["livre"].id()],
    })
    assert r_leg["ok"] and "parcial" not in r_leg

    # 4) Mudanca de altura de corte na LigacaoPlanta invalida _base e pede inteiro (descarta pegadas velhas)
    t = casa
    assert t.lig._base is not None and t.lig._pegadas is not None
    t.calculadas.clear()

    t.bruto(_corte_alto)
    assentar(t)
    assert t.Z in t.calculadas, "mudanca de corte deve forcar desenho inteiro"
    conferir(t)

