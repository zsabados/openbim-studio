# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rodapés (IfcCovering SKIRTINGBOARD): uma peça por face de parede. Metros e mundo na API; sem Qt."""

from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy

from openbim_app import esquadrias as ES
from openbim_app import paredes as P
from openbim_app import pisos
from openbim_app import vistas_ifc as V
from openbim_app.estado_projeto import codificar_guid_id as _cod
from openbim_app.rodapes_tipos import (  # noqa: F401  a API de tipos sai por aqui
    PERFIS, TIPOS_FABRICA, RodapeInvalido, TipoRodape, _curva, _eh, _ent_tipo, _ler_tipo, _nome_livre, _novo_tipo, _params,
    _por, _predef, _regravar_tipo, _tipos, criar_tipo, listar_tipos, perfil_pontos)

Face = namedtuple("Face", "parede lado p1 p2")  # lado olhando de p1 para p2 da parede
GeoRodape = namedtuple("GeoRodape", "nivel parede lado tipo trechos")
COLECAO, _LADOS, _MIN = "rodapes", ("esquerda", "direita"), 0.01
_FaceGeo = namedtuple("_FaceGeo", "o u m comp eixo")  # origem da face, sentido da parede, normal para fora dela, comprimento, origem do eixo
_checar, _num, _txt = pisos._checar, pisos._num, pisos._txt


def _face(cantos, lado):
    c = [numpy.array(p, float) for p in cantos]
    comp = float(numpy.linalg.norm(c[1] - c[0]))
    u = (c[1] - c[0]) / comp
    n = numpy.array((-u[1], u[0]))
    o, m = (c[3], n) if lado == "esquerda" else (c[0], -n)
    return _FaceGeo(o, u, m, comp, (c[0] + c[3]) / 2.0)


def _cruzar(o1, u1, o2, u2):  # posição ao longo de (o1, u1) onde cruza a reta (o2, u2); None = paralelas
    den = u1[0] * u2[1] - u1[1] * u2[0]
    d = o2 - o1
    return None if abs(den) < 1e-6 else float((d[0] * u2[1] - d[1] * u2[0]) / den)


def _canto(F, cantos_x, d):
    """Meia-esquadria com a parede X; d = -1 no começo, 1 no fim. (s, direção do corte, s no eixo) ou None."""
    c = [numpy.array(p, float) for p in cantos_x]  # pelas pontas do eixo de X: a quina de uma X grossa passa da face
    dentro = max(float(((c[0] + c[3]) / 2 - F.o) @ F.m), float(((c[1] + c[2]) / 2 - F.o) @ F.m)) > 1e-3  # X avança para o cômodo
    for lado in _LADOS:
        X = _face(cantos_x, lado)
        if float(X.m @ F.u) * d * (-1 if dentro else 1) > 1e-6:
            s, s_eixo = _cruzar(F.o, F.u, X.o, X.u), _cruzar(F.eixo, F.u, X.eixo, X.u)
            if s is None or s_eixo is None:
                return None
            c = F.m + X.m
            return s, c / numpy.linalg.norm(c), round(s_eixo, 9)
    return None


