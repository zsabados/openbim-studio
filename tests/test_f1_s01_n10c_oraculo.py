# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-N10c: motor nativo padrao no app, reserva explicita, cache e telemetria.

Contrato prescrito (Hydrogen implementa lendo este arquivo):
1. `geometria/obim_geometria/visib_nativo.py`:
   - `info(com_motivo=False)`: padrao retorna EXATAMENTE `{"ligado","disponivel","versao","flags_fp"}` (N1);
     `com_motivo=True` acrescenta `"motivo"` (`None` se disponivel; `str` nao vazia se indisponivel: erro import/OS,
     sem `versao()`, versao != `VERSAO_ESPERADA`, ou fallback nao vazio se `carregar()` for substituido). Chama `carregar()`.
   - `carregar()` e `exigir()` NUNCA caem para Python quando `OBIM_VISIB_NATIVO="1"`.
2. `app/openbim_app/main.py`:
   - `preparar_motor_visib() -> dict[str, object]`: retorna todas as chaves de `visib_nativo.info(com_motivo=True)`
     (`{"ligado","disponivel","versao","flags_fp","motivo"}`) mais `"motor"` (`"nativo"`/`"python"`) e `"reserva"` (`bool`).
     Chama `os.environ.setdefault("OBIM_VISIB_NATIVO", "1")` (NAO no nivel de modulo; preserva `"0"` e lixo) e importa
     `visib_nativo` via `import_module("obim_geometria.processo").__package__` + `import_module(".visib_nativo", ...)` (ADR-004).
     Se `ImportError` ao importar `obim_geometria`/`visib_nativo` (`PYTHONPATH=app` em `test_registro`/`test_localidade`),
     NUNCA propaga excecao em `main()`: trata como `disponivel=False, versao=None, flags_fp=None, motivo=str(exc)`
     (ramo da reserva se `OBIM_VISIB_NATIVO=="1"`, ou ramo desligado se `!="1"`).
     * Desligado (`valor_env != "1"`): `registro.log.info("motor de linhas: python (OBIM_VISIB_NATIVO=%s)", valor_env)`.
       Nao altera env nem chama `registro._avisar`. Retorna `motor="python", reserva=False, motivo=None`.
     * Ligado e disponivel: `registro.log.info("motor de linhas: nativo, versao %s, flags %s", ...)`. Mantem `"1"`,
       nao chama `registro._avisar`. Retorna `motor="nativo", reserva=False, motivo=None`.
     * Ligado e indisponivel/versao errada/`ImportError` (P1): poe `os.environ["OBIM_VISIB_NATIVO"] = "0"` 1 vez;
       `registro.log.warning("AVISO motor nativo indisponivel: %s; usando o motor Python (mais lento)", motivo)`
       (aceito `indisponivel`/`indisponível`); chama `registro._avisar(titulo, texto)` 1 vez via atributo citando desenho
       igual, mais devagar e reinstalar. Retorna `motor="python", reserva=True, motivo`.
   - `main(argv=None)`: chama `preparar_motor_visib()` apos `freeze_support()`/`registro.iniciar(...)` e ANTES de
     `MainWindow()`. Em `--selftest`, imprime `motor de linhas: ...` ANTES da ultima linha `"OK"`.
   - `tests/test_main_window.py` (`test_selftest_mode`): guarda `OBIM_VISIB_NATIVO` via `monkeypatch` (`setenv`+`delenv`).
3. `app/openbim_app/desenho/cache.py` (so stdlib, sem `obim_geometria` nem Qt):
   - `VERSAO_VISIB_NATIVO = "1"` e `motor_visib_chave() -> str`: `"nativo-" + VERSAO_VISIB_NATIVO` se env `=="1"`, senao `"python"`.
   - `CacheDesenho.chave(...)`: inclui `"visib_motor": motor_visib_chave()` nos DOIS ramos (arquivo e elementos); ignora `threads` e `OBIM_VISIB_THREADS`.
