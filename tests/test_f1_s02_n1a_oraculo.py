# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N1a (T3), revisao A: o viewport Python vai para app/openbim_app/viewport/, a geometria do IfcOpenShell
fica em geometria/obim_geometria/ (ADR-004 3C, regra 9 da trava) e viewport/ guarda os atalhos (shims) e as sondas.

Contrato fixado (sem pulos: sem o pacote novo os testes FALHAM, RG-03):
- Fonte unica no app: app/openbim_app/viewport/{__init__,formato_malha}.py e viewport_qrhi/{APP_MODS}.py, com os
  shaders .qsb em app/openbim_app/viewport/viewport_qrhi/shaders. Nenhum .qsb sobra em viewport/.
- Nenhum .py de app/ contem o texto "ifcopenshell.geom" (nem em comentario). processo_malhas e malha_de_ifc moram em
  obim_geometria (nome do modulo comeca por "obim_geometria."); selecao.py do app nao tem malha_de_ifc.
- sonda_memoria.py e sonda_memoria_t24.py sao scripts de dev: ficam em viewport/viewport_qrhi/, fora de app/.
- Os __init__.py do pacote novo nao importam PySide6.
- Atalho = o MESMO modulo (viewport_qrhi.X is openbim_app.viewport.viewport_qrhi.X; idem formato_malha, "medir" solto e
  processo_malhas de obim_geometria); selecao reexporta os mesmos objetos + malha_de_ifc (coordenadas do mundo). O
  atalho poe app/ e geometria/ em sys.path so quando faltam; rodado como script, executa o modulo real como __main__.
- python -I no layout do pacote (app/openbim_app + app/obim_geometria, build_*.sh:90-92): importa sem mexer em sys.path,
  sem modulo solto, e o filho spawn (alvo em obim_geometria) carrega um IFC ate o ResumoCarga.
- pick_objeto no espaco local de TODOS os lotes (copia com deslocamento zero); CaixasObjetos continua no mundo.
- OBIM_SHADERS no CMake do obimcore aponta exatamente para a pasta nova, que tem os .qsb que o foreach le.
Mutantes conferidos numa copia com implementacao de referencia; todos mortos (teste que mata entre parenteses):
 m1 "from formato_malha" solto no carregador (sem_import_absoluto, isolado_pacote, filho_spawn)
 m1b try/except antigo com sys.path.insert (os mesmos tres)
 m2/m2b atalho copiando simbolos sem sys.modules (atalhos_so_com_viewport, mesmo_modulo_e_monkeypatch)
 m3 pick_objeto sem deslocamento=0; m3b zerar no proprio lote; m3c zerar em CaixasObjetos (pick_objeto_no_espaco_local)
 m4 CMake antigo + .qsb copiados (fonte_unica, cmake); m4b .qsb copiados de volta (fonte_unica)
 m5/m5b __init__.py com PySide6 (isolado_pacote, atalhos_so_com_viewport)
 m6 atalho tambem no viewport/viewport_qrhi/__init__.py (geometria_fora, atalhos, mesmo_modulo, formato_unico)
 m7 medir com sys.path.insert e "from viewport_qrhi." (sem_import_absoluto, isolado_pacote, atalhos)
 m8 atalho sem por app/ no caminho; m8b sem por geometria/ (atalhos_so_com_viewport)
 m11 "ifcopenshell.geom" de volta num comentario do carregador (sem_ifcopenshell_geom)
 m12 malha_de_ifc de volta em selecao.py do app (sem_ifcopenshell_geom, geometria_fora_do_app)
 m13 processo_malhas copiado tambem para o app (fonte_unica, sem_ifcopenshell_geom)
 m14 sondas movidas para o app (fonte_unica, sem_ifcopenshell_geom, sem_import_absoluto)
 m15 carregador spawnando um processo_malhas dentro do app, texto disfarcado (fonte_unica, filho_spawn)
 m16 pick_objeto zera so o lote 0 (todos_os_lotes); m17 malha_ifc sem use-world-coords (mundo);
 m18 atalho sem runpy, m19 runpy com alter_sys=False (atalho_rodado_como_script)
