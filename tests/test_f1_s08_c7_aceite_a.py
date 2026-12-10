# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aceite F1-S08-C7 parte A: corpus publico (diferenca zero, audit hook e desempenho <= 10 s).

Roda obrigatoriamente sobre `tests/amostras/` (falha se 0 modelos; sem skip silencioso) e,
quando a pasta indicada por `OBIM_CORPUS` existir, tambem sobre os modelos validos dela,
imprimindo relatorio explicito com tempos com e sem `.obim`.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from openbim_app import obim_zip
from openbim_app.main_window import MainWindow

RAIZ = Path(__file__).resolve().parent.parent
PASTA_AMOSTRAS = RAIZ / "tests" / "amostras"
LIMITE_PRIMEIRO_DESENHO_S = 10.0

_AUDIT_REGISTRADO = False
_CAMINHOS_PROIBIDOS: set[str] = set()
_VIOLACOES_AUDIT: list[tuple[str, tuple]] = []


def _norm(p: os.PathLike | str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(p))))


def _audit_hook(evento: str, args: tuple) -> None:
    if not _CAMINHOS_PROIBIDOS:
        return
    if evento == "open":
        caminho, modo, flags = args
        if isinstance(caminho, (str, bytes)):
            c = caminho.decode("utf-8", "surrogateescape") if isinstance(caminho, bytes) else caminho
            mascara = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
            escrita = (isinstance(modo, str) and any(ch in modo for ch in "wax+")) or (
                isinstance(flags, int) and bool(flags & mascara)
            )
            if escrita and _norm(c) in _CAMINHOS_PROIBIDOS:
                _VIOLACOES_AUDIT.append((evento, (c, modo, flags)))
    elif evento in ("os.replace", "os.rename", "os.remove"):
        for item in args[:2]:
            if isinstance(item, (str, bytes)):
                c = item.decode("utf-8", "surrogateescape") if isinstance(item, bytes) else item
                if _norm(c) in _CAMINHOS_PROIBIDOS:
                    _VIOLACOES_AUDIT.append((evento, args))
                    break


