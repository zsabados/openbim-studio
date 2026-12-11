# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S01-C2 (spec F2-S01 §4.1). Contrato em `openbim_app.transacao`:
- `COLECOES_VISTA == frozenset({"visibilidade", "corte", "camera"})`; `Historico.transacao(esc, *, desfazivel=True, rotulo=None)`.
- Passo de vista (`desfazivel=False`): so o lateral muda; `anotar("transacao", [], ops)`; fora do historico e do refazer;
  `history`/`future` do ifcopenshell intactos; IFC dentro dele = `EdicaoForaDeTransacao`; excecao ou falha no `anotar`
  volta o lateral e o erro sobe; `revisao` +2. Passo desfazivel em `COLECOES_VISTA` = `ValueError` e nada muda.
- `rotulo_desfazer` / `rotulo_refazer`: rotulo do topo de cada pilha ou `None`; so na memoria (diario igual)."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.api.root
import pytest
import s05_conteudo_aux as R

from openbim_app import diario as D, transacao as T
from openbim_app.lateral import Lateral
from openbim_app.sessao_modelo import SessaoModelo

VISTA = ("visibilidade", "corte", "camera")
AQUI = Path(__file__).resolve().parent


def _casa(pasta: Path) -> tuple[Path, str, str]:
    pasta.mkdir(parents=True, exist_ok=True)
    f = ifcopenshell.file(schema="IFC4")
    proj = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="Casa")
    parede = ifcopenshell.api.root.create_entity(f, ifc_class="IfcWall", name="P1")
    casa = pasta / "Casa.ifc"
    f.write(str(casa))
    return casa, proj.GlobalId, parede.GlobalId


def _abrir(casa: Path, gid: str, base: Path):
    sessao, lat = SessaoModelo(ifcopenshell.open(str(casa))), Lateral()
    diario = D.Diario.abrir(D.chave_local(casa, gid), str(casa), pasta_base=base)
    c = SimpleNamespace(sessao=sessao, lat=lat, diario=diario, anot=[], falhar=False)

    def anotar(t, i, l):
        if c.falhar:
            raise OSError("falha simulada no anotar")
        c.anot.append((t, i, list(l)))
        diario.anotar(t, i, l)
    c.hist = T.Historico(sessao, lat, codificar=D.codificar_ifc, anotar=anotar)
    return c


@contextmanager
def _cena(tmp_path: Path):
    casa, gid, gw = _casa(tmp_path / "obra")
    c = _abrir(casa, gid, tmp_path / "rec")
    c.gw = gw
    try:
        yield c
    finally:
        c.diario.fechar(), c.hist.encerrar()


def _vista(c, col="visibilidade", ident="elem_a", obj=None):
    obj = {"guid": "a", "v": len(c.anot)} if obj is None else obj
    with c.sessao.escrever() as esc, c.hist.transacao(esc, desfazivel=False) as t:
        (t.lado.alterar if c.lat.obter(col, ident) is not None else t.lado.criar)(col, ident, obj)
    return obj


def _renomear(c, nome, rotulo=None):
    with c.sessao.escrever() as esc, c.hist.transacao(esc, rotulo=rotulo) as t:
        t.ifc.by_guid(c.gw).Name = nome


def _apagar(c, rotulo=None):
    with c.sessao.escrever() as esc, c.hist.transacao(esc, rotulo=rotulo) as t:
        ifcopenshell.api.root.remove_product(t.ifc, product=t.ifc.by_guid(c.gw))


def _mover(c, desfazer=True):
    with c.sessao.escrever() as esc:
        return (c.hist.desfazer if desfazer else c.hist.refazer)(esc)


def _estado(c):  # tudo o que um passo de vista nao pode mexer (fora o lateral de vista)
    with c.sessao.ler() as a:
        return c.hist.pode_desfazer, c.hist.pode_refazer, tuple(map(id, a.history)), tuple(map(id, a.future))


def _parede(c):
    with c.sessao.ler() as a:
        e = [x for x in a.by_type("IfcWall") if x.GlobalId == c.gw]
        return e[0].Name if e else None


def test_00_colecoes_vista():
    assert isinstance(T.COLECOES_VISTA, frozenset) and T.COLECOES_VISTA == frozenset(VISTA)


