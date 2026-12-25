# SPDX-License-Identifier: AGPL-3.0-or-later
"""Parede reta: tipo, criar e ler, motor sem Qt (spec F2-S04 §2 e §3.1). Metros e mundo na API; unidade do arquivo por dentro."""
import math
import numbers
from collections import namedtuple
from types import SimpleNamespace

import ifcopenshell.api.context
import ifcopenshell.guid
import ifcopenshell.util.element
import ifcopenshell.util.placement as U
import ifcopenshell.util.unit as UU
import numpy
from shapely.geometry import Polygon

from openbim_app import niveis as N
from openbim_app import vistas_ifc as V
from openbim_app.estado_projeto import codificar_guid_id as _cod
from openbim_app.estado_projeto import EstadoProjetoInvalido
from openbim_app.estado_projeto import decodificar_guid_id as _decod
from openbim_app.sessao_modelo import ModeloOcupado

Geo = namedtuple("Geo", "nivel p1 p2 base altura espessura linha tipo invertida", defaults=(False,))
# nome -> offset / espessura numa parede de 1 camada (§2.3); a ordem é o desempate da leitura
LINHAS = {"eixo": -0.5, "direita": 0.0, "esquerda": -1.0, "nucleo_eixo": -0.5, "nucleo_direita": 0.0, "nucleo_esquerda": -1.0}
_FUNCAO = {"LoadBearing": "estrutura", "Finish": "acabamento"}
JUNCAO = "OBIM:JUNCAO"  # Description das relações de junção criadas por nós


class ParedeInvalida(ValueError):
    """Parede, tipo ou pedido que o motor recusa."""


def _k(f):  # unidade do arquivo por metro
    return 1.0 / UU.calculate_unit_scale(f)


def _ent(f, guid, classe, o):
    try:
        e = f.by_guid(guid)
    except (RuntimeError, TypeError):
        e = None
    if e is None or not e.is_a(classe):
        raise ParedeInvalida(f"{o} inexistente")
    return e


def _rel(f, cls, **kw):
    return f.create_entity(cls, GlobalId=ifcopenshell.guid.new(), **V._kw(f), **kw)


def _camada(t):  # (layer set, camada) de um tipo de exatamente 1 camada
    ls = [r.RelatingMaterial for r in t.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    if len(ls) != 1 or not ls[0].is_a("IfcMaterialLayerSet") or len(ls[0].MaterialLayers) != 1:
        raise ParedeInvalida("tipo sem exatamente 1 camada")
    return ls[0], ls[0].MaterialLayers[0]


def _esp(f, t):
    return _camada(t)[1].LayerThickness / _k(f)


def recuo(camadas, linha, invertida=False):
    """y da face direita do corpo medido da linha (esquerda = positivo). Camadas na ordem do IFC, da direita se não invertida."""
    esps = [c[1] for c in camadas]
    if invertida:
        esps, camadas = esps[::-1], camadas[::-1]
    total = math.fsum(esps)
    nucleo = [i for i, c in enumerate(camadas) if c[2] == "estrutura"] or [0, len(esps) - 1]  # sem estrutura: tudo
    s0, s1 = math.fsum(esps[:nucleo[0]]), math.fsum(esps[:nucleo[-1] + 1])
    h = {"eixo": total / 2, "direita": 0.0, "esquerda": total,
         "nucleo_eixo": (s0 + s1) / 2, "nucleo_direita": s0, "nucleo_esquerda": s1}[linha]
    return 0.0 - h  # sem -0.0 no IFC


def _layerset(t):
    ls = [r.RelatingMaterial for r in (t.HasAssociations or ()) if r.is_a("IfcRelAssociatesMaterial")]
    return ls[0] if len(ls) == 1 and ls[0].is_a("IfcMaterialLayerSet") and ls[0].MaterialLayers else None


def _ler_ls(f, ls, tp):  # ((material, espessura m, função), ...); sem função conhecida = estrutura
    lys = ls.MaterialLayers
    if f.schema == "IFC4":
        fns = [_FUNCAO.get(ly.Category) for ly in lys]
    else:
        v = next((q.NominalValue.wrappedValue for p in (tp.HasPropertySets or ()) if p.Name == "OBIM_Camadas"
                  for q in (getattr(p, "HasProperties", None) or ()) if q.Name == "Funcoes" and q.NominalValue), None)
        fns = v.split(";") if isinstance(v, str) else []
        fns = fns if len(fns) == len(lys) else [None] * len(lys)
    return tuple((getattr(ly.Material, "Name", None), ly.LayerThickness / _k(f),
                  fn if fn in _FUNCAO.values() else "estrutura") for ly, fn in zip(lys, fns))


def _camadas(f, tp):  # (layer set, camadas) do tipo, com quantas camadas tiver
    ls = _layerset(tp)
    if ls is None:
        raise ParedeInvalida("tipo sem camadas")
    return ls, _ler_ls(f, ls, tp)


def camadas_do_tipo(f, guid):
    return _camadas(f, _ent(f, guid, "IfcWallType", "tipo"))[1]


def _camadas_geo(f, tipo, esp):  # camadas que valem para a linha; sem tipo de 2+, uma de estrutura
    tp = _ent(f, tipo, "IfcWallType", "tipo") if tipo else None
    if tp is not None and (ls := _layerset(tp)) is not None and len(ls.MaterialLayers) > 1:
        return _ler_ls(f, ls, tp)
    return (("", esp, "estrutura"),)


def camadas_previa(sessao, g):  # só as linhas do núcleo dependem das camadas; None = sai da espessura
    if not g or not g.tipo or not g.linha.startswith("nucleo"):
        return None
    try:
        with sessao.ler(espera=0.2) as f:
            return _camadas_geo(f, g.tipo, g.espessura)
    except (ParedeInvalida, ModeloOcupado):
        return None


def _num(v, o):
    try:
        ok = isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:
        ok = False
    if not ok:
        raise ParedeInvalida(f"{o} inválido")
    return float(v)


def _txt(v, o):  # texto de 1 a 255 caracteres sem controle; devolve cortado nas pontas
    if not isinstance(v, str) or not v.isprintable() or not 1 <= len(v.strip()) <= 255:
        raise ParedeInvalida(f"{o} vazio, longo ou inválido")
    return v.strip()


def _validar(esp, *, pts=(), base=0.0, altura=1.0, linha="eixo", textos=()):  # toda entrada, antes da transação
    for p in pts:
        if not isinstance(p, (tuple, list)) or len(p) != 2 or any(abs(_num(c, "ponto")) > 1e6 for c in p):
            raise ParedeInvalida("ponto inválido")
    if abs(_num(base, "base")) > 1000 or not 0 < _num(altura, "altura") <= 100 or not isinstance(linha, str) or linha not in LINHAS:
        raise ParedeInvalida("base, altura ou linha inválidas")
    if not 0.01 <= _num(esp, "espessura") <= 2.0:
        raise ParedeInvalida("espessura fora de 0,01 a 2,00 m")
    return [_txt(t, o) for t, o in textos]


def _achar(f, esp):  # 1º tipo (por nome) de 1 camada com essa espessura
    for t in sorted(f.by_type("IfcWallType"), key=lambda t: t.Name or ""):
        try:
            if abs(_esp(f, t) - esp) <= 1e-6:
                return t
        except ParedeInvalida:
            pass


def _novo_tipo(f, nome, esp, material):
    mat = next((m for m in f.by_type("IfcMaterial") if m.Name == material), None) or f.createIfcMaterial(material)
    tp = _rel(f, "IfcWallType", Name=nome, PredefinedType="NOTDEFINED")
    ls = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(mat, esp * _k(f))], nome)
    _rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=ls)
    return tp


