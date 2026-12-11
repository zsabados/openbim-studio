# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S01-C2 (spec F2-S01 §4.1): `transacao.COLECOES_VISTA`, `Historico.transacao(esc, *, desfazivel=True, rotulo=None)`,
`rotulo_desfazer`/`rotulo_refazer`. Passo de vista: so lateral, `anotar("transacao", [], ops)`, fora da fila (IFC intacto, refazer
fica), IFC nele = `EdicaoForaDeTransacao`, erro volta o lateral, `revisao` +2. Passo desfazivel em vista = `ValueError`, nada muda."""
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
    f.write(str(pasta / "Casa.ifc"))
    return pasta / "Casa.ifc", proj.GlobalId, parede.GlobalId


def _abrir(casa: Path, gid: str, gw: str, base: Path):
    sessao, lat = SessaoModelo(ifcopenshell.open(str(casa))), Lateral()
    diario = D.Diario.abrir(D.chave_local(casa, gid), str(casa), pasta_base=base)
    c = SimpleNamespace(sessao=sessao, lat=lat, diario=diario, anot=[], falhar=False, gw=gw)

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
    c = _abrir(casa, gid, gw, tmp_path / "rec")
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
        return next((x.Name for x in a.by_type("IfcWall") if x.GlobalId == c.gw), None)


@pytest.mark.parametrize("col", VISTA)
def test_01_passo_de_vista_no_diario_e_fora_da_fila(tmp_path, col):
    with _cena(tmp_path) as c:
        _renomear(c, "P2")
        _apagar(c)
        _vista(c, col, "pre", {"x": 0})  # criterio 2: apagar, vista, Ctrl+Z: a peca volta e a vista fica
        r = _mover(c)
        assert c.gw in r.criados and _parede(c) == "P2" and c.lat.obter(col, "pre") == {"x": 0}
        antes, n_anot, rev = _estado(c), len(c.anot), c.hist.revisao  # history 1, future 1
        obj = _vista(c, col, "atual", {"x": 1})
        assert c.anot[n_anot:] == [("transacao", [], [(col, "atual", None, obj)])]
        assert _estado(c) == antes and c.hist.revisao == rev + 2  # criterio 8: passa por _aberto como hoje
        assert _mover(c, desfazer=False) is not None and _parede(c) is None  # o refazer nao se perdeu
        assert _mover(c) is not None and _mover(c) is not None and _parede(c) == "P1" and _mover(c) is None
        assert (c.lat.obter(col, "pre"), c.lat.obter(col, "atual")) == ({"x": 0}, {"x": 1})  # a vista ficou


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


@pytest.mark.parametrize("col", VISTA)
def test_03b_passo_de_projeto_em_colecao_de_vista_da_value_error(tmp_path, col):
    assert isinstance(T.COLECOES_VISTA, frozenset) and T.COLECOES_VISTA == frozenset(VISTA)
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


@pytest.mark.parametrize("junto", [False, True])
def test_03c_passo_de_vista_fora_de_colecao_de_vista_da_value_error(tmp_path, junto):
    with _cena(tmp_path) as c:  # trava inversa (revisao Opus C2, item 1): vista so mexe em COLECOES_VISTA
        with c.sessao.escrever() as esc, c.hist.transacao(esc) as t:
            t.lado.criar("pastas", "p1", {"nome": "A"})
        _renomear(c, "P2")
        _mover(c)
        antes, lado, n = _estado(c), c.lat.canonico(), len(c.anot)
        with pytest.raises(ValueError):
            with c.sessao.escrever() as esc, c.hist.transacao(esc, desfazivel=False) as t:
                if junto:
                    t.lado.criar("corte", "atual", {"ativo": True})
                t.lado.alterar("pastas", "p1", {"nome": "B"})
        assert c.lat.canonico() == lado and _estado(c) == antes and len(c.anot) == n and not c.hist.quebrado
        assert _mover(c, desfazer=False) is not None and _parede(c) == "P2"  # o refazer ficou
        n = len(c.anot)
        with pytest.raises(KeyboardInterrupt):  # nota 1: BaseException no meio tambem volta o lateral
            with c.sessao.escrever() as esc, c.hist.transacao(esc, desfazivel=False) as t:
                t.lado.criar("corte", "outro", {"ativo": True})
                raise KeyboardInterrupt
        assert c.lat.canonico() == lado and len(c.anot) == n and c.hist.rotulo_desfazer is None
        _renomear(c, "P3", "Renomear parede")
        with pytest.raises(T.HistoricoQuebrado):  # nota 1: historico quebrado da rotulo None
            with c.sessao.escrever() as esc:
                esc.arquivo.transaction = None
                c.hist.transacao(esc).__enter__()
        assert c.hist.quebrado and c.hist.pode_desfazer and (c.hist.rotulo_desfazer, c.hist.rotulo_refazer) == (None, None)


@pytest.mark.parametrize("falha", ["excecao", "anotar"])
def test_04_falha_no_passo_de_vista_volta_o_lateral(tmp_path, falha):
    with _cena(tmp_path) as c:
        _apagar(c)
        _mover(c)
        _vista(c, "visibilidade", "elem_a", {"guid": "a"})
        antes, lado, n = _estado(c), c.lat.canonico(), len(c.anot)
        c.falhar = falha == "anotar"
        with pytest.raises(OSError if c.falhar else KeyError):
            with c.sessao.escrever() as esc, c.hist.transacao(esc, desfazivel=False) as t:
                t.lado.alterar("visibilidade", "elem_a", {"guid": "b"})
                t.lado.criar("corte", "atual", {"ativo": True})
                if not c.falhar:
                    raise KeyError("no meio")
        c.falhar = False
        assert c.lat.canonico() == lado and _estado(c) == antes and len(c.anot) == n and not c.hist.quebrado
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
    c = _abrir(Path(casa), gid, gw, Path(base))
    _sequencia(c)
    with c.sessao.ler() as a:
        print("fim", _digest(a, c.lat), flush=True)
    os._exit(0)


def test_05_diario_misturado_morte_e_recuperar(tmp_path):
    casa, gid, gw = _casa(tmp_path / "obra")
    base = tmp_path / "rec"
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("OBIM_S05_")}, "PYTHONPATH": os.pathsep.join([str(AQUI.parent / "app"), str(AQUI)])}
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
    assert [w.Name for w in arq.by_type("IfcWall") if w.GlobalId == gw] == ["P2"] and lat.obter("camera", "atual") == {"d": 3.0}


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
