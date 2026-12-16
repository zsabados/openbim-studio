# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8b, parte b (Opus; so o autor do oraculo edita): SVG sintetico. Recusas, guid, classes, subcaminhos, transform.
API e regras: docstring da parte a e docs/state/reports/F2-V2D/C8b-api-oraculo.md. Resumo das regras fixadas aqui:
  Recusa: `completo.SvgInvalido` E o `prancha.SvgInvalido` (reuso: _validar_xml, _parse_path, _parse_transform); a planta inteira cai.
  Peca = <g> com ifc:guid (namespace http://www.ifcopenshell.org/ns) nao vazio e sem classe espacial (IfcProject, IfcSite,
      IfcBuilding, IfcBuildingStorey); o caminho e da peca <g> mais proxima. Sem guid, guid vazio ou so espacos: ignorado.
      Mesmo guid em dois grupos: um Grupo so. So <path> e lido. Grupo sem nenhum <path>: fora de `grupos`.
  Classe do caminho = fichas de `class` do <path> e dos ancestrais ate o <g> da peca (inclusive), na ordem de prioridade:
      hatch|hachura -> hachura; projection|boundary -> vista; cut -> corte; nenhuma -> por subcaminho: fechado (ultimo ponto
      = primeiro, <= 1e-9, >= 4 pontos) -> corte, aberto -> vista (o gerador real nao marca a classe: medido na parte a).
  Subcaminho: cada M/m abre uma polilinha nova (m relativo ao ponto atual, regra SVG); Z fecha voltando ao inicio.
  Grupo.classe = 1a ficha `Ifc...` do class do <g> da peca, senao "".
