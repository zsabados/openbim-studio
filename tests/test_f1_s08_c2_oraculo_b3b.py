# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C2 parte B (continuacao, movida do b3 para caber em 400 linhas)."""
from __future__ import annotations

import ast, hashlib, os, shutil, subprocess, sys, threading, time, uuid  # noqa: E401
from contextlib import contextmanager
from pathlib import Path
import ifcopenshell, pytest  # noqa: E401

from openbim_app import autosave as A, diario as D, gravacao_atomica as GA, gravacao_par as GP, obim_zip
from openbim_app.lateral import Lateral
from openbim_app.sessao_modelo import SessaoModelo
from openbim_app.transacao import Historico

RAIZ = Path(__file__).resolve().parent.parent
_AUDIT_REG, _PROIB_ANY, _PROIB_WR, _VIOL = False, set(), set(), []
_WR_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def _norm(p) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(p))))


def _str_path(item) -> str | None:
    return item.decode("utf-8", "surrogateescape") if isinstance(item, bytes) else (item if isinstance(item, str) else None)


def _audit(evento: str, args: tuple) -> None:
    if not (_PROIB_ANY or _PROIB_WR):
        return
    if evento == "open":
        c = _str_path(args[0])
        wr = (isinstance(args[1], str) and any(ch in args[1] for ch in "wax+")) or (isinstance(args[2], int) and bool(args[2] & _WR_FLAGS))
        if c is not None and (_norm(c) in _PROIB_ANY or (_norm(c) in _PROIB_WR and wr)):
            _VIOL.append((evento, args))
    elif evento in ("os.replace", "os.rename", "os.remove"):
        if any((c := _str_path(it)) is not None and (_norm(c) in _PROIB_ANY or _norm(c) in _PROIB_WR) for it in args[:2]):
            _VIOL.append((evento, args))


@contextmanager
def vigiar(caminho: Path, *, proibir_leitura: bool = False):
    global _AUDIT_REG
    if not _AUDIT_REG:
        sys.addaudithook(_audit)
        _AUDIT_REG = True
    _VIOL.clear()
    (_PROIB_ANY if proibir_leitura else _PROIB_WR).add(_norm(caminho))
    try:
        yield _VIOL
    finally:
        _PROIB_ANY.clear()
        _PROIB_WR.clear()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _criar_ifc(pasta: Path, nome: str = "Casa.ifc", globalid: str | None = None) -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid = ifcopenshell.file(schema="IFC4"), globalid or ifcopenshell.guid.new()
    ifc.create_entity("IfcProject", GlobalId=gid, Name="Casa")
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    return destino, {"ifc_name": nome, "ifc_sha256": _sha(bruto), "ifc_size": len(bruto), "ifc_project_globalid": gid}


@contextmanager
def _abrir_fechando(*args, **kwargs):
    pr = A.abrir_projeto(*args, **kwargs)
    try:
        yield pr
    finally:
        pr.autosave and pr.autosave.parar()
        pr.diario and pr.diario.fechar()
        pr.historico.encerrar()
        getattr(pr, "trava", None) and pr.trava.soltar()


@contextmanager
def _cena(tmp_path: Path, base_rec: Path, *, casa_meta=None, lateral_alheio=None):
    casa, meta = casa_meta if casa_meta is not None else _criar_ifc(tmp_path / "obra")
    chave = D.chave_local(casa, meta["ifc_project_globalid"])
    sessao, lat = SessaoModelo(ifcopenshell.open(str(casa))), Lateral()
    diario = D.Diario.abrir(chave, str(casa), obim_sha256=None, pasta_base=base_rec)
    ref: list[A.Autosave] = []
    hist = Historico(sessao, lat, codificar=D.codificar_ifc, anotar=lambda t, i, l: ref[0].anotar(t, i, l))
    auto = A.Autosave(
        sessao, hist, lat, diario, "lado-estavel-1", casa,
        lateral_alheio=lateral_alheio, pasta_base=base_rec, ifc_meta=meta, chave_pasta=chave,
    )
    ref.append(auto)

    def tx(chave_nota: str, texto: str):
        with sessao.escrever() as esc, hist.transacao(esc) as t:
            t.lado.criar("notas", chave_nota, {"texto": texto})

    try:
        yield casa, meta, chave, lat, diario, auto, tx
    finally:
        auto.parar(); diario.fechar(); hist.encerrar()  # noqa: E702


@pytest.fixture(autouse=True)
def _limpar_env(monkeypatch):
    monkeypatch.delenv("OBIM_S05_FALHA_EM", raising=False)
    monkeypatch.delenv("OBIM_S05_MORRER_EM", raising=False)