def _contexto(f, tipo, ident, vista):  # sub-contexto existente ou criado uma vez
    for c in f.by_type("IfcGeometricRepresentationSubContext"):
        if (c.ContextType, c.ContextIdentifier, c.TargetView) == (tipo, ident, vista):
            return c
    pai = next((c for c in f.by_type("IfcGeometricRepresentationContext", include_subtypes=False) if c.ContextType == tipo), None)
    pai = pai or ifcopenshell.api.context.add_context(f, context_type=tipo)
    return ifcopenshell.api.context.add_context(f, context_type=tipo, context_identifier=ident, target_view=vista, parent=pai)


def _gravar(f, parede, geo, tp):  # posição, Axis, Body e usage (§2.1 a §2.3); geo.p1/p2 no mundo, em metros
    k, n = _k(f), f.by_guid(geo.nivel)
    ls, camadas = _camadas(f, tp)
    t, vira = math.fsum(c[1] for c in camadas), geo.invertida and len(camadas) > 1
    a, b = numpy.array(geo.p1, float), numpy.array(geo.p2, float)
    L = float(numpy.linalg.norm(b - a))
    u = (b - a) / L
    mn = U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    o = inv @ (a[0] * k, a[1] * k, mn[2, 3] + geo.base * k, 1.0)  # mundo -> relativo ao nível
    x = inv[:3, :3] @ (u[0], u[1], 0.0)
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    parede.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
        pt(*o[:3]), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection([float(v) for v in x])))
    off = recuo(camadas, geo.linha, vira) * k
    pts = [pt(0, off), pt(L * k, off), pt(L * k, off + t * k), pt(0, off + t * k), pt(0, off)]
    sol = f.createIfcExtrudedAreaSolid(f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcPolyline(pts)),
                                       f.createIfcAxis2Placement3D(pt(0, 0, 0)), f.createIfcDirection((0.0, 0.0, 1.0)), round(geo.altura * k, 6))
    eixo = f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint((L * k, 0.0))])
    parede.Representation = f.createIfcProductDefinitionShape(None, None, [
        f.createIfcShapeRepresentation(_contexto(f, "Plan", "Axis", "GRAPH_VIEW"), "Axis", "Curve2D", [eixo]),
        f.createIfcShapeRepresentation(_contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", [sol])])
    _rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[parede],
         RelatingMaterial=f.createIfcMaterialLayerSetUsage(ls, "AXIS2", "NEGATIVE" if vira else "POSITIVE",
                                                            off + t * k if vira else off))


def criar(sessao, historico, geo, topo_preso=False, *, fabrica=None, juntar=None, topo_nivel=None):
    if not isinstance(topo_preso, bool):
        raise ParedeInvalida("topo_preso inválido")
    if juntar is not None and not isinstance(juntar, bool):
        raise ParedeInvalida("juntar inválido")
    if not isinstance(geo, Geo):
        raise ParedeInvalida("geo inválido")
    if not isinstance(geo.invertida, bool):
        raise ParedeInvalida("invertida inválida")
    if fabrica is not None and (not isinstance(fabrica, (tuple, list)) or len(fabrica) != 2):
        raise ParedeInvalida("fábrica inválida")
    tx = _validar(geo.espessura, pts=(geo.p1, geo.p2), base=geo.base, altura=geo.altura, linha=geo.linha,
                  textos=((fabrica[0], "nome da fábrica"), (fabrica[1], "material")) if fabrica else ())
    if numpy.hypot(geo.p2[0] - geo.p1[0], geo.p2[1] - geo.p1[1]) < 0.01:
        raise ParedeInvalida("comprimento inválido")
    fabrica = tuple(tx) or None
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        n = _ent(f, geo.nivel, "IfcBuildingStorey", "nível")
        if not N.nivel_ok(n):
            raise ParedeInvalida("nível sem posição, singular ou inclinado")
        if not round(geo.altura * _k(f), 6) > 0:
            raise ParedeInvalida("altura some na unidade do arquivo")
        if geo.tipo is not None:
            tp = _ent(f, geo.tipo, "IfcWallType", "tipo")
            camadas = _camadas(f, tp)[1]
            if abs(math.fsum(c[1] for c in camadas) - geo.espessura) > 1e-6:
                raise ParedeInvalida("espessura difere das camadas do tipo")
            geo = geo._replace(invertida=geo.invertida and len(camadas) > 1)
        elif (tp := _achar(f, geo.espessura)) is None:
            if not fabrica:
                raise ParedeInvalida("sem tipo reusável nem fábrica")
            if fabrica[0] in {(t.Name or "").strip() for t in f.by_type("IfcWallType")}:
                raise ParedeInvalida("nome da fábrica já usado por tipo de outra espessura")
        if geo.tipo is None:
            geo = geo._replace(invertida=False)
        topo = None
        if topo_preso:  # a altura do geo é validada acima mas não usada
            topo, alt = _acima(f, geo.nivel, geo.base, topo_nivel)
            geo = geo._replace(altura=alt / _k(f))
        with historico.transacao(esc, rotulo="Criar parede") as t:
            tp = tp or _novo_tipo(f, fabrica[0], geo.espessura, fabrica[1])
            w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            _vincular(f, w, tp)
            if n.ContainsElements:
                r = n.ContainsElements[0]
                r.RelatedElements = (*r.RelatedElements, w)
            else:
                _rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[w], RelatingStructure=n)
            _gravar(f, w, geo, tp)
            if topo:
                t.lado.criar("paredes", _cod(w.GlobalId), _registro(topo))
            if juntar:
                from openbim_app import juncoes
                juncoes.resolver(f, t.lado, [w.GlobalId])
            elif juntar is False:
                t.lado.criar("juncoes", _cod(w.GlobalId), {"versao": 1, "inicio": True, "fim": True, "meio": True})
            from openbim_app import rodapes
            rodapes.seguir(f, t.lado)  # parede nova corta o rodapé
        return w.GlobalId


def _registro(topo, invertida=False):
    return {"versao": 1, "topo_nivel": topo, "invertida": invertida}


def _acima(f, nivel, base, topo=None):  # (GlobalId do nível `topo` ou do imediatamente acima, altura até ele em unidade do arquivo)
    if not N.niveis_ok(f):  # portão do C3, antes de ler_niveis
        raise ParedeInvalida("nível sem posição, singular ou inclinado")
    try:
        ns = N.ler_niveis(f)
    except N.NivelInvalido as e:
        raise ParedeInvalida(str(e)) from e
    c = next(n.cota for n in ns if n.guid == nivel)
    t = next((n for n in ns if (n.cota > c if topo is None else n.guid == topo)), None)  # ler_niveis ordena por cota
    if t is None or t.cota <= c:
        raise ParedeInvalida("sem nível acima")
    alt = round(t.cota - (c + base * _k(f)), 6)
    if invertida(f, alt):
        raise ParedeInvalida("o nível de cima fica a menos de 1 cm da base da parede")
    return t.guid, alt


def mudar(sessao, historico, guid, *, tipo=None, altura=None, topo_preso=None, linha=None, inverter=False, topo_nivel=None):
    if any(x is not None and not isinstance(x, bool) for x in (topo_preso,)) or not isinstance(inverter, bool):
        raise ParedeInvalida("topo_preso ou inverter inválido")
    if (tipo is not None and not isinstance(tipo, str)) or (linha is not None and (not isinstance(linha, str) or linha not in LINHAS)):
        raise ParedeInvalida("tipo ou linha inválido")
    if topo_nivel is not None:  # escolher o nível já prende o topo
        if not isinstance(topo_nivel, str) or topo_preso is False:
            raise ParedeInvalida("topo_nivel inválido")
        topo_preso = True
    if altura is not None and not 0 < _num(altura, "altura") <= 100:
        raise ParedeInvalida("altura fora de 0 a 100 m")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        so_topo = topo_preso is not None and tipo is None and altura is None and linha is None and not inverter
        mot, g = _analisar(f, guid, permitir_abertura=so_topo)  # porta e janela só deixam trocar o topo
        if mot:
            raise ParedeInvalida(f"parede travada: {mot}")
        try:
            i = _cod(guid)
        except EstadoProjetoInvalido:  # GlobalId de fora: sem registro possível
            i = None
        r = None if i is None else historico._lat.obter("paredes", i)
        presa = _presa(f, guid, r) is not None
        if altura is not None and (topo_preso or (topo_preso is None and presa)):
            raise ParedeInvalida("altura travada: topo preso")
        n, tp = g, None
        if tipo is not None and tipo != g.tipo:
            tp = _ent(f, tipo, "IfcWallType", "tipo")
            cam = _camadas(f, tp)[1]
            esp = math.fsum(c[1] for c in cam)
            if not 0.01 <= esp <= 2.0:  # antes da transação: tipo ruim não abre histórico
                raise ParedeInvalida("espessura do tipo fora de 0,01 a 2,00 m")
            n = n._replace(tipo=tipo, espessura=esp, invertida=n.invertida and len(cam) > 1)
        camadas = _camadas_geo(f, n.tipo, n.espessura)
        # nome de linha que cai no mesmo lugar (parede simples: núcleo = face) não é mudança
        if linha is not None and abs(recuo(camadas, linha, n.invertida) - recuo(camadas, n.linha, n.invertida)) > 1e-6:
            n = _deslocar(n, linha, camadas)
        if inverter:  # p1 e p2 ficam
            n = _trocar_lado(n, camadas)
        if altura is not None and abs(altura - n.altura) > 1e-6:
            if not round(altura * _k(f), 6) > 0:
                raise ParedeInvalida("altura some na unidade do arquivo")
            n = n._replace(altura=altura)
        topo = topo_preso is not None and (topo_preso != presa or topo_nivel not in (None, r and r.get("topo_nivel")))
        if n == g and not topo:
            return None
        if n != g:  # sem tipo de 1 camada não há espessura para regravar
            tp = tp or (f.by_guid(g.tipo) if g.tipo else None)
            if tp is None:
                raise ParedeInvalida("parede sem tipo")
            _camadas(f, tp)
        if topo and i is None:
            raise ParedeInvalida("GlobalId fora do padrão: não prende")
        t_, alt = _acima(f, g.nivel, g.base, topo_nivel) if topo and topo_preso else (None, None)
        if t_ and not _cabe(f, guid, alt):
            raise ParedeInvalida("porta ou janela não cabe nesta altura, ou o vão não se lê")
        from openbim_app import juncoes
        juntas = juncoes.afetar(f, [guid])
        with historico.transacao(esc, rotulo="Editar parede") as t:
            if n != g:
                _vincular(f, f.by_guid(guid), tp)
                _regravar(f, f.by_guid(guid), n, tp)
            if t_:
                _corpo(f, guid).Depth = alt
                (t.lado.criar if r is None else t.lado.alterar)("paredes", i, _registro(t_))
            elif topo:  # volta a fixa: mantém o Depth
                t.lado.apagar("paredes", i)
            if n != g or t_:  # só o topo também muda a altura, e com ela quem passa
                juncoes.resolver(f, t.lado, juntas)
            if n != g:
                from openbim_app import pisos
                pisos.seguir_paredes(f, t.lado, [guid])
    return t.resumo


def _checar_mover(f, guids, v):  # posição que não se calcula (sem posição, grade, eixo nulo, 2D) não move
    k = _k(f)
    mexe = {g for g0 in guids for g in (g0, *N.dependentes(f, g0))}
    for g in mexe:
        e = f.by_guid(g)
        m = U.get_local_placement(e.ObjectPlacement) if e.ObjectPlacement else None
        if (m is None and e.is_a("IfcWall")) or (m is not None and not numpy.isfinite(m).all()):
            raise ParedeInvalida("posição que não se calcula")
        if m is not None and e.is_a("IfcWall") and (abs(m[:2, 3] / k + numpy.array(v[:2])) > 1e6).any():
            raise ParedeInvalida("destino fora de 1e6 m")


def mover(sessao, historico, guids, vetor):  # R14, decisões 10 e 11: anda o lote inteiro (e dependentes) no mundo, num passo
    if not isinstance(guids, (list, tuple)) or any(not isinstance(g, str) for g in guids) \
            or not isinstance(vetor, (list, tuple)) or len(vetor) != 3:
        raise ParedeInvalida("guids ou vetor inválido")
    v = [_num(c, "vetor") for c in vetor]
    if any(abs(c) > 1e6 for c in v) or v[2] != 0:
        raise ParedeInvalida("vetor fora de 1e6 m ou com dz")
    if not guids or not any(v):
        return None
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, _k(esc.arquivo)
        ws = [_ent(f, g, "IfcWall", "parede") for g in dict.fromkeys(guids)]
        from openbim_app import edicao, esquadrias, juncoes
        try:
            g_m = [w.GlobalId for w in ws]
            _checar_mover(f, g_m, v)
            esticar = edicao.planejar_esticar(f, historico._lat, g_m, v)
            todas = g_m + [p[0] for p in esticar]
            juntas = juncoes.afetar(f, todas)
            with historico.transacao(esc, rotulo="Mover") as t:
                N._mover(f, g_m, tuple(c * k for c in v))
                for g, nova, tp_w, abs_ed in esticar:
                    edicao._regravar_parede(f, f.by_guid(g), nova, tp_w, abs_ed, esquadrias)
                juncoes.resolver(f, t.lado, juntas)
                from openbim_app import pisos
                pisos.seguir_paredes(f, t.lado, todas)
        except (ParedeInvalida, esquadrias.EsquadriaInvalida):
            raise
        except Exception as e:  # noqa: BLE001  grade, posição 2D, arquivo estragado
            raise ParedeInvalida("não foi possível mover") from e
    return t.resumo


def _espelho(linha):  # direita <-> esquerda, também no núcleo; os eixos ficam
    return linha.replace("direita", "#").replace("esquerda", "direita").replace("#", "esquerda")


def _trocar_lado(g, camadas):  # inverter e espelhar: a linha troca de face e as camadas, de lado
    return g._replace(linha=_espelho(g.linha), invertida=len(camadas) > 1 and not g.invertida)


def _deslocar(g, linha, camadas):  # a linha muda de lado e o corpo fica no mundo: p1 e p2 andam para a esquerda
    u = numpy.subtract(g.p2, g.p1)
    e = (recuo(camadas, g.linha, g.invertida) - recuo(camadas, linha, g.invertida)) * numpy.array((-u[1], u[0])) / numpy.linalg.norm(u)
    return g._replace(linha=linha, p1=tuple((g.p1 + e).tolist()), p2=tuple((g.p2 + e).tolist()))


def _vincular(f, w, tp):  # 1 relação por tipo: tira a parede da antiga (vazia sai) e põe na do tipo
    for r in list(f.by_type("IfcRelDefinesByType")):
        if w in r.RelatedObjects:
            if r.RelatingType == tp:
                return
            if len(r.RelatedObjects) == 1:
                f.remove(r)
            else:
                r.RelatedObjects = [x for x in r.RelatedObjects if x != w]
    rt = next((r for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp), None)
    if rt:
        rt.RelatedObjects = (*rt.RelatedObjects, w)
    else:
        _rel(f, "IfcRelDefinesByType", RelatedObjects=[w], RelatingType=tp)


def _religar_filhos(f, velho, novo):  # peças presas ao placement antigo passam ao novo, paradas no mundo
    if velho is None or velho == novo or velho.PlacesObject:  # outro produto ainda usa o antigo: continua válido
        return
    inv = numpy.linalg.inv(U.get_local_placement(novo))
    for p in [p for p in f.get_inverse(velho) if p.is_a("IfcLocalPlacement") and p.PlacementRelTo == velho]:
        m, rel = inv @ U.get_local_placement(p), p.RelativePlacement
        p.RelativePlacement = f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint(m[:3, 3].tolist()), f.createIfcDirection(m[:3, 2].tolist()),
            f.createIfcDirection(m[:3, 0].tolist()))
        p.PlacementRelTo = novo
        ifcopenshell.util.element.remove_deep2(f, rel)