def _livres(pegs, w, lado):
    """(F, trechos livres da face): cada trecho é ((s0, corte0, ponta0), (s1, corte1, ponta1))."""
    from shapely.geometry import LineString, Point, Polygon
    F = _face(pegs[w][0], lado)
    linha = LineString([F.o + F.m * 1e-4, F.o + F.u * F.comp + F.m * 1e-4])  # afastada: parede só encostada não corta
    outras = {g: (Polygon(c), c, t) for g, (c, t) in pegs.items() if g != w}
    cortes = []
    for g, (pol, _c, _t) in outras.items():
        parte = linha.intersection(pol)
        if parte.length > 1e-6:
            ss = [float((numpy.array(q) - F.o) @ F.u) for q in parte.coords]
            cortes.append((min(ss), max(ss), g))
    livres, ini, quem = [], 0.0, None
    for s0, s1, g in sorted(cortes):
        if s0 - ini > 1e-3:
            livres.append(((ini, quem), (s0, g)))
        if s1 > ini:
            ini, quem = s1, g
    if F.comp - ini > 1e-3:
        livres.append(((ini, quem), (F.comp, None)))
    eu = Polygon(pegs[w][0])

    def ponta(s, g, d):
        cands = []
        if g is not None:  # corte no meio: canto para dentro com quem cortou
            r = _canto(F, outras[g][1], d)
            if r is not None:  # quase alinhada: as faces só se cruzam longe, corte reto aqui mas o canto fica guardado
                if abs(r[0] - s) > 3 * max(outras[g][2], pegs[w][1]):
                    return s, F.m, ["canto", g, r[2]]
                cands.append((0.0, g, r))
        else:  # ponta da parede: parede que encosta, mesmo sem cruzar a face
            alvo = Point(F.o + F.u * s)
            for gx, (pol, c, t) in outras.items():
                if pol.distance(alvo) <= max(t, pegs[w][1]) + 1e-3 and pol.distance(eu) <= 2e-3:
                    r = _canto(F, c, d)
                    if r is None:
                        continue
                    v = (r[0] - s) * d  # 3t: quina aguda até uns 20 graus; antes da ponta só se X cruza o eixo depois dela
                    if v <= 3 * max(t, pegs[w][1]) and (v >= -1e-3 or v >= -max(t, pegs[w][1]) and (r[2] - s) * d >= -1e-3):
                        cands.append((v, gx, r))
        if not cands:
            return s, F.m, ["ponta"] if g is None else ["fixo", s]
        _, gx, (sx, corte, s_eixo) = min(cands, key=lambda x: (x[0], x[1]))
        return sx, corte, ["canto", gx, s_eixo]

    return F, [(ponta(s0, g0, -1), ponta(s1, g1, 1)) for (s0, g0), (s1, g1) in livres]


def _ponta(F, pegs, w, reg, d):
    """Ponta guardada no registro -> (s, corte, ponta atualizada)."""
    if reg[0] == "canto":
        from shapely.geometry import Point, Polygon
        x, fim = pegs.get(reg[1]), 0.0 if d < 0 else F.comp
        if x is not None and Polygon(x[0]).distance(Polygon(pegs[w][0])) <= 2e-3:
            na_ponta = Point(F.o + F.u * fim).distance(Polygon(x[0])) <= x[1] + 1e-3
            r = _canto(F, x[0], d)
            if r is not None and (not na_ponta or abs(r[0] - fim) <= 3 * max(x[1], pegs[w][1])):
                return r[0], r[1], ["canto", reg[1], r[2]]
            return fim if na_ponta else min(max(reg[2], 0.0), F.comp), F.m, reg  # ainda toca: não esquece o canto
        return reg[2], F.m, ["fixo", reg[2]]  # a parede X saiu: fica onde o eixo dela estava
    return reg[1] if reg[0] == "fixo" else (0.0 if d < 0 else F.comp), F.m, reg


def _extremos(pegs, reg):
    F, livres = _livres(pegs, reg["parede"], reg["lado"])
    a, b = _ponta(F, pegs, reg["parede"], reg["ini"], -1), _ponta(F, pegs, reg["parede"], reg["fim"], 1)
    if livres:  # ponta solta que ganhou uma parede no canto
        if reg["ini"][0] == "ponta" and livres[0][0][2][0] == "canto" and livres[0][0][0] <= 1e-3:
            a = livres[0][0]
        if reg["fim"][0] == "ponta" and livres[-1][1][2][0] == "canto" and livres[-1][1][0] >= F.comp - 1e-3:
            b = livres[-1][1]
    return F, livres, a, b


def _vaos(f, w, altura, cota):  # [(s0, s1)] dos vãos que cortam um rodapé dessa altura
    parede = f.by_guid(w)
    mot, base = P._base_parede(f, parede)
    if mot is not None:
        return []
    k, _, _, _, _, Mw, Ms = base[:7]
    z = float((Mw @ (0.0, 0.0, Ms[2, 3], 1.0))[2]) / k - cota
    ivs = (ES._intervalo_vao_na_parede(f, parede, base, r.RelatedOpeningElement) for r in parede.HasOpenings)
    return [(iv[0], iv[1]) for iv in ivs if iv is not None and iv[2] + z < altura - 1e-6]


