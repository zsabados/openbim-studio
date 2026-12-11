# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-PORTAO-C1 (T3): pecas dificeis ficam para o fim. Filho FALSO deterministico (sem processo, sem espera real).

CONTRATO (nao mudar sem revisao Opus):
- `CarregadorMalhas._executar(est, alvo, params, ao_receber, limite)` continua sendo o unico ponto que cria filho, tanto o de
  conversao (`params` tem a chave "isolado") quanto o da caixa substituta (sem "isolado"). O teste troca esse metodo NA
  INSTANCIA por um filho falso que fala o mesmo protocolo de `processo_malhas` (fase/inicio/lote/atual/fim; caixa/fim).
- Ordem: falha (limite) de um bloco no modo normal NAO cria filho isolado na hora. GRUPO adiado = so as pendentes do bloco.
  As irmas de peca-base (familia nao None) dessas pendentes, ainda nao resolvidas, vao para ESPERA: saem da fila normal e
  NAO entram no grupo. Laco: (a) fila normal; (b) um grupo por vez em isolado/uma-peca (culpada confirmada leva as irmas,
  inclusive as em espera, para caixa); (c) acabados os grupos, as irmas que sobraram em espera voltam ao modo normal; se
  falhar, vale a mesma regra. Toda peca de bloco que nao falhou sai (lote) antes de qualquer peca adiada. Nenhum filho
  normal da fase (a) recebe peca adiada ou em espera; filho isolado/uma-peca recebe pecas de UM grupo so, nunca de espera.
- Grupos um por vez: o corte por orcamento atinge so o grupo da falha (as vizinhas dos outros grupos seguem reais).
- Adiar conta como progresso: muitos blocos seguidos falhando no modo normal NAO viram caixa pela regra das 20 falhas.
- Continuam valendo: orcamento (`_estourou`; conferido em toda falha do modo normal), caixas, familia (peca-base), cancelar,
  regra de ouro (cada peca sai uma vez: lote OU sem_malha; nenhuma perdida).
- API NOVA (a menor possivel): enquanto trata as adiadas (filho isolado ou uma-peca, inclusive na releitura do arquivo,
  fases "abrindo"/"listando"/"convertendo" do filho), `CarregadorMalhas.fase == "dificeis"`. Fora disso `fase` segue igual.
  `barra_estado.texto_etapa("dificeis", x, y, ...)` = tr("Insistindo em peças difíceis: %1 de %2 peças") com %1=x, %2=y,
  contexto "BarraEstadoStudio" (mesmo padrao de "Gerando o desenho"). desenho_pronto=True continua mandando.
  x e y = totais da carga toda (feitos/total que a MainWindow ja passa). Adaptador e MainWindow nao precisam mudar.