@contextmanager
def _proibir_escrita_em(*caminhos: Path):
    global _AUDIT_REGISTRADO
    if not _AUDIT_REGISTRADO:
        sys.addaudithook(_audit_hook)
        _AUDIT_REGISTRADO = True
    _VIOLACOES_AUDIT.clear()
    _CAMINHOS_PROIBIDOS.update(_norm(c) for c in caminhos)
    try:
        yield _VIOLACOES_AUDIT
    finally:
        _CAMINHOS_PROIBIDOS.clear()


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _sha256(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _aguardar(condicao, timeout: float = 15.0) -> bool:
    app = _app()
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        app.processEvents()
        if condicao():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(condicao())


def _descobrir_modelos_amostras(pasta: Path) -> list[Path]:
    assert pasta.is_dir(), f"Pasta obrigatoria de amostras nao encontrada: {pasta}"
    modelos = sorted(p for p in pasta.rglob("*.ifc") if p.is_file())
    assert len(modelos) > 0, f"Zero modelos .ifc em {pasta} (proibido pular silenciosamente)"
    return modelos


def _eh_ifc_valido_para_corpus(caminho: Path) -> bool:
    nome = caminho.name.casefold()
    if nome.startswith("erro-"):
        return False
    try:
        arq = ifcopenshell.open(str(caminho))
        projs = arq.by_type("IfcProject")
        return len(projs) == 1 and bool(getattr(projs[0], "GlobalId", "").strip())
    except Exception:
        return False


def _descobrir_modelos_corpus_env() -> tuple[Path | None, list[Path]]:
    valor = os.environ.get("OBIM_CORPUS", "").strip()
    if not valor:
        return None, []
    pasta = Path(valor)
    if not pasta.exists():
        return None, []
    assert pasta.is_dir(), f"OBIM_CORPUS aponta para caminho que nao e pasta: {pasta}"
    candidatos = sorted(p for p in pasta.rglob("*.ifc") if p.is_file())
    validos = [p for p in candidatos if _eh_ifc_valido_para_corpus(p)]
    assert len(validos) > 0, f"OBIM_CORPUS existe ({pasta}), mas tem 0 modelos IFC validos"
    return pasta, validos


def _fechar_janela_limpa(w: MainWindow) -> None:
    w.close()
    _app().processEvents()
    for caixa in list(QApplication.topLevelWidgets()):
        if isinstance(caixa, QMessageBox) and caixa.isVisible():
            caixa.done(0)
            caixa.close()
    _app().processEvents()


def _abrir_e_medir_primeiro_desenho(
    ifc_path: Path,
    tamanho: tuple[int, int],
    pasta_rec: Path,
    pasta_cfg: Path,
    monkeypatch,
) -> tuple[MainWindow, float, object]:
    _app()
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(pasta_rec))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(pasta_cfg))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    w = MainWindow()
    w.preferencias.modo_mouse = "A"
    w.resize(*tamanho)
    cargas: list[object] = []
    erros: list[str] = []
    w.viewport_3d.carga_terminou.connect(lambda r: cargas.append(r))
    w.viewport_3d.carga_erro.connect(lambda e: erros.append(e))

    t0 = time.perf_counter()
    w.abrir_projeto_ui(str(ifc_path))
    ok = _aguardar(
        lambda: getattr(w, "projeto", None) is not None
        and Path(w.projeto.caminho).resolve() == ifc_path.resolve()
        and (bool(cargas) or bool(erros)),
        timeout=max(20.0, LIMITE_PRIMEIRO_DESENHO_S + 5.0),
    )
    dt = time.perf_counter() - t0
    if not ok or erros:
        _fechar_janela_limpa(w)
        pytest.fail(f"Falha ao abrir/desenhar {ifc_path.name}: ok={ok} erros={erros}")
    return w, dt, cargas[-1]


