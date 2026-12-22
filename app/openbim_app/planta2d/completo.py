# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-A-C8b: SVG da planta em caminhos por peca (sem Qt). Mapa medido: x_svg = x, y_svg = -y (metros do mundo);
so `transform` (translate/scale) entra; viewBox/width/height nao. Espaco da cena: (X, -Y) - deslocamento[:2].
Regras: docs/state/reports/F2-V2D/C8b-api-oraculo.md."""
import math
import re
import xml.etree.ElementTree as ET
from collections import namedtuple

import numpy as np

from openbim_app.prancha import SvgInvalido, _compose_transforms, _parse_path, _parse_transform, _validar_xml

# tracos: linhas de corte a desenhar quando a peça está unida a outra (o corte segue inteiro); None = desenhar o corte
Grupo = namedtuple("Grupo", "guid classe corte vista hachura caixa tracos", defaults=(None,))
PlantaCompleta = namedtuple("PlantaCompleta", "grupos incompleta")

_SVG = "{http://www.w3.org/2000/svg}"
_GUID = "{http://www.ifcopenshell.org/ns}guid"
_ESPACIAL = {"IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey"}
_ID = (1.0, 1.0, 0.0, 0.0)


def _subcaminhos(d, cont):
    """Polilinhas locais (lista de listas de (x, y)), uma por M/m; `m` e relativo ao ponto atual, como no SVG."""
    if not d or not d.strip():
        raise SvgInvalido("path vazio")
    polis = []
    for pedaco in re.split(r"(?=[Mm])", d):
        if not pedaco.strip(" \t\r\n,"):
            continue
        pts = []
        if pedaco[0] == "m" and polis:
            # ancora absoluta no ponto atual; o ponto da ancora sai da lista
            cx, cy = polis[-1][-1]
            _parse_path(f"M{cx!r},{cy!r} {pedaco}", lambda x, y: pts.append((x, y)), cont)
            pts = pts[1:]
        else:
            _parse_path(pedaco, lambda x, y: pts.append((x, y)), cont)
        polis.append(pts)
    return polis


def ler(svg, deslocamento=(0.0, 0.0)):
    try:
        dx, dy = (float(v) for v in deslocamento)
    except (TypeError, ValueError) as e:
        raise ValueError("deslocamento deve ter 2 numeros") from e
    if not (math.isfinite(dx) and math.isfinite(dy)) or len(deslocamento) != 2:
        raise ValueError("deslocamento deve ter 2 numeros finitos")
    if not isinstance(svg, str):
        raise SvgInvalido("svg deve ser texto")
    _validar_xml(svg)
    try:
        raiz = ET.fromstring(svg)
    except (ET.ParseError, ValueError) as e:
        raise SvgInvalido(f"xml da planta malformado: {e}") from e
    if raiz.tag != _SVG + "svg":
        raise SvgInvalido("raiz nao e svg")
    acum = {}  # guid -> [classe, corte, vista, hachura]
    tracos = {}  # só das peças unidas
    cont = [0]

    def visitar(el, tr, peca, fichas):
        tr = _compose_transforms(tr, _parse_transform(el.get("transform")))
        tag = el.tag
        if tag == _SVG + "g":
            cls = (el.get("class") or "").split()
            guid = (el.get(_GUID) or "").strip()
            if guid and not _ESPACIAL.intersection(cls):
                peca = (guid, next((c for c in cls if c.startswith("Ifc")), ""))
                fichas = tuple(cls)
            elif guid:  # pavimento e afins: nao e peca
                peca, fichas = None, ()
            else:
                fichas = fichas + tuple(cls)
        elif tag == _SVG + "path" and peca:
            ler_path(el, tr, peca, fichas + tuple((el.get("class") or "").split()))
        for f in el:
            visitar(f, tr, peca, fichas)

    def ler_path(el, tr, peca, fichas):
        sx, sy, tx, ty = tr
        fs = set(fichas)
        a = acum.setdefault(peca[0], [peca[1], [], [], []])
        if "obim-sem-traco" in fs:
            tracos.setdefault(peca[0], [])
        for loc in _subcaminhos(el.get("d"), cont):
            arr = np.array([(sx * x + tx - dx, -(sy * y + ty) - dy) for x, y in loc], dtype=np.float64).reshape(-1, 2)
            if "obim-traco" in fs:
                tracos.setdefault(peca[0], []).append(arr)
                continue
            if fs & {"hatch", "hachura"}:
                alvo = 3
            elif fs & {"projection", "boundary"}:
                alvo = 2
            elif "cut" in fs:
                alvo = 1
            else:
                fechado = len(loc) >= 4 and np.allclose(loc[-1], loc[0], rtol=0, atol=1e-9)
                alvo = 1 if fechado else 2
            a[alvo].append(arr)

    visitar(raiz, _ID, None, ())
    grupos = {}
    for guid, (cls, corte, vista, hach) in acum.items():
        todos = corte + vista
        caixa = None
        if todos:
            t = np.vstack(todos)
            caixa = (float(t[:, 0].min()), float(t[:, 1].min()), float(t[:, 0].max()), float(t[:, 1].max()))
        grupos[guid] = Grupo(guid, cls, tuple(corte), tuple(vista), tuple(hach), caixa,
                             tuple(tracos[guid]) if guid in tracos else None)
    return PlantaCompleta(grupos, "data-obim-incompleta" in raiz.attrib)