"""
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import pytest

from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
APP = RAIZ / "app"
GEOMETRIA = RAIZ / "geometria"
VIEWPORT = RAIZ / "viewport"
NOVO = APP / "openbim_app" / "viewport"
QRHI_NOVO = NOVO / "viewport_qrhi"
AMOSTRA = RAIZ / "tests" / "amostras" / "casa-simples.ifc"  # 4 IfcWall, 12 triangulos cada
REAL = "openbim_app.viewport.viewport_qrhi."
APP_MODS = ("adaptador", "camera", "carregador", "cubo_rhi", "foto_arquivo", "medir", "selecao", "viewport")
ALIAS = tuple(n for n in APP_MODS if n != "selecao")  # atalhos por sys.modules (selecao reexporta; ver contrato)
SONDAS = ("sonda_memoria", "sonda_memoria_t24")
SEM_QT = ("camera", "carregador", "foto_arquivo", "medir", "selecao")


def _py_isolado(codigo, cwd, timeout=300):
    """Roda `python -I -c codigo` (sem PYTHONPATH, sem pasta atual no caminho) e devolve o JSON da ultima linha."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(QT_QPA_PLATFORM="offscreen", LC_ALL="C")
    p = subprocess.run([sys.executable, "-I", "-c", codigo], cwd=str(cwd), env=env, capture_output=True, text=True,
                       timeout=timeout)
    assert p.returncode == 0, f"subprocesso -I falhou (codigo {p.returncode}):\n{p.stdout}\n{p.stderr}"
    return json.loads(p.stdout.strip().splitlines()[-1])


def _pacote(tmp_path):
    """Pasta app/ como o empacotador monta: openbim_app e obim_geometria lado a lado (sem viewport/ do repositorio)."""
    destino = tmp_path / "pacote" / "app"
    sem_cache = shutil.ignore_patterns("__pycache__")
    shutil.copytree(APP / "openbim_app", destino / "openbim_app", ignore=sem_cache)
    shutil.copytree(GEOMETRIA / "obim_geometria", destino / "obim_geometria", ignore=sem_cache)
    return destino


# ---------- caso 5 e fonte unica: arquivos no lugar novo ----------
def test_fonte_unica_no_pacote_do_app():
    # MATA: m4, m4b, m13, m14, m15; codigo copiado no atalho em vez de alias.
    assert (NOVO / "__init__.py").is_file() and (NOVO / "formato_malha.py").is_file(), "falta app/openbim_app/viewport/"
    assert (QRHI_NOVO / "__init__.py").is_file(), "falta app/openbim_app/viewport/viewport_qrhi/"
    for n in APP_MODS + ("__main__",):
        assert (QRHI_NOVO / f"{n}.py").is_file(), f"falta {n}.py no pacote novo"
    for n in ("processo_malhas",) + SONDAS:
        assert not (QRHI_NOVO / f"{n}.py").exists(), f"{n}.py nao entra em app/ (geometria ou sonda de dev)"
    for n in SONDAS:
        assert "def " in (VIEWPORT / "viewport_qrhi" / f"{n}.py").read_text(encoding="utf-8"), f"{n}.py fica em viewport/"
    assert {p.name for p in (QRHI_NOVO / "shaders").glob("*.qsb")} >= {"malha.vert.qsb", "malha.frag.qsb",
                                                                      "cubo.vert.qsb", "cubo.frag.qsb"}
    assert sorted(VIEWPORT.rglob("*.qsb")) == [], "os .qsb devem sair de viewport/ (fonte unica)"
    atalhos = [VIEWPORT / "formato_malha.py"] + [VIEWPORT / "viewport_qrhi" / f"{n}.py" for n in ALIAS + ("processo_malhas", "__main__")]
    for a in atalhos:
        t = a.read_text(encoding="utf-8")
        assert "sys.modules[__name__]" in t, f"{a.name}: atalho deve trocar sys.modules[__name__] pelo modulo real"
        assert not re.search(r"^\s*(class|def) ", t, re.M) and "np.dtype(" not in t, f"{a.name}: atalho com codigo copiado"
    t = (VIEWPORT / "viewport_qrhi" / "selecao.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(class|def) ", t, re.M), "selecao.py de viewport/ so reexporta"