def _verificar_modelo_corpus(origem: Path, workdir: Path, monkeypatch) -> dict[str, object]:
    pasta_proj = workdir / "proj"
    pasta_proj.mkdir(parents=True, exist_ok=True)
    ifc_copia = pasta_proj / origem.name
    shutil.copy2(origem, ifc_copia)
    obim_path = ifc_copia.with_suffix(".obim")

    bytes_orig = ifc_copia.read_bytes()
    sha_orig = _sha256(bytes_orig)
    mtime_orig = os.stat(ifc_copia).st_mtime_ns

    pasta_rec = workdir / "rec"
    pasta_cfg = workdir / "cfg"

    with _proibir_escrita_em(ifc_copia) as violacoes:
        # 1) Abrir sem .obim, alterar estado do projeto e salvar
        w1, t_sem_obim, resumo1 = _abrir_e_medir_primeiro_desenho(
            ifc_copia, (1000, 700), pasta_rec, pasta_cfg, monkeypatch
        )
        try:
            assert resumo1.estado == "concluido", f"{origem.name}: carga sem .obim falhou: {resumo1}"
            assert t_sem_obim <= LIMITE_PRIMEIRO_DESENHO_S, (
                f"{origem.name}: primeiro desenho sem .obim levou {t_sem_obim:.3f}s (> {LIMITE_PRIMEIRO_DESENHO_S}s)"
            )
            w1.painel_modelo.sessao_pastas.criar("AceiteC7")
            assert w1.salvar_projeto() is True, f"{origem.name}: salvar_projeto() retornou False"
            assert obim_path.exists(), f"{origem.name}: Casa.obim nao foi criado ao salvar"
        finally:
            _fechar_janela_limpa(w1)

        # Confere Casa.ifc intocado + zero aberturas para escrita via audit hook
        assert violacoes == [], f"{origem.name}: IFC aberto para escrita na sessao 1: {violacoes}"
        assert ifc_copia.read_bytes() == bytes_orig
        assert _sha256(ifc_copia.read_bytes()) == sha_orig
        assert os.stat(ifc_copia).st_mtime_ns == mtime_orig

        obim_bytes_1 = obim_path.read_bytes()
        obim_mtime_1 = os.stat(obim_path).st_mtime_ns
        canonico_1 = obim_zip.ler(obim_path).lateral.canonico()

        # 2) Reabrir com janela de OUTRO tamanho e salvar sem mexer
        w2, t_com_obim, resumo2 = _abrir_e_medir_primeiro_desenho(
            ifc_copia, (1320, 820), pasta_rec, pasta_cfg, monkeypatch
        )
        try:
            assert resumo2.estado == "concluido", f"{origem.name}: carga com .obim falhou: {resumo2}"
            assert t_com_obim <= LIMITE_PRIMEIRO_DESENHO_S, (
                f"{origem.name}: primeiro desenho com .obim levou {t_com_obim:.3f}s (> {LIMITE_PRIMEIRO_DESENHO_S}s)"
            )
            w2.salvar_projeto()
            canonico_mem = w2.projeto.lateral.canonico()
        finally:
            _fechar_janela_limpa(w2)

        assert violacoes == [], f"{origem.name}: IFC aberto para escrita na sessao 2: {violacoes}"

    assert ifc_copia.read_bytes() == bytes_orig
    assert _sha256(ifc_copia.read_bytes()) == sha_orig
    assert os.stat(ifc_copia).st_mtime_ns == mtime_orig
    assert obim_path.read_bytes() == obim_bytes_1, f"{origem.name}: .obim foi reescrito sem alteracao"
    assert os.stat(obim_path).st_mtime_ns == obim_mtime_1, f"{origem.name}: mtime_ns do .obim mudou sem alteracao"
    assert obim_zip.ler(obim_path).lateral.canonico() == canonico_1
    assert canonico_mem == canonico_1

    return {
        "modelo": origem.name,
        "sem_obim_s": t_sem_obim,
        "com_obim_s": t_com_obim,
    }


def test_01_corpus_amostras_e_obim_corpus_diferenca_zero_e_tempos(tmp_path, monkeypatch):
    # Spec secao 8 item 1: obrigatorio rodar tests/amostras/ (falha se 0) e OBIM_CORPUS se existir.
    amostras = _descobrir_modelos_amostras(PASTA_AMOSTRAS)
    pasta_corpus, extras = _descobrir_modelos_corpus_env()
    alvos: list[tuple[str, Path]] = [("amostras", p) for p in amostras] + [
        ("OBIM_CORPUS", p) for p in extras
    ]

    relatorio: list[dict[str, object]] = []
    for idx, (origem_tag, modelo) in enumerate(alvos):
        res = _verificar_modelo_corpus(modelo, tmp_path / f"m{idx}_{modelo.stem}", monkeypatch)
        res["origem"] = origem_tag
        relatorio.append(res)

    print(
        f"\n[ACEITE-CORPUS] total={len(relatorio)} pulados=0 "
        f"(amostras={len(amostras)}, OBIM_CORPUS={len(extras)} em {pasta_corpus or 'nao configurado'})"
    )
    for item in relatorio:
        print(
            f"  - [{item['origem']}] {item['modelo']}: "
            f"sem_obim={item['sem_obim_s']:.3f}s com_obim={item['com_obim_s']:.3f}s"
        )
    assert len(relatorio) == len(alvos) and len(relatorio) >= 1


def test_02_falha_explicita_se_pasta_amostras_vazia(tmp_path):
    # Garante que zero modelos em amostras nunca passa nem pula silenciosamente.
    vazia = tmp_path / "amostras_vazia"
    vazia.mkdir()
    with pytest.raises(AssertionError, match="Zero modelos"):
        _descobrir_modelos_amostras(vazia)
