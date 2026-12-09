# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C3 parte A: recuperacao com .obim.bak (e rejeicao de .bak
errado), _loop somente-.obim via Autosave(..., somente_obim=False), revisao do
pset e recuperacao repetida.

Contratos esperados pela spec F1-S08 v3 (secoes 1, 3, 5, 6 e 8.3):
1. `openbim_app.autosave`:
   - `_abrir_projeto_interno`: quando a base do diario nao casa com `Casa.obim`,
     confere tambem `Casa.obim.bak` (ao lado de `Casa.ifc`) antes de descartar;
     casando `obim_sha256` da base e SHA do IFC, pergunta
     `"Recuperar o trabalho de HH:MM?"` e recupera sem tocar no disco e sem
     aviso de diario descartado. Se `Casa.obim` foi alterado fora e o `.bak`
     tambem nao casa com `obim_sha256` da base, NAO aceita o `.bak`, NAO toca
     em `Casa.obim`, avisa e preserva o diario em `diario-descartado*`.
   - `Autosave(..., somente_obim=False)`: parametro nomeado; `abrir_projeto`
     passa `somente_obim=True`. No modo `somente_obim=True`, `Autosave._loop`
     chama `salvar_somente_obim()` em vez de `salvar()` — nunca copia o IFC,
     nao grava `gravacao.json` e nao abre/recalcula SHA-256 de `Casa.ifc`.
     Com `somente_obim=False` (padrao), `_loop` continua chamando `salvar()`.
   - `revisao` do manifesto: se `Casa.ifc` tiver pset `OBIM_Project` com
     `Revision` inteiro (e `SideId`), `salvar_somente_obim` e
     `gravar_normal_somente_obim` herdam essa `Revision` (e `SideId`), sem
     fixar `revisao=0`. Sem `OBIM_Project`, usam `Revision = 0`.
"""
from __future__ import annotations

import hashlib, os, re, shutil, subprocess, sys, time  # noqa: E401
from contextlib import contextmanager
from pathlib import Path
import ifcopenshell, ifcopenshell.api, pytest  # noqa: E401

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip
from openbim_app.lateral import Lateral
from openbim_app.sessao_modelo import SessaoModelo
from openbim_app.transacao import Historico

RAIZ = Path(__file__).resolve().parent.parent
_RE_PERGUNTA_REC = re.compile(r"^Recuperar o trabalho de \d{2}:\d{2}\?$")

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


def _criar_ifc(
    pasta: Path, nome: str = "Casa.ifc", globalid: str | None = None, *,
    paredes: tuple[tuple[str, str], ...] = (), pset: tuple[str, int] | None = None,
) -> tuple[Path, dict]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid = ifcopenshell.file(schema="IFC4"), globalid or ifcopenshell.guid.new()
    proj = ifc.create_entity("IfcProject", GlobalId=gid, Name="Casa")
    for p_gid, p_nome in paredes:
        ifc.create_entity("IfcWall", GlobalId=p_gid, Name=p_nome)
    if pset is not None:
        side_id, revisao = pset
        ps = ifcopenshell.api.run("pset.add_pset", ifc, product=proj, name="OBIM_Project")
        ifcopenshell.api.run("pset.edit_pset", ifc, pset=ps, properties={"SideId": side_id, "Revision": revisao})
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


def _tx_nota(pr, chave: str, texto: str) -> None:
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        t.lado.criar("notas", chave, {"texto": texto})


_FILHO_QUEDA_BAK = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from openbim_app import autosave as A

casa, base = Path(sys.argv[2]), Path(sys.argv[3])
pr = A.abrir_projeto(casa, perguntar=lambda _: False, pasta_base=base)
def tx(k, v):
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        t.lado.criar("notas", k, {"texto": v})
tx("n1", "v1")
pr.autosave.gravar_normal_somente_obim()
tx("n2", "v2")
def falhar(*a, **k):
    raise RuntimeError("falha simulada em diario.zerar")
pr.diario.zerar = falhar
try:
    pr.autosave.gravar_normal_somente_obim()
except RuntimeError:
    pass
tx("n3", "v3")
os._exit(86)
"""