def test_cmake_aponta_para_os_shaders_novos():
    # MATA: m4 (CMake com o caminho antigo, mesmo se os .qsb fossem copiados).
    bruto = (RAIZ / "native" / "obimcore" / "CMakeLists.txt").read_text(encoding="utf-8")
    texto = "\n".join(linha.split("#", 1)[0] for linha in bruto.splitlines())
    m = re.search(r'set\(OBIM_SHADERS\s+"([^"]+)"', texto)
    assert m, "CMakeLists.txt: set(OBIM_SHADERS ...) sumiu"
    pasta = Path(m.group(1).replace("${CMAKE_CURRENT_SOURCE_DIR}", str(RAIZ / "native" / "obimcore"))).resolve()
    assert pasta == (QRHI_NOVO / "shaders").resolve(), f"OBIM_SHADERS aponta para {pasta}"
    nomes = re.search(r"foreach\(sh ([^)]+)\)", texto).group(1).split()
    assert nomes == ["malha_vert", "malha_frag", "destaque_vert", "destaque_frag", "transp_frag", "corte_vert", "corte_frag", "corte_transp_frag", "corte_dest_vert", "linha_vert", "linha_frag"]  # N9c: destaque nativo; S05-N3b: transparencia; S06-N1a: corte
    for sh in nomes:
        assert (pasta / (".".join(sh.rsplit("_", 1)) + ".qsb")).stat().st_size > 0


def test_cubo_rhi_le_os_shaders_da_pasta_nova():
    cubo_rhi = importlib.import_module(REAL + "cubo_rhi")
    assert Path(cubo_rhi.SHADERS).resolve() == (QRHI_NOVO / "shaders").resolve()
    assert (Path(cubo_rhi.SHADERS) / "cubo.vert.qsb").is_file()


# ---------- ADR-004 3C: geometria do IfcOpenShell fora do app ----------
def test_sem_ifcopenshell_geom_em_app():
    # Espelha a regra 9 (test_s04_p1_trava_oraculo.py:343-346), que tambem tem de passar. MATA: m11, m12, m13.
    assert QRHI_NOVO.is_dir(), "falta o pacote novo"
    achados = [f"{p.relative_to(APP)}:{i}" for p in APP.rglob("*.py")
               for i, x in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
               if "ifcopenshell.geom" in x or "from ifcopenshell import geom" in x]
    assert achados == [], f"texto ifcopenshell.geom em app/: {achados}"


@pytest.fixture(autouse=True)
def _limpar_atalhos_sys_modules():
    antes = set(sys.modules)
    yield
    for k in list(sys.modules):
        if k not in antes and (k in ("formato_malha", "medir", "viewport_qrhi") or k.startswith("viewport_qrhi.")):
            sys.modules.pop(k, None)


def test_geometria_fora_do_app(monkeypatch):
    # MATA: m12 (malha_de_ifc de volta no app); processo_malhas que nao e o de obim_geometria.
    selecao = importlib.import_module(REAL + "selecao")
    assert not hasattr(selecao, "malha_de_ifc"), "selecao.py do app nao pode ter malha_de_ifc"
    monkeypatch.syspath_prepend(str(VIEWPORT))
    pm = importlib.import_module("viewport_qrhi.processo_malhas")
    assert pm is importlib.import_module("obim_geometria.processo_malhas") and callable(pm.entrada) and callable(pm.pico_memoria_mb)
    sel = importlib.import_module("viewport_qrhi.selecao")
    assert sel.malha_de_ifc.__module__.startswith("obim_geometria.")
    for nome in ("CaixasObjetos", "Malha", "pick", "pick_caixas", "pick_caixas_raio", "pick_raio", "raio_da_tela"):
        assert getattr(sel, nome) is getattr(selecao, nome), f"selecao.{nome} do atalho nao e o objeto do app"


# ---------- imports internos: relativos, sem mexer em sys.path ----------
_ABSOLUTO = re.compile(r"^\s*(from|import)\s+(formato_malha|viewport_qrhi)\b", re.M)


def test_codigo_do_pacote_sem_import_absoluto_nem_sys_path():
    # MATA: m1, m1b, m7 (depois da mudanca parent.parent = app/openbim_app/viewport: o mesmo arquivo carregaria de novo).
    arquivos = sorted(NOVO.glob("*.py")) + sorted(QRHI_NOVO.glob("*.py"))
    assert len(arquivos) >= 2 + len(APP_MODS), "pacote novo incompleto"
    for a in arquivos:
        t = a.read_text(encoding="utf-8")
        assert not _ABSOLUTO.search(t), f"{a.name}: import absoluto de formato_malha/viewport_qrhi (use relativo)"
        assert "sys.path.insert" not in t and "sys.path.append" not in t, f"{a.name}: mexe em sys.path"


