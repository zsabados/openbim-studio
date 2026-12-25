# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP planta rapida (Opus; so o autor do oraculo edita). Contrato: docs/state/reports/F2-DESEMP/spec-planta-rapida.md.
API fixada: `gerar_planta(..., por_peca=True)` -> `pedido["por_peca"] = True` (so a tela pede; sem a chave, nada muda).
  Decide o motor rapido com o pavimento INTEIRO; depois so a peca que pode ter linha vai aos ajudantes, sozinha, sempre por
  `faixas.rodar_filho`, no maximo 2 ao mesmo tempo. Sem faixas. `motor_pecas` verdadeiro na resposta.
Referencia = o caminho por grupos de hoje SEM as 8 faixas (com faixas, a peca baixa que cai longe de quem a barra ganha linhas do
motor so por causa da divisao). `test_1_guarda` prova que, fora dessas, a referencia e o desenho de hoje com as faixas.
Hoje falha tudo que usa `por_peca`; as guardas passam."""
import json
import math
import os
import threading
import time
from pathlib import Path

import ifcopenshell.guid
import numpy as np
import pytest

import obim_geometria.desenho as D
import obim_geometria.faixas as F
import s06_t07_aux as S7
from openbim_app import paredes as PA
from openbim_app.desenho import auxiliar
from openbim_app.desenho.cache import CacheDesenho
from openbim_app.desenho.planta import gerar_planta
from openbim_app.planta2d import completo
from openbim_app.vistas_ifc import criar_vista
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo, plantas  # noqa: F401  (novo = fixture)
from test_f2_s04c_oraculo import _abrir, _w
from test_f2_s07_m1_oraculo import _n0

TELA = {"pesados": "silhueta", "componentes": True, "motor_visivel": True, "sem_projecao": True}  # o que a tela pede hoje
ESQUADRIAS = ("IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase")  # a tela mostra o simbolo leve
CORTE = 1.2


# --- comparacao ---
def _segs(polis):
    """Segmentos sem ordem nem sentido, em 0,1 mm."""
    saida = []
    for p in () if polis is None else polis:
        p = np.round(np.asarray(p, float), 4) + 0.0
        saida += [tuple(sorted((tuple(a), tuple(b)))) for a, b in zip(p.tolist(), p.tolist()[1:])]
    return sorted(saida)


def _lido(svg):
    return {g: (x.classe, _segs(x.corte), _segs(x.vista), _segs(x.hachura), x.tracos is not None, _segs(x.tracos))
            for g, x in completo.ler(svg).grupos.items() if x.classe not in ESQUADRIAS}


def _iguais(novo_, ref, nome=lambda g: g):
    assert {nome(g) for g in novo_} == {nome(g) for g in ref}, "mesmas pecas"
    assert not [nome(g) for g in ref if novo_[g] != ref[g]], "pecas com linha diferente"


# --- geradores ---
class Ajudantes:
    """No lugar de `faixas.rodar_filho`: calcula aqui mesmo e anota o que foi pedido. `ruins`: guid -> quantas vezes falha.
    `morto`: quantas vezes o pedido inteiro com peca ruim cai (como ajudante que morreu)."""

    def __init__(self, ruins=None, morto=0, pausa=0.0):
        self.chamadas, self.pecas, self.pedidos = [], [], []
        self.ruins, self.morto, self.pausa = dict(ruins or {}), morto, pausa
        self.agora = self.pico = 0
        self.trava, self.calculo = threading.Lock(), threading.Lock()

    def __call__(self, pedido, *a, **k):
        with self.trava:
            self.agora += 1
            self.pico = max(self.pico, self.agora)
            self.chamadas.append(json.loads(json.dumps(pedido)))  # o canal real so leva JSON
        try:
            time.sleep(self.pausa)
            itens = pedido["pedidos"] if pedido.get("op") == "desenho_lote" else [pedido]
            guids = [[g for _i, g in q["elementos"]] for q in itens]
            with self.trava:
                self.pedidos += guids
                self.pecas += [g for gs in guids for g in gs]
                if self.morto and any(g in self.ruins for gs in guids for g in gs):
                    self.morto -= 1
                    return {"ok": False, "erro": {"tipo": "AuxiliarCaiu", "mensagem": "simulado", "rastro": ""}}
            with self.calculo:
                saida = [self._um(q, gs) for q, gs in zip(itens, guids)]
            return {"ok": True, "resultados": saida} if pedido.get("op") == "desenho_lote" else saida[0]
        finally:
            with self.trava:
                self.agora -= 1

    def _um(self, q, gs):
        for g in gs:
            if self.ruins.get(g, 0) > 0:
                self.ruins[g] -= 1
                return {"ok": False, "erro": {"tipo": "Simulado", "mensagem": "x", "rastro": ""}}
        return D.processar(json.loads(json.dumps(q)))


def _gerar(mp, f, gid, aj=None, faixas=True, **op):
    """(Planta, resposta do gerador, ajudantes), tudo neste processo."""
    aj, resp = aj or Ajudantes(), []

    def executor(pedido):
        resp.append(D.processar(json.loads(json.dumps(pedido))))
        return resp[-1]
    with mp.context() as m:
        m.setattr(F, "rodar_filho", aj)
        if not faixas:
            m.setattr(D, "LIMIAR_MEGAGRUPO_FRACAO", 9.0)
            m.setattr(D, "LIMIAR_MEGAGRUPO_PECAS", 10**9)
        p = gerar_planta(f, gid, executor=executor, **{**TELA, **op})
    return p, resp[0] if resp else None, aj


def referencia(mp, f, gid, **op):
    p, r, aj = _gerar(mp, f, gid, faixas=False, threads=1, **op)
    assert not p.incompleta and not any("faixa" in q for q in aj.chamadas)
    return p, r


def rapida(mp, f, gid, aj=None, **op):
    return _gerar(mp, f, gid, aj, por_peca=True, **op)


# --- casa sintetica (metros) ---
def _girar(e, graus):
    f, pos = e.file, e.ObjectPlacement.RelativePlacement
    a = math.radians(graus)
    pos.Axis = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    pos.RefDirection = f.create_entity("IfcDirection", DirectionRatios=(math.cos(a), math.sin(a), 0.0))
    return e


def _malha(f, nome, x, y, z, raio, alt, n=40):
    """Cilindro facetado com 4n - 4 triangulos."""
    e = S7.caixa(f, "IfcFurniture", nome, x, y, z, raio, raio, alt)
    aneis = [[(raio * math.cos(2 * math.pi * i / n), raio * math.sin(2 * math.pi * i / n), h) for i in range(n)] for h in (0.0, alt)]
    tri = [(1, i + 1, i) for i in range(2, n)] + [(n + 1, n + i, n + i + 1) for i in range(2, n)]
    for i in range(n):
        j = (i + 1) % n
        tri += [(i + 1, j + 1, n + j + 1), (i + 1, n + j + 1, n + i + 1)]
    rep = e.Representation.Representations[0]
    rep.Items = [f.create_entity("IfcTriangulatedFaceSet", Coordinates=f.create_entity(
        "IfcCartesianPointList3D", CoordList=aneis[0] + aneis[1]), Closed=True, CoordIndex=tri)]
    rep.RepresentationType = "Tessellation"
    return e


def _vao(f, parede, classe, nome, x, y, z, dx, dy, dz, folga=0.0):
    """Abertura na parede (0,25 de espessura) e a esquadria nela; `folga`: quanto a esquadria sai da parede em y."""
    o = S7.caixa(f, "IfcOpeningElement", "Vao " + nome, x, y, z, dx, dy, dz)
    f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=parede, RelatedOpeningElement=o)
    if classe is None:
        return None
    e = S7.caixa(f, classe, nome, x, y, z, dx, dy + folga, dz)
    f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(), RelatingOpeningElement=o, RelatedBuildingElement=e)
    return e


def _vista(f, pav):
    gid = criar_vista(f, "P", "PLANTA", origem=(0, 0, CORTE))
    S7.conter(f, pav, f.by_guid(gid))
    return gid


class Casa:
    def __init__(self, laje=None):
        """laje: None | "baixo" | "cima" (liga as pegadas num grupo so)."""
        f, (pav, _) = S7.estrutura("IFC4")
        self.f, self.n = f, {}
        c = lambda cls, nome, *m: self.n.setdefault(nome, S7.caixa(f, cls, nome, *m))  # noqa: E731
        P = c("IfcWall", "parede", 0, 0, 0, 6, .25, 2.75)
        self.n["porta"] = _vao(f, P, "IfcDoor", "porta", 1, 0, 0, .875, .25, 2.125, .5)  # sai 50 cm da parede
        self.n["janela"] = _vao(f, P, "IfcWindow", "janela", 3, 0, 1, 1, .25, 1)
        c("IfcFurniture", "so na porta", 1.125, .5, 0, .5, .5, .5)  # encosta na porta, nao na parede
        _girar(c("IfcWall", "diagonal", 8, 0, 0, 6, .25, 2.75), 45)
        c("IfcFurniture", "na caixa da diagonal", 11, .5, 0, 1, .5, .75)  # longe da parede, dentro da caixa dela
        c("IfcFurniture", "topo no corte barrada", 11, 1.25, 0, .5, .25, CORTE)
        c("IfcFurniture", "armario", 4, 3, 0, 1, .5, 2)
        c("IfcFurniture", "aereo", 4, 4, 1.5, 1, .5, .5)
        c("IfcFurniture", "base no corte", 5.5, 4, CORTE, .5, .5, .5)
        c("IfcFurniture", "solto", 1, 3, 0, 1, .5, .75)
        c("IfcFurniture", "debaixo", 1, 5, 0, 1, 1, .25)
        c("IfcFurniture", "por cima", 1.5, 5.5, 0, 1, 1, .5)  # esconde um canto do "debaixo"
        baixa = c("IfcWall", "mureta com vao", 7, 6, 0, 2, .25, .875)
        _vao(f, baixa, None, "mureta", 7.5, 6, .25, .5, .25, .25)
        p1, p2 = c("IfcColumn", "pilar 1", 14, 6, 0, .25, .25, 2.75), c("IfcColumn", "pilar 2", 15, 6, 0, .25, .25, 2.75)
        p2.Representation = p1.Representation  # mesma forma: hoje o 2o e copia do 1o
        mapa = c("IfcFurniture", "mapeado", 12, 6, 0, .5, .75, 1.5)
        rep = mapa.Representation.Representations[0]
        origem = f.create_entity("IfcAxis2Placement3D", Location=S7._pt(f, 0, 0, 0))
        fonte = f.create_entity("IfcRepresentationMap", MappingOrigin=origem, MappedRepresentation=f.create_entity(
            "IfcShapeRepresentation", ContextOfItems=rep.ContextOfItems, RepresentationIdentifier="Body",
            RepresentationType="SweptSolid", Items=rep.Items))
        rep.Items = [f.create_entity("IfcMappedItem", MappingSource=fonte, MappingTarget=f.create_entity(
            "IfcCartesianTransformationOperator3D", LocalOrigin=S7._pt(f, .125, 0, 0)))]
        rep.RepresentationType = "MappedRepresentation"
        escada = self.n["escada"] = S7.elemento(f, "IfcStair", "escada")
        lances = c("IfcStairFlight", "lance baixo", 9, 6, 0, 1, 1, .75), c("IfcStairFlight", "lance alto", 10, 6, 0, 1, 1, 1.5)
        S7.agregar(f, escada, *lances)
        # pesadas (mais de 50 triangulos): silhueta, mesmo abaixo do corte
        self.n["pesada baixa"] = _malha(f, "pesada baixa", 2.5, 7, 0, .5, .5)
        self.n["pesada cortada"] = _malha(f, "pesada cortada", 5, 7, 0, .5, 2)
        self.n["pesada aerea"] = _malha(f, "pesada aerea", 7, 8, 1.5, .5, .5)
        # a pesada encosta nos dois, mas sai antes do agrupamento: nao liga a mesa a parede
        _girar(c("IfcWall", "diagonal 2", 30, 0, 0, 6, .25, 2.75), 45)
        c("IfcFurniture", "mesa no tapete", 33, .5, 0, .5, .5, .75)
        self.n["tapete"] = _malha(f, "tapete", 32.5, 1.5, 0, 1.5, .0625)
        if laje:
            c("IfcSlab", "laje", -1, -1, -.25 if laje == "baixo" else 2.75, 20, 12, .25)
        fora = {"porta", "janela", "lance baixo", "lance alto"}
        S7.conter(f, pav, *(e for n, e in self.n.items() if n not in fora))
        self.gid, self.pav = _vista(f, pav), pav
        self._nome = {e.GlobalId: n for n, e in self.n.items()}

    def nome(self, g):
        return self._nome.get(g, g)

    def nomes(self, guids):
        return [self.nome(g) for g in guids]

    def do_motor(self, resp):
        return set(self.nomes(self.f.by_id(i).GlobalId for i in resp["motor_pecas"]))


OP = {"limiar_pesado": 50}
PESADAS = {"pesada baixa", "pesada cortada", "tapete"}  # silhueta; a aerea nao aparece


def cortadas(laje):
    """As unicas que vao aos ajudantes. A de topo exatamente no corte tem linha: barrada, sai do motor lento; solta, do rapido."""
    return {"parede", "diagonal", "diagonal 2", "armario", "base no corte", "pilar 1", "pilar 2", "mapeado", "lance alto"} | (
        {"topo no corte barrada"} if laje else set())


def do_rapido(laje):
    """A laje (embaixo ou em cima) junta as pegadas num grupo so, e a caixa da diagonal passa a barrar."""
    return {"solto", "debaixo", "por cima", "mesa no tapete"} | (set() if laje else {"na caixa da diagonal", "topo no corte barrada"})


@pytest.mark.parametrize("laje", [None, "baixo", "cima"])
def test_1_guarda_referencia_e_o_desenho_de_hoje(monkeypatch, laje):
    """Sem `por_peca`. Com as 8 faixas so muda peca do motor; e a casa tem os casos que prometeu."""
    c = Casa(laje)
    ref, r = referencia(monkeypatch, c.f, c.gid, **OP)
    assert c.do_motor(r) == do_rapido(laje)
    lido = _lido(ref.svg)
    assert set(c.nomes(lido)) == cortadas(laje) | do_rapido(laje) | PESADAS, "o resto nao tem linha hoje: quem mostra e a leve"
    hoje, _, aj = _gerar(monkeypatch, c.f, c.gid, threads=2, **OP)
    assert any("faixa" in q for q in aj.chamadas) == bool(laje), "com a laje, hoje vai as faixas"
    a = _lido(hoje.svg)
    difere = {c.nome(g) for g in {*a, *lido} if a.get(g) != lido.get(g)}
    assert not difere & (cortadas(laje) | PESADAS), "faixas so mudam peca do motor rapido"


@pytest.mark.parametrize("laje", [None, "baixo", "cima"])
def test_2_mesmas_linhas_e_so_as_cortadas_pedidas(monkeypatch, laje):
    c = Casa(laje)
    ref, r0 = referencia(monkeypatch, c.f, c.gid, **OP)
    p, r, aj = rapida(monkeypatch, c.f, c.gid, Ajudantes(pausa=.05), threads=8, **OP)
    _iguais(_lido(p.svg), _lido(ref.svg), c.nome)
    assert sorted(d["guid"] for d in p.pesados) == sorted(d["guid"] for d in ref.pesados), "o refino recebe as mesmas pesadas"
    assert c.do_motor(r) == c.do_motor(r0), "motor_pecas verdadeiro"
    assert sorted(c.nomes(aj.pecas)) == sorted(cortadas(laje)), "so as cortadas, cada uma uma vez: sem porta, janela nem peca muda"
    assert all(len(gs) == 1 for gs in aj.pedidos), "uma peca por vez"
    assert not any("faixa" in q or "faixas" in q for q in aj.chamadas) and 1 <= aj.pico <= 2
    assert not p.incompleta and not r["falhas_geometria"] and "data-obim-incompleta" not in p.svg
    assert p.pedido["por_peca"] is True and "por_peca" not in ref.pedido


def test_3_peca_barrada_que_se_afasta_passa_a_ter_linha(monkeypatch, tmp_path):
    """E o desenho guardado no cache nao serve depois do movimento, nem com a porta (que nao e desenhada, mas barra)."""
    c, cache = Casa("baixo"), CacheDesenho(tmp_path / "cache")
    mesa, movel, porta = (c.n[n] for n in ("na caixa da diagonal", "so na porta", "porta"))

    def conferir(tem, nao_tem=()):
        ref, _ = referencia(monkeypatch, c.f, c.gid, **OP)
        p, r, _aj = rapida(monkeypatch, c.f, c.gid, cache=cache, **OP)
        _iguais(_lido(p.svg), _lido(ref.svg), c.nome)
        nomes = set(c.nomes(_lido(p.svg)))
        assert set(tem) <= nomes and not nomes & set(nao_tem)
        assert rapida(monkeypatch, c.f, c.gid, cache=cache, **OP)[1] is None, "sem mudanca: sai do cache"

    def mover(e, dx, dy):
        loc = e.ObjectPlacement.RelativePlacement.Location
        x, y, z = loc.Coordinates
        loc.Coordinates = (x + dx, y + dy, z)
    conferir((), ("na caixa da diagonal", "so na porta"))
    mover(mesa, 4, 0)
    conferir(("na caixa da diagonal",), ("so na porta",))
    mover(porta, 3.5, 0)
    conferir(("na caixa da diagonal", "so na porta"))


@pytest.mark.parametrize("falha", ["uma vez", "ajudante cai", "sempre", "ajudante cai sempre", "todas sempre"])
def test_4_falha_nunca_some_em_silencio(monkeypatch, falha):
    """Refaz a peca que falhou, sozinha e em ajudante; se falha de novo, `faltantes`. As outras ficam prontas, mesmo as que
    dividiam o ajudante com a peca que o derruba."""
    c = Casa("baixo")
    ref, _ = referencia(monkeypatch, c.f, c.gid, **OP)
    ruins = cortadas("baixo") if falha == "todas sempre" else {"armario"}
    vezes = {"uma vez": 1, "ajudante cai": 0}.get(falha, 99)
    aj = Ajudantes({c.n[n].GlobalId: vezes for n in ruins}, morto={"ajudante cai": 1, "ajudante cai sempre": 99}.get(falha, 0))
    p, r, _ = rapida(monkeypatch, c.f, c.gid, aj, **OP)
    if vezes < 2:
        assert not p.incompleta and not r["falhas_geometria"]
        _iguais(_lido(p.svg), _lido(ref.svg), c.nome)
        return
    assert p.incompleta and set(c.nomes(c.f.by_id(i).GlobalId for i in p.faltantes)) == ruins
    assert f'data-obim-incompleta="{len(ruins)}"' in p.svg and completo.ler(p.svg).incompleta
    _iguais(_lido(p.svg), {g: v for g, v in _lido(ref.svg).items() if c.nome(g) not in ruins}, c.nome)


def test_5_peca_sem_forma_e_pedida_e_avisada(monkeypatch):
    c = Casa()
    c.n["armario"].Representation.Representations[0].Items[0].ExtrudedDirection.DirectionRatios = (0.0, 0.0, 0.0)
    ref, r0 = referencia(monkeypatch, c.f, c.gid, **OP)
    p, r, aj = rapida(monkeypatch, c.f, c.gid, **OP)
    ident = c.n["armario"].id()
    assert "armario" in c.nomes(aj.pecas), "sem malha nao da para provar que esta fora do corte"
    assert ident in r0["falhas_geometria"] and list(r["falhas_geometria"]) == [ident]
    assert p.incompleta == ref.incompleta
    _iguais(_lido(p.svg), _lido(ref.svg), c.nome)


@pytest.mark.parametrize("caso", ["porta e movel barrado", "so movel solto", "so porta"])
def test_6_pavimento_sem_nada_para_o_motor_lento(monkeypatch, caso):
    f, (pav, _) = S7.estrutura("IFC4")
    pecas = []
    if "porta" in caso:
        pecas.append(S7.caixa(f, "IfcDoor", "porta", 0, 0, 0, 1, .25, 2))
    if "movel" in caso:
        pecas.append(S7.caixa(f, "IfcFurniture", "movel", 0, .25, 0, 1, .5, .5))
    S7.conter(f, pav, *pecas)
    gid = _vista(f, pav)
    ref, r0 = referencia(monkeypatch, f, gid)
    p, r, aj = rapida(monkeypatch, f, gid)
    assert not aj.chamadas and not p.incompleta and not r["falhas_geometria"]
    assert _lido(p.svg) == _lido(ref.svg) and bool(_lido(p.svg)) == (caso == "so movel solto")
    assert list(r["motor_pecas"]) == list(r0["motor_pecas"])


CAMADAS = (("Gesso", 0.02, "acabamento"), ("Bloco", 0.14, "estrutura"), ("Reboco", 0.03, "acabamento"))


@pytest.mark.parametrize("motor", [True, False])
def test_7_juncoes_e_camadas_iguais(monkeypatch, novo, motor):  # noqa: F811
    """Tracos sem linha de encontro: L e T altos, muretas entre si, canto com camadas e mureta contra parede alta."""
    x = _abrir(novo)
    tipo = PA.criar_tipo_camadas(x.s, x.h, "Externa 19", CAMADAS)
    gs = [_w(x, ((0, 0), (4, 0))), _w(x, ((4, 0), (4, -3))),
          _w(x, ((10, 0), (16, 0))), _w(x, ((13, -3), (13, 0))),
          _w(x, ((20, 0), (24, 0)), alt=1.0), _w(x, ((24, 0), (24, -3)), alt=1.0),
          _w(x, ((30, 0), (34, 0)), .19, tipo=tipo), _w(x, ((34, 0), (34, -3)), .19, tipo=tipo),
          _w(x, ((40, 0), (46, 0))), _w(x, ((43, -3), (43, 0)), alt=1.0)]
    altas = [g for i, g in enumerate(gs) if i not in (4, 5, 9)]
    vista = plantas(x.f, x.f.by_guid(_n0(x.f)))[0].GlobalId
    with x.s.ler() as f:
        ref, _ = referencia(monkeypatch, f, vista, motor_visivel=motor)
        p, _r, aj = rapida(monkeypatch, f, vista, motor_visivel=motor)
    lido = _lido(ref.svg)
    _iguais(_lido(p.svg), lido, lambda g: gs.index(g) if g in gs else g)
    assert all(lido[gs[i]][5] for i in (0, 1, 2, 3, 6, 7)), "pre-condicao: tracos proprios"
    assert sorted(aj.pecas) == sorted(altas)
    if motor:
        assert gs[4] in lido and gs[5] in lido, "pre-condicao: muretas vistas de cima"


def test_8_de_ponta_a_ponta_com_processos_de_verdade(monkeypatch):
    """O motor do programa, com processos e o refino das pesadas (que troca a silhueta pelo exato)."""
    from openbim_app.desenho.gerente import _motor_padrao
    c = Casa("baixo")

    def pedir(**op):
        fases = []
        d = _motor_padrao("planta", c.f, c.gid, {"sem_projecao": True, **OP, **op}, cancelar=threading.Event(),
                          progresso=fases.append, cache=None)
        assert not d["incompleta"] and len(d["refinadas"]) == 3 and not d["falhas_refino"], d.get("falhas_refino")
        return _lido(d["svg"]), d["motores"]
    with monkeypatch.context() as m:
        m.setattr(F, "rodar_filho", Ajudantes())
        m.setattr(D, "LIMIAR_MEGAGRUPO_FRACAO", 9.0)
        ref = pedir(executor=lambda q: D.processar(json.loads(json.dumps(q))), threads=1)
    novo_ = pedir(por_peca=True)
    _iguais(novo_[0], ref[0], c.nome)
    assert novo_[1] == ref[1], "mesmo motor no refino de cada pesada"


def _filhos(pid):
    saida = []
    for arq in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            saida += [int(x) for x in arq.read_text().split()]
        except OSError:
            pass
    return saida


def _vivo(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


@pytest.mark.skipif(not Path("/proc/self/task").is_dir(), reason="le os processos em /proc")
def test_9_cancelar_nao_deixa_ajudante_calculando(monkeypatch):
    """Pedido novo cancela o anterior: os ajudantes do anterior morrem logo, mesmo no meio de uma peca (aqui, dormindo 8 s)."""
    c, cancelar, fim = Casa("baixo"), threading.Event(), []
    monkeypatch.setenv("OBIM_TESTE_AUX_DORMIR_S", "8")

    def correr():
        try:
            gerar_planta(c.f, c.gid, por_peca=True, cancelar=cancelar, **TELA, **OP)
        except BaseException as e:  # noqa: BLE001
            fim.append(e)
    antes = set(_filhos(os.getpid()))
    th = threading.Thread(target=correr, daemon=True)
    th.start()
    try:
        netos, limite = [], time.monotonic() + 40
        while not netos and not fim and time.monotonic() < limite:
            netos = [n for p in set(_filhos(os.getpid())) - antes for n in _filhos(p)]
            time.sleep(.02)
        assert netos, f"nenhum ajudante apareceu: {fim}"
        time.sleep(1.5)  # ja entrou na conta
        netos = sorted({n for p in set(_filhos(os.getpid())) - antes for n in _filhos(p)})
        assert 1 <= len(netos) <= 2
    finally:
        cancelar.set()
        th.join(10)
    assert len(fim) == 1 and isinstance(fim[0], auxiliar.DesenhoCancelado)
    limite = time.monotonic() + 3
    while any(map(_vivo, netos)) and time.monotonic() < limite:
        time.sleep(.05)
    assert not [n for n in netos if _vivo(n)], "ajudante orfao continua calculando"