def _calcular(f, pegs, reg, altura, cota):
    """(F, [(s0, corte0, s1, corte1)], registro atualizado)."""
    F, livres, a, b = _extremos(pegs, reg)
    trechos = []
    for p0, p1 in livres:
        ini = p0 if p0[0] > a[0] + 1e-6 else a
        fim = p1 if p1[0] < b[0] - 1e-6 else b
        trechos.append((ini[0], ini[1], fim[0], fim[1]))
    for v0, v1 in _vaos(f, reg["parede"], altura, cota):
        trechos = [t for s0, c0, s1, c1 in trechos for t in
                   ((s0, c0, min(s1, v0), c1 if s1 <= v0 else F.m), (max(s0, v1), c0 if s0 >= v1 else F.m, s1, c1))]
    return F, [t for t in trechos if t[2] - t[0] >= _MIN], {**reg, "ini": a[2], "fim": b[2]}


def _nivel(w):
    rels = w.ContainedInStructure or ()
    _checar(len(rels) == 1 and rels[0].RelatingStructure.is_a("IfcBuildingStorey"), "parede sem nível")
    return rels[0].RelatingStructure


def _cota(f, n):
    return float(U.get_local_placement(n.ObjectPlacement)[2, 3]) / P._k(f)


def _planos(F, trechos):  # por trecho: (s0, normal0, s1, normal1) no eixo local; a normal aponta para o que fica
    n = numpy.array((-F.u[1], F.u[0]))

    def normal(c, d):
        v = numpy.array((float(c @ n), -float(c @ F.u)))
        return (v if v[0] * d < 0 else -v) / numpy.linalg.norm(v)

    return [(s0, normal(c0, -1), s1, normal(c1, 1)) for s0, c0, s1, c1 in trechos]


def _gravar(f, cov, n, F, lado, trechos, tipo, cota):
    k = P._k(f)
    mn = U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    o, x = inv @ (F.o[0] * k, F.o[1] * k, cota * k, 1.0), inv[:3, :3] @ (F.u[0], F.u[1], 0.0)
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    dr = lambda *c: f.createIfcDirection([float(v) for v in c])  # noqa: E731
    cov.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(pt(*o[:3]), dr(0, 0, 1), dr(*x)))
    sinal = 1 if lado == "esquerda" else -1
    perfil = _curva(f, tipo.altura, tipo.perfil, tipo.espessura, tipo.raio, sinal) if trechos else None
    corpos = []
    for s0, n0, s1, n1 in _planos(F, trechos):
        ini = s0 - tipo.espessura * abs(n0[1] / n0[0]) - 0.01  # sobra dos dois lados; os planos aparam
        fim = s1 + tipo.espessura * abs(n1[1] / n1[0]) + 0.01
        corpo = f.createIfcExtrudedAreaSolid(
            perfil, f.createIfcAxis2Placement3D(pt(ini * k, 0, 0), dr(1, 0, 0), dr(0, 1, 0)), dr(0, 0, 1), (fim - ini) * k)
        for s, v in ((s0, n0), (s1, n1)):
            plano = f.createIfcPlane(f.createIfcAxis2Placement3D(pt(s * k, 0, 0), dr(v[0], v[1], 0), dr(0, 0, 1)))
            corpo = f.createIfcBooleanClippingResult("DIFFERENCE", corpo, f.createIfcHalfSpaceSolid(plano, True))
        corpos.append(corpo)
    cov.Representation = f.createIfcProductDefinitionShape(None, None, [f.createIfcShapeRepresentation(
        P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "Clipping", corpos)]) if corpos else None


def _assinatura(f, cov):  # o que está gravado, no mesmo formato de `_nova`
    k, m = P._k(f), U.get_local_placement(cov.ObjectPlacement)
    out = [m[0, 3] / k, m[1, 3] / k, m[0, 0], m[1, 0]]
    for item in (cov.Representation.Representations[0].Items if cov.Representation else ()):
        for plano in (item.FirstOperand.SecondOperand.BaseSurface.Position, item.SecondOperand.BaseSurface.Position):
            out += [plano.Location.Coordinates[0] / k, *plano.Axis.DirectionRatios[:2]]
    return out