- Fica em aberto (nao fixado aqui): a fase mostrada durante o filho da caixa e na volta da espera (c); a ordem entre os grupos.
"""
import threading
import time
import types

import numpy as np
import pytest

from openbim_app.barra_estado import texto_etapa
from openbim_app.viewport.viewport_qrhi import carregador as cr
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, LoteMalha, ResumoCarga

FASE = "dificeis"
TEXTO = "Insistindo em peças difíceis: %1 de %2 peças"
SEG = 20.0  # espera devolvida pelo filho falso em cada limite (o limite de verdade)
MAX_CHAMADAS = 300  # trava de laco: o carregador nao pode criar filhos sem fim


def _guid(i):
    return f"G{i:021d}"  # 22 caracteres ASCII, como o GlobalId


class FilhoFalso:
    """Substitui `_executar`. Pecas ids 101..100+n; `lentas` travam (limite) em qualquer modo; `familias` id -> familia."""

    def __init__(self, n, lentas=(), familias=None, pendurar=False):
        self.ids = list(range(101, 101 + n))
        self.lentas, self.fam, self.pendurar = set(lentas), dict(familias or {}), pendurar
        self.eventos = []  # ("filho", modo, ids|None) | ("lote", ids) | ("parou", modo, id|None, bloco) | ("caixa", ids)
        self.fases = []  # (modo, fase do carregador logo depois de cada mensagem)
        self.chamadas = 0
        self.no_isolado = threading.Event()

    def instalar(self, car):
        car._executar = types.MethodType(lambda c, est, alvo, params, ao, lim: self._executar(c, params, ao), car)
        return car

    def _lote(self, ids):
        prods = [(i, _guid(i), *cr._malha_caixa(np.array([i, 0.0, 0.0]), np.array([i + 0.5, 1.0, 1.0]))) for i in ids]
        for p in prods:  # cor cinza: so a caixa substituta do carregador e laranja
            p[4][:] = cr.CINZA
        return cr.montar_lote(0, prods, np.zeros(3), 0, len(self.ids))

    def _parar(self, car, modo, atual, bloco=()):
        self.eventos.append(("parou", modo, atual, list(bloco)))
        if self.pendurar and modo != "normal":
            self.no_isolado.set()
            fim = time.perf_counter() + 10.0
            while time.perf_counter() < fim:
                car._checar()  # cancelar() levanta aqui, como no laco do _executar de verdade
                time.sleep(0.01)
            raise AssertionError("cancelar() nao chegou ao filho pendurado")
        return {"motivo": "limite", "seg": SEG}

    def _executar(self, car, params, ao):
        self.chamadas += 1
        if self.chamadas > MAX_CHAMADAS:
            raise RuntimeError(f"mais de {MAX_CHAMADAS} filhos: laco sem fim no carregador")
        car._checar()
        if "isolado" not in params:  # filho da caixa substituta
            self.eventos.append(("caixa", list(params["ids"])))
            ao("fase", "abrindo")
            for i in params["ids"]:
                ao("caixa", (i, np.array([i, 0.0, 0.0]), np.array([i + 0.5, 1.0, 1.0]), "pontos"))
            ao("fim", None)
            return None
        ids = params["ids"]
        modo = "peca" if params.get("por_peca") else "iso" if params["isolado"] else "normal"
        self.eventos.append(("filho", modo, None if ids is None else list(ids)))

        def env(tipo, dados):
            car._checar()
            fim = ao(tipo, dados)
            self.fases.append((modo, car.fase))
            return fim

        env("fase", "abrindo")
        env("fase", "listando")
        pedidos = self.ids if ids is None else [i for i in self.ids if i in set(ids)]
        tabela = [(i, _guid(i), "IfcFurnishingElement", f"p{i}", self.fam.get(i)) for i in pedidos] if ids is None else []
        env("inicio", {"total": len(pedidos), "produtos": tabela})
        if modo == "normal":
            tb = params["tamanho_bloco"]
            for k in range(0, len(pedidos), tb):
                bloco = pedidos[k:k + tb]
                env("fase", "convertendo")
                if self.lentas & set(bloco):
                    return self._parar(car, modo, None, bloco)
                env("lote", self._lote(bloco))
                self.eventos.append(("lote", bloco))
        else:
            env("fase", "convertendo")
            prontas = []
            for i in pedidos:
                if modo == "peca":
                    env("atual", i)
                if i in self.lentas:
                    return self._parar(car, modo, i if modo == "peca" else None)
                if modo == "peca":
                    env("lote", self._lote([i]))
                    self.eventos.append(("lote", [i]))
                else:
                    prontas.append(i)
            if prontas:
                env("lote", self._lote(prontas))
                self.eventos.append(("lote", prontas))
        env("fim", {"tempos": {}, "mensagens": [], "pico_memoria_mb": 0.0, "pos_emitir_mb": None})
        return None


@pytest.fixture
def excecoes_em_thread(monkeypatch):
    capturadas = []
    monkeypatch.setattr(threading, "excepthook", lambda args: capturadas.append(args))
    return capturadas


def _novo(tmp_path, filho, **kw):
    kw = {"tamanho_bloco": 10, "threads": 4, "max_espera_s": 1e9, **kw}
    return filho.instalar(CarregadorMalhas(str(tmp_path / "falso.ifc"), **kw))


def _percorrer(car, limite_s=20.0):
    lotes, fim = [], time.perf_counter() + limite_s
    car.iniciar()
    while time.perf_counter() < fim:
        x = car.obter(timeout=0.05)
        if isinstance(x, ResumoCarga):
            return lotes, x
        if isinstance(x, LoteMalha):
            lotes.append(x)
    car.cancelar()
    raise AssertionError("carga nao terminou no tempo (laco?)")


def _ids_lote(lt):
    return [int(i) for i in lt.objetos["id_step"]]


def _regra_de_ouro(filho, lotes, r):
    """Cada peca sai uma vez (lote) ou vai para sem_malha; nenhuma perdida, nenhuma resolvida duas vezes."""
    assert r.estado == "concluido" and r.erro is None, f"estado {r.estado}: {r.erro}"
    vistos = [i for lt in lotes for i in _ids_lote(lt)]
    assert len(vistos) == len(set(vistos)), "peca entregue duas vezes"
    sem = [s[0] for s in r.sem_malha]
    assert not set(sem) & set(vistos) and len(sem) == len(set(sem)), "peca em lote e em sem_malha, ou duas vezes em sem_malha"
    assert set(vistos) | set(sem) == set(filho.ids), f"pecas perdidas: {sorted(set(filho.ids) - set(vistos) - set(sem))}"
    assert r.produtos_com_malha + len(r.sem_malha) == r.produtos_total == len(filho.ids)


def _blocos(filho, tb=10):
    return [filho.ids[k:k + tb] for k in range(0, len(filho.ids), tb)]


def _filhos(filho):
    return [(k, e[1], e[2]) for k, e in enumerate(filho.eventos) if e[0] == "filho"]


def _simp(r):
    return {s[0]: s[4] for s in r.simplificadas}


# ---------- ordem ----------
def test_resto_do_modelo_sai_antes_de_qualquer_filho_isolado(tmp_path, excecoes_em_thread):
    """Caso do portao: 3 pecas lentas em blocos diferentes (1, 3, 5 de 6). O modo normal passa por TODOS os blocos antes de
    insistir nas adiadas; as adiadas (de varios blocos) so vao a filho isolado/uma-peca; nenhuma peca perdida ou repetida."""
    lentas = {103, 125, 147}
    filho = FilhoFalso(60, lentas)
    car = _novo(tmp_path, filho)
    lotes, r = _percorrer(car)
    assert car.aguardar(5.0) and excecoes_em_thread == []
    _regra_de_ouro(filho, lotes, r)
    b = _blocos(filho)
    adiadas, resto = set(b[0] + b[2] + b[4]), set(b[1] + b[3] + b[5])
    fs = _filhos(filho)
    isol = [k for k, modo, _ in fs if modo != "normal"]
    assert isol, "as adiadas tinham de passar por filho isolado/uma-peca"
    assert max(k for k, modo, _ in fs if modo == "normal") < min(isol), f"filho normal depois de filho isolado: {[(m, k) for k, m, _ in fs]}"
    for _, modo, ids in fs:
        if modo != "normal":
            assert set(ids) <= adiadas, f"filho {modo} recebeu peca que nao foi adiada: {sorted(set(ids) - adiadas)}"
            assert sum(bool(set(ids) & set(bl)) for bl in b) == 1, f"filho {modo} misturou grupos: {ids}"
    falhos = set()  # nenhum filho normal recebe de novo peca de bloco que ja falhou
    for k, modo, ids in fs:
        if modo != "normal":
            continue
        assert not falhos & set(ids or []), f"filho normal {k} recebeu de novo pecas adiadas: {sorted(falhos & set(ids))}"
        prox = next((e for e in filho.eventos[k + 1:] if e[0] in ("parou", "filho")), None)
        if prox and prox[0] == "parou":
            falhos |= set(prox[3])
    assert falhos == adiadas, f"blocos que falharam no modo normal: {sorted(falhos)}"
    ordem = [i for lt in lotes for i in _ids_lote(lt)]  # a fila e FIFO: ordem de saida = ordem de producao
    ultima_resto = max(ordem.index(i) for i in resto)
    primeira_adiada = min(ordem.index(i) for i in adiadas)
    assert ultima_resto < primeira_adiada, "peca de bloco adiado saiu antes do resto do modelo"
    assert set(_simp(r)) == lentas and all("limite" in m for m in _simp(r).values()), _simp(r)
    assert r.produtos_com_malha == 60 and r.sem_malha == []


def test_todos_os_blocos_falham_termina_sem_erro(tmp_path, excecoes_em_thread):
    """Nenhum bloco normal passa: todas as pecas sao adiadas; a carga conclui, cada peca uma vez, so as lentas viram caixa."""
    lentas = {101, 115, 116, 129}
    filho = FilhoFalso(30, lentas)
    lotes, r = _percorrer(_novo(tmp_path, filho))
    _regra_de_ouro(filho, lotes, r)
    assert excecoes_em_thread == []
    assert set(_simp(r)) == lentas
    fs = _filhos(filho)
    assert [m for _, m, _ in fs][:3] == ["normal"] * 3, f"os 3 blocos tinham de ser tentados no modo normal primeiro: {fs}"


# ---------- o que continua valendo ----------
def test_irmas_vao_para_espera_e_caixa_com_a_culpada(tmp_path):
    """103 (lenta, bloco 1) tem irmas da mesma peca-base: 125 (lenta, bloco 3) e 155 (NAO lenta, bloco 6). A falha do bloco 1
    adia SO o bloco 1; as irmas vao para espera (saem da fila normal, o bloco 3 passa sem a 125, e nao entram no grupo).
    So a 103 passa por espera no modo uma-peca; as irmas viram caixa 'mesma peca-base' sem nova tentativa."""
    lentas, irmas = {103, 125}, {125, 155}
    filho = FilhoFalso(60, lentas, familias={103: 7, 125: 7, 155: 7})
    lotes, r = _percorrer(_novo(tmp_path, filho))
    _regra_de_ouro(filho, lotes, r)
    for k, modo, ids in _filhos(filho)[1:]:
        assert not irmas & set(ids), f"irma em espera foi a um filho {modo} ({k}): {sorted(irmas & set(ids))}"
        if modo != "normal":
            assert set(ids) <= set(range(101, 111)), f"grupo cresceu alem do bloco: {ids}"
    paradas = [e for e in filho.eventos if e[0] == "parou"]
    assert [e[1] for e in paradas].count("normal") == 1, f"a irma lenta fez outro bloco falhar no modo normal: {paradas}"
    assert [e[1] for e in paradas].count("peca") == 1, f"irma de peca confirmada foi tentada de novo: {paradas}"
    s = _simp(r)
    assert set(s) == {103} | irmas and "limite" in s[103] and all("mesma peça-base" in s[i] for i in irmas), s
    assert not set(s) & (set(range(121, 131)) - {125}), "vizinhas da irma viraram caixa"


def test_espera_volta_ao_modo_normal_e_falha_vale_a_mesma_regra(tmp_path):
    """104 (bloco 1, nao lenta, peca-base 8) e vizinha da lenta 103 (sem peca-base). Irmas da 104: 155 (normal) e 156 (lenta),
    no bloco 6: vao para espera. A culpada 103 nao tem irmas, entao a espera sobra; acabados os grupos ela volta ao modo
    normal, falha pela 156, vira grupo e so a 156 vira caixa; 104 e 155 saem reais."""
    filho = FilhoFalso(60, {103, 156}, familias={104: 8, 155: 8, 156: 8})
    lotes, r = _percorrer(_novo(tmp_path, filho))
    _regra_de_ouro(filho, lotes, r)
    fs = _filhos(filho)
    modos = [m for _, m, _ in fs]
    primeiro_iso = next(k for k, m in enumerate(modos) if m != "normal")
    volta = [(k, ids) for k, (_, m, ids) in enumerate(fs) if m == "normal" and k > primeiro_iso]
    assert volta, f"a espera nao voltou ao modo normal: {modos}"
    assert set(volta[0][1]) == {155, 156}, f"a volta ao modo normal tinha de levar so a espera: {volta[0][1]}"
    assert all(m != "normal" for m in modos[primeiro_iso:volta[0][0]]), "espera voltou antes de acabarem os grupos"
    for k, ids in volta:
        assert set(ids) <= {155, 156}
    depois = [ids for k, (_, m, ids) in enumerate(fs) if m != "normal" and k > volta[0][0]]
    assert depois and all(set(ids) <= {155, 156} for ids in depois), f"falha na volta nao virou grupo: {fs}"
    assert {i: m for i, m in _simp(r).items()}.keys() == {103, 156} and all("limite" in m for m in _simp(r).values())


def test_orcamento_de_espera_conferido_no_modo_normal(tmp_path):
    """max_espera_s=50, cada limite 20 s: o 3o e o 4o bloco com lenta estouram o orcamento ja no modo normal e viram caixa
    inteiros de uma vez; blocos sem lenta seguem reais."""
    lentas = {103, 113, 123, 133}
    filho = FilhoFalso(60, lentas)
    lotes, r = _percorrer(_novo(tmp_path, filho, max_espera_s=50.0))
    _regra_de_ouro(filho, lotes, r)
    b, s = _blocos(filho), _simp(r)
    for bl in (b[2], b[3]):
        assert all(s.get(i) == cr.MOTIVO_CORTE for i in bl), f"bloco {bl[0]}..{bl[-1]} tinha de ser cortado inteiro: {s}"
    assert lentas <= set(s)
    assert not set(s) & set(b[4] + b[5]), "bloco sem lenta virou caixa"


def test_orcamento_de_pecas_grupo_por_grupo(tmp_path):
    """max_pecas_condenadas=1, 4 grupos (blocos 1, 2, 3, 5): 2 confirmadas por limite; os grupos seguintes cortados INTEIROS;
    nos grupos confirmados as vizinhas seguem reais (o corte nao engole outro grupo); blocos sem lenta seguem reais."""
    lentas = {103, 113, 123, 143}
    filho = FilhoFalso(60, lentas)
    lotes, r = _percorrer(_novo(tmp_path, filho, max_pecas_condenadas=1))
    _regra_de_ouro(filho, lotes, r)
    b, s = _blocos(filho), _simp(r)
    assert lentas <= set(s)
    confirmadas = {i for i, m in s.items() if "limite" in m}
    assert len(confirmadas) == 2, s
    grupos = [b[0], b[1], b[2], b[4]]
    for g in grupos:
        cortadas = {i for i in g if s.get(i) == cr.MOTIVO_CORTE}
        if cortadas:
            assert cortadas == set(g), f"corte parcial do grupo {g[0]}..{g[-1]}: {sorted(cortadas)}"
        else:
            assert set(g) & set(s) == set(g) & confirmadas, f"vizinha de grupo confirmado virou caixa: {s}"
    assert sum(all(s.get(i) == cr.MOTIVO_CORTE for i in g) for g in grupos) == 2
    assert not set(s) & set(b[3] + b[5])


def test_muitos_blocos_seguidos_falhando_nao_viram_caixa_pela_regra_das_20(tmp_path):
    """25 blocos seguidos, cada um com 1 lenta: no modo normal nenhum entrega nada, mas adiar conta como progresso; nenhuma
    peca e cortada, so as lentas viram caixa (por limite) e as vizinhas saem reais."""
    lentas = set(range(101, 151, 2))
    filho = FilhoFalso(50, lentas)
    lotes, r = _percorrer(_novo(tmp_path, filho, tamanho_bloco=2, max_pecas_condenadas=1000), limite_s=40.0)
    _regra_de_ouro(filho, lotes, r)
    s = _simp(r)
    assert cr.MOTIVO_CORTE not in s.values(), "a regra das 20 falhas cortou pecas"
    assert set(s) == lentas and all("limite" in m for m in s.values())
    assert [m for _, m, _ in _filhos(filho)][:25] == ["normal"] * 25


def test_cancelar_durante_as_adiadas(tmp_path, excecoes_em_thread):
    filho = FilhoFalso(60, {103, 147}, pendurar=True)
    car = _novo(tmp_path, filho)
    car.iniciar()
    assert filho.no_isolado.wait(10.0), "nao chegou ao tratamento das adiadas"
    n = filho.chamadas
    t = time.perf_counter()
    car.cancelar()
    assert car.aguardar(2.0) and time.perf_counter() - t < 2.0
    saida = []
    while (x := car.obter(timeout=0.2)) is not None:
        saida.append(x)
    assert len(saida) == 1 and isinstance(saida[0], ResumoCarga) and saida[0].estado == "cancelado"
    assert filho.chamadas == n, "filho criado depois do cancelamento"
    assert excecoes_em_thread == []


# ---------- barra de estado ----------
def test_fase_dificeis_durante_as_adiadas_inclusive_na_releitura(tmp_path):
    filho = FilhoFalso(60, {103, 125, 147})
    lotes, r = _percorrer(_novo(tmp_path, filho))
    _regra_de_ouro(filho, lotes, r)
    isol = [f for m, f in filho.fases if m != "normal"]
    normais = [f for m, f in filho.fases if m == "normal"]
    assert isol and all(f == FASE for f in isol), f"fase durante as adiadas: {sorted(set(isol), key=str)}"
    assert FASE not in normais and {"abrindo", "listando", "convertendo"} <= set(normais)


def test_texto_etapa_dificeis():
    assert texto_etapa(FASE, 5250, 14810, projeto_pronto=False, desenho_pronto=False) == \
        "Insistindo em peças difíceis: 5250 de 14810 peças"
    assert texto_etapa(FASE, 1, 2, projeto_pronto=True, desenho_pronto=True) == "Montando a árvore"
    assert texto_etapa("convertendo", 3, 9, projeto_pronto=False, desenho_pronto=False) == "Gerando o desenho: 3 de 9 peças"


def test_texto_etapa_dificeis_passa_pela_traducao(monkeypatch):
    from openbim_app import barra_estado as be
    pedidos = []
    monkeypatch.setattr(be.QCoreApplication, "translate", staticmethod(lambda ctx, s, *a: pedidos.append((ctx, s)) or "T %1/%2"))
    assert texto_etapa(FASE, 4, 8, projeto_pronto=False, desenho_pronto=False) == "T 4/8"
    assert ("BarraEstadoStudio", TEXTO) in pedidos