4. Telemetria no lado do filho e guarda de cache:
   - `geometria/obim_geometria/desenho.py` (`processar`): NAO acrescenta `visib_motor`/`visib_threads` (mantem chaves exatas do oraculo t24b).
   - Lado do filho: `geometria/obim_geometria/processo.py` (`entrada`, `op=="desenho"` e itens `ok=True` de `"desenho_lote"`)
     e `geometria/obim_geometria/persistente.py` (`servir`, `op=="desenho"`): em toda resposta `ok=True`, acrescentam antes
     de enviar ao pai `visib_motor` (`"nativo"` se `visib_nativo.visib_nativo_ligado()` NO FILHO, senao `"python"`) e
     `visib_threads` (`int` nao `bool`, `>= 1`, resolvido NO FILHO: `nucleos.limitar_threads(pedido["threads"])` se
     `pedido.get("threads") is not None`, senao `visibilidade._resolver_trabalhadores_auto(0, 0)`).
   - `app/openbim_app/desenho/planta.py` e `corte.py`: registram `registro.log.info(...)` local com `"visib_motor"` e
     `"visib_threads"` (e o motor). Antes de `cache.guardar(...)` (inclusive ramo `divergente` de `planta.py`), conferem
     `r.get("visib_motor")` contra o motor da chave (`"nativo"` se comeca com `"nativo"`, senao `"python"`): so NAO gravam
     se `"visib_motor"` vier (`is not None`) E diferir da chave, registrando `registro.log.warning(...)` com `"nao grava"`/
     `"não grava"` e `"visib_motor"`; se faltar (`None`/ausente), gravam normalmente (compat t25b/t24d/t27b).