def _nova(F, trechos):
    return [*F.o, *F.u, *(v for s0, n0, s1, n1 in _planos(F, trechos) for v in (s0, *n0, s1, *n1))]


def acompanhar(f, w, z0, z1, n0, n1):
    """Os rodapés de `w` andam o que a base dela andou no mundo (z0 -> z1, unidade do arquivo) e vão ao nível `n1`.
    Base abaixo do nível: o rodapé fica no piso (PO, 23/12)."""
    k = P._k(f)
    piso0, piso1 = (_cota(f, n) * k for n in (n0, n1))
    for cov in [c for r in w.HasCoverings for c in r.RelatedCoverings if _eh(c)]:
        pl = cov.ObjectPlacement
        if pl is None or not pl.is_a("IfcLocalPlacement"):
            continue
        m = U.get_local_placement(pl)
        z = float(m[2, 3])
        novo = z + z1 - z0 if z < piso0 - 1e-6 * k else max(piso1, max(piso1, z1) + z - max(piso0, z0))
        if n1 == n0 and abs(novo - z) <= 1e-6 * k:
            continue
        pisos.trocar_nivel(f, cov, n1)
        m[2, 3] = novo
        rel = numpy.linalg.inv(U.get_local_placement(n1.ObjectPlacement)) @ m
        eixo = f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint(rel[:3, 3].tolist()), f.createIfcDirection(rel[:3, 2].tolist()),
            f.createIfcDirection(rel[:3, 0].tolist()))
        cov.ObjectPlacement = f.createIfcLocalPlacement(n1.ObjectPlacement, eixo)
        UE.remove_deep2(f, pl)


def _atualizar(f, lado, i, guid, reg, forcar=False, cache=None, cota=None):
    """Recalcula uma peça; só regrava o que mudou. Dentro de transação."""
    cov, w = _por(f, guid), _por(f, reg["parede"])
    if cov is None or w is None:
        return
    n = _nivel(w)
    cache, tp = {} if cache is None else cache, UE.get_type(cov)
    pegs = cache.get(n.GlobalId)
    if pegs is None:
        pegs = cache[n.GlobalId] = pisos._pegadas_nivel(f, n.GlobalId)
    if reg["parede"] not in pegs or tp is None or not (tipo := _ler_tipo(f, tp)).editavel:
        return
    if cota is None:  # peça que já existe fica na altura em que está (nível apagado com destino); nova nasce no piso
        cota = _cota(f, n if cov.ObjectPlacement is None else cov)
    F, trechos, novo = _calcular(f, pegs, reg, tipo.altura, cota)
    velha, nova = None if forcar else _assinatura(f, cov), _nova(F, trechos)
    if forcar or len(velha) != len(nova) or not numpy.allclose(velha, nova, rtol=0, atol=1e-6):
        velhos = [e for e in (cov.ObjectPlacement, cov.Representation) if e is not None]
        _gravar(f, cov, n, F, reg["lado"], trechos, tipo, cota)
        for e in velhos:
            UE.remove_deep2(f, e)
    if novo != reg:
        lado.alterar(COLECAO, i, novo)


def _analisar(f, guid):  # (motivo, geo)
    cov = _por(f, guid)
    if not _eh(cov):
        return "classe", None
    rels = getattr(cov, "CoversElements", None) or getattr(cov, "Covers", None) or ()
    w = rels[0].RelatingBuildingElement if len(rels) == 1 else None
    pg = P.pegada(f, w.GlobalId) if w is not None else None
    if pg is None:
        return "parede", None
    try:
        v, k = _assinatura(f, cov), P._k(f)
        o, u = numpy.array(v[:2]), numpy.array(v[2:4])
        meio = (numpy.array(pg[0][0]) + pg[0][3]) / 2.0
        lado = "esquerda" if float((o - meio) @ (-u[1], u[0])) > 0 else "direita"
        pt = lambda s: tuple(float(c) for c in o + u * s)  # noqa: E731
        trechos = tuple((pt(v[j]), pt(v[j + 3])) for j in range(4, len(v), 6))
        tp = UE.get_type(cov)
        return None, GeoRodape(_nivel(w).GlobalId, w.GlobalId, lado, tp.GlobalId if tp else None, trechos)
    except (AttributeError, TypeError, ValueError, IndexError, RuntimeError, KeyError):
        return "corpo", None


