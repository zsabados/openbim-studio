# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tipos de piso (IfcSlabType) com camadas de material."""

import math
import numbers
from collections import namedtuple

from openbim_app import paredes as P

_CAT = {"estrutura": "LoadBearing", "acabamento": "Finish"}
_CAT_INV = {v: k for k, v in _CAT.items()}


class PisoInvalido(ValueError):
    """Tipo de piso ou camada que o motor recusa."""


Camada = namedtuple("Camada", "material espessura funcao")
TipoPiso = namedtuple("TipoPiso", "guid nome camadas editavel")


def _num(v, o):
    try:
        ok = isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:
        ok = False
    if not ok:
        raise PisoInvalido(f"{o} inválido")
    return float(v)


def _txt(v, o):
    if not isinstance(v, str) or not v.isprintable() or not 1 <= len(v.strip()) <= 255:
        raise PisoInvalido(f"{o} vazio, longo ou inválido")
    return v.strip()


def _validar_camadas(camadas):
    if isinstance(camadas, (str, bytes, bytearray, dict)) or not hasattr(camadas, "__iter__"):
        raise PisoInvalido("camadas inválidas")
    itens = list(camadas)
    if not 1 <= len(itens) <= 10:
        raise PisoInvalido("quantidade de camadas inválida")
    saida = []
    for item in itens:
        if not isinstance(item, (tuple, list)) or len(item) != 3:
            raise PisoInvalido("camada inválida")
        mat = _txt(item[0], "material")
        esp = _num(item[1], "espessura")
        if not 0.001 <= esp <= 2.0:
            raise PisoInvalido("espessura fora da faixa")
        fn = item[2]
        if not isinstance(fn, str) or fn not in _CAT:
            raise PisoInvalido("função de camada inválida")
        saida.append(Camada(mat, esp, fn))
    if not 0.01 <= math.fsum(c.espessura for c in saida) <= 3.0:
        raise PisoInvalido("espessura total fora da faixa")
    return saida


def _novo_tipo(f, nome, camadas):
    k = P._k(f)
    tp = P._rel(f, "IfcSlabType", Name=nome, PredefinedType="NOTDEFINED")
    lys = []
    for c in camadas:
        mat = next((m for m in f.by_type("IfcMaterial") if m.Name == c.material), None) or f.createIfcMaterial(c.material)
        esp_u = round(c.espessura * k, 6)
        if f.schema == "IFC4":
            ly = f.createIfcMaterialLayer(mat, esp_u, None, Name=c.material, Category=_CAT[c.funcao])
        else:
            ly = f.createIfcMaterialLayer(mat, esp_u, None)
        lys.append(ly)
    ls = f.createIfcMaterialLayerSet(lys, nome)
    P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=ls)
    if f.schema != "IFC4":
        fn_str = ";".join(c.funcao for c in camadas)
        prop = f.createIfcPropertySingleValue("Funcoes", None, f.createIfcLabel(fn_str), None)
        ps = P._rel(f, "IfcPropertySet", Name="OBIM_Camadas", HasProperties=[prop])
        tp.HasPropertySets = [ps]
    return tp


def _ler_camadas(arquivo, tp, k):
    rels = [r for r in (tp.HasAssociations or ()) if r.is_a("IfcRelAssociatesMaterial")]
    if len(rels) != 1 or not rels[0].RelatingMaterial or not rels[0].RelatingMaterial.is_a("IfcMaterialLayerSet"):
        raise ValueError
    lys = rels[0].RelatingMaterial.MaterialLayers or ()
    if not lys:
        raise ValueError
    fns = None
    if arquivo.schema != "IFC4":
        pss = [x for x in (tp.HasPropertySets or ()) if x.Name == "OBIM_Camadas"]
        props = [q for x in pss for q in (x.HasProperties or ()) if q.Name == "Funcoes"]
        if len(pss) != 1 or len(props) != 1 or not props[0].NominalValue or not props[0].NominalValue.is_a("IfcLabel"):
            raise ValueError
        fns = props[0].NominalValue.wrappedValue.split(";")
        if len(fns) != len(lys) or any(fn not in _CAT for fn in fns):
            raise ValueError
    camadas = []
    for i, ly in enumerate(lys):
        mat, esp_u = ly.Material, ly.LayerThickness
        if mat is None or not isinstance(mat.Name, str) or not 1 <= len(mat.Name.strip()) <= 255:
            raise ValueError
        if not (isinstance(esp_u, numbers.Real) and not isinstance(esp_u, bool) and math.isfinite(esp_u) and esp_u > 0):
            raise ValueError
        fn = _CAT_INV.get(ly.Category) if arquivo.schema == "IFC4" else fns[i]
        if fn is None:
            raise ValueError
        camadas.append(Camada(mat.Name, float(esp_u) / k, fn))
    return tuple(camadas)


def listar_tipos(arquivo):
    k = P._k(arquivo)
    tipos = []
    for tp in arquivo.by_type("IfcSlabType"):
        nome = tp.Name or ""
        try:
            camadas, editavel = _ler_camadas(arquivo, tp, k), True
        except Exception:
            camadas, editavel = (), False
        tipos.append(TipoPiso(tp.GlobalId, nome, camadas, editavel))
    return sorted(tipos, key=lambda t: t.nome)


def criar_tipo(sessao, historico, nome, camadas):
    nome = _txt(nome, "nome")
    camadas_ok = _validar_camadas(camadas)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if nome in {(t.Name or "").strip() for t in f.by_type("IfcSlabType")}:
            raise PisoInvalido("nome repetido")
        with historico.transacao(esc, rotulo="Criar tipo de piso"):
            return _novo_tipo(f, nome, camadas_ok).GlobalId