def test_06_queda_entre_etapa1_e_etapa2_nao_perde_dado(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    with _cena(tmp_path, base) as (casa, _, _, _, diario, auto, tx):
        tx("n1", "v1")
        auto.gravar_normal_somente_obim()
        tx("n2", "v2")
        monkeypatch.setattr(diario, "zerar", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("queda 1-2")))
        with pytest.raises(RuntimeError, match="queda 1-2"):
            auto.gravar_normal_somente_obim()
        obim, bak = casa.with_suffix(".obim"), casa.with_name("Casa.obim.bak")
        assert obim_zip.ler(obim).lateral.obter("notas", "n2") == {"texto": "v2"}
        assert obim_zip.ler(bak).lateral.obter("notas", "n1") == {"texto": "v1"}
        _, lat_rec, av = D.recuperar(casa, diario.caminho, lateral=obim_zip.ler(bak).lateral)
        assert av == [] and lat_rec.obter("notas", "n1") == {"texto": "v1"} and lat_rec.obter("notas", "n2") == {"texto": "v2"}
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base) as pr:
        assert pr.lateral.obter("notas", "n2") == {"texto": "v2"}


def test_07_descarte_numerado_sem_shutil_rmtree(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa_meta = _criar_ifc(tmp_path / "obra")
    casa, meta = casa_meta
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    monkeypatch.setattr(shutil, "rmtree", lambda *a, **k: pytest.fail("shutil.rmtree proibido no descarte"))

    for marcador in ("sessao_1", "sessao_2"):
        with _cena(tmp_path, base, casa_meta=casa_meta) as (_, _, _, _, _, auto, tx):
            tx(marcador, marcador)
            assert auto.salvar_somente_obim() is True
            tx(f"{marcador}_extra", "pendente")
        perguntas = []
        with _abrir_fechando(casa, perguntar=lambda msg: (perguntas.append(msg), False)[1], pasta_base=base) as pr:
            assert perguntas and perguntas[0].startswith("Recuperar o trabalho de ") and pr.recuperado is False

    desc0, desc1 = pasta_proj / "autosave-descartado" / "Casa.obim", pasta_proj / "autosave-descartado-1" / "Casa.obim"
    assert desc0.exists() and desc1.exists()
    assert obim_zip.ler(desc0).lateral.obter("notas", "sessao_1") == {"texto": "sessao_1"}
    assert obim_zip.ler(desc1).lateral.obter("notas", "sessao_2") == {"texto": "sessao_2"}
    assert len(list((pasta_proj / "diario").glob("diario-descartado*.obimlog"))) >= 2


_FILHO_TRAVA = (
    "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
    "from openbim_app.trava import TravaProjeto; "
    "t = TravaProjeto.adquirir(Path(sys.argv[2]), ifc_caminho=Path(sys.argv[3])); "
    "print('TRAVADO', flush=True); sys.stdin.readline(); t.soltar()"
)


@contextmanager
def _processo_segurando_trava(pasta_proj: Path, ifc: Path):
    proc = subprocess.Popen(
        [sys.executable, "-c", _FILHO_TRAVA, str(RAIZ / "app"), str(pasta_proj), str(ifc)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        assert proc.stdout.readline().strip() == "TRAVADO", proc.stderr.read()
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


@pytest.mark.skipif(sys.platform == "win32", reason="flock real especifico de POSIX/Linux")
def test_09_abrir_projeto_travado_oferece_somente_leitura_sem_tocar_diario(tmp_path):
    from openbim_app.trava import ProjetoJaAberto

    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    (pasta_proj / "diario").mkdir(parents=True)
    (pasta_proj / "autosave").mkdir(parents=True)
    arq_diario, arq_tmp = pasta_proj / "diario" / "diario.obimlog", pasta_proj / "autosave" / "Casa.obim.tmp"
    arq_diario.write_bytes(b"sentinela-outra-janela\n")
    arq_tmp.write_bytes(b"tmp-outra-janela")
    diario_antes, tmp_antes = (arq_diario.read_bytes(), arq_diario.stat().st_mtime_ns), arq_tmp.read_bytes()

    with _processo_segurando_trava(pasta_proj, casa):
        with pytest.raises(ProjetoJaAberto, match="Projeto já aberto em outra janela"):
            A.abrir_projeto(casa, perguntar=lambda _: False, pasta_base=base)
        with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base, somente_leitura=True) as pr:
            assert pr.somente_leitura is True and pr.diario is None and pr.autosave is None
        assert (arq_diario.read_bytes(), arq_diario.stat().st_mtime_ns) == diario_antes
        assert arq_tmp.exists() and arq_tmp.read_bytes() == tmp_antes