def reconhecer_editavel(arquivo, guid):
    mot = _analisar(arquivo, guid)[0]
    return pisos.Reconhecimento("editavel" if mot is None else "travada", mot)


def ler(arquivo, guid):
    mot, geo = _analisar(arquivo, guid)
    _checar(mot is None, f"rodapé travado: {mot}")
    return geo


def editar_tipo(sessao, historico, tipo, *, nome=None, perfil=None, altura=None, espessura=None, raio=None, material=None):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        tp = _ent_tipo(f, tipo)
        t0 = _ler_tipo(f, tp)
        t1 = [t0.nome if nome is None else _txt(nome, "nome"),
              *_params(*(a if b is None else b for a, b in zip(t0[2:6], (perfil, altura, espessura, raio)))),
              t0.material if material is None else _txt(material, "material")]
        if t1 == list(t0[1:7]):
            return None
        _nome_livre(f, t1[0], menos=tp)
        pecas = [c.GlobalId for c in f.by_type("IfcCovering") if UE.get_type(c) == tp]
        regs = _com_registro(historico, pecas)
        with historico.transacao(esc, rotulo="Editar tipo de rodapé") as t:
            velho = tp.Name
            _regravar_tipo(f, tp, *t1)
            P.seguir_nome_do_tipo(f, tp, velho)
            for g in pecas:
                _atualizar(f, t.lado, regs[g][0], g, regs[g][1], forcar=True)
        return t.resumo


def _ponto(p):
    _checar(isinstance(p, (tuple, list)) and len(p) == 2, "ponto inválido")
    return numpy.array((_num(p[0], "x"), _num(p[1], "y")))


def _como_face(w, lado, F, trecho):
    return Face(w, lado, *(tuple(float(c) for c in F.o + F.u * p[0]) for p in trecho))


def faces_do_comodo(arquivo, nivel, ponto):
    """Só leitura: faces das paredes do próprio nível que dão para o cômodo do ponto."""
    from shapely.geometry import LineString, Point
    regiao, ligadas = pisos.regiao_por_paredes(arquivo, nivel, ponto, "face_interna", pisos.FORRO)
    contorno = LineString([*regiao.contorno, regiao.contorno[0]])
    pegs, saida = pisos._pegadas_nivel(arquivo, nivel), []
    for w in ligadas:
        for lado in _LADOS:
            F, livres = _livres(pegs, w, lado)
            saida += [_como_face(w, lado, F, t) for t in livres
                      if contorno.distance(Point(F.o + F.u * (t[0][0] + t[1][0]) / 2.0)) <= 2e-3]
    _checar(bool(saida), "aberto")
    return tuple(saida)


def face_da_parede(arquivo, parede, ponto):
    p, w = _ponto(ponto), pisos._ent(arquivo, parede, "IfcWall", "parede")
    pegs = pisos._pegadas_nivel(arquivo, _nivel(w).GlobalId)
    _checar(parede in pegs, "parede que não aceita rodapé")
    F = _face(pegs[parede][0], "esquerda")
    lado = "esquerda" if float((p - F.eixo) @ F.m) > 0 else "direita"
    F, livres = _livres(pegs, parede, lado)
    _checar(bool(livres), "parede sem face livre")
    s = float((p - F.o) @ F.u)
    return _como_face(parede, lado, F, min(livres, key=lambda t: max(t[0][0] - s, s - t[1][0], 0.0)))


