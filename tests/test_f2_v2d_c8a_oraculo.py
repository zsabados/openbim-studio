# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8a, parte a (Opus; so o autor do oraculo edita): desenho completo em segundo plano sem corrida.
API em docs/state/reports/F2-V2D/C8a-api-oraculo.md: GerenteDesenho.pedir("planta", ifc, vista, *, leitura=sessao.ler, revisao=R).
  leitura(espera=s) so na thread de fundo: janela 1 = selecao + chave + preparar (IFC reduzido) numa janela so; 1 janela por peca
  pesada do refino (chave + preparar); solta antes do filho; espera em passos (ModeloOcupado -> de novo) olhando o cancelamento.
Parte a: criterios 1, 2, 3 e 8 e cancelar na espera. auxiliar.executar vira filho falso (thread do gerente, guarda o IFC reduzido).
Hoje: falha porque pedir nao aceita `leitura` (vai a gerar_planta(**opcoes) -> TypeError -> sinal falhou)."""
import shutil
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import ifcopenshell
import pytest
import s06_t07_aux as S7
from PySide6.QtCore import QCoreApplication
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, plantas

ESPERA_EDICAO = 0.2  # escrever(espera=0.2) da edicao (spec §6.3)


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def aguardar(cond, limite=10.0):
    fim = time.monotonic() + limite
    while not cond() and time.monotonic() < fim:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    QCoreApplication.processEvents()
    return bool(cond())


class Sonda:
    """Provedor de leitura do teste (embrulha SessaoModelo.ler, mede cada janela) e sonda de leitura do ifc fora da trava."""

    def __init__(self, s):
        self.s, self.local, self.trava = s, threading.local(), threading.Lock()
        self.n, self.janelas, self.fora, self.fases = 0, [], [], []  # janelas: (id, s); fases: (nome, id da janela ou None)
        self.pausa = None  # (entrou, soltar): a janela 1 para la dentro ate o teste soltar
        self.erro = None  # excecao que o provedor levanta
        self.cms = []  # referencia forte: trava esquecida nao e solta pelo coletor de lixo

    def janela(self):
        return getattr(self.local, "janela", None)

    def leitura(self, espera=None):
        self.cms.append(self._leitura(espera))
        return self.cms[-1]

    @contextmanager
    def _leitura(self, espera):
        if self.erro is not None:
            raise self.erro
        with self.s.ler(espera=espera) as arq:
            with self.trava:
                self.n += 1
                jid = self.n
            self.local.janela, t0 = jid, time.perf_counter()
            try:
                if self.pausa is not None and jid == 1:
                    self.pausa[0].set()
                    self.pausa[1].wait(5)
                yield arq
            finally:
                dt, self.local.janela = time.perf_counter() - t0, None
                with self.trava:
                    self.janelas.append((jid, dt))

    @contextmanager
    def escrever(self, espera=None):
        with self.s.escrever(espera=espera) as esc:
            self.local.janela = -1
            try:
                yield esc
            finally:
                self.local.janela = None

    def instalar(self, mp):
        """Conta acesso ao ifc (arquivo e entidades) feito fora de ler()/escrever() por thread que nao e a do teste,
        e grava em que janela rodam selecionar, CacheDesenho.chave e auxiliar.preparar."""
        from openbim_app.desenho import auxiliar, selecao
        from openbim_app.desenho.cache import CacheDesenho
        principal = threading.main_thread()

        def contar(cls, nome):
            orig = getattr(cls, nome)

            def f(obj, *a, **k):
                if threading.current_thread() is not principal and self.janela() is None:
                    with self.trava:
                        self.fora.append((nome, a[0] if a and isinstance(a[0], (str, int)) else ""))
                return orig(obj, *a, **k)
            mp.setattr(cls, nome, f)

        for nome in ("by_id", "by_guid", "by_type", "traverse", "get_inverse", "write"):
            contar(ifcopenshell.file, nome)
        for nome in ("__getattr__", "is_a", "get_info"):
            contar(ifcopenshell.entity_instance, nome)

        def fase(dono, nome):
            orig = getattr(dono, nome)

            def f(*a, **k):
                with self.trava:
                    self.fases.append((nome, self.janela()))
                return orig(*a, **k)
            mp.setattr(dono, nome, f)

        fase(selecao, "selecionar")
        fase(CacheDesenho, "chave")
        fase(auxiliar, "preparar")


class Filho:
    """Troca auxiliar.executar: roda na thread do gerente (fora da trava, se certo), guarda a copia do IFC reduzido e responde."""

    def __init__(self, sonda, pasta):
        self.sonda, self.pasta = sonda, pasta
        self.chamadas = []  # dicts: op, dentro (thread com a trava?), leitores, copia, elementos
        self.portoes = []  # um Event por pedido principal, na ordem; sem portao responde na hora
        self.entrou = threading.Event()
        self.pesados = []  # [(guid, id)] devolvidos como pesados -> refino
        self.acao = None  # roda no filho do pedido principal, antes de responder
        self.erro = None

    def principais(self):
        return [c for c in self.chamadas if c["op"] == "desenho"]

    def __call__(self, prep, *, limite_s=None, cancelar=None, executor=None, previa=None, filho=None):
        from openbim_app.desenho.auxiliar import DesenhoCancelado
        p = prep.pedido
        copia = self.pasta / f"reduzido_{len(self.chamadas)}.ifc"
        shutil.copyfile(p["arquivo"], copia)
        self.chamadas.append(dict(op=p.get("op"), dentro=self.sonda.janela() is not None, copia=copia,
                                  leitores=self.sonda.s.estado()["leitores"], elementos=[e[1] for e in p.get("elementos", ())]))
        if p.get("op") == "peca_visivel":
            g = p["elementos"][0][1]
            return {"ok": True, "grupo": f'<g ifc:guid="{g}"><path d="M0,0 L1,1"/></g>', "tempos": {}}
        k = len(self.principais()) - 1
        portao = self.portoes[k] if k < len(self.portoes) else None
        self.entrou.set()
        while portao is not None and not portao.wait(0.02):
            if cancelar is not None and cancelar.is_set():
                raise DesenhoCancelado("cancelado no filho")
        if self.acao is not None:
            self.acao()
        if self.erro is not None:
            raise self.erro
        return {"ok": True, "svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>', "n_paths": 0, "tempos": {}, "caixas": [],
                "pesados": [{"guid": g, "id": i, "faces": 10 + j} for j, (g, i) in enumerate(self.pesados)]}


def montar_pequena():
    """Casa IFC4 em mm: 3 paredes e 1 movel (caixas cruas) no Terreo, com a vista de planta do projeto novo."""
    from openbim_app.sessao_modelo import SessaoModelo
    f = casa("IFC4", "MILLIMETRE")
    n = nivel(f, "Térreo")
    pecas = [S7.caixa(f, "IfcWall", f"P{i}", 1000.0 * i, 0.0, 0.0, 150.0, 4000.0, 2800.0) for i in range(3)]
    pecas.append(S7.caixa(f, S7.MOVEL[f.schema], "M", 500.0, 500.0, 0.0, 800.0, 400.0, 700.0))
    S7.conter(f, n, *pecas)
    return SimpleNamespace(f=f, s=SessaoModelo(f), vista=plantas(f, n)[0].GlobalId, pecas=pecas)


def x_de(e):
    return float(e.ObjectPlacement.RelativePlacement.Location.Coordinates[0])


def x_na_copia(copia, guid):
    return x_de(ifcopenshell.open(str(copia)).by_guid(guid))


def mover(w, e, dx, espera=ESPERA_EDICAO):
    with w.sonda.escrever(espera=espera):
        loc = e.ObjectPlacement.RelativePlacement.Location
        c = loc.Coordinates
        loc.Coordinates = (c[0] + dx, c[1], c[2])


def preparar_mundo(m, tmp_path, monkeypatch):
    from openbim_app.desenho import auxiliar
    from openbim_app.desenho.cache import CacheDesenho
    from openbim_app.desenho.gerente import GerenteDesenho
    sonda = Sonda(m.s)
    filho = Filho(sonda, tmp_path)
    monkeypatch.setattr(auxiliar, "executar", filho)
    g = GerenteDesenho(cache=CacheDesenho(tmp_path / "cache"), filho_persistente=False)
    prontos, falhas = [], []
    g.pronto.connect(lambda c, d: prontos.append((c, d)))
    g.falhou.connect(lambda c, e: falhas.append((c, e)))
    return SimpleNamespace(**vars(m), sonda=sonda, filho=filho, g=g, prontos=prontos, falhas=falhas, mp=monkeypatch,
                           pedir=lambda rev=1, **kw: g.pedir("planta", m.f, m.vista, leitura=sonda.leitura, revisao=rev, **kw))


@pytest.fixture
def mundo(app, tmp_path, monkeypatch):
    w = preparar_mundo(montar_pequena(), tmp_path, monkeypatch)
    yield w
    for ev in w.filho.portoes:
        ev.set()
    w.g.fechar()


def chegou(w, n=1, limite=10.0):
    return aguardar(lambda: len(w.prontos) >= n or w.falhas, limite) and not w.falhas


def test_1_edicao_durante_o_calculo_do_filho_passa(mundo):  # criterios 1 e 8
    w, ev = mundo, threading.Event()
    w.filho.portoes.append(ev)
    w.pedir(rev=1)
    assert aguardar(w.filho.entrou.is_set), f"o filho nao foi chamado (falhas: {w.falhas})"
    c = w.filho.chamadas[0]
    assert not c["dentro"] and c["leitores"] == 0, "o filho calcula com a trava de leitura presa (criterio 8)"
    mover(w, w.pecas[0], 500.0)  # ModeloOcupado aqui = criterio 1 quebrado
    ev.set()
    assert chegou(w), w.falhas
    assert w.prontos[0][1]["revisao"] == 1


def test_2_edicao_na_janela_espera_e_o_pedido_seguinte_ve_o_estado_novo(mundo):  # criterio 2; completo repara o parcial perdido
    w, entrou, soltar = mundo, threading.Event(), threading.Event()
    alvo = w.pecas[0]
    g, x0 = alvo.GlobalId, x_de(alvo)
    w.sonda.pausa = (entrou, soltar)
    w.pedir(rev=1)
    assert aguardar(lambda: entrou.is_set() or w.falhas) and entrou.is_set(), f"o gerente nao entrou na trava (falhas: {w.falhas})"
    res = {}

    def editar():
        try:
            mover(w, alvo, 500.0)
            res["ok"] = True
        except Exception as e:  # ModeloOcupado: a janela passou de 0,2 s ou nao soltou
            res["erro"] = e
    t = threading.Thread(target=editar)
    t.start()
    time.sleep(0.05)
    assert not res, "a edicao entrou com o gerente lendo"
    soltar.set()
    t.join(5)
    assert res.get("ok"), f"a edicao nao passou depois da janela: {res.get('erro')!r}"
    assert chegou(w), w.falhas
    assert x_na_copia(w.filho.principais()[0]["copia"], g) == pytest.approx(x0), \
        "o pedido 1 misturou estados: a edicao entrou entre a selecao e o IFC reduzido (janela 1 tem de ser uma so)"
    w.pedir(rev=2)  # sem invalidar: o completo le o estado atual (repara lote parcial perdido no C7)
    assert chegou(w, 2), w.falhas
    assert x_na_copia(w.filho.principais()[1]["copia"], g) == pytest.approx(x0 + 500.0)
    assert [d["revisao"] for _, d in w.prontos] == [1, 2]


def test_3_nenhuma_leitura_do_ifc_fora_da_trava(mundo):  # criterio 3, com refino de 2 pecas pesadas
    w = mundo
    w.filho.pesados = [(e.GlobalId, e.id()) for e in w.pecas[:2]]
    w.sonda.instalar(w.mp)
    w.pedir(rev=1)
    assert chegou(w, limite=20), w.falhas
    assert w.sonda.fora == [], f"{len(w.sonda.fora)} leituras do ifc fora da trava, ex.: {w.sonda.fora[:8]}"
    assert all(not c["dentro"] for c in w.filho.chamadas), "filho chamado com a trava presa"
    fases = w.sonda.fases
    assert all(j is not None for _, j in fases), f"fase fora da trava: {fases}"
    assert [n for n, _ in fases] == ["selecionar", "chave", "preparar"] + ["chave", "preparar"] * 2, fases
    j1 = fases[0][1]
    assert fases[1][1] == fases[2][1] == j1, "selecao, chave e IFC reduzido do pedido tem de sair da MESMA janela"
    refino = [j for _, j in fases[3:]]
    assert refino[0] == refino[1] != refino[2] == refino[3] and j1 not in refino, f"1 janela por peca do refino: {fases}"
    assert w.prontos[0][1]["tempos"]["trava_n"] == w.sonda.n == 3


def test_4_cancelar_na_espera_da_trava_sai_logo(mundo):
    w, tem, sair = mundo, threading.Event(), threading.Event()

    def segurar():
        with w.sonda.escrever():
            tem.set()
            sair.wait(5)
    tw = threading.Thread(target=segurar)
    tw.start()
    assert tem.wait(5)
    antes = set(threading.enumerate())
    chave = w.pedir(rev=1)
    novas = [t for t in set(threading.enumerate()) - antes]
    time.sleep(0.15)
    assert novas and all(t.is_alive() for t in novas), f"o pedido devia estar esperando a trava (falhas: {w.falhas})"
    w.g.cancelar(chave)
    fim = time.monotonic() + 0.5
    while any(t.is_alive() for t in novas) and time.monotonic() < fim:
        time.sleep(0.01)
    vivas = [t for t in novas if t.is_alive()]
    sair.set()
    tw.join(5)
    aguardar(lambda: False, 0.3)
    assert not vivas, "a thread do pedido nao saiu da espera da trava em 0,5 s depois de cancelar (espera sem passo?)"
    assert w.sonda.n == 0 and w.filho.chamadas == [] and not w.prontos and not w.falhas, (w.sonda.n, w.falhas)
