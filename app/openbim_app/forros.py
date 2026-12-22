# SPDX-License-Identifier: AGPL-3.0-or-later
"""Forros (IfcCovering CEILING): fachada do motor de pisos. `altura` = face de baixo acima do piso do nível."""

from collections import namedtuple

from openbim_app import pisos

ForroInvalido = pisos.PisoInvalido
TipoComTravadas = pisos.TipoComTravadas
GeoForro = namedtuple("GeoForro", "nivel regioes altura tipo")
TIPOS_FABRICA = (
    ("Forro de gesso", (("Gesso", 0.0125, "acabamento"),)),
    ("Forro de PVC", (("PVC", 0.01, "acabamento"),)),
    ("Forro de madeira", (("Madeira", 0.01, "acabamento"),)),
)
_F = pisos.FORRO

ler_vinculo, solto = pisos.ler_vinculo, pisos.solto


def _altura(v):
    a = pisos._num(v, "altura")
    pisos._checar(0 < a <= 1000.0, "altura fora do limite")
    return a


def criar(sessao, historico, geo, *, vinculo=None, fabrica=None):
    pisos._checar(isinstance(geo, GeoForro), "geo inválido")
    g = pisos.GeoPiso(geo.nivel, geo.regioes, _altura(geo.altura), geo.tipo, False)
    return pisos.criar(sessao, historico, g, vinculo=vinculo, fabrica=fabrica, fam=_F)


def ler(arquivo, guid):
    g = pisos.ler(arquivo, guid, _F)
    return GeoForro(g.nivel, g.regioes, g.deslocamento, g.tipo)


def reconhecer_editavel(arquivo, guid):
    return pisos.reconhecer_editavel(arquivo, guid, _F)


def mudar(sessao, historico, guid, *, tipo=None, altura=None, furos=None, regioes=None):
    return pisos.mudar(sessao, historico, guid, tipo=tipo, deslocamento=None if altura is None else _altura(altura),
                       furos=furos, regioes=regioes, fam=_F)


def listar_tipos(arquivo):
    return pisos.listar_tipos(arquivo, _F)


def criar_tipo(sessao, historico, nome, camadas):
    return pisos.criar_tipo(sessao, historico, nome, camadas, _F)


def editar_tipo(sessao, historico, tipo, *, nome=None, camadas=None, continuar_travadas=False):
    return pisos.editar_tipo(sessao, historico, tipo, nome=nome, camadas=camadas,
                             continuar_travadas=continuar_travadas, fam=_F)


def regiao_por_paredes(arquivo, nivel, ponto, borda="face_interna"):
    """Só paredes do próprio nível."""
    return pisos.regiao_por_paredes(arquivo, nivel, ponto, borda, _F)
