# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8b, parte a (Opus; so o autor do oraculo edita): planta REAL do gerador -> caminhos por peca no espaco da cena.
API (detalhe em docs/state/reports/F2-V2D/C8b-api-oraculo.md; parte b = SVG sintetico, recusas e regras de classe):
  completo.ler(svg: str, deslocamento=(0.0, 0.0)) -> PlantaCompleta(grupos: dict[guid, Grupo], incompleta: bool)
  Grupo(guid, classe, corte, vista, hachura, caixa): corte/vista/hachura = tupla de polilinhas (n,2) float64 (1 por subcaminho),
      caixa = (xmin, ymin, xmax, ymax) de corte + vista (hachura fora) ou None.
  Mapa MEDIDO no gerador real (este arquivo prova): coordenada do SVG = metros do MUNDO com y trocado de sinal, para m e mm,
      IFC4 e IFC2X3, qualquer cota e origem; viewBox, width e height NAO entram (sao janela, nao mapa); so `transform` dos
      ancestrais entra. Espaco da cena: (x, -y) - deslocamento[:2] (o deslocamento da carga 3D, como em ControladorParede).
Casa montada; SVG pelo gerador real (desenho.gerente._motor_padrao: o que o GerenteDesenho entrega, com refino dos pesados) e malha real do 3D
(processo_malhas.malhas_de_pecas, menos o deslocamento em float64 e depois float32, como carregador.montar_lote).
Hoje: falha por ImportError/ModuleNotFoundError (openbim_app.planta2d.completo nao existe)."""
import re

import ifcopenshell.guid
import numpy as np
import pytest
import s06_t07_aux as S7
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, plantas

TOL = 1e-3  # 1 mm por lado (spec §6.4, criterio sem pulo)
# (esquema, unidade, nivel, origem do arquivo em m, opcoes do gerente): cota != 0 na Cobertura; origem longe de 0 em quatro casos;
# limiar_pesado=1 poe toda peca no caminho silhueta -> refino (pecas.py), que o gerente usa nas pecas pesadas
VARIANTES = [("IFC4", "MILLIMETRE", "Térreo", (0.0, 0.0), {}), ("IFC4", "METRE", "Cobertura", (250000.0, -175000.0), {}),
             ("IFC2X3", "MILLIMETRE", "Cobertura", (-480000.0, 730000.0), {}), ("IFC2X3", "METRE", "Térreo", (31000.0, 92000.0), {}),
             ("IFC4", "MILLIMETRE", "Cobertura", (250000.0, -175000.0), {"limiar_pesado": 1})]


def _completo():
    from openbim_app.planta2d import completo
    return completo


def _montar(esquema, unidade, nome, origem):
    """Casa no nivel `nome`: 3 paredes cortadas (eixo, direita, esquerda; uma diagonal), mureta de 0,6 m (vista, abaixo do corte),
    pilar retangular girado e pilar circular, parede com porta e janela em aberturas (cortadas), laje e movel (vista).
    Tudo deslocado de `origem` (mundo, m); o nivel tambem. Devolve (f, nivel, cortadas, mureta, [laje, movel])."""
    import ifcopenshell.util.placement as U
    from openbim_app import estrutura as E
    from openbim_app import paredes
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    f = casa(esquema, unidade)
    k = 1000.0 if unidade == "MILLIMETRE" else 1.0
    n = nivel(f, nome)
    z = float(U.get_local_placement(n.ObjectPlacement)[2, 3])
    rp = n.ObjectPlacement.RelativePlacement
    n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint((origem[0] * k, origem[1] * k, z)), rp.Axis, rp.RefDirection)
    ox, oy = origem
    s = SessaoModelo(f)
    h = Historico(s, Lateral())
    try:
        P = lambda x, y: (ox + x, oy + y)  # noqa: E731
        Gp = lambda a, b, alt, base, linha: paredes.Geo(n.GlobalId, P(*a), P(*b), base, alt, 0.15, linha, None)  # noqa: E731
        fab = ("Parede 15 cm", "Reboco")
        cortadas = [paredes.criar(s, h, Gp((1.0, 2.0), (9.0, 2.0), 2.8, 0.0, "eixo"), fabrica=fab),
                    paredes.criar(s, h, Gp((9.0, 2.0), (9.0, 8.5), 2.8, 0.0, "direita"), fabrica=fab),
                    paredes.criar(s, h, Gp((1.0, 2.5), (4.0, 7.5), 2.8, 0.0, "esquerda"), fabrica=fab)]
        mureta = paredes.criar(s, h, Gp((1.0, 9.0), (6.0, 9.0), 0.6, 0.0, "eixo"), fabrica=fab)
        for forma, rot, pt in (("retangular", 0.7, (6.0, 5.0)), ("circular", 0.0, (3.0, 4.0))):
            dim = dict(largura=0.25, profundidade=0.40, diametro=None) if forma == "retangular" else dict(largura=None, profundidade=None, diametro=0.30)
            cortadas.append(E.criar_pilar(s, h, E.GeoPilar(nivel=n.GlobalId, ponto=P(*pt), base=0.0, altura=2.8, forma=forma, rotacao=rot,
                                                           estrutural=True, tipo=None, **dim), fabrica=(f"Pilar {forma}", "Concreto")))
    finally:
        h.encerrar()
    # pecas cruas (colocacao absoluta, s06_t07_aux.caixa): parede com 2 aberturas preenchidas por porta e janela (cortadas), laje e movel (vista)
    cx = lambda cls, nm, x, y, zb, dx, dy, dz: S7.caixa(f, cls, nm, (ox + x) * k, (oy + y) * k, z + zb * k, dx * k, dy * k, dz * k)  # noqa: E731
    pa = cx("IfcWall", "PA", 1.0, 11.0, 0.0, 6.0, 0.2, 2.8)
    od, porta = cx("IfcOpeningElement", "OD", 2.0, 11.0, 0.0, 1.0, 0.2, 2.1), cx("IfcDoor", "D", 2.0, 11.0, 0.0, 1.0, 0.2, 2.1)
    ow, janela = cx("IfcOpeningElement", "OW", 4.5, 11.0, 1.0, 1.2, 0.2, 1.0), cx("IfcWindow", "W", 4.5, 11.0, 1.0, 1.2, 0.2, 1.0)
    laje, movel = cx("IfcSlab", "L", 0.0, 0.0, 0.0, 10.0, 12.0, 0.1), cx(S7.MOVEL[f.schema], "M", 6.0, 6.5, 0.1, 1.0, 0.5, 0.5)
    S7.conter(f, n, pa, porta, janela, laje, movel)
    for o, e in ((od, porta), (ow, janela)):
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=pa, RelatedOpeningElement=o, **S7.kw(f))
        f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(), RelatingOpeningElement=o, RelatedBuildingElement=e, **S7.kw(f))
    cortadas += [pa.GlobalId, porta.GlobalId, janela.GlobalId]
    return f, n, cortadas, mureta, [laje.GlobalId, movel.GlobalId]


def _leve(f, n, vista):
    """Camada leve (C2) com a malha real do 3D, no espaco da cena; deslocamento como a carga (centro da caixa, ao metro)."""
    import obim_geometria.processo_malhas as PM
    from openbim_app.planta2d import leve as L
    from openbim_app.viewport.atualizacao_3d import BIBLIOTECA, EXCLUIR
    prods = [p for p in f.by_type("IfcProduct") if p.Representation is not None and not any(p.is_a(c) for c in EXCLUIR)]
    pecas = PM.malhas_de_pecas(f, prods, BIBLIOTECA)
    mn = np.min([p[2].min(axis=0) for p in pecas], axis=0)
    mx = np.max([p[2].max(axis=0) for p in pecas], axis=0)
    desl = np.rint((mn + mx) / 2.0).astype(np.float64)
    c = L.CamadaLeve(n.GlobalId, L.z_corte(f, vista, float(desl[2])), (-1e9, 1e9))
    c.adicionar({g: L.Malha((np.asarray(pos, np.float64) - desl).astype(np.float32), ind, n.GlobalId) for _i, g, pos, _n, _c, ind in pecas})
    return c, desl


@pytest.fixture(scope="module", params=VARIANTES, ids=lambda v: f"{v[0]}-{v[1]}-{v[2]}-{'longe' if any(v[3]) else 'zero'}{'-pesados' if v[4] else ''}")
def casa_real(request):
    from openbim_app.desenho.gerente import _motor_padrao  # o SVG que o GerenteDesenho entrega (opcoes da planta + refino dos pesados)
    f, n, cortadas, mureta, vistas = _montar(*request.param[:4])
    vista = plantas(f, n)[0].GlobalId
    dados = _motor_padrao("planta", f, vista, dict(request.param[4]), cancelar=None, progresso=lambda *a: None, cache=None)
    assert not dados["incompleta"] and (not request.param[4] or dados["pesados"]), "a variante pesados passa mesmo pelo refino"
    camada, desl = _leve(f, n, vista)
    return dict(svg=dados["svg"], camada=camada, desl=desl, cortadas=cortadas, mureta=mureta, vistas=vistas, nivel=n.GlobalId, origem=request.param[3])


def _caixa(polis):
    t = np.vstack([np.asarray(p, float) for p in polis])
    return np.array([t[:, 0].min(), t[:, 1].min(), t[:, 0].max(), t[:, 1].max()])


def test_toda_peca_cortada_bate_com_o_contorno_leve(casa_real):
    r = _completo().ler(casa_real["svg"], tuple(casa_real["desl"][:2]))
    cam = casa_real["camada"]
    cortadas_leve = [g for g in cam.guids() if len(cam.peca(g).segmentos) and not cam.peca(g).provisoria]
    assert sorted(cortadas_leve) == sorted(casa_real["cortadas"]), "a casa tem 8 pecas cortadas na camada leve"
    for g in cortadas_leve:
        assert g in r.grupos, f"peca cortada {g} sem grupo no completo"
        gr = r.grupos[g]
        assert gr.guid == g and len(gr.corte) >= 1 and all(np.asarray(p).dtype == np.float64 and np.asarray(p).shape[1] == 2 for p in gr.corte)
        cx_leve = np.asarray(cam.peca(g).caixa, float)
        assert np.max(np.abs(np.asarray(gr.caixa, float) - cx_leve)) <= TOL, (g, gr.caixa, cx_leve.tolist())
        assert np.max(np.abs(_caixa(gr.corte + gr.vista) - np.asarray(gr.caixa, float))) <= 1e-9, "caixa = corte + vista"
    assert not r.incompleta


def test_mapa_e_medido_e_nao_ignora_o_deslocamento(casa_real):
    """Mutantes: y sem trocar sinal, escala por unidade do arquivo, deslocamento ignorado ou somado; origem longe dobra o erro."""
    C, desl = _completo(), casa_real["desl"]
    g = casa_real["cortadas"][0]  # parede eixo de (1, 2) a (9, 2) + origem, 15 cm
    ox, oy = casa_real["origem"]
    esperado = np.array([ox + 1.0, oy + 1.925, ox + 9.0, oy + 2.075]) - np.tile(desl[:2], 2)
    assert np.max(np.abs(np.asarray(C.ler(casa_real["svg"], tuple(desl[:2])).grupos[g].caixa) - esperado)) <= TOL
    sem = np.asarray(C.ler(casa_real["svg"]).grupos[g].caixa)  # deslocamento padrao (0, 0): mundo
    assert np.max(np.abs(sem - (esperado + np.tile(desl[:2], 2)))) <= TOL


def test_pecas_abaixo_do_corte_sao_vista_nos_dois(casa_real):
    """Mureta de 0,6 m e movel: so vista no leve e no completo (o gerador nao marca classe: caminho aberto = vista).
    A laje pode faltar no completo (projecao dela vai para a <g class="projection"> sem guid); se vier, tambem e vista."""
    cam, gr = casa_real["camada"], _completo().ler(casa_real["svg"], tuple(casa_real["desl"][:2])).grupos
    for m in [casa_real["mureta"], *casa_real["vistas"]]:
        assert len(cam.peca(m).segmentos) == 0 and len(cam.peca(m).arestas) > 0, f"leve: {m} so de vista"
        if m == casa_real["vistas"][0] and m not in gr:
            continue
        assert m in gr and gr[m].corte == () and len(gr[m].vista) >= 1, f"completo: {m} so de vista"
        assert np.max(np.abs(np.asarray(gr[m].caixa) - np.asarray(cam.peca(m).caixa))) <= TOL


def test_pavimento_e_projecao_sem_guid_nao_viram_peca(casa_real):
    r = _completo().ler(casa_real["svg"], tuple(casa_real["desl"][:2]))
    assert casa_real["nivel"] not in r.grupos, "grupo IfcBuildingStorey nao e peca (a caixa dele seria a uniao de todas)"
    obrig = set(casa_real["cortadas"]) | {casa_real["mureta"], casa_real["vistas"][1]}
    assert obrig <= set(r.grupos) <= obrig | {casa_real["vistas"][0]}, sorted(r.grupos)
    assert all(gr.classe in ("IfcWall", "IfcColumn", "IfcDoor", "IfcWindow", "IfcSlab", "IfcFurniture", "IfcFurnishingElement") for gr in r.grupos.values())


def test_viewbox_e_tamanho_nao_mudam_o_mapa(casa_real):
    """viewBox, width e height sao janela de exibicao; o SVG normalizado pela prancha ou estilizado em outra escala da o mesmo."""
    from openbim_app.desenho.estilo import aplicar_estilo
    from openbim_app.prancha import normalizar_planta
    C, d = _completo(), tuple(casa_real["desl"][:2])
    base = C.ler(casa_real["svg"], d)
    torto = re.sub(r"<svg\b", '<svg viewBox="-777 333 5 0.5" width="12mm" height="900mm"', casa_real["svg"], count=1)
    for svg in (normalizar_planta(casa_real["svg"], margem_m=3.0), aplicar_estilo(casa_real["svg"], "1:50", margem_m=2.0), torto):
        assert re.search(r"<svg\b[^>]*\bviewBox=", svg)
        outro = C.ler(svg, d)
        assert set(outro.grupos) == set(base.grupos)
        for g, gr in base.grupos.items():
            assert np.max(np.abs(np.asarray(outro.grupos[g].caixa) - np.asarray(gr.caixa))) <= 1e-9, g


def test_planta_incompleta_tambem_passa_pelo_mapa(casa_real):
    """`data-obim-incompleta` (desenho.py, caminho por componentes) marca a planta; os grupos presentes saem iguais."""
    C, d = _completo(), tuple(casa_real["desl"][:2])
    inc = re.sub(r"<svg\b([^>]*?)(/?)>", r'<svg\1 data-obim-incompleta="2"\2>', casa_real["svg"], count=1)
    a, b = C.ler(casa_real["svg"], d), C.ler(inc, d)
    assert b.incompleta is True and a.incompleta is False
    assert set(a.grupos) == set(b.grupos)
    for g in a.grupos:
        assert np.max(np.abs(np.asarray(a.grupos[g].caixa) - np.asarray(b.grupos[g].caixa))) <= 1e-9