# ---------- caso 3: __init__ sem PySide6; caso 1 parte A: python -I no layout do pacote ----------
def test_isolado_pacote_importa_sem_qt_e_sem_duplicata(tmp_path):
    # MATA: m1, m1b, m5, m5b, m7 (ModuleNotFoundError sob -I, sys.path mudado ou modulo solto duplicado).
    app = _pacote(tmp_path)
    codigo = f"""
import importlib, json, sys
sys.path.insert(0, {str(app)!r})
antes = list(sys.path)
import openbim_app.viewport, openbim_app.viewport.viewport_qrhi
fm = importlib.import_module("openbim_app.viewport.formato_malha")
mods = {{n: importlib.import_module({REAL!r} + n) for n in {SEM_QT!r}}}
car = mods["carregador"]
print(json.dumps({{
    "qt": "PySide6" in sys.modules,
    "path_igual": sys.path == antes,
    "soltos": sorted(k for k in sys.modules if k.split(".")[0] in
                     ("formato_malha", "viewport_qrhi", "medir", "carregador", "processo_malhas", "selecao")),
    "ident": car.DTYPE_VERTICE is fm.DTYPE_VERTICE and car.DTYPE_OBJETO is fm.DTYPE_OBJETO and car.LoteMalha is fm.LoteMalha,
    "do_pacote": all(m.__file__.startswith({str(app)!r}) for m in mods.values()),
}}))
"""
    r = _py_isolado(codigo, tmp_path)
    assert r["qt"] is False, "importar o pacote (sem cubo_rhi/adaptador) nao pode carregar PySide6"
    assert r["path_igual"], "importar o pacote mexeu em sys.path"
    assert r["soltos"] == [], f"modulos soltos duplicados: {r['soltos']}"
    assert r["ident"] and r["do_pacote"]


_SHIMS_ISOLADOS = (
    [("formato_malha", "openbim_app.viewport.formato_malha", VIEWPORT, True)]
    + [("medir", REAL + "medir", VIEWPORT / "viewport_qrhi", True)]
    + [("viewport_qrhi." + n, REAL + n, VIEWPORT, n in SEM_QT) for n in ALIAS + ("__main__",)]
    + [("viewport_qrhi.processo_malhas", "obim_geometria.processo_malhas", VIEWPORT, True)]
    + [("viewport_qrhi.selecao", REAL + "selecao", VIEWPORT, True)]
)


@pytest.mark.parametrize("atalho,real,pasta,sem_qt", _SHIMS_ISOLADOS, ids=[s[0] for s in _SHIMS_ISOLADOS])
def test_isolado_atalhos_so_com_viewport_poem_app_no_caminho(tmp_path, atalho, real, pasta, sem_qt):
    # MATA: m2, m2b, m5, m5b, m6, m7, m8, m8b; cada shim e o PRIMEIRO import no subprocesso -I.
    if atalho == "viewport_qrhi.selecao":
        comp = ("mod.malha_de_ifc.__module__.startswith('obim_geometria.') "
                f"and mod.CaixasObjetos is importlib.import_module({real!r}).CaixasObjetos")
    else:
        comp = f"mod is importlib.import_module({real!r})"
    codigo = f"""
import importlib, json, sys
sys.path.insert(0, {str(pasta)!r})
mod = importlib.import_module({atalho!r})
caminho = [str(p) for p in sys.path]
print(json.dumps({{"qt": "PySide6" in sys.modules, "igual": {comp},
                  "vezes": [caminho.count({str(APP)!r}), caminho.count({str(GEOMETRIA)!r})]}}))
"""
    r = _py_isolado(codigo, tmp_path)
    assert r["igual"], f"{atalho}: nao aponta para {real}"
    if sem_qt:
        assert r["qt"] is False, f"{atalho} carregou PySide6"
    assert r["vezes"] == [1, 1], f"{atalho} deve por app/ e geometria/ em sys.path uma vez cada"


