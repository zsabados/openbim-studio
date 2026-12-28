# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S13-V10 (T3): vista 3D salva no IFC, só ângulo e distância. Quem implementa não edita este arquivo.
Fontes: decisões 8 e 10 do PO (27/12), spec F2-VISTAS §3 (armadilha 7) e linha V10, ADR-003 §18.

CONTRATO
`app/openbim_app/vistas_ifc.py` (recebem o `ifcopenshell.file`; escrever só dentro de `Historico.transacao`, que é de quem chama):
  criar_vista_3d(ifc, nome, camera, deslocamento=(0.0, 0.0, 0.0)) -> GlobalId
  ler_camera(ifc, gid, deslocamento=(0.0, 0.0, 0.0)) -> EstadoCamera        (nunca grava)
  atualizar_camera(ifc, gid, camera, deslocamento=(0.0, 0.0, 0.0)) -> None
      camera = `camera_3d.EstadoCamera`: metros e graus, no espaço local da cena. deslocamento = o da cena (`lote.deslocamento`), em metros,
      tupla ou numpy, mesmo sinal de `ler_quadro`: mundo = local + deslocamento.
No arquivo (ADR-003 §18):
  EPset_Drawing.TargetView = "MODEL_VIEW"; `ler_vista` e `listar_vistas` dão tipo "3D" (e `duplicar_vista` funciona com ele).
  Posição da anotação NO MUNDO = alvo + deslocamento, na unidade do arquivo.
  OBIM_View com CameraDistance (metros), CameraAzimuth, CameraElevation e CameraFov (graus), em IfcReal, também em arquivo em milímetros.
      Só esses quatro: `proporcao` é da janela, não se grava e volta no padrão; nada de corte, ocultos ou cores (decisão 8).
      O azimute pode ser normalizado (vale módulo 360).
  Volume = cubo do que a câmera enquadra, sem giro e centrado no alvo: lado = 2 * distância * tan(fov / 2) (escolha do oráculo; a spec só diz
      "cubo do que a câmera enquadra").
  A vista não entra em pavimento.