5. P2: falha do nativo no meio do desenho propaga erro sem repetir em Python (`obter_chamadas_py()` zerado; pai nao muda env nem tenta 2x).
6. Mutantes mortos: M3, M4a/M4b, M5, M6, M9, G1/G2 (corte e ramo divergente da planta), ImportError em `main()`.
"""
from __future__ import annotations

import ast, importlib, logging, os, re, shutil, subprocess, sys
from pathlib import Path
from types import SimpleNamespace
import numpy as np, pytest

from obim_geometria import desenho as geo_desenho, local as geo_local, nucleos as geo_nucleos, visib_base, visib_mapa, visib_nativo, visibilidade
from openbim_app import main as app_main, registro
from openbim_app.desenho import auxiliar, cache as cache_mod, corte, filho as filho_mod, planta
import s06_t07e_aux as T

RAIZ = Path(__file__).resolve().parent.parent
BUILD_SH, CACHE_PY = RAIZ / "native" / "obim_visib" / "build.sh", RAIZ / "app" / "openbim_app" / "desenho" / "cache.py"
_CHAVES_EST = {"ligado", "disponivel", "versao", "flags_fp", "motivo", "motor", "reserva"}
_RE_AVISO_LOG = re.compile(r"AVISO motor nativo indispon[ií]vel:\s*.+;\s*usando o motor Python \(mais lento\)")
_RE_GUARDA_LOG = re.compile(r"n[aã]o grava", re.IGNORECASE)

@pytest.fixture(autouse=True)
def _env_visib_registrado(monkeypatch):
    # main()/preparar_motor_visib() mexem em os.environ fora do monkeypatch; setenv+delenv registram o valor original.
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "")
    monkeypatch.delenv("OBIM_VISIB_NATIVO")

@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])

@pytest.fixture(scope="module")
def obimvisib_mod(tmp_path_factory):
    bash = shutil.which("bash")
    if os.environ.get("OBIM_VISIB_BUILD") != "1" or not os.environ.get("CONDA_PREFIX") or shutil.which("cmake") is None or bash is None:
        pytest.skip("requer OBIM_VISIB_BUILD=1, CONDA_PREFIX, cmake e bash no PATH")
    assert BUILD_SH.is_file(), f"ausente: {BUILD_SH}"
    out = tmp_path_factory.mktemp("obimvisib_n10c")
    res = subprocess.run([bash, str(BUILD_SH), str(out)], capture_output=True, text=True, timeout=300)
    assert res.returncode == 0, f"build.sh falhou ({res.returncode}):\n{res.stdout}\n{res.stderr}"
    antes = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "obimvisib" or k.startswith("obimvisib.")}
    sys.path.insert(0, str(out)); importlib.invalidate_caches()
    try:
        yield importlib.import_module("obimvisib"), out
    finally:
        if str(out) in sys.path:
            sys.path.remove(str(out))
        for k in [k for k in sys.modules if k == "obimvisib" or k.startswith("obimvisib.")]:
            sys.modules.pop(k, None)
        sys.modules.update(antes)

def _mod_falso(versao: str = "1", flags: str = "-ffp-contract=off", **extras):
    return SimpleNamespace(versao=lambda: versao, flags_fp=lambda: flags, **extras)

def _resp_falsa(motor_resp: str | None) -> dict:
    r = {"ok": True, "svg": "<svg><path d='M0,0 L1,1'/></svg>", "n_paths": 1, "enviados": [], "caixas": [],
         "em_cache": [], "pesados": [], "falhas_geometria": [], "tempos": {"geo_s": 0.0, "write_s": 0.0, "finalize_s": 0.0}}
    if motor_resp is not None:
        r["visib_motor"], r["visib_threads"] = motor_resp, 2
    return r

def _modelo_n10c(tmp_path: Path):
    """IFC pequeno em coordenadas diadicas (1/8 m): parede P + blocos B1/B2 sobrepostos abaixo do corte."""
    f, d = T.modelo()
    pav0 = f.by_type("IfcBuildingStorey")[0]
    b1 = T.caixa(f, "IfcBuildingElementProxy", "B1", 0.0, 3.0, 0.0, 2.0, 2.0, 0.5)
    b2 = T.caixa(f, "IfcBuildingElementProxy", "B2", 0.5, 3.5, 0.5, 1.0, 1.0, 0.375)
    T._rel(f, "IfcRelContainedInSpatialStructure", RelatingStructure=pav0, RelatedElements=[b1, b2])
    ann_c = f.by_guid(d["vc"])
    eixo = ann_c.ObjectPlacement.RelativePlacement
    eixo.Axis = f.create_entity("IfcDirection", DirectionRatios=(0.0, -1.0, 0.0))
    eixo.RefDirection = f.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0, 0.0))
    ann_c.Representation.Representations[0].Items[0].TreeRootExpression.Position.Location.Coordinates = (0.0, 0.0, -4.0)
    arq = tmp_path / "modelo_n10c.ifc"; f.write(str(arq))
    elems = [[e.id(), e.GlobalId] for e in (d["P"], b1, b2)]
    ped_planta = {"protocolo": 1, "op": "desenho", "arquivo": str(arq), "elementos": elems, "moveis_como_caixa": False,
                  "cache_tipo": True, "motor_visivel": True, "vista": {"tipo": "PLANTA", "guid": d["vp"], "altura_corte_m": 1.2,
                  "origem_pav": [0.0, 0.0, 0.0], "escala": 1.0, "pavimento": pav0.GlobalId}}
    ped_corte = {"protocolo": 1, "op": "desenho", "arquivo": str(arq), "elementos": elems,
                 "vista": {"tipo": "CORTE", "guid": d["vc"], "escala": 1.0,
                           "matriz": [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, -1.0], [0.0, -1.0, 0.0, -0.5], [0.0, 0.0, 0.0, 1.0]],
                           "bloco": {"XLength": 10.0, "YLength": 4.0, "ZLength": 4.0, "Location": [0.0, 0.0, -4.0]}}}
    return f, arq, d, ped_planta, ped_corte

def _malha_minima():
    p = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.2, 0.2, 1.0], [0.8, 0.2, 1.0], [0.2, 0.8, 1.0]], dtype=np.float64)
    return p, np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64)

def test_caso1_main_setdefault_preserva_env_e_selftest(monkeypatch, caplog, capsys, qapp):
    # Mata M3: usar os.environ[...]="1" no lugar de setdefault falha em "0" e "lixo".
    avisos = []
    monkeypatch.setattr(registro, "_avisar", lambda t, m: avisos.append((t, m)))
    monkeypatch.setitem(sys.modules, "obimvisib", _mod_falso())
    with caplog.at_level(logging.INFO, logger="openbim"):
        monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
        est = app_main.preparar_motor_visib()
        assert os.environ.get("OBIM_VISIB_NATIVO") == "1" and set(est.keys()) == _CHAVES_EST
        assert est["motor"] == "nativo" and est["disponivel"] is True and est["reserva"] is False and est["motivo"] is None
        assert any("motor de linhas: nativo" in r.message for r in caplog.records) and avisos == []
        for val in ("0", "lixo"):
            caplog.clear(); monkeypatch.setenv("OBIM_VISIB_NATIVO", val)
            est_off = app_main.preparar_motor_visib()
            assert os.environ.get("OBIM_VISIB_NATIVO") == val and set(est_off.keys()) == _CHAVES_EST and not visib_nativo.visib_nativo_ligado()
            assert est_off["motor"] == "python" and est_off["reserva"] is False and est_off["motivo"] is None and avisos == []
            assert any("motor de linhas: python" in r.message and f"OBIM_VISIB_NATIVO={val}" in r.message for r in caplog.records)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0")
    assert app_main.main(["openbim", "--selftest"]) == 0 and os.environ.get("OBIM_VISIB_NATIVO") == "0"
    linhas = [ln.strip() for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert linhas[-1] == "OK" and any("motor de linhas:" in ln for ln in linhas[:-1])

def test_caso2_reserva_explicita_ausente_e_versao_errada(monkeypatch, caplog, qapp):
    # Mata M5: reserva silenciosa (sem log WARNING forte ou sem registro._avisar) falha aqui.
    avisos = []
    monkeypatch.setattr(registro, "_avisar", lambda t, m: avisos.append((t, m)))
    with monkeypatch.context() as mp:
        mp.setattr(visib_nativo, "carregar", lambda: None)
        monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
        with caplog.at_level(logging.INFO, logger="openbim"):
            est = app_main.preparar_motor_visib()
    assert os.environ.get("OBIM_VISIB_NATIVO") == "0" and set(est.keys()) == _CHAVES_EST
    assert est["motor"] == "python" and est["disponivel"] is False and est["reserva"] is True and isinstance(est["motivo"], str) and est["motivo"].strip()
    warns = [r.message for r in caplog.records if r.levelno >= logging.WARNING]
    assert any(_RE_AVISO_LOG.search(m) for m in warns), f"aviso ausente no log: {warns!r}"
    assert len(avisos) == 1 and all(p in avisos[0][1].lower() for p in ("igual", "devagar", "reinstale"))

    # Versao errada e ausencia real no sys.modules: info() preserva 4 chaves (N1); com_motivo=True traz motivo.
    avisos.clear(); caplog.clear()
    monkeypatch.setitem(sys.modules, "obimvisib", None); monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    inf_aus = visib_nativo.info(com_motivo=True)
    assert inf_aus["disponivel"] is False and isinstance(inf_aus["motivo"], str) and inf_aus["motivo"].strip()
    monkeypatch.setitem(sys.modules, "obimvisib", _mod_falso(versao="99"))
    assert set(visib_nativo.info().keys()) == {"ligado", "disponivel", "versao", "flags_fp"}
    inf_v = visib_nativo.info(com_motivo=True)
    assert inf_v["disponivel"] is False and isinstance(inf_v["motivo"], str) and "99" in inf_v["motivo"]
    with caplog.at_level(logging.INFO, logger="openbim"):
        est_v = app_main.preparar_motor_visib()
    assert os.environ.get("OBIM_VISIB_NATIVO") == "0" and set(est_v.keys()) == _CHAVES_EST and est_v["reserva"] is True and "99" in est_v["motivo"]
    warns_v = [r.message for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(avisos) == 1 and any(_RE_AVISO_LOG.search(m) and "99" in m for m in warns_v), f"log fraco: {warns_v!r}"

    # Ordem em main(): reserva ocorre ANTES de MainWindow() (e de qualquer filho).
    env_na_janela, orig_init = [], app_main.MainWindow.__init__
    avisos.clear(); monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    monkeypatch.setattr(app_main.MainWindow, "__init__", lambda self, *a, **kw: (env_na_janela.append(os.environ.get("OBIM_VISIB_NATIVO")), orig_init(self, *a, **kw))[1])
    assert app_main.main(["openbim", "--selftest"]) == 0 and env_na_janela == ["0"] and len(avisos) == 1

def test_caso2b_import_error_obim_geometria_vira_reserva(monkeypatch, caplog, tmp_path, qapp):
    # ImportError de obim_geometria/visib_nativo vira reserva explicita (nunca quebra test_registro / test_localidade).
    avisos = []
    monkeypatch.setattr(registro, "_avisar", lambda t, m: avisos.append((t, m)))
    for mod_nome in ("obim_geometria", "obim_geometria.processo", "obim_geometria.visib_nativo"):
        monkeypatch.setitem(sys.modules, mod_nome, None)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    with caplog.at_level(logging.INFO, logger="openbim"):
        est = app_main.preparar_motor_visib()
    assert os.environ.get("OBIM_VISIB_NATIVO") == "0" and set(est.keys()) == _CHAVES_EST
    assert est["ligado"] is True and est["disponivel"] is False and est["motor"] == "python" and est["reserva"] is True
    assert isinstance(est["motivo"], str) and est["motivo"].strip()
    warns = [r.message for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(avisos) == 1 and any(_RE_AVISO_LOG.search(m) for m in warns), f"log sem aviso padrao: {warns!r}"
    avisos.clear(); monkeypatch.setenv("OBIM_VISIB_NATIVO", "0")
    est_off = app_main.preparar_motor_visib()
    assert os.environ.get("OBIM_VISIB_NATIVO") == "0" and est_off["motor"] == "python" and est_off["reserva"] is False and avisos == []

    pasta_log = tmp_path / "log_sem_geo"
    env = {k: v for k, v in os.environ.items() if k != "OBIM_VISIB_NATIVO"}
    env.update(PYTHONPATH=str(RAIZ / "app"), QT_QPA_PLATFORM="offscreen", OPENBIM_SEM_DIALOGO="1", OPENBIM_LOG_DIR=str(pasta_log))
    res = subprocess.run([sys.executable, "-m", "openbim_app", "--selftest"], env=env, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"main --selftest sem geometria falhou:\n{res.stdout}\n{res.stderr}"
    linhas = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    assert linhas[-1] == "OK" and any("motor de linhas:" in ln for ln in linhas[:-1])
    assert _RE_AVISO_LOG.search((pasta_log / registro.NOME_LOG).read_text(encoding="utf-8"))

def test_sem_vazamento_env_no_import_e_no_test_main_window(tmp_path):
    # 1) Importar openbim_app.main NAO pode setar OBIM_VISIB_NATIVO no nivel de modulo.
    env = {k: v for k, v in os.environ.items() if k != "OBIM_VISIB_NATIVO"}
    env["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "app"), str(RAIZ / "geometria"), str(RAIZ / "tests")])
    cod = "import os, openbim_app.main; from obim_geometria import visib_nativo; assert 'OBIM_VISIB_NATIVO' not in os.environ and not visib_nativo.visib_nativo_ligado()"
    res_imp = subprocess.run([sys.executable, "-c", cod], env=env, capture_output=True, text=True, timeout=30)
    assert res_imp.returncode == 0, f"import vazou env:\n{res_imp.stdout}\n{res_imp.stderr}"

    # 2) test_main_window.py com obimvisib disponivel NAO pode vazar =1 ao proximo teste na sessao pytest.
    stub_dir = tmp_path / "stub_pkg"; stub_dir.mkdir()
    (stub_dir / "obimvisib.py").write_text("def versao(): return '1'\ndef flags_fp(): return '-ffp-contract=off'\n", encoding="utf-8")
    check_test = tmp_path / "test_confere_nao_vazou.py"
    check_test.write_text("import os\ndef test_env_limpo():\n    assert os.environ.get('OBIM_VISIB_NATIVO') is None\n", encoding="utf-8")
    env2 = {**env, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": os.pathsep.join([str(stub_dir), env["PYTHONPATH"]])}
    res_py = subprocess.run([sys.executable, "-m", "pytest", "-q", str(RAIZ / "tests" / "test_main_window.py"), str(check_test)], env=env2, capture_output=True, text=True, timeout=60)
    assert res_py.returncode == 0, f"test_main_window vazou OBIM_VISIB_NATIVO:\n{res_py.stdout}\n{res_py.stderr}"

def test_caso3_nunca_silencioso_e_p2_falha_no_meio_do_desenho(monkeypatch, tmp_path):
    # Mata M6: carregar() caindo para Python quando OBIM_VISIB_NATIVO=1 falha aqui.
    monkeypatch.setitem(sys.modules, "obimvisib", None); monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    visib_nativo.zerar_chamadas_py()
    assert visib_nativo.carregar() is None
    with pytest.raises(ImportError):
        visib_nativo.exigir("unir_intervalos")
    p, t = _malha_minima()
    z1, f1, p3, t3 = np.zeros(1, np.int64), np.zeros(1, np.float64), np.zeros((1, 3), np.float64), np.zeros((1, 3), np.int64)
    m22 = (p3, p3, p3, z1, z1, t3, p3, f1, f1, p3, p3, p3, f1, f1, f1, f1, f1, f1, f1, f1, f1, f1)
    etapas = [
        lambda: visib_base._expandir_celulas(z1, z1, z1, z1, 1),
        lambda: visib_base._subseg_cels(p3, p3, np.ones(1, np.int64), 0.0, 0.0, 1.0, 2, 2),
        lambda: visib_base._dedup_triangulos(t), lambda: visib_base._arestas_candidatas(p, t), lambda: visib_base._preparar_triangulos(p, t),
        lambda: visib_mapa._unir_intervalos(z1, f1, np.ones(1, np.float64)),
        lambda: visib_mapa._filtrar_e_recortar(z1, z1, *m22, 1, 1e-4, 0.0, []),
        lambda: visib_mapa._subgrade_celulas_densas(z1, z1, z1, z1, z1, 0, 0, 1, 0.0, 0.0, 1.0, *m22, 1, 1e-4, 0.0, []),
        lambda: visib_mapa._filtrar_arestas_mapa_z(p3, p3, np.full((2, 2), -np.inf), 0.0, 0.0, 1.0, 1e-4, []),
        lambda: visib_mapa._pares_celulas_e_recortar(z1, z1, z1, z1, z1, np.full(4, -np.inf), False, 0.0, 0.0, 1.0, 2, 2, *m22, 1, 1e-4, 0.0, True, []),
        lambda: visibilidade.linhas_visiveis_multi([(p, t)]),
    ]
    for fn in etapas:
        with pytest.raises(ImportError):
            fn()
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())

    # P2: falha do nativo no meio do desenho NAO repete em Python (motor propaga erro; pai nao troca env nem tenta 2x).
    _explodir = lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("boom-nativo-n10c"))
    monkeypatch.setitem(sys.modules, "obimvisib", _mod_falso(dedup_triangulos=_explodir, preparar_triangulos=_explodir))
    visib_nativo.zerar_chamadas_py()
    with pytest.raises(RuntimeError, match="boom-nativo-n10c"):
        visibilidade.linhas_visiveis_multi([(p, t)])
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    f, _arq, d, _ped_p, _ped_c = _modelo_n10c(tmp_path)
    tentativas = []
    def _exec_falha(ped: dict) -> dict:
        tentativas.append(os.environ.get("OBIM_VISIB_NATIVO"))
        return {"ok": False, "erro": {"tipo": "RuntimeError", "mensagem": "boom-nativo-n10c", "rastro": ""}}
    with pytest.raises(auxiliar.FalhaNoAuxiliar, match="boom-nativo-n10c"):
        planta.gerar_planta(f, d["vp"], executor=_exec_falha)
    assert tentativas == ["1"] and os.environ.get("OBIM_VISIB_NATIVO") == "1"

def test_caso4_chave_cache_nos_dois_ramos(monkeypatch, tmp_path):
    # Mata M4a (chave sem visib_motor no ramo arquivo) e M4b (chave sem visib_motor no ramo elementos).
    for val in (None, "0", "lixo"):
        monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False) if val is None else monkeypatch.setenv("OBIM_VISIB_NATIVO", val)
        assert cache_mod.motor_visib_chave() == "python"
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    assert cache_mod.motor_visib_chave() == f"nativo-{visib_nativo.VERSAO_ESPERADA}"
    f, arq, _d, ped_planta, _ped_corte = _modelo_n10c(tmp_path)
    cd = cache_mod.CacheDesenho(tmp_path / "cache")
    for kw_ramo in ({"arquivo": arq}, {}):
        monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
        ch_none = cd.chave(f, {**ped_planta, "threads": 1}, **kw_ramo)
        monkeypatch.setenv("OBIM_VISIB_NATIVO", "0")
        ch_0 = cd.chave(f, {**ped_planta, "threads": 1}, **kw_ramo)
        monkeypatch.setenv("OBIM_VISIB_NATIVO", "lixo")
        assert ch_none == ch_0 == cd.chave(f, {**ped_planta, "threads": 4}, **kw_ramo)
        monkeypatch.setenv("OBIM_VISIB_NATIVO", "1"); monkeypatch.setenv("OBIM_VISIB_THREADS", "1")
        ch_nat_1 = cd.chave(f, {**ped_planta, "threads": 1}, **kw_ramo)
        monkeypatch.setenv("OBIM_VISIB_THREADS", "4")
        assert ch_nat_1 == cd.chave(f, {**ped_planta, "threads": 4}, **kw_ramo) and ch_nat_1 != ch_0
    arvore = ast.parse(CACHE_PY.read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        mods = [a.name for a in no.names] if isinstance(no, ast.Import) else ([no.module or ""] if isinstance(no, ast.ImportFrom) else [])
        assert all(not m.startswith(("obim_geometria", "PySide6")) for m in mods), f"import proibido em cache.py: {mods}"

def test_caso5_telemetria_do_filho_e_guarda_cache(monkeypatch, caplog, tmp_path):
    # Telemetria vem do filho (processo.entrada e persistente.servir), NAO de desenho.processar (t24b) nem do pai (M9).
    f, arq, d, ped_planta, ped_corte = _modelo_n10c(tmp_path)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0"); monkeypatch.setenv("OBIM_VISIB_THREADS", "3")
    r_dir = geo_desenho.processar(ped_planta)
    assert r_dir["ok"] is True and "visib_motor" not in r_dir and "visib_threads" not in r_dir

    # Filho efemero (processo.entrada): planta sem "threads" (OBIM_VISIB_THREADS=3) e corte com threads=2.
    with auxiliar.preparar(f, ped_planta, caminho_ifc=arq) as prep_p:
        prep_p.pedido.pop("threads", None); rp = auxiliar.executar(prep_p)
    assert rp["ok"] is True and rp["visib_motor"] == "python" and type(rp["visib_threads"]) is int and rp["visib_threads"] == 3
    with auxiliar.preparar(f, {**ped_corte, "threads": 2}, caminho_ifc=arq) as prep_c:
        rc = auxiliar.executar(prep_c)
    assert rc["ok"] is True and rc["visib_motor"] == "python" and type(rc["visib_threads"]) is int and rc["visib_threads"] == geo_nucleos.limitar_threads(2)

    # Filho persistente (persistente.servir) nasce com "0" e OBIM_VISIB_THREADS=3; pai depois muda para "1" (mata M9).
    filho, resps_filho = filho_mod.FilhoPersistente(arq), []
    orig_exec = filho.executar
    try:
        filho.aquecer()
        r_pers_c = filho.executar(ped_corte)
        assert r_pers_c["ok"] is True and r_pers_c["visib_motor"] == "python" and type(r_pers_c["visib_threads"]) is int and r_pers_c["visib_threads"] == 3
        monkeypatch.setattr(filho, "executar", lambda ped, **kw: (r := orig_exec(ped, **kw), resps_filho.append(r) if ped.get("op") == "desenho" else None)[0])
        monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
        with caplog.at_level(logging.INFO, logger="openbim"):
            planta.gerar_planta(f, d["vp"], caminho_ifc=arq, filho=filho, cache=cache_mod.CacheDesenho(tmp_path / "cache_div"))
        assert resps_filho and resps_filho[-1]["visib_motor"] == "python" and resps_filho[-1]["visib_threads"] == auxiliar.threads_padrao()
        assert list((tmp_path / "cache_div").glob("*.json")) == []
        assert any(r.levelno >= logging.WARNING and _RE_GUARDA_LOG.search(r.message) and "visib_motor" in r.message for r in caplog.records)
    finally:
        filho.fechar()

    _exec_motor = lambda m: (lambda ped: geo_local.executar(ped) if ped.get("op") != "desenho" else _resp_falsa(m))
    # Guarda do cache (planta + corte): diverge -> nao grava + warning; bate -> grava + info; ausente -> grava (compat t25b/t24d/t27b).
    for env_val, motor_resp, grava in (("0", "nativo", False), ("1", "python", False), ("0", "python", True), ("1", None, True)):
        monkeypatch.setenv("OBIM_VISIB_NATIVO", env_val)
        for fn, gid, pasta in ((planta.gerar_planta, d["vp"], tmp_path / f"cp_{env_val}_{motor_resp}"), (corte.gerar_corte, d["vc"], tmp_path / f"cc_{env_val}_{motor_resp}")):
            caplog.clear()
            with caplog.at_level(logging.INFO, logger="openbim"):
                fn(f, gid, cache=cache_mod.CacheDesenho(pasta), executor=_exec_motor(motor_resp))
            arqs, warns = list(pasta.glob("*.json")), [r.message for r in caplog.records if r.levelno >= logging.WARNING]
            if grava:
                assert len(arqs) == 1 and not any(_RE_GUARDA_LOG.search(m) for m in warns)
                if motor_resp is not None:
                    assert any("visib_motor" in r.message and "visib_threads" in r.message and motor_resp in r.message for r in caplog.records)
            else:
                assert arqs == [] and any(_RE_GUARDA_LOG.search(m) and "visib_motor" in m for m in warns), f"log fraco: {warns!r}"

    # Guarda do cache no ramo divergente da planta (mata G2): 1a chamada levanta Divergente, 2a devolve motor divergente.
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    p_div, chamadas_div = tmp_path / "cp_divergente", []
    def _exec_div(ped: dict) -> dict:
        if ped.get("op") != "desenho":
            return geo_local.executar(ped)
        chamadas_div.append("assinatura" in ped)
        return {"ok": False, "erro": {"tipo": "Divergente", "mensagem": "arquivo mudou", "rastro": ""}} if len(chamadas_div) == 1 else _resp_falsa("python")
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="openbim"):
        res_div = planta.gerar_planta(f, d["vp"], caminho_ifc=arq, cache=cache_mod.CacheDesenho(p_div), executor=_exec_div)
    assert res_div.divergente is True and chamadas_div == [True, False] and list(p_div.glob("*.json")) == []
    assert any(r.levelno >= logging.WARNING and _RE_GUARDA_LOG.search(r.message) and "visib_motor" in r.message for r in caplog.records)

def test_caso6_modulo_compilado_planta_svg_igual_e_zero_py(obimvisib_mod, monkeypatch, caplog, tmp_path):
    _mod, out_dir = obimvisib_mod
    avisos = []
    monkeypatch.setattr(registro, "_avisar", lambda t, m: avisos.append((t, m)))
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    with caplog.at_level(logging.INFO, logger="openbim"):
        est = app_main.preparar_motor_visib()
    assert os.environ.get("OBIM_VISIB_NATIVO") == "1" and set(est.keys()) == _CHAVES_EST
    assert est["motor"] == "nativo" and est["reserva"] is False and visib_nativo.info(com_motivo=True)["motivo"] is None and avisos == []

    f, arq, _d, ped_planta, _ped_corte = _modelo_n10c(tmp_path)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0"); visib_nativo.zerar_chamadas_py()
    resp_py, chamadas_py = geo_desenho.processar(ped_planta), visib_nativo.obter_chamadas_py()
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1"); visib_nativo.zerar_chamadas_py()
    resp_nat, chamadas_nat = geo_desenho.processar(ped_planta), visib_nativo.obter_chamadas_py()
    assert resp_py["ok"] is True and resp_nat["ok"] is True and all(k not in resp_py and k not in resp_nat for k in ("visib_motor", "visib_threads"))
    assert resp_py.get("motor_pecas") and resp_nat.get("motor_pecas") == resp_py.get("motor_pecas")
    assert sum(chamadas_py.values()) > 0 and all(v == 0 for v in chamadas_nat.values())
    assert resp_nat["svg"] == resp_py["svg"] and resp_nat["n_paths"] == resp_py["n_paths"] > 0

    pp = os.pathsep.join(p for p in (str(out_dir), str(RAIZ / "app"), str(RAIZ / "geometria"), os.environ.get("PYTHONPATH", "")) if p)
    monkeypatch.setenv("PYTHONPATH", pp); monkeypatch.setenv("OBIM_VISIB_THREADS", "3")
    with auxiliar.preparar(f, ped_planta, caminho_ifc=arq) as prep:
        prep.pedido.pop("threads", None)
        monkeypatch.setenv("OBIM_VISIB_NATIVO", "0"); rf_py = auxiliar.executar(prep)
        monkeypatch.setenv("OBIM_VISIB_NATIVO", "1"); rf_nat = auxiliar.executar(prep)
    assert rf_py["visib_motor"] == "python" and rf_nat["visib_motor"] == "nativo"
    assert type(rf_py["visib_threads"]) is int and rf_py["visib_threads"] == 3 and rf_nat["visib_threads"] == 3 and rf_nat["svg"] == rf_py["svg"] == resp_py["svg"]

    filho_nat = filho_mod.FilhoPersistente(arq)
    try:
        rf_pers = filho_nat.executar(ped_planta)
    finally:
        filho_nat.fechar()
    assert rf_pers["ok"] is True and rf_pers["visib_motor"] == "nativo" and rf_pers["visib_threads"] == 3 and rf_pers["svg"] == resp_py["svg"]