def _regravar(f, w, geo, tp):  # _gravar e depois solta posição, corpo e material antigos: nada órfão
    mats = [r for r in w.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    velhos = [w.ObjectPlacement, w.Representation]
    _gravar(f, w, geo, tp)
    for r in mats:
        if len(r.RelatedObjects) > 1:
            r.RelatedObjects = [x for x in r.RelatedObjects if x != w]
        else:
            ifcopenshell.util.element.remove_deep2(f, r)
    _religar_filhos(f, velhos[0], w.ObjectPlacement)
    for e in velhos:  # com outro dono (corpo compartilhado) o remove_deep2 não apaga
        ifcopenshell.util.element.remove_deep2(f, e)


def _corpo(f, guid):  # a extrusão do Body; só depois de ler
    return next(r for r in f.by_guid(guid).Representation.Representations if r.RepresentationIdentifier == "Body").Items[0]


def _presa(f, guid, r):  # (extrusão, Geo) da parede presa; None = solta. Não lê os outros níveis
    try:  # limite de confiança: arquivo e .obim editados fora
        if not registro_ok(r) or not f.by_guid(r["topo_nivel"]).is_a("IfcBuildingStorey"):
            return None
        mot, g = _analisar(f, guid, permitir_abertura=True)  # com porta ou janela continua presa
        return None if mot else (_corpo(f, guid), g)
    except Exception:
        return None


def _cabe(f, guid, alt):  # todo vão cabe na altura nova (unidade do arquivo)? altura igual sempre cabe
    from openbim_app import esquadrias
    w, k = f.by_guid(guid), _k(f)
    if not w.HasOpenings or abs(alt - _corpo(f, guid).Depth) / k <= 1e-6:
        return True
    base = _base_parede(f, w)[1]
    for r in w.HasOpenings:
        try:  # vão de fora pode estar quebrado
            iv = esquadrias._intervalo_vao_na_parede(f, w, base, r.RelatedOpeningElement)
        except Exception:
            return False
        if iv is None or iv[2] + iv[3] > alt / k + 1e-6:  # peitoril + altura
            return False
    return True


def _z(f, p, cotas):  # z da base no edifício (a conta de `ler`), ou None
    return None if p is None or p[1].nivel not in cotas else cotas[p[1].nivel] + p[1].base * _k(f)


def _topo(r, z, cotas):  # altura nova até o topo preso, ou None (solta)
    return None if z is None or r["topo_nivel"] not in cotas else round(cotas[r["topo_nivel"]] - z, 6)


def presas(f, lado):  # GlobalId das paredes presas agora
    return {g for _, g, r in registros(lado) if _presa(f, g, r) is not None}


def existe(f, guid):  # parede que ainda existe, mesmo sem corpo simples
    try:
        return f.by_guid(guid).is_a("IfcWall")
    except (RuntimeError, TypeError, ValueError):
        return False


def invertida(f, alt):  # altura (unidade do arquivo) abaixo de 1 cm
    return bool(round(alt, 6) / _k(f) < 0.01)  # bool puro: o lateral só aceita JSON


def registro_ok(r):  # registro .obim de topo completo; outro = parede solta
    return isinstance(r, dict) and isinstance(r.get("topo_nivel"), str) and isinstance(r.get("invertida"), bool)


def registros(lado):  # (id, GlobalId, registro) das paredes; id que não decodifica (lixo) fica de fora e intacto
    out = []
    for i in lado.ids("paredes"):
        try:
            out.append((i, _decod(i), lado.obter("paredes", i)))
        except EstadoProjetoInvalido:
            pass
    return out


def recalcular_topos(f, lado, antes=None):  # dentro da transação do plano de níveis; antes = presas de antes do plano; devolve as invertidas
    cotas = {n.guid: n.cota for n in N.ler_niveis(f)}
    inv = []
    for i, g, r in registros(lado):
        p = _presa(f, g, r) if antes is None or g in antes else None  # a releitura é só para o z
        alt = _topo(r, _z(f, p, cotas), cotas)
        if alt is None:  # solta (parede, topo ou registro ruim): vira fixa, o Depth fica
            lado.apagar("paredes", i)
            continue
        ruim = invertida(f, alt) or not _cabe(f, g, alt)  # fica a altura de antes, ainda presa
        if ruim:
            inv.append(g)
        elif p[0].Depth != alt:
            p[0].Depth = alt
        if ruim != r["invertida"]:
            lado.alterar("paredes", i, {**r, "invertida": ruim})
    return sorted(inv)


def criar_tipo(sessao, historico, nome, espessura, material):
    nome, material = _validar(espessura, textos=((nome, "nome"), (material, "material")))
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if nome in {(t.Name or "").strip() for t in f.by_type("IfcWallType")}:
            raise ParedeInvalida("nome repetido")
        with historico.transacao(esc, rotulo="Criar tipo de parede"):
            return _novo_tipo(f, nome, espessura, material).GlobalId


def _validar_camadas(camadas):
    from openbim_app import pisos
    try:
        cam = pisos._validar_camadas(camadas)
    except pisos.PisoInvalido as e:
        raise ParedeInvalida(str(e)) from e
    if math.fsum(c.espessura for c in cam) > 2.0:
        raise ParedeInvalida("espessura fora de 0,01 a 2,00 m")
    return cam


def criar_tipo_camadas(sessao, historico, nome, camadas):
    from openbim_app import pisos
    nome = _txt(nome, "nome")
    cam = _validar_camadas(camadas)
    fam = SimpleNamespace(classe_tipo="IfcWallType", predef_tipo="NOTDEFINED")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if nome in {(t.Name or "").strip() for t in f.by_type("IfcWallType")}:
            raise ParedeInvalida("nome repetido")
        with historico.transacao(esc, rotulo="Criar tipo de parede"):
            return pisos._novo_tipo(f, nome, cam, fam).GlobalId


Reconhecimento = namedtuple("Reconhecimento", "estado motivo")
TOL_MM, TOL_ANG = 5e-4, 1e-3


def _ang(v):
    v = numpy.asarray(v, float)
    return math.acos(max(-1.0, min(1.0, v[2] / numpy.linalg.norm(v))))


def unioes(w):
    """Relações de junção nossas em que a parede entra."""
    return [r for r in (*(getattr(w, "ConnectedTo", None) or ()), *(getattr(w, "ConnectedFrom", None) or ()))
            if r.is_a("IfcRelConnectsPathElements") and r.Description == JUNCAO]


def _eixo(reps):  # os 2 pontos do Axis; () se o item não é uma linha de 2 pontos; None sem Axis
    ax = [r for r in reps if r.RepresentationIdentifier == "Axis"]
    if not ax:
        return None
    it = ax[0].Items
    c = it[0] if len(ax) == 1 and len(it) == 1 else None
    if c is not None and c.is_a("IfcPolyline"):
        ap = [q.Coordinates[:2] for q in c.Points]
    elif c is not None and c.is_a("IfcIndexedPolyCurve") and not c.Segments:
        ap = [q[:2] for q in c.Points.CoordList]
    else:
        ap = ()
    return ap if len(ap) == 2 else ()


def _desenhado(f, w):  # (x0, y0, x1, y1, t) pelo Axis e usage, na parede; None se falta um deles
    ap = _eixo(w.Representation.Representations)
    us = [r.RelatingMaterial for r in w.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    if not ap or len(us) != 1 or not us[0].is_a("IfcMaterialLayerSetUsage"):
        return None
    t = math.fsum(ly.LayerThickness for ly in us[0].ForLayerSet.MaterialLayers)
    y0 = ap[0][1] + us[0].OffsetFromReferenceLine - (t if us[0].DirectionSense == "NEGATIVE" else 0.0)
    return ap[0][0], y0, ap[1][0], y0 + t, t


def _base_parede(f, w, desenhado=False):
    k = _k(f)
    tol = TOL_MM * k
    if w.is_a("IfcCurtainWall") or w.is_a("IfcWallElementedCase") or any(r.RelatedObjects for r in (w.IsDecomposedBy or ())):
        return "partes", None
    p = w.ObjectPlacement
    while p is not None:
        if not p.is_a("IfcLocalPlacement"):
            return "grade", None
        p = p.PlacementRelTo
    cont = [r.RelatingStructure for r in (w.ContainedInStructure or ())]
    if len(cont) != 1 or not cont[0].is_a("IfcBuildingStorey") or w.ObjectPlacement is None or not N.nivel_ok(cont[0]):
        return "sem_nivel", None
    reps = w.Representation.Representations if w.Representation else ()
    bd = [r for r in reps if r.RepresentationIdentifier == "Body"]
    if len(bd) != 1 or len(bd[0].Items) != 1 or bd[0].Items[0].is_a() != "IfcExtrudedAreaSolid":
        return "corpo", None
    ex = bd[0].Items[0]
    if ex.Depth <= 0:
        return "corpo", None
    pr = ex.SweptArea
    junta = desenhado or bool(unioes(w))  # corpo cortado ou esticado: o desenhado vem do Axis e do usage
    if pr.is_a() == "IfcRectangleProfileDef":
        X, Y = pr.XDim / 2, pr.YDim / 2
        pm = U.get_axis2placement(pr.Position) if pr.Position else numpy.eye(4)
        pts = [tuple((pm @ (x, y, 0.0, 1.0))[:2]) for x, y in ((-X, -Y), (X, -Y), (X, Y), (-X, Y))]
    elif pr.is_a() == "IfcArbitraryClosedProfileDef":
        c = pr.OuterCurve
        if c.is_a("IfcPolyline"):
            pts = [tuple(q.Coordinates[:2]) for q in c.Points]
        elif c.is_a("IfcIndexedPolyCurve") and not c.Segments:
            pts = [tuple(q[:2]) for q in c.Points.CoordList]
        else:
            return "perfil", None
        if len(pts) > 1 and numpy.allclose(pts[0], pts[-1], atol=1e-9 * k):
            pts = pts[:-1]
        if len(pts) != 4 and not (junta and len(pts) > 2 and Polygon(pts).is_valid):
            return "perfil", None
    else:
        return "perfil", None
    P4 = numpy.array(pts, float)
    for i in range(0 if junta else 4):
        a, b = P4[i] - P4[i - 1], P4[(i + 1) % 4] - P4[i]
        if abs(numpy.dot(a, b)) > TOL_ANG * numpy.linalg.norm(a) * numpy.linalg.norm(b):
            return "perfil", None
    try:
        Mw = U.get_local_placement(w.ObjectPlacement)
        Ms = U.get_axis2placement(ex.Position) if ex.Position else numpy.eye(4)
        if any(len(q.Location.Coordinates) != 3 for q in (w.ObjectPlacement.RelativePlacement, ex.Position) if q):
            return "sem_nivel", None
    except Exception:
        return "sem_nivel", None
    R3 = (Mw @ Ms)[:3, :3]
    if not numpy.all(numpy.isfinite(Mw)) or not numpy.allclose(R3.T @ R3, numpy.eye(3), atol=1e-6) or numpy.linalg.det(R3) < 0.5:
        return "sem_nivel", None
    d = (Mw @ Ms)[:3, :3] @ numpy.array(ex.ExtrudedDirection.DirectionRatios, float)
    if d[2] <= 0 or _ang(d) > TOL_ANG or _ang(Mw[:3, 2]) > TOL_ANG or _ang((Mw @ Ms)[:3, 2]) > TOL_ANG:
        return "inclinada", None
    loc = numpy.array([(Ms @ (x, y, 0.0, 1.0))[:2] for x, y in P4])
    if junta:
        d = _desenhado(f, w)
        if d is None:
            return "eixo", None
        x0, y0, x1, y1, t = d
        if loc[:, 1].min() < y0 - tol or loc[:, 1].max() > y1 + tol:
            return "perfil", None
    else:
        e = loc[1] - loc[0]
        if min(abs(e[0]), abs(e[1])) > TOL_ANG * numpy.linalg.norm(e):
            return "orientacao", None
        x0, y0 = loc.min(0)
        x1, y1 = loc.max(0)
        if x1 - x0 <= y1 - y0:
            return "orientacao", None
        t = float(y1 - y0)
    if not 0.01 * k - tol <= t <= 2.0 * k + tol:
        return "perfil", None
    return None, (k, tol, cont, reps, ex, Mw, Ms, x0, y0, x1, y1, t)


def pegada(arquivo, guid):
    """(cantos_4pts_mundo_m, espessura_m) de parede reta mesmo com abertura/camadas/linha, ou None."""
    try:
        if not isinstance(guid, str):
            return None
        w = arquivo.by_guid(guid)
        if w is None or not (w.is_a("IfcWall") or w.is_a("IfcCurtainWall")):
            return None
        mot, base = _base_parede(arquivo, w)
        if mot is not None:
            return None
        k, _, _, _, _, Mw, Ms, x0, y0, x1, y1, t = base
        cantos = tuple((Mw @ (cx, cy, 0.0, 1.0))[:2] / k for cx, cy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
        cantos = tuple((float(p[0]), float(p[1])) for p in cantos)
        if not all(math.isfinite(c) for p in cantos for c in p) or not math.isfinite(t / k):
            return None
        return cantos, float(t / k)
    except Exception:
        return None


def _analisar(f, guid, permitir_abertura=False, desenhado=False):  # (motivo, dados)
    try:
        w = f.by_guid(guid)
    except (RuntimeError, TypeError, ValueError):
        w = None
    if w is None or not (w.is_a("IfcWall") or w.is_a("IfcCurtainWall")):
        raise ParedeInvalida("parede inexistente")
    mot, base = _base_parede(f, w, desenhado)
    if mot is not None:
        return mot, None
    k, tol, cont, reps, ex, Mw, Ms, x0, y0, x1, y1, t = base
    if w.HasOpenings and not permitir_abertura:
        return "abertura", None
    tp = ifcopenshell.util.element.get_type(w)
    lt = [] if tp is None else [r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    lt = [x for x in lt if x.is_a("IfcMaterialLayerSet")]
    mats = [r.RelatingMaterial for r in w.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    mt = mats[0] if mats else None
    ls = mt.ForLayerSet if mt is not None and mt.is_a("IfcMaterialLayerSetUsage") else None
    varias = any(len(x.MaterialLayers) > 1 for x in (*lt, *([ls] if ls else [])))
    camadas = (("", t / k, "estrutura"),)
    if varias:  # editável só com o mesmo conjunto do tipo (ou igual): regravar não pode trocar as camadas dela
        if len(mats) != 1 or len(lt) != 1 or ls is None:
            return "camadas", None
        camadas = _ler_ls(f, ls, tp)
        do_tipo = _ler_ls(f, lt[0], tp)
        if len(camadas) != len(do_tipo) or any(a[::2] != b[::2] or abs(a[1] - b[1]) * k > tol for a, b in zip(camadas, do_tipo)):
            return "camadas", None
    elif any(len(x.MaterialLayers) != 1 or abs(x.MaterialLayers[0].LayerThickness - t) > tol for x in lt):
        return "material", None
    us = None
    if len(mats) > 1:
        return "material", None
    if mats:
        if ls is not None:
            if mt.LayerSetDirection != "AXIS2" or abs(math.fsum(ly.LayerThickness for ly in ls.MaterialLayers) - t) > tol:
                return "material", None
            us = mt
        elif not mt.is_a("IfcMaterial"):
            return "material", None
    ap = _eixo(reps)
    if ap is not None:
        if len(ap) != 2:
            return "eixo", None
        (a0, b0), (a1, b1) = ap
        if abs(a0) > tol or abs(b0) > tol or abs(b1 - b0) > tol or a1 <= a0 or abs(a0 - x0) > tol or abs((a1 - a0) - (x1 - x0)) > tol:
            return "eixo", None
        yr = b0
    else:
        yr = (y0 + y1) / 2
    off = y0 - yr
    if us is not None:
        uo = us.OffsetFromReferenceLine - (t if us.DirectionSense == "NEGATIVE" else 0.0)
        if abs(uo - off) > tol:
            return "material", None
    vira = varias and us.DirectionSense == "NEGATIVE"
    erros = {x: abs(recuo(camadas, x, vira) * k - off) for x in LINHAS}
    perto = min(erros.values())
    if perto > tol:
        return "linha", None
    ln = next(x for x, e in erros.items() if e <= perto + 1e-6 * k)  # a mais próxima; ordem só no empate
    n = cont[0]
    M = Mw @ Ms
    q1, q2 = M @ (x0, yr, 0.0, 1.0), M @ (x1, yr, 0.0, 1.0)
    if not numpy.all(numpy.isfinite((q1, q2))):  # transbordo: trava
        return "sem_nivel", None
    zn = U.get_local_placement(n.ObjectPlacement)[2, 3]
    return None, Geo(n.GlobalId, (float(q1[0] / k), float(q1[1] / k)), (float(q2[0] / k), float(q2[1] / k)), float((q1[2] - zn) / k), ex.Depth / k, t / k, ln,
                     tp.GlobalId if tp else None, vira)


def reconhecer_editavel(arquivo, guid):
    mot, _ = _analisar(arquivo, guid)
    return Reconhecimento("editavel" if mot is None else "travada", mot)


def ler(arquivo, guid):
    mot, g = _analisar(arquivo, guid)
    if mot:
        raise ParedeInvalida(f"parede travada: {mot}")
    return g


class TipoComTravadas(ParedeInvalida):
    """Mudar a espessura do tipo deixaria paredes travadas incoerentes; `lista` = GlobalId delas."""

    def __init__(self, lista):
        super().__init__(f"{len(lista)} parede(s) travada(s) no tipo")
        self.lista = tuple(lista)


def _sem(nome):  # a tela corta as pontas: "B " e "B" são o mesmo material
    return (nome or "").strip()


def _material(f, nome):  # o de nome exato; senão o que só difere nas pontas; senão novo
    ms = f.by_type("IfcMaterial")
    return (next((m for m in ms if m.Name == nome), None) or next((m for m in ms if _sem(m.Name) == _sem(nome)), None)
            or f.createIfcMaterial(nome))


def _copiar_props(f, velho, novo):  # IfcMaterialProperties presas à camada ou ao conjunto (IFC4) vão junto
    for p in getattr(velho, "HasProperties", None) or ():
        np = ifcopenshell.util.element.copy_deep(f, p, exclude=["IfcMaterialDefinition", "IfcNamedUnit", "IfcDerivedUnit"])
        np.Material = novo
    return novo


def _copiar_camada(f, ly):
    return _copiar_props(f, ly, ifcopenshell.util.element.copy(f, ly))


def _remover_sem_uso(f, ent):  # conjunto ou camada que só as próprias propriedades citam: sai com elas
    inv = f.get_inverse(ent)
    if any(not x.is_a("IfcMaterialProperties") for x in inv):
        return
    camadas = ent.MaterialLayers if ent.is_a("IfcMaterialLayerSet") else ()
    for p in list(inv):
        valores = p.Properties
        f.remove(p)
        for v in valores:
            if not f.get_inverse(v):
                ifcopenshell.util.element.remove_deep2(f, v)
    f.remove(ent)
    for ly in camadas:
        _remover_sem_uso(f, ly)


def _copiar_tipo(f, tp, nome):  # o mesmo tipo, com psets próprios, classificação e demais vínculos; sem o material
    cp = ifcopenshell.util.element.copy(f, tp)
    cp.Name = nome
    if tp.HasPropertySets:
        cp.HasPropertySets = [ifcopenshell.util.element.copy_deep(f, p, exclude=["IfcOwnerHistory", "IfcNamedUnit", "IfcDerivedUnit"])
                              for p in tp.HasPropertySets]
    for r in tp.HasAssociations or ():
        if not r.is_a("IfcRelAssociatesMaterial"):
            r.RelatedObjects = (*r.RelatedObjects, cp)
    return cp


def _casar(c0, c1, origem):  # camada antiga de cada nova (índice no IFC) ou None
    if origem is None:
        if len(c0) == len(c1):
            return list(range(len(c0)))
        livres, origem = list(range(len(c0))), []
        for c in c1:
            origem.append(next((i for i in livres if (_sem(c0[i][0]), c0[i][2]) == (_sem(c[0]), c[2])), None))
            if origem[-1] is not None:
                livres.remove(origem[-1])
        return origem
    usados = [i for i in origem if i is not None]
    if len(origem) != len(c1) or len(set(usados)) != len(usados) or any(i not in range(len(c0)) for i in usados):
        raise ParedeInvalida("origem das camadas inválida")
    return list(origem)


def _ajustar_camadas(f, ls, c0, c1, origem, copiar):  # muda a própria camada: IsVentilated, Name, Priority... ficam
    from openbim_app import pisos
    saida = []
    for i, c in zip(origem, c1):
        v = (None, None, None) if i is None else c0[i]
        if i is None:
            ly = f.createIfcMaterialLayer(None, 1.0)
        else:
            ly = _copiar_camada(f, ls.MaterialLayers[i]) if copiar else ls.MaterialLayers[i]
        if _sem(c[0]) != _sem(v[0]):
            ly.Material = _material(f, c[0])
            if f.schema == "IFC4" and ly.Name in (None, v[0]):
                ly.Name = c[0]
        if v[1] is None or abs(c[1] - v[1]) > 1e-9:
            ly.LayerThickness = round(c[1] * _k(f), 6)
        if f.schema == "IFC4" and c[2] != v[2]:
            ly.Category = pisos._CAT[c[2]]
        saida.append(ly)
    return saida


def _copiar_ls(f, ls, camadas, nome):
    nls = ifcopenshell.util.element.copy(f, ls)
    nls.MaterialLayers, nls.LayerSetName = camadas, nome
    return _copiar_props(f, ls, nls)


def salvar_tipo_como(sessao, historico, tipo, nome, camadas=None, origem=None):
    """Tipo novo = o original inteiro mais as mudanças (`camadas` None = as mesmas). As paredes ficam no original."""
    from openbim_app import pisos
    nome = _txt(nome, "nome")
    novas = None if camadas is None else _validar_camadas(camadas)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        tp = _ent(f, tipo, "IfcWallType", "tipo")
        ls, c0 = _camadas(f, tp)
        if nome in {(t.Name or "").strip() for t in f.by_type("IfcWallType")}:
            raise ParedeInvalida("nome repetido")
        c1 = c0 if novas is None else [tuple(c) for c in novas]
        origem = _casar(c0, c1, origem)
        with historico.transacao(esc, rotulo="Criar tipo de parede"):
            cp = _copiar_tipo(f, tp, nome)
            nls = _copiar_ls(f, ls, _ajustar_camadas(f, ls, c0, c1, origem, True), nome)
            _rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[cp], RelatingMaterial=nls)
            if novas is not None and f.schema != "IFC4":
                velhos = [p for p in (cp.HasPropertySets or ()) if p.Name == "OBIM_Camadas"]
                pisos._definir_pset_funcoes(f, cp, novas)
                for p in velhos:
                    pisos._remover_se_orfao(f, p)
            return cp.GlobalId


def _trocar_camada(f, ly, mat, espessura):  # cópia da camada (atributos extras ficam); espessura na unidade do arquivo
    nly = _copiar_camada(f, ly)
    if f.schema == "IFC4" and ly.Name is not None and ly.Name == getattr(ly.Material, "Name", None):
        nly.Name = mat.Name
    nly.Material, nly.LayerThickness = mat, espessura
    return nly


def _vaos(abw):  # de esquadrias._analisar para o que edicao._regravar_parede pede
    return [(cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, ab, dob)
            for cat, el, op, _w, _b, s0, s1, peit, alt, ab, dob, _tp in abw]


def _com_vaos(f, w):  # (geo, vãos) de parede editável; porta e janela do programa não travam. None = travada
    from openbim_app import edicao, esquadrias
    try:
        geo, _tp, abw = edicao._ler_parede(f, w.GlobalId, esquadrias)
    except ParedeInvalida:
        return None
    if any(esquadrias.desenho_proprio(d[1]) for d in abw):
        return None
    return geo, _vaos(abw)


def editar_tipo(sessao, historico, tipo, nome, espessura, material, *, continuar_travadas=False):
    if not isinstance(tipo, str):
        raise ParedeInvalida("tipo inválido")
    esp = _num(espessura, "espessura")
    nome, material = [_txt(t, o) for t, o in ((nome, "nome"), (material, "material"))]
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        tp = _ent(f, tipo, "IfcWallType", "tipo")
        ls, ly = _camada(tp)
        mud = abs(esp - _esp(f, tp)) > 1e-6
        if mud and not 0.01 <= esp <= 2.0:
            raise ParedeInvalida("espessura fora de 0,01 a 2,00 m")
        if nome != (tp.Name or "").strip() and nome in {(t.Name or "").strip() for t in f.by_type("IfcWallType") if t != tp}:
            raise ParedeInvalida("nome repetido")
        if not mud and nome == (tp.Name or "").strip() and material == _sem(getattr(ly.Material, "Name", None)):
            return None
        rels = [r for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp]
        eds, trav = [], []  # classificar antes de mexer na camada
        lidas = {}
        for w in (w for r in rels if mud for w in r.RelatedObjects):
            lidas[w] = _com_vaos(f, w)
            (eds if lidas[w] else trav).append(w)
        if trav and not continuar_travadas:
            raise TipoComTravadas(sorted(w.GlobalId for w in trav))
        [a] = [r for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        dono = {w for r in rels for w in r.RelatedObjects}  # paredes do tipo (editáveis e travadas)
        dividido = (len(a.RelatedObjects) > 1 or any(r != a for r in f.get_inverse(ls) if r.is_a("IfcRelAssociatesMaterial"))
                    or any(o not in dono for u in f.get_inverse(ls) if u.is_a("IfcMaterialLayerSetUsage")
                           for r in f.get_inverse(u) if r.is_a("IfcRelAssociatesMaterial") for o in r.RelatedObjects)
                    or any(x != ls and not x.is_a("IfcMaterialProperties") for x in f.get_inverse(ly)))
        from openbim_app import edicao, esquadrias, juncoes
        juntas = juncoes.afetar(f, [w.GlobalId for w in eds])
        with historico.transacao(esc, rotulo="Editar tipo de parede") as t:
            mat = ly.Material if material == _sem(getattr(ly.Material, "Name", None)) else _material(f, material)
            antigo = (tp.Name or "").strip()
            if trav:  # as travadas ficam com o layer set antigo, num tipo cópia
                nome_c = f"{antigo} (espessura antiga)"
                while nome_c in {(t.Name or "").strip() for t in f.by_type("IfcWallType")}:
                    nome_c += " 2"
                cp = _copiar_tipo(f, tp, nome_c)
                _rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[cp], RelatingMaterial=ls)
                nls = _copiar_ls(f, ls, [_trocar_camada(f, ly, mat, esp * _k(f))], nome)
                _proprio(f, tp, a, nls)
                for w in trav:
                    _vincular(f, w, cp)
            elif dividido:  # layer set ou relação dividida: o tipo ganha os seus
                nls = _copiar_ls(f, ls, [_trocar_camada(f, ly, mat, esp * _k(f) if mud else ly.LayerThickness)], nome)
                _proprio(f, tp, a, nls)
                for r in rels:
                    for w in r.RelatedObjects:
                        for x in [x for x in w.HasAssociations if x.is_a("IfcRelAssociatesMaterial")]:
                            u = x.RelatingMaterial
                            if not (u.is_a("IfcMaterialLayerSetUsage") and u.ForLayerSet == ls):
                                continue
                            if all(o in dono for y in f.get_inverse(u) if y.is_a("IfcRelAssociatesMaterial") for o in y.RelatedObjects):
                                u.ForLayerSet = nls
                                continue
                            nu = ifcopenshell.util.element.copy(f, u)  # usage compartilhado com parede de fora: copia
                            nu.ForLayerSet = nls
                            if len(x.RelatedObjects) > 1:
                                x.RelatedObjects = [o for o in x.RelatedObjects if o != w]
                                _rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[w], RelatingMaterial=nu)
                            else:
                                x.RelatingMaterial = nu
                _remover_sem_uso(f, ls)
            else:
                ly.Material, ls.LayerSetName = mat, nome
                if mud:
                    ly.LayerThickness = esp * _k(f)
            velho, tp.Name = tp.Name, nome
            seguir_nome_do_tipo(f, tp, velho)
            for w in eds:
                geo, abw = lidas[w]
                edicao._regravar_parede(f, w, geo._replace(espessura=esp), tp, abw, esquadrias)
            if mud and eds:
                juncoes.resolver(f, t.lado, juntas)
                from openbim_app import pisos
                pisos.seguir_paredes(f, t.lado, [w.GlobalId for w in eds])
    return t.resumo


def seguir_nome_do_tipo(f, tp, velho):
    """Peça que ainda tem o nome do tipo (`velho`) acompanha o novo, e o vão dela; nome dado pelo usuário fica."""
    if not velho or velho == tp.Name:
        return
    for o in [o for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp for o in r.RelatedObjects]:
        if o.Name == velho:
            o.Name = tp.Name
        for v in getattr(o, "FillsVoids", None) or ():
            if v.RelatingOpeningElement.Name == f"Vão {velho}":
                v.RelatingOpeningElement.Name = f"Vão {tp.Name}"


def _proprio(f, tp, a, nls):  # o tipo passa a um layer set e uma relação só dele
    if len(a.RelatedObjects) > 1:
        a.RelatedObjects = [x for x in a.RelatedObjects if x != tp]
        _rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=nls)
    else:
        a.RelatingMaterial = nls


def editar_tipo_camadas(sessao, historico, tipo, *, nome=None, camadas=None, continuar_travadas=False, origem=None):
    """Como `pisos.editar_tipo`. Só mudança de espessura ou função regrava as paredes."""
    from openbim_app import juncoes, pisos
    if not isinstance(tipo, str) or not isinstance(continuar_travadas, bool):
        raise ParedeInvalida("tipo ou continuar_travadas inválido")
    nome = None if nome is None else _txt(nome, "nome")
    novas = None if camadas is None else _validar_camadas(camadas)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        tp = _ent(f, tipo, "IfcWallType", "tipo")
        ls, c0 = _camadas(f, tp)
        antigo = (tp.Name or "").strip()
        nome = antigo if nome is None else nome
        c1 = list(c0) if novas is None else [tuple(c) for c in novas]
        if nome != antigo and nome in {(t.Name or "").strip() for t in f.by_type("IfcWallType") if t != tp}:
            raise ParedeInvalida("nome repetido")
        mud_geo = len(c0) != len(c1) or any(a[2] != b[2] or abs(a[1] - b[1]) > 1e-6 for a, b in zip(c0, c1))
        mud_mat = not mud_geo and any(_sem(a[0]) != _sem(b[0]) for a, b in zip(c0, c1))
        origem = _casar(c0, c1, origem)
        if not (mud_geo or mud_mat or nome != antigo):
            return None
        if mud_geo and not round(math.fsum(c[1] for c in c1) * _k(f), 6) > 0:
            raise ParedeInvalida("espessura some na unidade do arquivo")
        dono = {w for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp for w in r.RelatedObjects}
        eds, trav, lidas = [], [], {}  # classificar antes de mexer no tipo; só material: vão não trava nada
        for w in sorted(dono, key=lambda w: w.GlobalId) if mud_geo or mud_mat else ():
            if mud_geo:
                lidas[w] = _com_vaos(f, w)
                (eds if lidas[w] else trav).append(w)
            else:
                (eds if _analisar(f, w.GlobalId, permitir_abertura=True)[0] is None else trav).append(w)
        if mud_geo and trav and not continuar_travadas:
            raise TipoComTravadas([w.GlobalId for w in trav])
        juntas = juncoes.afetar(f, [w.GlobalId for w in eds]) if mud_geo else []
        [a] = [r for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        dividido = (len(a.RelatedObjects) > 1 or any(r != a for r in f.get_inverse(ls) if r.is_a("IfcRelAssociatesMaterial"))
                    or any(o not in dono for u in f.get_inverse(ls) if u.is_a("IfcMaterialLayerSetUsage")
                           for r in f.get_inverse(u) if r.is_a("IfcRelAssociatesMaterial") for o in r.RelatedObjects)
                    or any(x != ls and not x.is_a("IfcMaterialProperties") for ly in ls.MaterialLayers for x in f.get_inverse(ly)))
        ls_id, ly_ids = ls.id(), [ly.id() for ly in ls.MaterialLayers]
        with historico.transacao(esc, rotulo="Editar tipo de parede") as t:
            psets = [] if f.schema == "IFC4" else [p for p in (tp.HasPropertySets or ()) if p.Name == "OBIM_Camadas"]
            if mud_geo and trav:  # as travadas ficam com as camadas antigas, num tipo cópia
                nomes = {(x.Name or "").strip() for x in f.by_type("IfcWallType")} | {nome}
                cp = _copiar_tipo(f, tp, pisos._nome_copia(antigo, nomes))
                _rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[cp], RelatingMaterial=ls)
                if f.schema != "IFC4" and not any(p.Name == "OBIM_Camadas" for p in (cp.HasPropertySets or ())):
                    cp.HasPropertySets = [pisos._criar_pset_funcoes(f, [pisos.Camada(*c) for c in c0])]
                for w in trav:
                    _vincular(f, w, cp)
            novo = mud_geo or (mud_mat and dividido)
            if novo:
                nls = _copiar_ls(f, ls, _ajustar_camadas(f, ls, c0, c1, origem, True), nome)
                _proprio(f, tp, a, nls)
            else:
                nls = ls
                if mud_mat:
                    velhas = ls.MaterialLayers
                    ls.MaterialLayers = _ajustar_camadas(f, ls, c0, c1, origem, False)
                    for ly in velhas:
                        if ly not in ls.MaterialLayers:
                            _remover_sem_uso(f, ly)
                if not dividido:
                    ls.LayerSetName = nome
            velho, tp.Name = tp.Name, nome
            seguir_nome_do_tipo(f, tp, velho)
            if mud_geo:
                if f.schema != "IFC4":  # antes de regravar: as funções saem daqui
                    pisos._definir_pset_funcoes(f, tp, novas)
                    for p in psets:
                        pisos._remover_se_orfao(f, p)
                from openbim_app import edicao, esquadrias
                for w in eds:
                    geo, abw = lidas[w]
                    edicao._regravar_parede(f, w, geo._replace(espessura=math.fsum(c[1] for c in c1)), tp, abw, esquadrias)
                juncoes.resolver(f, t.lado, juntas)
                pisos.seguir_paredes(f, t.lado, [w.GlobalId for w in eds])
            elif mud_mat:  # quem tinha o conjunto antigo, ou um próprio igual, passa ao do tipo (senão trava)
                if dividido:  # as travadas do tipo também
                    pisos._repontar_usages(f, dono, ls, nls, dono)
                for w in eds:
                    for r in w.HasAssociations:
                        u = r.is_a("IfcRelAssociatesMaterial") and r.RelatingMaterial
                        if u and u.is_a("IfcMaterialLayerSetUsage") and u.ForLayerSet != nls:
                            velho = u.ForLayerSet
                            pisos._repontar_usages(f, [w], velho, nls, dono)
                            _remover_sem_uso(f, velho)
            if novo:
                for i in (ls_id, *ly_ids):  # o _regravar pode já ter apagado o conjunto e deixado camada com propriedade
                    try:
                        _remover_sem_uso(f, f.by_id(i))
                    except RuntimeError:
                        pass
    return t.resumo