def _planejar(f, lado, faces):
    """Registros das peças que faltam em cada face."""
    existentes = [r for _, g, r in pisos.registros(lado, COLECAO) if _reg_ok(r) and _por(f, g) is not None]
    feitos, planos = {}, []
    for face in faces:
        w = pisos._ent(f, face.parede, "IfcWall", "parede")
        n = _nivel(w)
        pegs = pisos._pegadas_nivel(f, n.GlobalId)
        _checar(face.parede in pegs and face.lado in _LADOS, "face inválida")
        if (chave := (face.parede, face.lado)) not in feitos:
            feitos[chave] = [(a[0], b[0]) for _F, _l, a, b in
                             (_extremos(pegs, r) for r in existentes if (r["parede"], r["lado"]) == chave)]
        F, livres = _livres(pegs, *chave)
        s = float(((_ponto(face.p1) + _ponto(face.p2)) / 2.0 - F.o) @ F.u)
        t = next((t for t in livres if t[0][0] - 1e-6 <= s <= t[1][0] + 1e-6), None)
        _checar(t is not None, "face inexistente")
        (ini, _c0, p0), (fim, _c1, p1) = t
        for a, b in sorted(feitos[chave]):
            if b <= ini or a >= fim:
                continue
            if a - ini >= _MIN:
                planos.append((n, {"versao": 1, "parede": face.parede, "lado": face.lado, "ini": p0, "fim": ["fixo", a]}))
            ini, p0 = b, ["fixo", b]
        if fim - ini >= _MIN:
            planos.append((n, {"versao": 1, "parede": face.parede, "lado": face.lado, "ini": p0, "fim": p1}))
        feitos[chave].append((t[0][0], t[1][0]))
    return planos


def _nova_peca(f, n, parede, tp):
    cov = f.create_entity("IfcCovering", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f), **_predef(f, "ObjectType"))
    P._vincular(f, cov, tp)
    if n.ContainsElements:
        r = n.ContainsElements[0]
        r.RelatedElements = (*r.RelatedElements, cov)
    else:
        P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[cov], RelatingStructure=n)
    P._rel(f, "IfcRelCoversBldgElements", RelatingBuildingElement=f.by_guid(parede), RelatedCoverings=[cov])
    return cov


def criar(sessao, historico, faces, *, tipo=None, fabrica=None):
    _checar(isinstance(faces, (tuple, list)) and len(faces) > 0 and all(isinstance(c, Face) for c in faces), "sem faces")
    fab = None
    if tipo is None:
        _checar(isinstance(fabrica, (tuple, list)) and len(fabrica) == 6, "sem tipo nem fábrica")
        fab = (_txt(fabrica[0], "nome"), *_params(*fabrica[1:5]), _txt(fabrica[5], "material"))
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if tipo is not None:
            tp = _ent_tipo(f, tipo)
        else:
            tp = next((t for t in _tipos(f) if (t.Name or "").strip() == fab[0]), None)
            _checar(tp is None or tuple(_ler_tipo(f, tp)[1:7]) == fab, "nome da fábrica já usado por outro tipo")
        planos = _planejar(f, historico, faces)
        _checar(bool(planos), "essa face já tem rodapé")
        with historico.transacao(esc, rotulo="Criar rodapé") as t:
            tp = tp or _novo_tipo(f, *fab)
            criados = []
            for n, reg in planos:
                cov = _nova_peca(f, n, reg["parede"], tp)
                i = _cod(cov.GlobalId)
                t.lado.criar(COLECAO, i, reg)
                _atualizar(f, t.lado, i, cov.GlobalId, reg, forcar=True)
                criados.append(cov.GlobalId)
        return tuple(criados)


def mudar(sessao, historico, guids, *, tipo):
    _checar(isinstance(guids, (tuple, list)) and len(guids) > 0, "guids inválido")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        tp = _ent_tipo(f, tipo)
        for g in guids:
            ler(f, g)
        gs = [g for g in dict.fromkeys(guids) if UE.get_type(f.by_guid(g)) != tp]
        if not gs:
            return None
        regs = _com_registro(historico, gs)
        with historico.transacao(esc, rotulo="Editar rodapé") as t:
            for g in gs:
                cov = f.by_guid(g)
                velho = getattr(UE.get_type(cov), "Name", None)
                P._vincular(f, cov, tp)
                if cov.Name == velho:
                    cov.Name = tp.Name
                _atualizar(f, t.lado, regs[g][0], g, regs[g][1], forcar=True)
        return t.resumo