@pytest.mark.parametrize("col", VISTA)
def test_01_passo_de_vista_vai_ao_diario_e_nao_mexe_na_fila(tmp_path, col):
    with _cena(tmp_path) as c:
        _renomear(c, "P2")
        _apagar(c)
        _mover(c)  # history 1, future 1: a vista nao pode mexer em nenhum dos dois
        antes, n_anot, rev = _estado(c), len(c.anot), c.hist.revisao
        obj = _vista(c, col, "atual", {"x": 1})
        assert c.lat.obter(col, "atual") == {"x": 1}
        assert c.anot[n_anot:] == [("transacao", [], [(col, "atual", None, obj)])]
        assert _estado(c) == antes
        assert c.hist.revisao == rev + 2  # criterio 8: passa por _aberto como hoje
        regs, avisos = D.ler_diario(str(c.diario.caminho))
        assert avisos == [] and regs[-1]["tipo"] == "transacao" and regs[-1]["ifc"] == [] and "rotulo" not in regs[-1]
        assert _mover(c, desfazer=False) is not None and _parede(c) is None  # o refazer nao se perdeu
        assert _mover(c) is not None and _mover(c) is not None and _parede(c) == "P1"
        assert not c.hist.pode_desfazer and c.lat.obter(col, "atual") == {"x": 1}  # a vista ficou


def test_02_desfazer_volta_a_peca_e_a_vista_continua(tmp_path):
    with _cena(tmp_path) as c:
        _apagar(c)
        _vista(c, "visibilidade", "elem_x", {"guid": "x"})
        r = _mover(c)
        assert c.gw in r.criados and _parede(c) == "P1"
        assert c.lat.obter("visibilidade", "elem_x") == {"guid": "x"}
        _vista(c, "corte", "atual", {"ativo": True})
        assert c.hist.pode_refazer
        assert _mover(c, desfazer=False) is not None and _parede(c) is None
        assert c.lat.obter("visibilidade", "elem_x") == {"guid": "x"} and c.lat.obter("corte", "atual") == {"ativo": True}
        assert _mover(c) is not None and _mover(c) is None  # so o apagar esta na fila


@pytest.mark.parametrize("col", VISTA)
def test_03a_ifc_dentro_do_passo_de_vista_recusado(tmp_path, col):
    with _cena(tmp_path) as c:
        _renomear(c, "P2")
        antes, lado, n = _estado(c), c.lat.canonico(), len(c.anot)
        with pytest.raises(T.EdicaoForaDeTransacao):
            with c.sessao.escrever() as esc, c.hist.transacao(esc, desfazivel=False) as t:
                t.lado.criar(col, "atual", {"x": 1})
                esc.arquivo.by_guid(c.gw).Name = "P3"
        assert _parede(c) == "P2" and c.lat.canonico() == lado and _estado(c) == antes and len(c.anot) == n
        assert not c.hist.quebrado
        _vista(c, col, "atual", {"x": 2})
        assert c.lat.obter(col, "atual") == {"x": 2} and _estado(c) == antes


@pytest.mark.parametrize("col", VISTA)
def test_03b_passo_de_projeto_em_colecao_de_vista_da_value_error(tmp_path, col):
    with _cena(tmp_path) as c:
        _renomear(c, "P2")
        _mover(c)
        antes, lado, n = _estado(c), c.lat.canonico(), len(c.anot)
        with pytest.raises(ValueError):
            with c.sessao.escrever() as esc, c.hist.transacao(esc) as t:
                t.ifc.by_guid(c.gw).Name = "P9"
                t.lado.criar("pastas", "p1", {"nome": "A"})
                t.lado.criar(col, "atual", {"x": 1})
        assert _parede(c) == "P1" and c.lat.canonico() == lado and _estado(c) == antes and len(c.anot) == n
        assert not c.hist.quebrado
        assert _mover(c, desfazer=False) is not None and _parede(c) == "P2"  # o refazer ficou
        _renomear(c, "P4")
        assert _parede(c) == "P4" and c.hist.pode_desfazer


@pytest.mark.parametrize("falha", ["excecao", "anotar"])
def test_04_falha_no_passo_de_vista_volta_o_lateral(tmp_path, falha):
    with _cena(tmp_path) as c:
        _apagar(c)
        _mover(c)
        _vista(c, "visibilidade", "elem_a", {"guid": "a"})
        antes, lado, n = _estado(c), c.lat.canonico(), len(c.anot)
        regs0, _ = D.ler_diario(str(c.diario.caminho))
        c.falhar = falha == "anotar"
        with pytest.raises(OSError if c.falhar else KeyError):
            with c.sessao.escrever() as esc, c.hist.transacao(esc, desfazivel=False) as t:
                t.lado.alterar("visibilidade", "elem_a", {"guid": "b"})
                t.lado.criar("corte", "atual", {"ativo": True})
                if not c.falhar:
                    raise KeyError("no meio")
        c.falhar = False
        assert c.lat.canonico() == lado and _estado(c) == antes and len(c.anot) == n and not c.hist.quebrado
        regs1, avisos = D.ler_diario(str(c.diario.caminho))
        assert avisos == [] and len(regs1) == len(regs0)
        assert _mover(c, desfazer=False) is not None and _parede(c) is None