Hoje: falha por ImportError/ModuleNotFoundError (openbim_app.planta2d.completo nao existe)."""
import time

import numpy as np
import pytest

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns"'


def _C():
    from openbim_app.planta2d import completo
    return completo


def _svg(corpo, raiz=""):
    return f"<svg {NS}{raiz}>{corpo}</svg>"


def _g(guid, corpo, cls="IfcWall", extra=""):
    return f'<g class="{cls}" ifc:guid="{guid}"{extra}>{corpo}</g>'


def _p(d, cls=None):
    return f'<path d="{d}"' + (f' class="{cls}"' if cls else "") + "/>"


def _igual(polis, esperado):
    assert len(polis) == len(esperado), (len(polis), [np.asarray(p).tolist() for p in polis])
    for p, e in zip(polis, esperado):
        p = np.asarray(p)
        assert p.dtype == np.float64 and p.shape == (len(e), 2) and np.allclose(p, e, atol=1e-12, rtol=0), (p.tolist(), e)


QUADRADO = "M0,0 L2,0 L2,-1 L0,-1 L0,0"  # fechado; mundo y = 0..1


MALICIOSOS = {
    "doctype_risos": '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
                     '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]>' + _svg(_g("A", _p(QUADRADO)) + "<text>&c;</text>"),
    "entidade_externa": '<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>' + _svg(_g("A", _p(QUADRADO)) + "<text>&x;</text>"),
    "doctype_vazio": "<!DOCTYPE svg>" + _svg(_g("A", _p(QUADRADO))),
    "transform_enorme": _svg(_g("A", _p(QUADRADO), extra=' transform="scale(1e13)"')),
    "transform_composto_enorme": _svg('<g transform="scale(1e7)">' + _g("A", _p(QUADRADO), extra=' transform="scale(1e7)"') + "</g>"),
    "transform_infinito": _svg(_g("A", _p(QUADRADO), extra=' transform="translate(1e400,0)"')),
    "transform_girar": _svg(_g("A", _p(QUADRADO), extra=' transform="rotate(30)"')),
    "numero_enorme": _svg(_g("A", _p("M0,0 L1e13,0"))),
    "caminho_lixo": _svg(_g("A", _p("M0,0 L1,x"))),
    "xml_quebrado": _svg(_g("A", _p(QUADRADO)))[:-3],
    "raiz_nao_svg": f'<html {NS}>' + _g("A", _p(QUADRADO)) + "</html>",
    "svg_sem_namespace": '<svg xmlns:ifc="http://www.ifcopenshell.org/ns">' + _g("A", _p(QUADRADO)) + "</svg>",
    "profundo": _svg("<g>" * 300 + _g("A", _p(QUADRADO)) + "</g>" * 300),
}


@pytest.mark.parametrize("nome", sorted(MALICIOSOS))
def test_svg_malicioso_recusado_sem_queda(nome):
    from openbim_app.prancha import SvgInvalido
    C = _C()
    assert C.SvgInvalido is SvgInvalido, "reusa a excecao da prancha"
    t0 = time.perf_counter()
    with pytest.raises(SvgInvalido):
        C.ler(MALICIOSOS[nome])
    assert time.perf_counter() - t0 < 2.0


@pytest.mark.parametrize("entrada", [None, b"<svg/>", 12])
def test_entrada_que_nao_e_texto_recusada(entrada):
    with pytest.raises(_C().SvgInvalido):
        _C().ler(entrada)


@pytest.mark.parametrize("desl", [(float("nan"), 0.0), (0.0, float("inf")), (1.0,), (1.0, 2.0, 3.0, 4.0), "ab"])
def test_deslocamento_invalido_recusado(desl):
    with pytest.raises(ValueError):
        _C().ler(_svg(_g("A", _p(QUADRADO))), desl)


def test_grupo_sem_guid_guid_vazio_e_espacial_ignorados():
    corpo = (_g("", _p("M50,50 L60,50")) + _g("   ", _p("M50,50 L60,50")) + f'<g class="IfcWall">{_p("M50,50 L60,50")}</g>'
             + f'<g class="IfcWall" guid="SEMNS">{_p("M50,50 L60,50")}</g>' + _p("M70,70 L80,80")
             + f'<g class="IfcBuildingStorey" ifc:guid="PAV">{_p("M90,0 L91,0")}<g class="projection">{_p("M90,0 L95,0")}</g>'
             + _g("A", _p(QUADRADO)) + "</g>"
             + _g("SITE", _p("M0,0 L1,1"), cls="IfcSite") + _g("VAZIO", "") + _g("RET", '<rect x="0" y="0" width="1" height="1"/>'))
    r = _C().ler(_svg(corpo))
    assert set(r.grupos) == {"A"}, sorted(r.grupos)
    assert r.grupos["A"].caixa == pytest.approx((0.0, 0.0, 2.0, 1.0), abs=1e-12)


def test_mesmo_guid_em_dois_grupos_vira_um_so():
    r = _C().ler(_svg(_g("A", _p(QUADRADO)) + _g("A", _p("M10,-5 L12,-5"))))
    gr = r.grupos["A"]
    _igual(gr.corte, [[(0, 0), (2, 0), (2, 1), (0, 1), (0, 0)]])
    _igual(gr.vista, [[(10, 5), (12, 5)]])
    assert gr.caixa == pytest.approx((0.0, 0.0, 12.0, 5.0), abs=1e-12)


def test_hachura_nao_vira_corte_nem_entra_na_caixa():
    hach = _p("M-50,-50 L50,50", "hatch") + f'<g class="hachura">{_p("M-40,0 L40,0 L40,-1 L-40,-1 L-40,0")}</g>'
    r = _C().ler(_svg(_g("A", _p(QUADRADO) + hach, cls="IfcWall cut") + _g("H", _p("M0,0 L1,-1", "hatch"))))
    a = r.grupos["A"]
    _igual(a.corte, [[(0, 0), (2, 0), (2, 1), (0, 1), (0, 0)]])
    assert a.vista == () and len(a.hachura) == 2
    _igual(a.hachura[:1], [[(-50, 50), (50, -50)]])
    assert a.caixa == pytest.approx((0.0, 0.0, 2.0, 1.0), abs=1e-12)
    h = r.grupos["H"]
    assert h.corte == () and h.vista == () and len(h.hachura) == 1 and h.caixa is None


def test_vista_e_corte_separados_pela_classe():
    aberto, fechado = "M0,0 L3,0", QUADRADO
    corpo = (_g("CUTG", _p(aberto), cls="IfcWall cut") + _g("CUTP", _p(aberto, "cut"))
             + _g("PROJ", f'<g class="projection">{_p(fechado)}</g>') + _g("BOUND", _p(fechado, "boundary"), cls="IfcFurniture")
             + _g("SEM", _p(fechado) + _p(aberto)))
    gr = _C().ler(_svg(corpo)).grupos
    for g in ("CUTG", "CUTP"):
        assert len(gr[g].corte) == 1 and gr[g].vista == (), g  # classe cut ganha do caminho aberto
    for g in ("PROJ", "BOUND"):
        assert gr[g].corte == () and len(gr[g].vista) == 1, g  # projection/boundary ganham do caminho fechado
    _igual(gr["SEM"].corte, [[(0, 0), (2, 0), (2, 1), (0, 1), (0, 0)]])  # sem classe: fechado = corte, aberto = vista
    _igual(gr["SEM"].vista, [[(0, 0), (3, 0)]])
    assert gr["CUTG"].classe == "IfcWall" and gr["BOUND"].classe == "IfcFurniture"


def test_varios_subcaminhos_viram_varias_polilinhas():
    d = "M0,0 L1,0 L1,-1 Z M5,-5 L6,-5 M7,-7 H9 V-8 M0,-1 L1,-1 m2,0 l1,0"
    gr = _C().ler(_svg(_g("A", _p(d)) + _g("B", _p(d, "cut")))).grupos
    _igual(gr["A"].corte, [[(0, 0), (1, 0), (1, 1), (0, 0)]])
    _igual(gr["A"].vista, [[(5, 5), (6, 5)], [(7, 7), (9, 7), (9, 8)], [(0, 1), (1, 1)], [(3, 1), (4, 1)]])
    assert len(gr["B"].corte) == 5 and gr["B"].vista == ()


def test_transform_dos_ancestrais_e_deslocamento_entram_no_mapa():
    """A escala vem do proprio SVG (transform), nunca suposta; o deslocamento da cena sai depois do mapa."""
    corpo = '<g transform="translate(10,-20) scale(2,3)">' + _g("A", _p("M1,1 L2,1") + _p("M0,0 L1,0", "cut"), extra=' transform="translate(1,0)"') + "</g>"
    r = _C().ler(_svg(corpo), (2.0, 3.0))
    a = r.grupos["A"]
    _igual(a.vista, [[(14 - 2, 17 - 3), (16 - 2, 17 - 3)]])  # svg (2*(1+1)+10, 3*1-20) = (14, -17) -> mundo (14, 17)
    _igual(a.corte, [[(12 - 2, 20 - 3), (14 - 2, 20 - 3)]])
    assert a.caixa == pytest.approx((10.0, 14.0, 14.0, 17.0), abs=1e-12)
    assert isinstance(r.grupos, dict) and r.incompleta is False and isinstance(a.caixa, tuple)
