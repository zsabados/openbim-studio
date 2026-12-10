# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aceite F1-S08-C7 parte A: corpus publico (diferenca zero, audit hook e desempenho <= 10 s).

Roda obrigatoriamente sobre `tests/amostras/` (falha se 0 modelos; sem skip silencioso) e tambem
sobre o corpus local (`OBIM_CORPUS` — falha se definida e inexistente — ou, sem a variavel,
`corpus/modelos` ou `corpus` onde `scripts/baixar_corpus.py` grava, se houver modelos).
Imprime relatorio explicito com descartados+motivo, tempo base opcional (`OBIM_BASE_TEMPOS`)
e tempos com e sem `.obim`.
"""
from __future__ import annotations

import hashlib
import json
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
PASTA_CORPUS_MODELOS = RAIZ / "corpus" / "modelos"
PASTA_CORPUS_PADRAO = RAIZ / "corpus"  # destino padrao de scripts/baixar_corpus.py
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


def _motivo_descarte_corpus(caminho: Path) -> str | None:
    nome = caminho.name.casefold()
    if nome.startswith("erro-"):
        return "prefixo erro- (modelo negativo de teste)"
    try:
        arq = ifcopenshell.open(str(caminho))
    except Exception as exc:
        return f"falha ao abrir IFC ({type(exc).__name__}: {exc})"
    projs = arq.by_type("IfcProject")
    if len(projs) != 1:
        return f"IfcProject={len(projs)} (esperado 1)"
    if not str(getattr(projs[0], "GlobalId", "") or "").strip():
        return "IfcProject sem GlobalId"
    return None


def _classificar_modelos_pasta(pasta: Path) -> tuple[list[Path], list[tuple[Path, str]]]:
    candidatos = sorted(p for p in pasta.rglob("*.ifc") if p.is_file())
    validos: list[Path] = []
    descartados: list[tuple[Path, str]] = []
    for caminho in candidatos:
        motivo = _motivo_descarte_corpus(caminho)
        if motivo is None:
            validos.append(caminho)
        else:
            descartados.append((caminho, motivo))
    return validos, descartados


def _descobrir_modelos_corpus_local(
    pastas_padrao: tuple[Path, ...] = (PASTA_CORPUS_MODELOS, PASTA_CORPUS_PADRAO),
) -> tuple[str | None, Path | None, list[Path], list[tuple[Path, str]]]:
    valor = os.environ.get("OBIM_CORPUS")
    if valor is not None:
        caminho_str = valor.strip()
        assert caminho_str, "OBIM_CORPUS definida, mas vazia"
        pasta = Path(caminho_str)
        assert pasta.exists(), f"OBIM_CORPUS definida, mas pasta nao existe: {pasta}"
        assert pasta.is_dir(), f"OBIM_CORPUS aponta para caminho que nao e pasta: {pasta}"
        validos, descartados = _classificar_modelos_pasta(pasta)
        assert len(validos) > 0, (
            f"OBIM_CORPUS existe ({pasta}), mas tem 0 modelos IFC validos (descartados={len(descartados)})"
        )
        return "OBIM_CORPUS", pasta, validos, descartados

    for pasta in pastas_padrao:
        if not pasta.is_dir():
            continue
        validos, descartados = _classificar_modelos_pasta(pasta)
        if validos or descartados:
            tag = "corpus/modelos" if pasta == PASTA_CORPUS_MODELOS else "corpus"
            assert len(validos) > 0, (
                f"Corpus local em {pasta} tem 0 modelos IFC validos (descartados={len(descartados)})"
            )
            return tag, pasta, validos, descartados

    return None, None, [], []


def _carregar_base_tempos() -> dict[str, float]:
    bruto = os.environ.get("OBIM_BASE_TEMPOS")
    if bruto is None or not bruto.strip():
        return {}
    texto = bruto.strip()
    if not texto.startswith("{"):
        caminho = Path(texto)
        if caminho.is_file():
            texto = caminho.read_text(encoding="utf-8")
    try:
        dados = json.loads(texto)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"OBIM_BASE_TEMPOS invalido (esperado JSON nome->segundos): {exc}") from exc
    assert isinstance(dados, dict), "OBIM_BASE_TEMPOS deve ser um objeto JSON nome->segundos"
    tempos: dict[str, float] = {}
    for nome, seg in dados.items():
        assert isinstance(nome, str) and nome.strip(), f"Chave invalida em OBIM_BASE_TEMPOS: {nome!r}"
        assert isinstance(seg, (int, float)) and not isinstance(seg, bool) and seg >= 0, (
            f"Tempo invalido em OBIM_BASE_TEMPOS para {nome!r}: {seg!r}"
        )
        tempos[nome] = float(seg)
    return tempos


def _buscar_tempo_base(base_tempos: dict[str, float], nome_modelo: str) -> float | None:
    if nome_modelo in base_tempos:
        return base_tempos[nome_modelo]
    return base_tempos.get(Path(nome_modelo).stem)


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
    # Spec secao 8 item 1: obrigatorio rodar tests/amostras/ (falha se 0) e corpus local/OBIM_CORPUS.
    amostras = _descobrir_modelos_amostras(PASTA_AMOSTRAS)
    fonte_corpus, pasta_corpus, extras, descartados = _descobrir_modelos_corpus_local()
    base_tempos = _carregar_base_tempos()
    tag_corpus = fonte_corpus or "corpus"
    alvos: list[tuple[str, Path]] = [("amostras", p) for p in amostras] + [
        (tag_corpus, p) for p in extras
    ]

    relatorio: list[dict[str, object]] = []
    for idx, (origem_tag, modelo) in enumerate(alvos):
        res = _verificar_modelo_corpus(modelo, tmp_path / f"m{idx}_{modelo.stem}", monkeypatch)
        res["origem"] = origem_tag
        relatorio.append(res)

    print(
        f"\n[ACEITE-CORPUS] executados={len(relatorio)} descartados={len(descartados)} "
        f"(amostras={len(amostras)}, corpus={len(extras)} via {fonte_corpus or 'nenhum'} "
        f"em {pasta_corpus or 'nao encontrado'}, base_tempos={len(base_tempos)})"
    )
    for item in relatorio:
        nome = str(item["modelo"])
        sem_s = float(item["sem_obim_s"])
        com_s = float(item["com_obim_s"])
        base_s = _buscar_tempo_base(base_tempos, nome)
        if base_s is not None:
            base_txt = f"base_main={base_s:.3f}s (delta_sem_obim={sem_s - base_s:+.3f}s)"
        else:
            base_txt = "base_main=n/d"
        print(
            f"  - [{item['origem']}] {nome}: {base_txt} | "
            f"sem_obim={sem_s:.3f}s | com_obim={com_s:.3f}s"
        )
    for caminho_desc, motivo in descartados:
        print(f"  - [descartado] {caminho_desc.name}: {motivo}")
    assert len(relatorio) == len(alvos) and len(relatorio) >= 1


def test_02_falha_explicita_se_pasta_amostras_vazia(tmp_path):
    # Garante que zero modelos em amostras nunca passa nem pula silenciosamente.
    vazia = tmp_path / "amostras_vazia"
    vazia.mkdir()
    with pytest.raises(AssertionError, match="Zero modelos"):
        _descobrir_modelos_amostras(vazia)


def test_03_falha_explicita_se_obim_corpus_definida_nao_existe(tmp_path, monkeypatch):
    inexistente = tmp_path / "corpus_que_nao_existe"
    monkeypatch.setenv("OBIM_CORPUS", str(inexistente))
    with pytest.raises(AssertionError, match="nao existe"):
        _descobrir_modelos_corpus_local()


def test_04_fallback_corpus_local_e_descartados_com_motivo(tmp_path, monkeypatch):
    monkeypatch.delenv("OBIM_CORPUS", raising=False)
    amostra_valida = _descobrir_modelos_amostras(PASTA_AMOSTRAS)[0]

    pasta_modelos = tmp_path / "corpus" / "modelos"
    pasta_padrao = tmp_path / "corpus"
    pasta_padrao.mkdir(parents=True)
    shutil.copy2(amostra_valida, pasta_padrao / "valido.ifc")
    shutil.copy2(amostra_valida, pasta_padrao / "erro-negativo.ifc")
    (pasta_padrao / "corrompido.ifc").write_text("nao e um ifc valido", encoding="utf-8")

    fonte, pasta, validos, descartados = _descobrir_modelos_corpus_local(
        pastas_padrao=(pasta_modelos, pasta_padrao)
    )
    assert fonte == "corpus"
    assert pasta == pasta_padrao
    assert [p.name for p in validos] == ["valido.ifc"]
    motivos = {p.name: m for p, m in descartados}
    assert len(motivos) == 2
    assert "erro-" in motivos["erro-negativo.ifc"]
    assert "falha ao abrir IFC" in motivos["corrompido.ifc"]


def test_05_obim_base_tempos_json_inline_arquivo_e_invalido(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_BASE_TEMPOS", '{"casa.ifc": 1.25, "predio": 3.5}')
    tempos = _carregar_base_tempos()
    assert _buscar_tempo_base(tempos, "casa.ifc") == 1.25
    assert _buscar_tempo_base(tempos, "predio.ifc") == 3.5
    assert _buscar_tempo_base(tempos, "outro.ifc") is None

    arq_json = tmp_path / "base.json"
    arq_json.write_text('{"casa.ifc": 2.0}', encoding="utf-8")
    monkeypatch.setenv("OBIM_BASE_TEMPOS", str(arq_json))
    assert _carregar_base_tempos() == {"casa.ifc": 2.0}

    monkeypatch.setenv("OBIM_BASE_TEMPOS", "{invalido")
    with pytest.raises(AssertionError, match="OBIM_BASE_TEMPOS invalido"):
        _carregar_base_tempos()
