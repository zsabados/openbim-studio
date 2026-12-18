# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-CI-C2-CHAVE (lote Opus V2D7; so o autor do oraculo edita): chave incremental do cache de desenho.
Contrato (cache.py): `CacheDesenho.chave` mantem assinatura e resultado; no modo grafo (sem `arquivo`) a mesma instancia guarda a
assinatura de cada elemento por arquivo IFC e so recalcula (por `cache._assinatura_elemento`, chamada pelo nome do modulo) os
elementos cujo conteudo lido mudou. Depois de cada chamada no modo grafo, `ultima_contagem` = {"recalculados": n, "reaproveitados": m}.
Referencia: uma instancia nova (fria) de CacheDesenho; o resumo da quente tem de ser IGUAL ao da fria em todo caso (o cache em disco
de hoje continua valendo). A mudanca vem do proprio modelo, nao do historico: a casa da C8a edita sem Historico (como a c2).
Hoje: falha porque `ultima_contagem` nao existe."""
import gc
import statistics
import threading
import time
import weakref

import ifcopenshell
import ifcopenshell.guid
import pytest
import s06_t07_aux as S7
from test_f2_v2d_c8a_oraculo_c import montar_200

RAZAO_MAX = 0.5  # mediana quente (1 movel mudou) / mediana fria, mesma maquina; prototipo do lote mediu 0,31 no Linux


def contagem(c):
    v = getattr(c, "ultima_contagem", None)
    if not (isinstance(v, dict) and set(v) == {"recalculados", "reaproveitados"}):
        pytest.fail("F2-CI-C2-CHAVE: CacheDesenho.ultima_contagem ainda nao existe (chave incremental nao implementada)")
    return v


def pedido(f, m, elementos=None):
    els = elementos if elementos is not None else sorted(
        (e for e in f.by_type("IfcElement") if not e.is_a("IfcOpeningElement")), key=lambda e: e.id())
    pav = f.by_type("IfcBuildingStorey")[0]
    return {"op": "desenho", "elementos": [[e.id(), e.GlobalId] for e in els],
            "vista": {"tipo": "PLANTA", "guid": m.vista, "pavimento": pav.GlobalId, "altura_corte_m": 1.2}}


class Mundo:
    def __init__(self, tmp, mp):
        from openbim_app.desenho import cache as C
        self.C, self.tmp, self.n = C, tmp, 0
        self.m = montar_200()
        self.f = self.m.f
        self.ped = pedido(self.f, self.m)
        self.q = C.CacheDesenho(tmp / "quente")
        self.esp, orig = [], C._assinatura_elemento

        def espiao(ifc, entrada, *a, **k):
            self.esp.append(entrada[1])
            return orig(ifc, entrada, *a, **k)
        mp.setattr(C, "_assinatura_elemento", espiao)

    def frio(self, f=None, ped=None, **kw):
        self.n += 1
        return self.C.CacheDesenho(self.tmp / f"frio{self.n}").chave(f or self.f, ped or self.ped, **kw)

    def quente(self, f=None, ped=None):
        """Chave quente, conferida com a fria; devolve (chave, guids recalculados)."""
        ped = ped or self.ped
        self.esp.clear()
        k = self.q.chave(f or self.f, ped)
        rec, c = list(self.esp), contagem(self.q)
        assert c["recalculados"] == len(rec), (c, rec)
        assert c["recalculados"] + c["reaproveitados"] == len(ped["elementos"]), c
        assert k == self.frio(f, ped), "chave quente diferente da fria (chave velha ou formato mudado)"
        return k, set(rec)


@pytest.fixture
def w(tmp_path, monkeypatch):
    w = Mundo(tmp_path, monkeypatch)
    w.k0, _ = w.quente()
    return w


def mover(e, dx):
    loc = e.ObjectPlacement.RelativePlacement.Location
    c = loc.Coordinates
    loc.Coordinates = (c[0] + dx, c[1], c[2])


def mudou(w, k_antes, devem=()):
    k, rec = w.quente()
    assert k != k_antes, "a mudanca nao mudou a chave"
    falta = {g.GlobalId if hasattr(g, "GlobalId") else g for g in devem} - rec
    assert not falta, f"nao recalculou {falta}"
    return k, rec


def test_01_nada_muda_nada_recalcula(w):
    k, rec = w.quente()
    assert k == w.k0 and rec == set()
    assert contagem(w.q) == {"recalculados": 0, "reaproveitados": len(w.ped["elementos"])}


def test_02_laco_da_c2_sem_historico_so_o_movel_movido(w):
    vistas = {w.k0}
    for i in range(20):
        p = w.m.pecas[2 + i % 18]
        mover(p, 10.0)
        k, rec = w.quente()
        assert rec == {p.GlobalId}, f"pedido {i}: recalculou {len(rec)} em vez de so o movel movido"
        vistas.add(k)
    assert len(vistas) == 21, "duas chaves iguais no laco (alguma edicao nao mudou a chave)"


def test_03_movimento_minimo_e_volta(w):
    p = w.m.pecas[0]
    loc = p.ObjectPlacement.RelativePlacement.Location
    c0 = tuple(loc.Coordinates)
    loc.Coordinates = (c0[0] + 1e-9, c0[1], c0[2])
    mudou(w, w.k0, [p])
    loc.Coordinates = c0
    k, rec = w.quente()
    assert k == w.k0 and rec == {p.GlobalId}, "voltar a peca ao lugar nao voltou a chave"


def test_04_material_compartilhado_das_paredes(w):
    paredes = [w.f.by_guid(g) for g in w.m.paredes]
    uso = paredes[0].HasAssociations[0].RelatingMaterial
    uso.ForLayerSet.MaterialLayers[0].Material.Name = "Outro material"
    _, rec = mudou(w, w.k0, paredes)
    assert not rec & {p.GlobalId for p in w.m.pecas}, "moveis sem o material foram recalculados"


def test_05_tipo_da_parede(w):
    paredes = [w.f.by_guid(g) for g in w.m.paredes]
    paredes[0].IsTypedBy[0].RelatingType.Name = "Tipo renomeado"
    mudou(w, w.k0, paredes)


def test_06_vao_muda_parede_e_porta_recalculam(w):
    porta = w.f.by_type("IfcDoor")[0]
    vao = porta.FillsVoids[0].RelatingOpeningElement
    mover(vao, 5.0)
    mudou(w, w.k0, [porta, vao.VoidsElements[0].RelatingBuildingElement])


def test_07_vao_novo_so_pelo_inverso(w):
    parede = w.f.by_guid(w.m.paredes[3])
    o = S7.caixa(w.f, "IfcOpeningElement", "Vnovo", 0.0, 6000.0, 0.0, 150.0, 900.0, 2100.0)
    w.f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=parede,
                      RelatedOpeningElement=o, **S7.kw(w.f))
    k, _ = mudou(w, w.k0, [parede])
    rel = parede.HasOpenings[-1]
    w.f.remove(rel)
    k2, _ = mudou(w, k, [parede])
    assert k2 == w.k0, "tirar o vao novo nao voltou a chave"


def test_08_propriedade_do_conjunto(w):
    e = next(x for x in w.f.by_type("IfcElement") if [r for r in x.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")])
    rel = next(r for r in e.IsDefinedBy if r.is_a("IfcRelDefinesByProperties"))
    prop = rel.RelatingPropertyDefinition.HasProperties[0]
    prop.Description = "mudou"
    mudou(w, w.k0, [e])


def _estilo(f, vermelho):
    cor = f.create_entity("IfcColourRgb", Red=vermelho, Green=0.0, Blue=0.0)
    som = f.create_entity("IfcSurfaceStyleShading", SurfaceColour=cor)
    return f.create_entity("IfcSurfaceStyle", Side="BOTH", Styles=[som]), cor


def test_09_estilo_no_item_da_peca(w):
    p = w.m.pecas[0]
    item = p.Representation.Representations[0].Items[0]
    est, cor = _estilo(w.f, 1.0)
    w.f.create_entity("IfcStyledItem", Item=item, Styles=[est])
    k, _ = mudou(w, w.k0, [p])
    cor.Red = 0.5
    mudou(w, k, [p])


def test_10_estilo_pelo_mapped_item(w):
    f, p = w.f, w.m.pecas[1]
    forma = p.Representation.Representations[0]
    item = forma.Items[0]
    origem = f.create_entity("IfcShapeRepresentation", ContextOfItems=forma.ContextOfItems, RepresentationIdentifier="Body",
                             RepresentationType="SweptSolid", Items=[item])
    mapa = f.create_entity("IfcRepresentationMap", MappingOrigin=f.create_entity(
        "IfcAxis2Placement3D", Location=f.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))), MappedRepresentation=origem)
    op = f.create_entity("IfcCartesianTransformationOperator3D",
                         LocalOrigin=f.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0)))
    forma.Items = [f.create_entity("IfcMappedItem", MappingSource=mapa, MappingTarget=op)]
    forma.RepresentationType = "MappedRepresentation"
    k, _ = mudou(w, w.k0, [p])
    est, cor = _estilo(f, 1.0)
    f.create_entity("IfcStyledItem", Item=item, Styles=[est])  # so alcancavel por MappingSource.MappedRepresentation.Items
    k2, _ = mudou(w, k, [p])
    cor.Green = 0.25
    mudou(w, k2, [p])


def test_11_pavimento_e_unidades(w):
    pav = w.f.by_type("IfcBuildingStorey")[0]
    pav.Elevation = (pav.Elevation or 0.0) + 100.0
    k, _ = mudou(w, w.k0)
    un = next(u for u in w.f.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT")
    un.Prefix = "CENTI" if un.Prefix != "CENTI" else "MILLI"
    mudou(w, k)


def test_12_apagado_novo_e_ordem(w):
    p = w.m.pecas[5]
    w.f.remove(p)  # o pedido ainda lista a peca: ramo "entidade nao existe"
    k, _ = mudou(w, w.k0)
    novo = S7.caixa(w.f, S7.MOVEL[w.f.schema], "Mnovo", 1000.0, 12000.0, 0.0, 800.0, 500.0, 750.0)
    S7.conter(w.f, w.f.by_type("IfcBuildingStorey")[0], novo)
    vivos = [e for e in w.f.by_type("IfcElement") if not e.is_a("IfcOpeningElement")]
    ped2 = pedido(w.f, w.m, sorted(vivos, key=lambda e: e.id()))
    k2, rec = w.quente(ped=ped2)
    assert novo.GlobalId in rec and k2 != k
    ped3 = pedido(w.f, w.m, sorted(vivos, key=lambda e: -e.id()))
    k3, rec = w.quente(ped=ped3)
    assert rec == set() and k3 != k2, "ordem trocada: reaproveita tudo, mas a chave segue a ordem do pedido"


def test_13_mesmo_guid_outra_entidade(w):
    p = w.m.pecas[7]
    g, velho = p.GlobalId, p.id()
    w.f.remove(p)
    novo = S7.caixa(w.f, S7.MOVEL[w.f.schema], "Mtroca", 3000.0, 3000.0, 0.0, 800.0, 500.0, 750.0)
    novo.GlobalId = g
    ped_novo = {**w.ped, "elementos": [[novo.id() if i == velho else i, gg] for i, gg in w.ped["elementos"]]}
    k, rec = w.quente(ped=ped_novo)
    assert g in rec and k != w.k0
    k2, rec2 = w.quente()  # pedido com o id velho: o guid acha a entidade nova
    assert k2 != w.k0 and g in rec2


def test_14_desfazer_e_refazer_com_historico(tmp_path):
    # casa propria: a de 200 m2 ja encerrou o historico dela (encerrar tira o arquivo do registro e o desfazer nao gravaria)
    from types import SimpleNamespace

    from openbim_app.desenho.cache import CacheDesenho
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    from test_f2_s03_c2_oraculo import casa, nivel, plantas
    f = casa("IFC4", "MILLIMETRE")
    n = nivel(f, "Térreo")
    pecas = [S7.caixa(f, "IfcWall", f"P{i}", 1000.0 * i, 0.0, 0.0, 150.0, 4000.0, 2800.0) for i in range(3)]
    pecas.append(S7.caixa(f, S7.MOVEL[f.schema], "M", 500.0, 500.0, 0.0, 800.0, 400.0, 700.0))
    S7.conter(f, n, *pecas)
    ped = pedido(f, SimpleNamespace(vista=plantas(f, n)[0].GlobalId), pecas)
    s, q, cont = SessaoModelo(f), CacheDesenho(tmp_path / "q"), iter(range(99))
    h = Historico(s, Lateral())

    def par():
        k = q.chave(f, ped)
        contagem(q)
        assert k == CacheDesenho(tmp_path / f"f{next(cont)}").chave(f, ped), "chave quente diferente da fria"
        return k
    try:
        k0 = par()
        with s.escrever() as esc, h.transacao(esc):
            mover(pecas[3], 250.0)
            pecas[0].Name = "Parede editada"
        k1 = par()
        assert k1 != k0
        with s.escrever() as esc:
            h.desfazer(esc)
        assert par() == k0, "desfazer nao voltou a chave"
        with s.escrever() as esc:
            h.refazer(esc)
        assert par() == k1, "refazer nao voltou a chave editada"
    finally:
        h.encerrar()


def test_15_dois_arquivos_com_os_mesmos_ids(w):
    f2 = ifcopenshell.file.from_string(w.f.to_string())
    mover(f2.by_guid(w.m.pecas[0].GlobalId), 40.0)
    k2, _ = w.quente(f=f2)
    assert k2 != w.k0, "outro arquivo com os mesmos ids devolveu a chave do primeiro"
    k, rec = w.quente()
    assert k == w.k0


def test_16_cancelado_no_meio_nao_deixa_memo_pela_metade(w, monkeypatch):
    C, p = w.C, w.m.pecas[4]
    mover(p, 30.0)
    atual = C._assinatura_elemento

    def corta(ifc, entrada, *a, **k):
        if entrada[1] == p.GlobalId:
            raise C.CacheCancelado("corte no meio da assinatura")
        return atual(ifc, entrada, *a, **k)
    monkeypatch.setattr(C, "_assinatura_elemento", corta)
    with pytest.raises(C.CacheCancelado):
        w.q.chave(w.f, w.ped)
    monkeypatch.setattr(C, "_assinatura_elemento", atual)
    mudou(w, w.k0, [p])
    mover(p, 30.0)
    ev = threading.Event()

    def marca(ifc, entrada, *a, **k):
        ev.set()  # cancela durante a peca: a proxima checagem corta
        return atual(ifc, entrada, *a, **k)
    monkeypatch.setattr(C, "_assinatura_elemento", marca)
    with pytest.raises(C.CacheCancelado):
        w.q.chave(w.f, w.ped, cancelar=ev)
    monkeypatch.setattr(C, "_assinatura_elemento", atual)
    w.quente()


def test_17_threads_na_mesma_instancia(w):
    for rodada in range(3):
        mover(w.m.pecas[rodada], 15.0)
        certo, erros = w.frio(), []

        def rodar():
            try:
                for _ in range(8):
                    if w.q.chave(w.f, w.ped) != certo:
                        erros.append("chave errada")
            except Exception as e:  # noqa: BLE001
                erros.append(repr(e))
        ts = [threading.Thread(target=rodar) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        assert not erros, erros[:3]


def test_18_nao_prende_o_arquivo(tmp_path):
    from openbim_app.desenho.cache import CacheDesenho
    m = montar_200()
    c, ped = CacheDesenho(tmp_path / "q"), pedido(m.f, m)
    c.chave(m.f, ped)
    contagem(c)
    ref = weakref.ref(m.f)
    del m
    gc.collect()
    assert ref() is None, "o memo da chave prende o arquivo IFC na memoria"


def test_19_modo_arquivo_motor_e_opcoes(w, tmp_path, monkeypatch):
    arq = tmp_path / "x.ifc"
    arq.write_text("ISO-10303-21;")
    assert w.q.chave(w.f, w.ped, arquivo=arq) == w.frio(arquivo=arq)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    k, rec = mudou(w, w.k0)
    monkeypatch.delenv("OBIM_VISIB_NATIVO")
    w.ped["vista"]["altura_corte_m"] = 1.5
    k2, _ = mudou(w, w.k0)
    assert k2 != k


def test_20_tempo_quente_ate_metade_do_frio(w):
    tq, tf = [], []
    for i in range(20):
        mover(w.m.pecas[i], 10.0)
        t0 = time.perf_counter()
        w.q.chave(w.f, w.ped)
        t1 = time.perf_counter()
        w.frio()
        tq.append(t1 - t0)
        tf.append(time.perf_counter() - t1)
        assert contagem(w.q)["recalculados"] == 1
    q, f = statistics.median(tq), statistics.median(tf)
    print(f"\nF2-CI-C2-CHAVE: quente {q * 1000:.1f} ms, frio {f * 1000:.1f} ms, razao {q / f:.2f}")
    assert q <= RAZAO_MAX * f, f"chave quente {q * 1000:.1f} ms > {RAZAO_MAX} x fria {f * 1000:.1f} ms"


def test_21_partes_e_projecoes_pelo_inverso(w):
    f, pav = w.f, w.f.by_type("IfcBuildingStorey")[0]
    conj = S7.elemento(f, "IfcElementAssembly", "Conjunto")
    filho = S7.caixa(f, "IfcMember", "Barra", 2000.0, 2000.0, 0.0, 250.0, 250.0, 2000.0)
    S7.conter(f, pav, conj)
    S7.agregar(f, conj, filho)
    parede = f.by_guid(w.m.paredes[1])
    saliencia = S7.caixa(f, "IfcProjectionElement", "Saliencia", 14000.0, 2000.0, 0.0, 100.0, 500.0, 2800.0)
    f.create_entity("IfcRelProjectsElement", GlobalId=ifcopenshell.guid.new(), RelatingElement=parede,
                    RelatedFeatureElement=saliencia, **S7.kw(f))
    w.ped = pedido(f, w.m, sorted((e for e in f.by_type("IfcElement") if not e.is_a("IfcFeatureElement")), key=lambda e: e.id()))
    k, _ = w.quente()
    mover(filho, 50.0)  # so pelo IsDecomposedBy do conjunto
    k2, _ = mudou(w, k, [conj])
    mover(saliencia, 50.0)  # so pelo HasProjections da parede
    mudou(w, k2, [parede])
