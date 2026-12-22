# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C1 (Opus; só o Opus edita): motor de Apagar e Renomear, sem Qt. Regras: spec F2-S01 §4.5 e §4.6.
API de `app/openbim_app/edicao.py` (a menor possível):
  apagaveis(arquivo, guids) -> (alvos, recusados)  listas de GlobalId; alvo = IfcElement menos IfcFeatureElement; repetido conta uma vez.
  apagar(sessao, historico, guids) -> ResultadoApagar(resumo, contagem_por_classe, recusados)
      cascata: partes agregadas (em profundidade) e portas/janelas dos vãos da peça; UMA transação (`historico.transacao`), um passo.
      contagem_por_classe: {classe IFC: n} das peças apagadas, vãos fora ("Apagado: 1 parede e 2 portas", §4.5).
      Nada apagável: resumo None e nenhuma transação aberta.
  renomear(sessao, historico, guid, nome) -> Resumo | None  corta espaços; vazio ou > 255 caracteres: NomeInvalido; nome igual: None, sem passo.
  NomeInvalido(ValueError). As duas usam sessao.escrever(espera=0.2): ModeloOcupado sobe.
Modelo sintético IFC4 montado aqui: parede A com 2 vãos e 2 portas; paredes B e C com pset e tipo compartilhados; conjunto > escada > 2 lances."""
import itertools
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

AQUI = Path(__file__).resolve().parent


def _ed():
    import openbim_app.edicao as E  # hoje: ModuleNotFoundError em cada caso
    return E


def montar(caminho):  # GlobalId em sequência fixa; nomes únicos servem de chave
    import ifcopenshell.api
    import ifcopenshell.guid
    run, cont, novo = ifcopenshell.api.run, itertools.count(1), ifcopenshell.guid.new
    ifcopenshell.guid.new = lambda: ifcopenshell.guid.compress("%032x" % next(cont))
    try:
        f = ifcopenshell.file(schema="IFC4")
        cria = lambda c, n: run("root.create_entity", f, ifc_class=c, name=n)  # noqa: E731
        proj = cria("IfcProject", "Projeto")
        run("unit.assign_unit", f)
        corpo = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW",
                    parent=run("context.add_context", f, context_type="Model"))
        sitio, ed, pav = cria("IfcSite", "Terreno"), cria("IfcBuilding", "Edificio"), cria("IfcBuildingStorey", "Terreo")
        for filho, mae in ((sitio, proj), (ed, sitio), (pav, ed), (cria("IfcSpace", "Sala"), pav)):
            run("aggregate.assign_object", f, products=[filho], relating_object=mae)
        tipo, paredes = cria("IfcWallType", "Tipo"), [cria("IfcWall", n) for n in "ABC"]
        for w in paredes:
            run("geometry.edit_object_placement", f, product=w)
            run("geometry.assign_representation", f, product=w,
                representation=run("geometry.add_wall_representation", f, context=corpo, length=4, height=2.8, thickness=0.15))
        for w, n in ((paredes[0], "SoDeA"), (paredes[1], "Comum")):
            run("pset.edit_pset", f, pset=(ps := run("pset.add_pset", f, product=w, name=n)), properties={"Valor": 1.5})
        run("pset.assign_pset", f, products=[paredes[2]], pset=ps)  # "Comum" em B e C
        run("type.assign_type", f, related_objects=paredes[1:], relating_type=tipo)
        for i in (1, 2):
            run("feature.add_feature", f, feature=(vao := cria("IfcOpeningElement", f"Vao{i}")), element=paredes[0])
            run("feature.add_filling", f, opening=vao, element=cria("IfcDoor", f"Porta{i}"))
        conj, esc = cria("IfcElementAssembly", "Conjunto"), cria("IfcStair", "Escada")
        run("spatial.assign_container", f, products=[*paredes, *f.by_type("IfcDoor"), conj], relating_structure=pav)
        run("aggregate.assign_object", f, products=[esc], relating_object=conj)
        run("aggregate.assign_object", f, products=[cria("IfcStairFlight", "Lance1"), cria("IfcStairFlight", "Lance2")], relating_object=esc)
        f.write(str(caminho))
    finally:
        ifcopenshell.guid.new = novo


def nomes(f):
    return {e.Name: e.GlobalId for e in f.by_type("IfcRoot") if e.Name}


@pytest.fixture(scope="module")
def casa(tmp_path_factory):
    R.exigir()
    p = tmp_path_factory.mktemp("f2c1") / "Casa.ifc"
    montar(p)
    valido(R.ifcopenshell.open(str(p)))  # o modelo sintético nasce válido
    return p


def abrir(caminho, **kw):  # sessão, lateral vazio e Historico real sobre o arquivo
    import ifcopenshell
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    f = ifcopenshell.open(str(caminho))
    s, lat = SessaoModelo(f), Lateral()
    x = SimpleNamespace(f=f, s=s, lat=lat, h=Historico(s, lat, **kw), g=nomes(f))
    x.foto = lambda: R.foto(f, lat)
    x.existe = lambda *ns: all(_por_nome(f, n) is not None for n in ns)
    x.desfazer = lambda: _com(s, x.h.desfazer)
    x.refazer = lambda: _com(s, x.h.refazer)
    return x


@pytest.fixture
def m(casa):  # modelo novo por caso
    x = abrir(casa)
    yield x
    x.h.encerrar()


def _por_nome(f, n):
    return next((e for e in f.by_type("IfcRoot") if e.Name == n), None)


def _com(s, fn):
    with s.escrever() as esc:
        return fn(esc)


def apagar(m, *ns):
    return _ed().apagar(m.s, m.h, [m.g.get(n, n) for n in ns])


def valido(f):  # critério 9: tipos, cardinalidade de listas e inversos (sem regras EXPRESS)
    import ifcopenshell.validate
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    erros = [x for x in log.statements if x.get("level") != "info"]
    assert not erros, erros[:5]


def test_apagaveis_regra(m):
    alvos, recusados = _ed().apagaveis(m.f, [m.g[n] for n in ("A", "A", "Porta1", "Lance1", "Terreo", "Sala", "Vao1", "Projeto", "Tipo")])
    assert sorted(alvos) == sorted(m.g[n] for n in ("A", "Porta1", "Lance1"))
    assert sorted(recusados) == sorted(m.g[n] for n in ("Terreo", "Sala", "Vao1", "Projeto", "Tipo"))


def test_parede_com_portas_um_passo(m):  # critérios 1, 7 e 9
    antes = m.foto()
    r = apagar(m, "A")
    assert r.contagem_por_classe == {"IfcWall": 1, "IfcDoor": 2} and not r.recusados
    assert {m.g[n] for n in ("A", "Porta1", "Porta2", "Vao1", "Vao2")} <= set(r.resumo.apagados)
    assert all(_por_nome(m.f, n) is None for n in ("A", "Porta1", "Porta2", "Vao1", "Vao2", "SoDeA"))
    assert not m.f.by_type("IfcRelVoidsElement") and not m.f.by_type("IfcRelFillsElement")
    valido(m.f)  # sem relação com lista vazia ou alvo apagado (o validador acusa os dois; conferido com mutantes)
    depois = m.foto()
    assert m.desfazer() is not None and not m.h.pode_desfazer, "apagar deve ser UM passo"
    assert not R.diferencas(m.foto(), antes)
    m.refazer()
    assert not R.diferencas(m.foto(), depois)


def test_porta_sozinha_fecha_o_vao(m):  # critério 2 (PO 2026-12-21 revoga P2: o vão fecha)
    r = apagar(m, "Porta1")
    assert r.contagem_por_classe == {"IfcDoor": 1}
    assert _por_nome(m.f, "Porta1") is None and _por_nome(m.f, "Vao1") is None and m.existe("A", "Porta2")
    assert len(_por_nome(m.f, "A").HasOpenings) == 1
    assert len(m.f.by_type("IfcRelFillsElement")) == 1
    valido(m.f)


def test_agregado_em_profundidade(m):  # critério 3
    antes = m.foto()
    r = apagar(m, "Conjunto")
    assert r.contagem_por_classe == {"IfcElementAssembly": 1, "IfcStair": 1, "IfcStairFlight": 2}
    assert all(_por_nome(m.f, n) is None for n in ("Conjunto", "Escada", "Lance1", "Lance2"))
    valido(m.f)
    m.desfazer()
    assert not R.diferencas(m.foto(), antes) and not m.h.pode_desfazer
    r = apagar(m, "Lance1")
    assert r.contagem_por_classe == {"IfcStairFlight": 1} and m.existe("Conjunto", "Escada", "Lance2")
    assert [e.Name for e in _por_nome(m.f, "Escada").IsDecomposedBy[0].RelatedObjects] == ["Lance2"]
    valido(m.f)


def test_pset_e_tipo_compartilhados_ficam(m):  # critério 4
    apagar(m, "B")
    c = _por_nome(m.f, "C")
    assert _por_nome(m.f, "B") is None and m.existe("Comum", "Tipo")
    assert [r.RelatingPropertyDefinition.Name for r in c.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")] == ["Comum"]
    assert c.IsTypedBy[0].RelatingType.Name == "Tipo"
    valido(m.f)


def test_recusados_nao_mexem_em_nada(m):  # critério 5
    antes, rev = m.foto(), m.h.revisao
    r = apagar(m, "Terreo", "Sala", "Vao1", "Projeto", "Tipo")
    assert r.resumo is None and not r.contagem_por_classe
    assert sorted(r.recusados) == sorted(m.g[n] for n in ("Terreo", "Sala", "Vao1", "Projeto", "Tipo"))
    assert m.h.revisao == rev and not m.h.pode_desfazer and not R.diferencas(m.foto(), antes)


def test_selecao_repetida_e_coberta(m):  # critério 6; seleção mista apaga o que pode e devolve o resto
    antes = m.foto()
    r = apagar(m, "A", "A", "Porta1", "Conjunto", "Lance1", "Terreo")
    assert r.recusados == [m.g["Terreo"]]
    assert r.contagem_por_classe == {"IfcWall": 1, "IfcDoor": 2, "IfcElementAssembly": 1, "IfcStair": 1, "IfcStairFlight": 2}
    assert m.existe("B", "C", "Terreo") and not any(m.existe(n) for n in ("A", "Porta1", "Vao2", "Conjunto", "Lance2"))
    valido(m.f)
    m.desfazer()
    assert not R.diferencas(m.foto(), antes) and not m.h.pode_desfazer


def test_renomear(m):  # critério 10
    E = _ed()
    antes = m.foto()
    r = E.renomear(m.s, m.h, m.g["A"], "  Parede nova  ")
    assert _por_nome(m.f, "Parede nova").GlobalId == m.g["A"] and m.g["A"] in r.alterados
    m.desfazer()
    assert not R.diferencas(m.foto(), antes) and not m.h.pode_desfazer
    for nome in ("", "   ", "x" * 256):
        with pytest.raises(E.NomeInvalido):
            E.renomear(m.s, m.h, m.g["A"], nome)
    assert issubclass(E.NomeInvalido, ValueError)
    assert E.renomear(m.s, m.h, m.g["Terreo"], " Terreo ") is None and not m.h.pode_desfazer, "nome igual não cria passo"
    assert E.renomear(m.s, m.h, m.g["Sala"], "x" * 255) is not None and _por_nome(m.f, "x" * 255).is_a("IfcSpace")
    assert E.renomear(m.s, m.h, m.g["Terreo"], "Pavimento 1") is not None
    m.desfazer(), m.desfazer()
    assert not R.diferencas(m.foto(), antes) and not m.h.pode_desfazer


def _segurar(s, dentro, sai):  # leitor em OUTRA thread (na mesma daria ReentradaProibida e não provaria a espera)
    with s.ler():
        dentro.set()
        sai.wait(3)


def test_modelo_ocupado_sobe_sem_travar(m):
    from openbim_app.sessao_modelo import ModeloOcupado
    E, dentro, sai = _ed(), threading.Event(), threading.Event()
    t = threading.Thread(target=lambda: _segurar(m.s, dentro, sai))
    t.start()
    try:
        dentro.wait(3)
        for chamar in (lambda: E.apagar(m.s, m.h, [m.g["A"]]), lambda: E.renomear(m.s, m.h, m.g["A"], "Z")):
            t0 = time.monotonic()
            with pytest.raises(ModeloOcupado):
                chamar()
            assert time.monotonic() - t0 < 1.5, "espera deve ser curta (0,2 s)"
    finally:
        sai.set()
        t.join()
    assert _por_nome(m.f, "A") is not None and not m.h.pode_desfazer


def operacoes(s, h, g):  # a mesma sequência no filho (com diário) e no pai (esperado)
    E = _ed()
    E.apagar(s, h, [g["A"]])
    E.renomear(s, h, g["B"], "Parede B2")
    E.apagar(s, h, [g["Conjunto"]])
    _com(s, h.desfazer)


def test_diario_recupera_apagar_e_renomear(m, casa, tmp_path):  # critério 8: filho morre com os._exit, recuperar reconstrói
    _ed()
    from openbim_app import diario as D
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(AQUI.parent / "app"), str(AQUI)]))
    r = subprocess.run([sys.executable, __file__, str(casa), str(tmp_path)], env=env, capture_output=True, text=True, timeout=120)
    linhas = r.stdout.splitlines()
    assert r.returncode == 0 and linhas and linhas[-1].startswith("diario "), r.stdout + r.stderr[-3000:]
    operacoes(m.s, m.h, m.g)
    arq, lat, avisos = D.recuperar(str(casa), linhas[-1][7:])
    assert not avisos
    dif = R.diferencas(R.foto(arq, lat), m.foto())
    assert not dif, dif[:6]


def test_tempo_no_corpus_informativo():  # critério 11: só mede (OBIM_CORPUS), nunca falha por tempo
    pasta = os.environ.get("OBIM_CORPUS") or pytest.skip("OBIM_CORPUS não definida (informativo)")
    p = max(Path(pasta).glob("*.ifc"), key=lambda p: p.stat().st_size, default=None) or pytest.skip("OBIM_CORPUS sem .ifc")
    x = abrir(p)
    w = next((w for w in x.f.by_type("IfcWall") if sum(len(o.RelatedOpeningElement.HasFillings) for o in w.HasOpenings) >= 2), None)
    w or pytest.skip(f"{p.name}: sem parede com 2 portas")
    t0 = time.monotonic()
    r = _ed().apagar(x.s, x.h, [w.GlobalId])
    print(f"\nMEDIDA F2-S01-C1: apagar 1 parede em {p.name} ({p.stat().st_size >> 20} MB): {time.monotonic() - t0:.3f} s {r.contagem_por_classe}")
    x.h.encerrar()


if __name__ == "__main__":  # o filho do critério 8: apaga, renomeia e morre sem fechar nada
    import hashlib

    import ifcopenshell
    from openbim_app import diario as D
    casa_ = sys.argv[1]
    sha = hashlib.sha256(Path(casa_).read_bytes()).hexdigest()
    d = D.Diario.abrir(D.lado_id_de(ifcopenshell.open(casa_), sha), casa_, pasta_base=sys.argv[2])
    x = abrir(casa_, codificar=D.codificar_ifc, anotar=d.anotar)
    operacoes(x.s, x.h, x.g)
    print("diario", d.caminho, flush=True)
    os._exit(0)