# ---------- caso 1 parte B: python -I no layout do pacote + spawn ate o ResumoCarga ----------
def test_isolado_cubo_rhi_e_filho_spawn_ate_resumo(tmp_path):
    # MATA: m1, m1b, m15 e qualquer import do filho fora do pacote (o filho roda com -I e so herda o sys.path do pai).
    assert AMOSTRA.is_file()
    app = _pacote(tmp_path)
    codigo = f"""
import json, sys, time
sys.path.insert(0, {str(app)!r})
antes = list(sys.path)
from openbim_app.viewport import formato_malha as fm
from openbim_app.viewport.viewport_qrhi import carregador, cubo_rhi
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga
alvos = []
real = carregador.CarregadorMalhas._executar
def espiao(self, est, alvo, *a, **k):
    alvos.append(alvo.__module__ + "." + alvo.__name__)
    return real(self, est, alvo, *a, **k)
carregador.CarregadorMalhas._executar = espiao
car = CarregadorMalhas({str(AMOSTRA)!r}, threads=1)
car.iniciar()
lotes, r, fim = [], None, time.perf_counter() + 240.0
while time.perf_counter() < fim:
    x = car.obter(timeout=0.05)
    if isinstance(x, ResumoCarga):
        r = x
        break
    if x is not None:
        lotes.append(x)
if r is None:
    car.cancelar()
car.aguardar(timeout=30.0)
print(json.dumps({{
    "isolado": sys.flags.isolated, "path_igual": sys.path == antes,
    "estado": None if r is None else r.estado, "erro": None if r is None else r.erro,
    "com_malha": None if r is None else r.produtos_com_malha, "tri": None if r is None else r.triangulos,
    "filhos": None if r is None else r.filhos, "pico": None if r is None else r.pico_filho_mb,
    "tipo_lote": all(type(l) is fm.LoteMalha for l in lotes) and len(lotes) > 0,
    "dtype": all(l.vertices.dtype == fm.DTYPE_VERTICE and l.objetos.dtype == fm.DTYPE_OBJETO for l in lotes),
    "alvos": alvos, "bytes": cubo_rhi.BYTES_VERTICE_MALHA,
    "soltos": sorted(k for k in sys.modules if k.split(".")[0] in ("formato_malha", "viewport_qrhi", "processo_malhas")),
}}))
"""
    r = _py_isolado(codigo, tmp_path)
    assert r["isolado"] == 1 and r["path_igual"]
    assert r["estado"] == "concluido" and r["erro"] is None, r
    assert r["com_malha"] == 4 and r["tri"] == 48, r
    assert r["filhos"] >= 1 and r["pico"] > 0, "a carga deve passar por um filho spawn de verdade"
    assert r["tipo_lote"] and r["dtype"]
    assert r["alvos"] and all(a.startswith("obim_geometria.") for a in r["alvos"]), f"alvo do filho fora de obim_geometria: {r['alvos']}"
    assert r["bytes"] == 28 and r["soltos"] == []


# ---------- caso 2: identidade dos modulos e monkeypatch pelo atalho ----------
def _modulos_por_atalho(monkeypatch):
    monkeypatch.syspath_prepend(str(VIEWPORT))  # como os testes antigos (test_formato_malha.py:10)
    pares = [(importlib.import_module("formato_malha"), importlib.import_module("openbim_app.viewport.formato_malha"))]
    for n in ALIAS:
        pares.append((importlib.import_module("viewport_qrhi." + n), importlib.import_module(REAL + n)))
    pares.append((importlib.import_module("viewport_qrhi.processo_malhas"),
                  importlib.import_module("obim_geometria.processo_malhas")))
    return pares


def test_atalho_e_o_mesmo_modulo_e_monkeypatch_reflete(monkeypatch):
    # MATA: m2, m2b, m6 (os simbolos seriam os mesmos, o modulo nao; o monkeypatch de
    # test_s04_t29b_reinicio_oraculo.py:133 e test_s04_t29e_pos_emitir_oraculo.py:48 deixaria de valer).
    marca = object()
    for atalho, real in _modulos_por_atalho(monkeypatch):
        assert atalho is real, f"{atalho.__name__}: o atalho deve ser o proprio modulo {real.__name__}"
        monkeypatch.setattr(atalho, "_marca_oraculo_n1a", marca, raising=False)
        assert getattr(real, "_marca_oraculo_n1a") is marca
    car = importlib.import_module(REAL + "carregador")
    monkeypatch.setattr(importlib.import_module("viewport_qrhi.carregador"), "FATIA_S", 0.123)
    assert car.FATIA_S == 0.123