def _reg_ok(r):  # o .obim pode ter sido editado fora
    def ponta(p):
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= 1e6  # noqa: E731
        return isinstance(p, list) and (p == ["ponta"] or (len(p) == 2 and p[0] == "fixo" and num(p[1]))
                                        or (len(p) == 3 and p[0] == "canto" and isinstance(p[1], str) and num(p[2])))

    return (isinstance(r, dict) and r.get("versao") == 1 and isinstance(r.get("parede"), str) and r.get("lado") in _LADOS
            and ponta(r.get("ini")) and ponta(r.get("fim")))


def _com_registro(lado, guids):
    """{guid: (id, registro)}; sem registro bom não há como regravar o corpo, então nada muda."""
    regs = {g: (i, r) for i, g, r in pisos.registros(lado, COLECAO) if _reg_ok(r)}
    _checar(all(g in regs for g in guids), "rodapé sem registro no projeto (.obim)")
    return regs


def _usa_parede(r, mex):
    return (r["parede"] in mex
            or any(isinstance(r.get(k), list) and len(r[k]) >= 2 and r[k][0] == "canto" and r[k][1] in mex
                   for k in ("ini", "fim")))


def seguir(f, lado, mexidas=None):
    """Recalcula os rodapés depois de qualquer mudança. Dentro de transação.
    Quando `mexidas` é passado, filtra registros ligados às paredes mexidas (vazio retorna rápido; None = cheio)."""
    mex = None if mexidas is None else set(mexidas)
    if mex is not None and not mex:
        return
    lado, cache = pisos._lado_de(lado), {}
    for i, g, r in pisos.registros(lado, COLECAO):
        if mex is not None and g not in mex and not (_reg_ok(r) and _usa_parede(r, mex)):
            continue
        if _por(f, g) is None:
            lado.apagar(COLECAO, i)
        elif _reg_ok(r) and _analisar(f, g)[0] is None:  # peça editada fora fica como está
            try:
                _atualizar(f, lado, i, g, r, cache=cache)
            except RodapeInvalido:  # parede sem nível: não derruba a edição dela
                pass


def dividir(sessao, historico, guid, ponto):
    p = _ponto(ponto)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        geo = ler(f, guid)
        reg, n, cov = _com_registro(historico, [guid])[guid][1], f.by_guid(geo.nivel), f.by_guid(guid)
        F, _livre, a, b = _extremos(pisos._pegadas_nivel(f, geo.nivel), reg)
        s = float((p - F.o) @ F.u)
        _checar(a[0] + _MIN <= s <= b[0] - _MIN, "ponto fora do rodapé ou perto demais da ponta")
        with historico.transacao(esc, rotulo="Dividir rodapé") as t:
            novo = _nova_peca(f, n, reg["parede"], UE.get_type(cov))
            i, antes, depois = _cod(novo.GlobalId), {**reg, "fim": ["fixo", s]}, {**reg, "ini": ["fixo", s]}
            t.lado.alterar(COLECAO, _cod(guid), antes)
            t.lado.criar(COLECAO, i, depois)
            z = _cota(f, cov)
            _atualizar(f, t.lado, _cod(guid), guid, antes, forcar=True)
            _atualizar(f, t.lado, i, novo.GlobalId, depois, forcar=True, cota=z)
        return novo.GlobalId


def fora_da_selecao(f, guids, exc):
    """Tira os rodapés cuja parede também está na seleção (a parede leva); sem ela, recusa."""
    rods = {g for g in guids if _eh(_por(f, g))}
    for g in rods:
        mot, geo = _analisar(f, g)
        if mot is not None or geo.parede not in guids:
            raise exc("o rodapé acompanha a parede: selecione a parede junto ou mova só ela")
    return [g for g in guids if g not in rods]


def trocar_lados(lado, paredes):
    """Espelhar no lugar: a face esquerda passa a ser a direita."""
    for i, _g, r in pisos.registros(lado, COLECAO):
        if _reg_ok(r) and r["parede"] in paredes:
            lado.alterar(COLECAO, i, {**r, "lado": _LADOS[1 - _LADOS.index(r["lado"])]})
