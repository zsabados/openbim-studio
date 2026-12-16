# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C6 parte b (Opus; só o Opus edita): apagar peça nos 3 caminhos, prévia somada à da parede, ganchos de nível
(interface spec §6), registro ruim e regra 9. Registro, criar/mudar e recálculo: c6 (importa daqui).
API fixada (além do c6):
  estrutura.recalcular_vinculos(arquivo, lado, eventos) -> list[GlobalId invertidas]   chamada UMA vez por niveis.aplicar,
      dentro da transação "Editar níveis" (o `lado` é o da transação; o que ela grava volta no mesmo Ctrl+Z). `eventos`: livre.
  estrutura.previa_vinculos(arquivo, plano, lateral)   chamada por niveis.previa só com lateral e plano que muda algo; não
      muda nada. O que ela acha entra nos campos que já existem (Previa não ganha campo: o S04-C4a compara previa[3:]):
      pilar invertida em Previa.invertidas, pilar que perde o topo em Previa.soltas, como (GlobalId, Name), somados aos da
      parede e em ordem de GlobalId.
  estrutura.limpar_vinculos(lado, guids_apagados)   chamada dentro da transação de edicao.apagar e de apagar_pilar/apagar_viga
      com todos os GlobalId apagados; o registro da peça sai no mesmo passo (Ctrl+Z volta IFC e registro).
  Apagar nível "apagar junto" leva a peça e o registro (pelo recálculo). Registro ruim no .obim (topo que não é nível, peça
      que não existe): vira fixa sem erro, registro sai no recálculo, Depth fica.
  Regra 9: importar niveis e edicao não carrega openbim_app.estrutura (import tardio, dentro da função)."""
import inspect
import os
import subprocess
import sys
from pathlib import Path

import ifcopenshell.guid
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s04_c4a_oraculo import aplicar, cod, nada, novo, parede, passos, um_passo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, valido
from test_f2_s06_c6_oraculo import ESQ2, REGP, _nv, abrir, alt, corpo, gid, pil, reg, vig


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_apagar_peca_tres_caminhos(novo, esquema, unidade):
    from openbim_app import edicao as ED
    E, m = _es(), abrir(novo, esquema, unidade)
    p, v, p2, v2, fica = pil(m), vig(m), pil(m, ponto=(5.0, 5.0)), vig(m, p1=(0.0, 0.0), p2=(3.0, 0.0)), pil(m, ponto=(9.0, 9.0))
    for apagar, g in ((lambda: E.apagar_pilar(m.s, m.h, [p]), [p]), (lambda: E.apagar_viga(m.s, m.h, [v]), [v]),
                      (lambda: ED.apagar(m.s, m.h, [p2, v2]), [p2, v2])):
        antes = m.foto()
        apagar()
        um_passo(m, antes, m.h.rotulo_desfazer)  # Ctrl+Z volta IFC e registro juntos
        assert all(reg(m, x) is None for x in g), "registro sai com a peça"
    assert m.lat.ids("estrutura") == [cod(fica)] and reg(m, fica) == REGP(m, "Cobertura")
    valido(m.f)


def test_previa_soma_parede(novo):
    N, m = _nv(), abrir(novo, "IFC4", "MILLIMETRE")
    k, c = m.k, gid(m, "Cobertura")
    w, p = parede(m, preso=True, base=0.2), pil(m)
    nw, np_ = m.f.by_guid(w).Name, m.f.by_guid(p).Name
    aplicar(m, N.MudarCota(c, 3.5 * k, False))
    alt(m, p, 3.3)
    assert corpo(m, w)[0].Depth == pytest.approx(3.3 * k), "a parede segue recalculando (S04 sem regressão)"
    antes, n = m.foto(), passos(m)
    assert N.previa(m.f, [N.MudarCota(c, 0.205 * k, False)], lateral=m.lat).invertidas == tuple(sorted([(w, nw), (p, np_)]))
    pv = N.previa(m.f, [N.Apagar(c, None)], lateral=m.lat)
    assert pv.soltas == tuple(sorted([(w, nw), (p, np_)])) and pv.invertidas == ()
    assert N.previa(m.f, [N.Apagar(c, None)])[3:] == ((), ()), "sem lateral: sem aviso"
    nada(m, antes, n)
    aplicar(m, N.Apagar(c, None))
    assert m.lat.ids("paredes") == [] and m.lat.ids("estrutura") == []
    alt(m, p, 3.3)
    valido(m.f)


def _espiar(monkeypatch, E, nome, grava=None):  # chama a original e anota os argumentos pelo nome; grava no lado se pedir
    orig, chamadas = getattr(E, nome), []

    def espiao(*a, **kw):
        args = inspect.signature(orig).bind(*a, **kw).arguments
        chamadas.append(args)
        if grava:
            args[grava].criar("teste", f"{nome[:3]}{len(chamadas)}", {"v": 1})
        return orig(*a, **kw)
    monkeypatch.setattr(E, nome, espiao)
    return chamadas


def test_ganchos(novo, monkeypatch):
    from openbim_app import edicao as ED
    E, N, m = _es(), _nv(), abrir(novo, "IFC4", "MILLIMETRE")
    for nome, params in (("recalcular_vinculos", ["arquivo", "lado", "eventos"]), ("previa_vinculos", ["arquivo", "plano", "lateral"]),
                         ("limpar_vinculos", ["lado", "guids_apagados"])):
        assert list(inspect.signature(getattr(E, nome)).parameters) == params, nome
    p, q = pil(m), pil(m, ponto=(5.0, 5.0))
    rec = _espiar(monkeypatch, E, "recalcular_vinculos", "lado")
    pre = _espiar(monkeypatch, E, "previa_vinculos")
    limpa = _espiar(monkeypatch, E, "limpar_vinculos", "lado")
    plano = [N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False)]
    N.previa(m.f, plano)
    N.previa(m.f, [N.MudarCota(gid(m, "Cobertura"), 3.0 * m.k, False)], lateral=m.lat)  # plano sem mudança
    assert pre == [], "sem lateral ou sem passo: não chama"
    N.previa(m.f, plano, lateral=m.lat)
    assert len(pre) == 1 and pre[0]["arquivo"] is m.f and pre[0]["plano"] == plano and pre[0]["lateral"] is m.lat
    antes = m.foto()
    aplicar(m, *plano)
    assert len(rec) == 1 and rec[0]["arquivo"] is m.f and m.lat.ids("teste") == ["rec1"]
    um_passo(m, antes, "Editar níveis")  # o que o gancho gravou volta junto: mesma transação
    alt(m, p, 3.3)
    for apagar, g in ((lambda: ED.apagar(m.s, m.h, [p]), p), (lambda: E.apagar_pilar(m.s, m.h, [q]), q)):
        n = len(limpa)
        apagar()
        assert len(limpa) == n + 1 and g in limpa[-1]["guids_apagados"] and reg(m, g) is None
        assert f"lim{n + 1}" in m.lat.ids("teste"), "gancho fora da transação do apagar"


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_registro_ruim(novo, esquema, unidade):  # .obim editado fora: limite de confiança
    N, m = _nv(), abrir(novo, esquema, unidade)
    p, w = pil(m), parede(m)
    fantasma = cod(ifcopenshell.guid.new())
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="forjar") as t:
        t.lado.alterar("estrutura", cod(p), {**t.lado.obter("estrutura", cod(p)), "topo_nivel": w})  # topo que não é nível
        t.lado.criar("estrutura", fantasma, {**REGP(m, "Cobertura")})  # peça que não existe
    antes, n = m.foto(), passos(m)
    N.previa(m.f, [N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False)], lateral=m.lat)
    nada(m, antes, n)
    aplicar(m, N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False))
    alt(m, p, 2.8)  # vira fixa: Depth de antes
    assert m.lat.ids("estrutura") == []
    valido(m.f)


def test_regra9():
    import openbim_app
    app = str(Path(openbim_app.__file__).resolve().parent.parent)
    cod_ = "import sys, openbim_app.niveis, openbim_app.edicao; print('openbim_app.estrutura' in sys.modules)"
    r = subprocess.run([sys.executable, "-c", cod_], env={**os.environ, "PYTHONPATH": app}, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout.strip() == "False", r.stderr[-2000:]