def test_medir_solto_e_o_mesmo_modulo(monkeypatch):
    # test_localidade_prototipos.py:28 e test_medir_*.py importam "medir" com viewport/viewport_qrhi no caminho.
    monkeypatch.syspath_prepend(str(VIEWPORT / "viewport_qrhi"))
    assert importlib.import_module("medir") is importlib.import_module(REAL + "medir")


def test_formato_unico_entre_os_modulos_carregados(monkeypatch):
    # MATA: m6 (DTYPE_VERTICE/LoteMalha duplicados: modulo carregado duas vezes com nomes diferentes).
    fm = _modulos_por_atalho(monkeypatch)[0][1]
    nossos = [m for k, m in list(sys.modules.items()) if m is not None and
              (k.split(".")[0] in ("formato_malha", "viewport_qrhi", "medir") or k.startswith("openbim_app.viewport")
               or k.startswith("obim_geometria.processo"))]
    for nome in ("DTYPE_VERTICE", "DTYPE_OBJETO", "LoteMalha"):
        vistos = {id(getattr(m, nome)) for m in nossos if hasattr(m, nome)}
        assert vistos == {id(getattr(fm, nome))}, f"{nome} existe em mais de um objeto"


# ---------- caso 4: pick por caixas no espaco local (IFC georreferenciado) ----------
def _lote_geo(fm, desl, id_step=42, guid=b"Z" * 22, centro=(0.0, 0.0, 0.0), semi=1.0):
    ob = np.zeros(1, fm.DTYPE_OBJETO)
    c = np.asarray(centro, np.float64)
    ob[0]["id_step"], ob[0]["guid"] = id_step, guid
    ob[0]["caixa_min"], ob[0]["caixa_max"] = c - semi, c + semi  # espaco local do lote
    return fm.LoteMalha(0, np.zeros(0, fm.DTYPE_VERTICE), np.zeros(0, np.uint32), ob, np.asarray(desl, np.float64), 1, 1)


def test_pick_objeto_no_espaco_local_com_deslocamento_utm():
    # MATA: m3 (a caixa iria para 500 km dali e o clique erraria), m3b (lote do carregador mudado), m3c.
    from PySide6.QtWidgets import QApplication
    fm = importlib.import_module("openbim_app.viewport.formato_malha")
    cubo_rhi = importlib.import_module(REAL + "cubo_rhi")
    selecao = importlib.import_module(REAL + "selecao")
    _app = QApplication.instance() or QApplication([])
    desl = (500000.0, 7500000.0, 800.0)
    lote = _lote_geo(fm, desl)
    w = cubo_rhi.CuboViewport(girar=False)
    try:
        w.limpar()
        w.adicionar_lote(lote)
        w.resize(400, 300)
        w.enquadrar()  # camera no espaco local: alvo no centro da caixa local
        assert np.allclose(w.camera.alvo, (0.0, 0.0, 0.0))
        assert w.pick_objeto(200, 150) == (42, "Z" * 22)
        assert w.pick(200, 150) == 42
        assert w.pick(2, 2) is None and w.pick_objeto(2, 2) is None
        assert w.pick_objeto(200, 150) == (42, "Z" * 22)  # de novo, com o cache de caixas
    finally:
        w.deleteLater()
    assert np.array_equal(lote.deslocamento, np.asarray(desl, np.float64)), "pick_objeto mudou o lote"
    c = selecao.CaixasObjetos([lote])  # CaixasObjetos continua no mundo (selecao.py:168-169 sem mudanca)
    assert np.allclose(c.caixa_min[0], np.asarray(desl) - 1.0) and np.allclose(c.caixa_max[0], np.asarray(desl) + 1.0)


def _px_tela(cam, ponto, larg, alt):
    h = cam.matriz_projecao() @ cam.matriz_vista() @ np.append(np.asarray(ponto, np.float64), 1.0)
    ndc = h[:2] / h[3]
    return float((ndc[0] + 1.0) * 0.5 * larg), float((1.0 - ndc[1]) * 0.5 * alt)