def _sequencia(c):  # IFC e vista misturados; termina com um desfeito no refazer
    _renomear(c, "P2", "Renomear parede")
    _vista(c, "visibilidade", "elem_a", {"guid": "a"})
    _apagar(c, "Apagar parede")
    _vista(c, "corte", "atual", {"ativo": True})
    _mover(c)
    _vista(c, "camera", "atual", {"d": 3.0})
    _mover(c)
    _mover(c, desfazer=False)
    _vista(c, "visibilidade", "elem_a", {"guid": "b"})


def _digest(a, lat):
    f = R.foto(a, lat)
    return hashlib.sha256(repr((sorted(f["com"].items()), sorted(f["sem"].items()), f["lado"])).encode()).hexdigest()


def _filho(casa, gid, gw, base):  # processo filho: roda a sequencia e morre sem fechar o diario
    c = _abrir(Path(casa), gid, Path(base))
    c.gw = gw
    _sequencia(c)
    with c.sessao.ler() as a:
        print("fim", _digest(a, c.lat), flush=True)
    os._exit(0)


def test_05_diario_misturado_morte_e_recuperar(tmp_path):
    casa, gid, gw = _casa(tmp_path / "obra")
    base = tmp_path / "rec"
    env = {k: v for k, v in os.environ.items() if k not in ("OBIM_S05_FALHA_EM", "OBIM_S05_MORRER_EM")}
    env["PYTHONPATH"] = os.pathsep.join([str(AQUI.parent / "app"), str(AQUI)])
    cod = f"import sys; sys.path[:0] = [{str(AQUI.parent / 'app')!r}, {str(AQUI)!r}]; import test_f2_s01_c2_oraculo as M; M._filho(*sys.argv[1:])"
    p = subprocess.run([sys.executable, "-c", cod, str(casa), gid, gw, str(base)], env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0 and "Traceback" not in p.stderr, p.stderr[-3000:]
    esperado = next(x.split()[1] for x in p.stdout.splitlines() if x.startswith("fim "))
    diario = D.pasta_projeto(D.chave_local(casa, gid), pasta_base=base) / "diario" / "diario.obimlog"
    regs, avisos = D.ler_diario(str(diario))
    assert avisos == [] and [r["tipo"] for r in regs] == ["base", "transacao", "transacao", "transacao", "transacao", "desfazer",
                                                         "transacao", "desfazer", "refazer", "transacao"]
    assert all("rotulo" not in r for r in regs)
    arq, lat, avisos = D.recuperar(str(casa), str(diario))
    assert avisos == [] and _digest(arq, lat) == esperado
    assert [w.Name for w in arq.by_type("IfcWall") if w.GlobalId == gw] == ["P2"]
    assert (lat.obter("visibilidade", "elem_a"), lat.obter("corte", "atual"), lat.obter("camera", "atual")) == (
        {"guid": "b"}, {"ativo": True}, {"d": 3.0})


def test_06_rotulo_do_passo(tmp_path):
    with _cena(tmp_path) as c:
        assert c.hist.rotulo_desfazer is None and c.hist.rotulo_refazer is None
        _renomear(c, "P2")
        assert c.hist.rotulo_desfazer is None  # passo sem rotulo
        _apagar(c, "Apagar parede")
        _vista(c)
        assert (c.hist.rotulo_desfazer, c.hist.rotulo_refazer) == ("Apagar parede", None)
        _mover(c)
        assert (c.hist.rotulo_desfazer, c.hist.rotulo_refazer) == (None, "Apagar parede")
        _vista(c)
        assert c.hist.rotulo_refazer == "Apagar parede"
        _mover(c, desfazer=False)
        assert (c.hist.rotulo_desfazer, c.hist.rotulo_refazer) == ("Apagar parede", None)
        _mover(c)
        _renomear(c, "P3", "Renomear parede")
        assert (c.hist.rotulo_desfazer, c.hist.rotulo_refazer) == ("Renomear parede", None)
        _mover(c)
        _mover(c)
        assert (c.hist.rotulo_desfazer, c.hist.rotulo_refazer) == (None, None)