def test_01_recuperacao_com_casa_obim_bak_como_candidato(tmp_path):
    # Spec §3 (BLOQUEANTE): queda entre gravar .obim e zerar diario usa Casa.obim.bak e recupera n3 sem sobrescrever disco.
    base = tmp_path / "rec"
    casa, _ = _criar_ifc(tmp_path / "obra")
    proc = subprocess.run(
        [sys.executable, "-c", _FILHO_QUEDA_BAK, str(RAIZ / "app"), str(casa), str(base)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 86, proc.stderr

    obim = casa.with_suffix(".obim")
    bak = casa.with_name("Casa.obim.bak")
    assert obim.exists() and bak.exists()
    bytes_obim_antes, bytes_ifc_antes = obim.read_bytes(), casa.read_bytes()

    perguntas = []
    with _abrir_fechando(casa, perguntar=lambda m: (perguntas.append(m), True)[1], pasta_base=base) as pr:
        assert len(perguntas) == 1 and _RE_PERGUNTA_REC.match(perguntas[0]), f"pergunta esperada, obteve {perguntas!r}"
        assert pr.recuperado is True
        assert pr.lateral.obter("notas", "n1") == {"texto": "v1"}
        assert pr.lateral.obter("notas", "n2") == {"texto": "v2"}
        assert pr.lateral.obter("notas", "n3") == {"texto": "v3"}
        assert not any("descartado" in av.lower() for av in pr.avisos), f"aviso indevido: {pr.avisos!r}"
    assert obim.read_bytes() == bytes_obim_antes
    assert casa.read_bytes() == bytes_ifc_antes


def test_01b_bak_errado_nao_e_aceito_quando_obim_alterado_fora(tmp_path):
    # Spec §8.3: .obim alterado fora entre sessoes nao pode aceitar .bak velho cuja base nao casa; preserva diario em descartado.
    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    chave = D.chave_local(casa, meta["ifc_project_globalid"])
    pasta_proj = D.pasta_projeto(chave, pasta_base=base)

    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n1", "v1")
        pr.autosave.gravar_normal_somente_obim()
        _tx_nota(pr, "n2", "v2")
        pr.autosave.gravar_normal_somente_obim()
        _tx_nota(pr, "n3", "pendente_apos_v2")

    obim, bak = casa.with_suffix(".obim"), casa.with_name("Casa.obim.bak")
    assert obim.exists() and bak.exists()
    # Altera Casa.obim por fora sem girar .bak (bak continua em v1; diario espera base=v2)
    ext_dir = tmp_path / "ext"
    ext_dir.mkdir()
    GP.gravar_somente_obim(ext_dir / "Casa.ifc", Lateral({"notas": {"ext": {"texto": "externo"}}}), "lado-ext", ifc_meta=meta)
    shutil.copyfile(ext_dir / "Casa.obim", obim)
    bytes_obim_ext = obim.read_bytes()

    regs_d, _ = D.ler_diario(str(pasta_proj / "diario" / "diario.obimlog"))
    base_obim_sha = regs_d[0].get("obim_sha256")
    assert base_obim_sha is not None
    assert _sha(obim_zip.ler(bak).lateral.canonico()) != base_obim_sha
    assert _sha(obim_zip.ler(obim).lateral.canonico()) != base_obim_sha

    perguntas = []
    with _abrir_fechando(casa, perguntar=lambda m: (perguntas.append(m), True)[1], pasta_base=base) as pr2:
        assert perguntas == [], f"nao deve aceitar .bak velho nem perguntar; obteve {perguntas!r}"
        assert pr2.recuperado is False
        assert pr2.lateral.obter("notas", "ext") == {"texto": "externo"}
        assert "n3" not in pr2.lateral.ids("notas")
        assert pr2.avisos, "deve avisar sobre diario descartado"
        descartados = list((pasta_proj / "diario").glob("diario-descartado*.obimlog"))
        assert descartados, "diario deve ser preservado em diario-descartado*"
    assert obim.read_bytes() == bytes_obim_ext


def test_02_autosave_loop_somente_obim_nao_copia_ifc_nem_recalcula_sha(tmp_path, monkeypatch):
    # Spec §3 e §5: Autosave(..., somente_obim=True) (usado por abrir_projeto) roda salvar_somente_obim no _loop; padrao False chama salvar().
    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    chave = D.chave_local(casa, meta["ifc_project_globalid"])
    pasta_auto = D.pasta_projeto(chave, pasta_base=base) / "autosave"

    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n1", "loop_somente_obim")
        pr.autosave._intervalo_s = 0.05
        monkeypatch.setattr(A, "_sha256", lambda p: pytest.fail(f"_loop recalculou sha256 de {p}"))

        with vigiar(casa, proibir_leitura=True) as violacoes:
            pr.autosave.iniciar()
            prazo = time.monotonic() + 5.0
            alvo = pasta_auto / "Casa.obim"
            while time.monotonic() < prazo and not alvo.exists():
                time.sleep(0.02)
            pr.autosave.parar()

        assert violacoes == [], f"_loop abriu ou tocou em Casa.ifc: {violacoes!r}"
        assert alvo.exists(), "autosave/_loop nao gravou Casa.obim"
        assert not (pasta_auto / "Casa.ifc").exists(), "_loop copiou Casa.ifc no modo somente-.obim"
        assert not (pasta_auto / "gravacao.json").exists(), "_loop gravou gravacao.json no modo somente-.obim"
        lido = obim_zip.ler(alvo)
        assert lido.manifesto["autosave"] is True
        assert lido.manifesto["origem_ifc_sha256"] == meta["ifc_sha256"]
        assert lido.lateral.obter("notas", "n1") == {"texto": "loop_somente_obim"}

    # Contrato explicito do parametro nomeado somente_obim (default False mantem salvar() para oraculos antigos)
    casa2, meta2 = _criar_ifc(tmp_path / "obra_manual")
    arq2 = ifcopenshell.open(str(casa2))
    sessao2, lat2 = SessaoModelo(arq2), Lateral()
    hist2 = Historico(sessao2, lat2, codificar=D.codificar_ifc)
    chave2 = D.chave_local(casa2, meta2["ifc_project_globalid"])
    diario2 = D.Diario.abrir(chave2, casa2, pasta_base=base)
    try:
        auto_true = A.Autosave(
            sessao2, hist2, lat2, diario2, "lado-m", casa2,
            intervalo_s=0.05, pasta_base=base, ifc_meta=meta2, chave_pasta=chave2, somente_obim=True,
        )
        chamadas_somente = []
        monkeypatch.setattr(auto_true, "salvar_somente_obim", lambda: (chamadas_somente.append(1), False)[1])
        monkeypatch.setattr(auto_true, "salvar", lambda: pytest.fail("somente_obim=True nao deve chamar salvar()"))
        auto_true.iniciar()
        prazo = time.monotonic() + 2.0
        while time.monotonic() < prazo and not chamadas_somente:
            time.sleep(0.02)
        auto_true.parar()
        assert chamadas_somente, "_loop com somente_obim=True nao chamou salvar_somente_obim()"

        auto_padrao = A.Autosave(
            sessao2, hist2, lat2, diario2, "lado-m", casa2,
            intervalo_s=0.05, pasta_base=base, ifc_meta=meta2, chave_pasta=chave2,
        )
        chamadas_padrao = []
        monkeypatch.setattr(auto_padrao, "salvar", lambda: (chamadas_padrao.append(1), False)[1])
        auto_padrao.iniciar()
        prazo = time.monotonic() + 2.0
        while time.monotonic() < prazo and not chamadas_padrao:
            time.sleep(0.02)
        auto_padrao.parar()
        assert chamadas_padrao, "Autosave sem somente_obim deve continuar chamando salvar() no _loop"
    finally:
        diario2.fechar()
        hist2.encerrar()


def test_03_revisao_do_manifesto_herda_pset_obim_project(tmp_path):
    # Spec §1: com OBIM_Project no IFC, manifesto herda SideId e Revision do pset; sem pset, usa Revision = 0.
    base = tmp_path / "rec"
    casa_pset, meta_pset = _criar_ifc(tmp_path / "com_pset", pset=("lado-pset-7", 7))
    chave = D.chave_local(casa_pset, meta_pset["ifc_project_globalid"])

    with _abrir_fechando(casa_pset, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n1", "com_pset")
        assert pr.autosave.salvar_somente_obim() is True
        man_auto = obim_zip.ler(D.pasta_projeto(chave, pasta_base=base) / "autosave" / "Casa.obim").manifesto
        assert man_auto["Revision"] == 7 and man_auto["SideId"] == "lado-pset-7"

        pr.autosave.gravar_normal_somente_obim()
        man_disco = obim_zip.ler(casa_pset.with_suffix(".obim")).manifesto
        assert man_disco["Revision"] == 7 and man_disco["SideId"] == "lado-pset-7"

    casa_sem, _ = _criar_ifc(tmp_path / "sem_pset")
    with _abrir_fechando(casa_sem, perguntar=lambda _: False, pasta_base=base) as pr2:
        _tx_nota(pr2, "n1", "sem_pset")
        pr2.autosave.gravar_normal_somente_obim()
        assert obim_zip.ler(casa_sem.with_suffix(".obim")).manifesto["Revision"] == 0


def test_04_recuperacao_repetida_nao_duplica_nem_perde(tmp_path):
    # Spec §3: aceitar recuperacao sem salvar e reabrir volta a perguntar e restaura o mesmo estado sem duplicar nem perder.
    base = tmp_path / "rec"
    casa, _ = _criar_ifc(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr1:
        _tx_nota(pr1, "n1", "no_autosave")
        assert pr1.autosave.salvar_somente_obim() is True
        _tx_nota(pr1, "n2", "no_diario")

    perg2 = []
    with _abrir_fechando(casa, perguntar=lambda m: (perg2.append(m), True)[1], pasta_base=base) as pr2:
        assert len(perg2) == 1 and _RE_PERGUNTA_REC.match(perg2[0])
        assert pr2.recuperado is True
        assert pr2.lateral.obter("notas", "n1") == {"texto": "no_autosave"}
        assert pr2.lateral.obter("notas", "n2") == {"texto": "no_diario"}
        canonico_2 = pr2.lateral.canonico()
        assert not obim.exists()

    perg3 = []
    with _abrir_fechando(casa, perguntar=lambda m: (perg3.append(m), True)[1], pasta_base=base) as pr3:
        assert len(perg3) == 1 and _RE_PERGUNTA_REC.match(perg3[0])
        assert pr3.recuperado is True
        assert pr3.lateral.canonico() == canonico_2
        assert not obim.exists()