def test_pick_objeto_zera_o_deslocamento_de_todos_os_lotes():
    # MATA: m16 (so o lote 0 ou so o ultimo zerado) e falha ao invalidar _caixas_sel em adicionar_lote()/limpar().
    from PySide6.QtWidgets import QApplication
    fm, cubo_rhi, _app = importlib.import_module("openbim_app.viewport.formato_malha"), importlib.import_module(
        REAL + "cubo_rhi"), QApplication.instance() or QApplication([])
    w = cubo_rhi.CuboViewport(girar=False)
    try:
        w.resize(400, 300)
        w.camera.proporcao = 400.0 / 300.0
        w.camera.alvo, w.camera.distancia = np.zeros(3), 10.0
        direita, _, _ = w.camera.eixos()
        c0, c1 = -2.0 * direita, 2.0 * direita
        pt0, pt1 = _px_tela(w.camera, c0, 400, 300), _px_tela(w.camera, c1, 400, 300)
        l0 = _lote_geo(fm, (500000.0, 7500000.0, 800.0), id_step=41, guid=b"A" * 22, centro=c0, semi=0.5)
        l1 = _lote_geo(fm, (600000.0, 7400000.0, 900.0), id_step=42, guid=b"B" * 22, centro=c1, semi=0.5)
        w.limpar()
        w.adicionar_lote(l0)
        assert w.pick_objeto(*pt0) == (41, "A" * 22)
        assert w.pick_objeto(*pt1) is None
        w.adicionar_lote(l1)
        assert w.pick_objeto(*pt0) == (41, "A" * 22)
        assert w.pick_objeto(*pt1) == (42, "B" * 22)
        w.limpar()
        assert w.pick_objeto(*pt0) is None and w.pick_objeto(*pt1) is None
    finally:
        w.deleteLater()


def test_malha_de_ifc_em_coordenadas_do_mundo(monkeypatch):
    # MATA: m17 (malha_ifc sem use-world-coords). Casa de 6 x 4 m, paredes de 0,15 m e 2,8 m de altura (casa-simples.ifc).
    monkeypatch.syspath_prepend(str(VIEWPORT))
    m = importlib.import_module("viewport_qrhi.selecao").malha_de_ifc(AMOSTRA)
    k = m.ids.index("0GBGGdY41A1eOq891RNJpG")  # Parede 2, posta em x = 6 m e girada 90 graus
    assert np.allclose(m.caixa_min[k], (5.85, 0.0, 0.0), atol=1e-4) and np.allclose(m.caixa_max[k], (6.0, 4.0, 2.8), atol=1e-4)
    assert m.n_triangulos == 48 and np.allclose(m.caixa_max.max(0) - m.caixa_min.min(0), (6, 4, 2.8), atol=1e-4)


def test_atalho_rodado_como_script(tmp_path):
    # MATA: m18 (atalho sem runpy: nao roda nada) e m19 (runpy com alter_sys=False: __main__ continua sendo o atalho).
    rodar = ("import contextlib, io, json, runpy, sys\nsys.path.insert(0, {d!r}); sys.argv = [{a!r}, '--help']; b, c = io.StringIO(), None\n"
             "try:\n    with contextlib.redirect_stdout(b):\n        runpy.run_path({a!r}, run_name='__main__')\n"
             "except SystemExit as e:\n    c = e.code\nprint(json.dumps([c, b.getvalue()]))\n")
    medir = str(VIEWPORT / "viewport_qrhi" / "medir.py")
    c, saida = _py_isolado(rodar.format(d=str(tmp_path), a=medir), tmp_path)
    assert c in (0, None) and "usage" in saida.lower(), saida  # medir.py --help pelo atalho
    (tmp_path / "alvo_n1a.py").write_text("import json, sys\nprint(json.dumps([sys.modules['__main__'].__dict__ is globals(),"
                                          " __name__, sys.argv[0].endswith('alvo_n1a.py')]))\n")
    (atalho := tmp_path / "atalho.py").write_text(Path(medir).read_text(encoding="utf-8").replace(REAL + "medir", "alvo_n1a"))
    _, saida = _py_isolado(rodar.format(d=str(tmp_path), a=str(atalho)), tmp_path)
    assert json.loads(saida) == [True, "__main__", True], saida