atualizar_camera muda alvo, os quatro valores e o cubo; nome, documento, escala e o resto do OBIM_View ficam. O que serve a outra vista
(posição, volume, pset, propriedade; IFC de fora) é copiado antes; quem pende da posição desta vista não sai do lugar; nada fica solto. Se a
posição pende de outra, movida ou girada, o alvo no mundo é o pedido e o pai não se mexe. Vista que chegou sem volume: lê e atualiza sem erro.
Recusas, antes de mudar qualquer coisa:
  gid que não é vista -> `VistaInexistente`.
  Limites de `estado_projeto.restaurar_camera`: tudo finito, distância > 0, |elevação| < 90, 0 < fov < 180, alvo e deslocamento com 3 números; e
      nome vazio -> ValueError.
  Planta ou corte (mesmo com campos Camera*), e MODEL_VIEW sem os quatro campos ou com valor fora dos limites (não é vista 3D nossa): ler_camera
      e atualizar_camera -> ValueError; o tipo desta última em `ler_vista` segue None, como hoje."""
import dataclasses
import math
from collections import Counter

import ifcopenshell
import ifcopenshell.util.placement as UP
import ifcopenshell.util.unit as UU
import numpy as np
import pytest
import s05_conteudo_aux as R
import s06_t04_aux as A
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v02_oraculo import (UNIDADES, _abrir, _apagar, _arquivo, _classes, _dar_pset, _duplicar, _ida_e_volta, _passo, _props,
                                     _reabrir, _recusa, _tirar_pset)
from test_f2_s13_v07_oraculo import _partilhar, _soltos

from openbim_app import vistas_ifc as V
from openbim_app.camera_3d import EstadoCamera

# Conta à mão: tan(90/2) = 1 -> cubo de 25 m; tan(FOV2/2) = 0,5 -> cubo de 8 m.
FOV2 = math.degrees(2 * math.atan(0.5))
CAM = EstadoCamera(alvo=(4.25, -3.5, 1.75), distancia=12.5, azimute=235.0, elevacao=30.0, fov=90.0)
CAM2 = EstadoCamera(alvo=(-1.2, 6.4, 3.1), distancia=8.0, azimute=310.0, elevacao=-15.0, fov=FOV2)
LADO, LADO2 = 25.0, 8.0
OBRA = (350000.0, 7400000.0, 800.0)  # coordenada de obra, longe da origem
MUNDO, MUNDO2 = (350004.25, 7399996.5, 801.75), (349998.8, 7400006.4, 803.1)
CAMPOS = ("CameraDistance", "CameraAzimuth", "CameraElevation", "CameraFov")


@pytest.fixture(params=[(e, u) for e in A.ESQUEMAS for u in UNIDADES], ids="-".join)
def f(request):
    return _arquivo(*request.param)


def _criar(f, cam=CAM, nome="Vista 3D", desl=OBRA):  # adiada: hoje falha cada teste por falta da função, não a coleta
    return V.criar_vista_3d(f, nome, cam, desl)


def _planta(f):
    return V.criar_planta_do_pavimento(f, f.by_type("IfcBuildingStorey")[0], "Planta Térreo")


def _corte(f):
    return V.criar_corte(f, "Corte AA", (2, 5), (7, 5), (4, 9), 2.5, (-0.5, 6.0))


def _perto(v, abs=1e-6):  # sempre absoluta: a relativa do pytest aceitaria 7 m de erro na coordenada de obra
    return pytest.approx(v, rel=0, abs=abs)


def _igual(lida, cam, mm=1e-6, grau=1e-6):
    assert isinstance(lida, EstadoCamera)
    assert tuple(lida.alvo) == _perto(tuple(cam.alvo), mm) and lida.distancia == _perto(cam.distancia, mm)
    assert math.remainder(lida.azimute - cam.azimute, 360.0) == _perto(0, grau)
    assert (lida.elevacao, lida.fov) == _perto((cam.elevacao, cam.fov), grau)


def _confere(f, gid, mundo, cam, lado):
    """Lê cru, sem passar pelas funções novas."""
    k, a = UU.calculate_unit_scale(f), f.by_guid(gid)
    assert (a.is_a(), a.ObjectType) == ("IfcAnnotation", "DRAWING")
    assert tuple(float(x) * k for x in UP.get_local_placement(a.ObjectPlacement)[:3, 3]) == _perto(mundo)
    assert _props(f, gid, "EPset_Drawing")["TargetView"].NominalValue.wrappedValue == "MODEL_VIEW"
    ps = _props(f, gid, "OBIM_View")
    assert [ps[n].NominalValue.is_a() for n in CAMPOS] == ["IfcReal"] * 4
    d, az, el, fov = (ps[n].NominalValue.wrappedValue for n in CAMPOS)
    assert (d, el, fov) == _perto((cam.distancia, cam.elevacao, cam.fov)), "metros e graus, em qualquer unidade de arquivo"
    assert math.remainder(az - cam.azimute, 360.0) == _perto(0)
    bloco = V._bloco(a)
    assert not V._girado(bloco.Position)
    assert [x * k for x in (bloco.XLength, bloco.YLength, bloco.ZLength)] == _perto([lado] * 3)
    assert [x * k for x in bloco.Position.Location.Coordinates] == _perto([-lado / 2] * 3), "alvo no centro do cubo"


def _erros(f):
    import ifcopenshell.validate as VAL
    log = VAL.json_logger()
    VAL.validate(f, log, express_rules=True)
    return Counter(str(x.get("message", x))[:200] for x in log.statements)


# ---------- criar e ler ----------
def test_criar_grava_o_que_o_adr_manda(f, tmp_path):
    planta = _planta(f)
    c = _abrir(f)
    gid = _ida_e_volta(c, lambda: _passo(c, _criar))
    for g in (f, _reabrir(f, tmp_path)):
        _confere(g, gid, MUNDO, CAM, LADO)
        assert set(_props(g, gid, "OBIM_View")) == set(CAMPOS), "só ângulo e distância"
        v = V.ler_vista(g, gid)
        assert (v["nome"], v["tipo"]) == ("Vista 3D", "3D") and v["location"]
        assert {x["gid"]: x["tipo"] for x in V.listar_vistas(g)} == {planta: "PLANTA", gid: "3D"}
        assert not g.by_guid(gid).ContainedInStructure
        _igual(V.ler_camera(g, gid, OBRA), CAM)


def test_sem_deslocamento(f):
    gid = V.criar_vista_3d(f, "Vista 3D", CAM)
    _confere(f, gid, CAM.alvo, CAM, LADO)
    _igual(V.ler_camera(f, gid), CAM)
    V.atualizar_camera(f, gid, CAM2)
    _confere(f, gid, CAM2.alvo, CAM2, LADO2)


def test_ler_com_outro_deslocamento(f):
    """A cena de amanhã pode ter outro deslocamento: 350004,25 - 350010; 7399996,5 - 7399990; 801,75 - 0."""
    gid = _criar(f)
    _igual(V.ler_camera(f, gid, (350010.0, 7399990.0, 0.0)), dataclasses.replace(CAM, alvo=(-5.75, 6.5, 801.75)))
    _igual(V.ler_camera(f, gid), dataclasses.replace(CAM, alvo=MUNDO))


@pytest.mark.parametrize("cam", [
    EstadoCamera((1 / 3, -2 / 7, 0.123456789), 17.654321, 123.456789, -33.333333, 47.1234567),
    EstadoCamera((-812.3456789, 1033.0004, -6.0006), 0.1, 0.0, 89.0, 1.5),
    EstadoCamera((0.0, 0.0, 0.0), 10000.0, -45.0, -89.0, 120.0),
    EstadoCamera((0.0004, 0.0006, 0.0), 3.2, 359.9999, 0.0, 45.0)])
def test_ida_e_volta_ate_1_mm_e_um_milesimo_de_grau(f, cam, tmp_path):
    obra = (350123.4567, 7400987.6543, -12.3456)
    gid = _criar(f, cam, desl=obra)
    outro = _criar(f, nome="Outra", desl=obra)
    V.atualizar_camera(f, outro, cam, obra)
    g = _reabrir(f, tmp_path)
    for x in (gid, outro):
        _igual(V.ler_camera(g, x, obra), cam, 0.001, 0.001)


def test_proporcao_nao_se_grava(f):
    gid = _criar(f, dataclasses.replace(CAM, proporcao=2.5))
    _confere(f, gid, MUNDO, CAM, LADO)
    assert V.ler_camera(f, gid, OBRA).proporcao == EstadoCamera((0, 0, 0), 1, 0, 0).proporcao


def test_numpy_e_inteiros(f):
    """O painel guarda o deslocamento em numpy; a câmera pode vir com inteiros."""
    cam = EstadoCamera(alvo=tuple(np.array([1.0, 2.0, 3.0])), distancia=10, azimute=45, elevacao=30, fov=90)
    gid = _criar(f, cam, desl=np.array(OBRA))
    _confere(f, gid, (350001, 7400002, 803), cam, 20)
    lida = V.ler_camera(f, gid, np.array(OBRA))
    _igual(lida, cam)
    V.atualizar_camera(f, gid, lida, np.array(OBRA))
    _confere(f, gid, (350001, 7400002, 803), cam, 20)


def test_ler_nao_grava(f):
    gid = _criar(f)
    antes = R.foto(f)
    V.ler_camera(f, gid, OBRA)
    assert R.diferencas(antes, R.foto(f)) == []


# ---------- atualizar ----------
def test_atualizar(f, tmp_path):
    gid, outra, planta = _criar(f), _criar(f, nome="Outra"), _planta(f)
    V.mudar_escala(f, gid, "1:75")
    ps = f.by_id(V.UE.get_psets(f.by_guid(gid))["OBIM_View"]["id"])
    ps.HasProperties = [*ps.HasProperties, *(f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.create_entity(t, v))
                                             for n, t, v in (("TopHeight", "IfcReal", 2.3), ("Outra", "IfcLabel", "x")))]
    c, classes, soltos = _abrir(f), _classes(f), _soltos(f)
    fixos = {g: V.ler_vista(f, g) for g in (outra, planta)}
    v = V.ler_vista(f, gid)
    assert _ida_e_volta(c, lambda: _passo(c, V.atualizar_camera, gid, CAM2, OBRA)) is None
    assert _classes(f) == classes and _soltos(f) <= soltos, "sobrou ou faltou entidade"
    for g in (f, _reabrir(f, tmp_path)):
        _confere(g, gid, MUNDO2, CAM2, LADO2)
        _confere(g, outra, MUNDO, CAM, LADO)
        _igual(V.ler_camera(g, gid, OBRA), CAM2)
        w = V.ler_vista(g, gid)
        assert {n: w[n] for n in ("nome", "tipo", "escala", "location")} == {n: v[n] for n in ("nome", "tipo", "escala", "location")}
        assert {n: V.ler_vista(g, n) for n in fixos} == fixos
        ps = _props(g, gid, "OBIM_View")
        assert set(ps) == {*CAMPOS, "TopHeight", "Outra"}
        assert (ps["TopHeight"].NominalValue.wrappedValue, ps["Outra"].NominalValue.wrappedValue) == (2.3, "x")


def test_posicao_pendurada_em_outra_girada(f):
    """Pai em (10, 20, 1) girado 90 graus: (x, y, z) -> (10 - y, 20 + x, 1 + z). (4,25; -3,5; 1,75) -> (13,5; 24,25; 2,75)."""
    k = 1 / UU.calculate_unit_scale(f)
    eixo = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((10 * k, 20 * k, 1 * k)), f.createIfcDirection((0.0, 0.0, 1.0)),
                                       f.createIfcDirection((0.0, 1.0, 0.0)))
    gid = V.criar_vista_3d(f, "Vista 3D", CAM)
    f.by_guid(gid).ObjectPlacement.PlacementRelTo = f.createIfcLocalPlacement(None, eixo)
    _igual(V.ler_camera(f, gid), dataclasses.replace(CAM, alvo=(13.5, 24.25, 2.75)))
    V.atualizar_camera(f, gid, CAM2, (1.0, 2.0, 3.0))
    _confere(f, gid, (-0.2, 8.4, 6.1), CAM2, LADO2)
    _igual(V.ler_camera(f, gid, (1.0, 2.0, 3.0)), CAM2)
    assert tuple(eixo.Location.Coordinates) == _perto((10 * k, 20 * k, k)), "o pai não se mexe"


def test_vista_que_chegou_sem_volume(f):
    gid = _criar(f)
    a = f.by_guid(gid)
    forma, a.Representation = a.Representation, None
    V.UE.remove_deep2(f, forma)
    _igual(V.ler_camera(f, gid, OBRA), CAM)
    V.atualizar_camera(f, gid, CAM2, OBRA)
    _igual(V.ler_camera(f, gid, OBRA), CAM2)


# ---------- partilhado com outra vista (IFC de fora) ----------
def _so_uma_muda(f, a, b):
    """Atualiza `b` e depois `a`: cada uma só mexe em si."""
    for g in (a, b):
        _confere(f, g, MUNDO, CAM, LADO)
    c, soltos = _abrir(f), _soltos(f)
    _ida_e_volta(c, lambda: _passo(c, V.atualizar_camera, b, CAM2, OBRA))
    _confere(f, b, MUNDO2, CAM2, LADO2)
    _confere(f, a, MUNDO, CAM, LADO)
    assert _soltos(f) <= soltos, "ficou entidade solta"
    cam3 = dataclasses.replace(CAM2, distancia=20.0, azimute=10.0)
    _passo(c, V.atualizar_camera, a, cam3, OBRA)
    _confere(f, a, MUNDO2, cam3, 20.0)
    _confere(f, b, MUNDO2, CAM2, LADO2)
    guids = [e.GlobalId for e in f.by_type("IfcRoot")]
    assert len(guids) == len(set(guids))


@pytest.mark.parametrize("oque", ["representacao", "forma", "solido", "bloco", "posicao_bloco", "ponto_bloco", "posicao", "ponto", "lugar"])
def test_posicao_e_volume_partilhados(f, oque):
    a, b = _criar(f), _criar(f, nome="Outra")
    _partilhar(f, a, b, oque)
    _so_uma_muda(f, a, b)


VALORES = [("CameraDistance", "IfcReal", 12.5), ("CameraAzimuth", "IfcReal", 235.0), ("CameraElevation", "IfcReal", 30.0),
           ("CameraFov", "IfcReal", 90.0)]


@pytest.mark.parametrize("juntas", [True, False], ids=["uma-relacao", "duas-relacoes"])
def test_pset_partilhado(f, juntas):
    a, b = _criar(f), _criar(f, nome="Outra")
    for g in (a, b):
        _tirar_pset(f, g, "OBIM_View")
    _dar_pset(f, [a, b], "OBIM_View", VALORES, juntas)
    _so_uma_muda(f, a, b)


def test_propriedades_partilhadas(f):
    a, b = _criar(f), _criar(f, nome="Outra")
    pa, pb = (f.by_id(V.UE.get_psets(f.by_guid(g))["OBIM_View"]["id"]) for g in (a, b))
    velhas, pb.HasProperties = pb.HasProperties, pa.HasProperties
    for x in velhas:
        f.remove(x)
    _so_uma_muda(f, a, b)


def test_vista_pendurada_nesta_fica(f):
    """O corte pende da posição da vista 3D, que muda de alvo: ele não sai do lugar, e o arquivo segue válido."""
    gid, corte = V.criar_vista_3d(f, "Vista 3D", CAM), _corte(f)
    k, lugar = 1 / UU.calculate_unit_scale(f), f.by_guid(corte).ObjectPlacement
    lugar.PlacementRelTo = f.by_guid(gid).ObjectPlacement
    ponto = lugar.RelativePlacement.Location
    ponto.Coordinates = [x - y * k for x, y in zip(ponto.Coordinates, CAM.alvo)]

    def linha():
        q = V.ler_quadro(f, corte)
        return (*q.origem, *q.u, *q.w)
    assert linha() == _perto((2, 5, -0.5, 1, 0, 0, 0, -1, 0))
    c, erros, soltos = _abrir(f), _erros(f), _soltos(f)
    _ida_e_volta(c, lambda: _passo(c, V.atualizar_camera, gid, CAM2))
    _confere(f, gid, CAM2.alvo, CAM2, LADO2)
    assert linha() == _perto((2, 5, -0.5, 1, 0, 0, 0, -1, 0))
    assert _erros(f) - erros == Counter() and _soltos(f) <= soltos


# ---------- com o resto do programa ----------
def test_duplicar_e_apagar(f):
    c = _abrir(f)
    inicio = R.foto(f)
    gid = _passo(c, _criar)
    so_uma = R.foto(f)
    copia = _ida_e_volta(c, lambda: _duplicar(c, gid))
    assert (V.ler_vista(f, copia)["nome"], V.ler_vista(f, copia)["tipo"]) == ("Vista 3D (2)", "3D")
    _confere(f, copia, MUNDO, CAM, LADO)
    _passo(c, V.atualizar_camera, copia, CAM2, OBRA)
    _confere(f, copia, MUNDO2, CAM2, LADO2)
    _confere(f, gid, MUNDO, CAM, LADO)
    _apagar(c, copia)
    assert R.diferencas(so_uma, R.foto(f)) == []
    _ida_e_volta(c, lambda: _apagar(c, gid))
    assert R.diferencas(inicio, R.foto(f)) == [], "nada da vista fica no IFC"


def test_validador_sem_erro_novo(f):
    antes = _erros(f)
    c = _abrir(f)
    gid = _passo(c, _criar)
    assert _erros(f) - antes == Counter()
    _passo(c, V.atualizar_camera, gid, CAM2, OBRA)
    _passo(c, V.atualizar_camera, _duplicar(c, gid), CAM, OBRA)
    assert _erros(f) - antes == Counter()


def test_copia_2x3_sem_residuo(f, tmp_path):
    from openbim_app.exportar_ifc2x3 import exportar
    if f.schema not in ("IFC4", "IFC2X3"):
        pytest.skip("a cópia 2x3 só sai de projeto IFC4 ou IFC2X3")
    c = _abrir(f)
    exportar(c.s, tmp_path / "sem.ifc")
    _passo(c, _criar)
    exportar(c.s, tmp_path / "com.ifc")
    sem, com = (ifcopenshell.open(str(tmp_path / n)) for n in ("sem.ifc", "com.ifc"))
    assert com.schema == "IFC2X3" and _classes(com) == _classes(sem)
    texto = (tmp_path / "com.ifc").read_text()
    assert [x for x in ("OBIM_View", "EPset_Drawing", "Camera") if x in texto] == []


# ---------- recusas ----------
NAN, INF = float("nan"), float("inf")
RUINS = [{"alvo": (NAN, 0.0, 0.0)}, {"alvo": (0.0, 0.0, INF)}, {"alvo": (1.0, 2.0)}, {"alvo": None}, {"distancia": 0.0}, {"distancia": -1.0},
         {"distancia": NAN}, {"distancia": INF}, {"distancia": None}, {"azimute": NAN}, {"azimute": INF}, {"elevacao": 90.0},
         {"elevacao": -90.0}, {"elevacao": NAN}, {"fov": 0.0}, {"fov": 180.0}, {"fov": -45.0}, {"fov": NAN}]


@pytest.mark.parametrize("ruim", RUINS, ids=str)
def test_camera_invalida(f, ruim):
    gid, cam = _criar(f), dataclasses.replace(CAM, **ruim)
    c = _abrir(f)
    _recusa(c, ValueError, lambda: _passo(c, _criar, cam))
    _recusa(c, ValueError, lambda: _passo(c, V.atualizar_camera, gid, cam, OBRA))
    antes = R.foto(f)  # e sem transação: a função confere antes de mexer, não é o desfazer que limpa
    for fn in (lambda: _criar(f, cam), lambda: V.atualizar_camera(f, gid, cam, OBRA)):
        with pytest.raises(ValueError):
            fn()
        assert R.diferencas(antes, R.foto(f)) == []


@pytest.mark.parametrize("desl", [(0.0, 0.0), (NAN, 0.0, 0.0), (0.0, INF, 0.0), None, ("a", 0.0, 0.0)], ids=str)
def test_deslocamento_invalido(f, desl):
    gid = _criar(f)
    antes = R.foto(f)
    for fn in (lambda: _criar(f, desl=desl), lambda: V.atualizar_camera(f, gid, CAM2, desl), lambda: V.ler_camera(f, gid, desl)):
        with pytest.raises(ValueError):
            fn()
        assert R.diferencas(antes, R.foto(f)) == []


@pytest.mark.parametrize("nome", ["", "  ", None])
def test_nome_vazio(f, nome):
    c = _abrir(f)
    _recusa(c, ValueError, lambda: _passo(c, lambda g: _criar(g, nome=nome)))


def _nao_e_3d(c, gid, erro=ValueError):
    f = c.f
    _recusa(c, erro, lambda: V.ler_camera(f, gid, OBRA))
    _recusa(c, erro, lambda: _passo(c, V.atualizar_camera, gid, CAM2, OBRA))
    antes = R.foto(f)
    with pytest.raises(erro):
        V.atualizar_camera(f, gid, CAM2, OBRA)
    assert R.diferencas(antes, R.foto(f)) == []


def test_so_vista_3d(f):
    vistas = [_planta(f), _corte(f), _planta(f), _corte(f)]
    _dar_pset(f, vistas[2:], "OBIM_View", VALORES)
    c = _abrir(f)
    for gid in vistas:
        _nao_e_3d(c, gid)
        assert V.ler_vista(f, gid)["tipo"] in ("PLANTA", "CORTE")
    for gid in ("0" * 22, f.by_type("IfcBuildingStorey")[0].GlobalId):
        _nao_e_3d(c, gid, V.VistaInexistente)


@pytest.mark.parametrize("valores", [None, *(VALORES[:i] + VALORES[i + 1:] for i in range(4)),
                                     *(VALORES[:i] + [(n, *ruim)] + VALORES[i + 1:] for i, n, ruim in (
                                         (0, "CameraDistance", ("IfcReal", 0.0)), (0, "CameraDistance", ("IfcLabel", "longe")),
                                         (2, "CameraElevation", ("IfcReal", 90.0)), (3, "CameraFov", ("IfcReal", 180.0))))],
                         ids=["sem-pset", *(f"sem-{n}" for n in CAMPOS), "distancia-0", "distancia-texto", "elevacao-90", "fov-180"])
def test_model_view_de_fora_nao_e_vista_3d_nossa(f, valores):
    gid = _criar(f)
    assert V.ler_vista(f, gid)["tipo"] == "3D"
    _tirar_pset(f, gid, "OBIM_View")
    if valores:
        _dar_pset(f, [gid], "OBIM_View", valores)
    assert V.ler_vista(f, gid)["tipo"] is None
    _nao_e_3d(_abrir(f), gid)


def test_comandos_de_corte_e_planta_recusam_a_vista_3d(f):
    gid = _criar(f)
    antes = R.foto(f)
    for fn in (lambda: V.ler_quadro(f, gid), lambda: V.ler_faixa(f, gid), lambda: V.mover_corte(f, gid, (1, 1)),
               lambda: V.inverter_corte(f, gid), lambda: V.mudar_profundidade(f, gid, 3), lambda: V.mudar_faixa(f, gid, 1.5, None)):
        with pytest.raises(ValueError):
            fn()
    assert R.diferencas(antes, R.foto(f)) == []
