"""Oraculo F2-POS-S03-B3: prazo absoluto por peca (batimento nao salva peca travada no C++ com o GIL solto).

CONTRATO NOVO:
  carregador.py: TETO_FATOR = 6 (constante do modulo, lida A CADA `_executar`, injetavel por monkeypatch).
  `_executar`: (1) progresso real = qualquer mensagem do filho EXCETO "batimento". (2) O batimento renova so o prazo curto
    do silencio (limite() = `limite_peca_s` na conversao), NUNCA o teto. (3) Teto = TETO_FATOR * limite() contado do inicio
    ou do ultimo progresso real: passou dele sem progresso real -> {"motivo": "limite", "seg": s}, mesmo com batimento, com
    `seg` = segundos desde o ultimo progresso real (e o que soma em est["espera"] no caminho de corte/condenacao de hoje).
    limite() None desliga os dois prazos. (4) `_maior_gap` e `_reg["max_silencio_s"]` medem o silencio entre mensagens
    REAIS: o batimento nao e amostra nem zera a contagem.
  processo.py: (5) `iniciar_batimento(...)` -> parar(): set + join COM timeout (~2 s); nao trava se `enviar` esta bloqueado
    (pipe cheio). (6) Controles: mudo e cortado no prazo curto; lenta com mensagens reais nao e cortada; batimento + 1
    mensagem real a cada < teto nao e cortada.
Duble: filho = thread, canal real, tempo real curto (limite 0,3 s; TETO_FATOR 3 -> teto 0,9 s).
"""
import threading
import time

from openbim_app.viewport.viewport_qrhi import carregador as mc
from test_f2_pos_s03_b2_oraculo import _ctx_falso, _est

LIM, FATOR = 0.3, 3


def _rodar(monkeypatch, passos, total, fator=FATOR, lim=LIM):
    """Filho duble: `passos` = [(periodo_s, mensagem)]; manda cada mensagem em t=0 e a cada periodo ate `total` s ou ate ser morto."""
    morto = threading.Event()
    _ctx_falso(monkeypatch, morto)
    monkeypatch.setattr(mc, "TETO_FATOR", fator, raising=False)
    c, est = mc.CarregadorMalhas("x.ifc"), _est()

    def filho(tx, params):
        t0, prox = time.perf_counter(), [0.0] * len(passos)
        try:
            while not morto.wait(0.01) and time.perf_counter() - t0 < total:
                for k, (p, m) in enumerate(passos):
                    if time.perf_counter() - t0 >= prox[k]:
                        tx.send(m(time.perf_counter() - t0))
                        prox[k] += p
            if not morto.is_set():
                tx.send(("fim", None))
        except (OSError, EOFError, BrokenPipeError):
            pass
    t0 = time.perf_counter()
    r = c._executar(est, filho, {}, lambda t, d: t == "fim" or c._tratar(t, d, est), lambda: lim)
    return r, time.perf_counter() - t0, c


BAT = (0.05, lambda s: ("batimento", None))
REAL = lambda p: (p, lambda s: ("feitos", int(s * 1000)))


def test_teto_fator_padrao_6():
    assert mc.TETO_FATOR == 6


# (2)(3) travada no C++: so batimento -> cortada no teto, com `seg` contado do ultimo progresso real
def test_so_batimento_e_cortada_no_teto(monkeypatch):
    r, dt, _c = _rodar(monkeypatch, [BAT], total=4.0)
    assert r is not None and r["motivo"] == "limite", "peca so com batimento nunca foi cortada"
    assert 0.85 <= dt < 2.5 and r["seg"] >= 0.85


# (4) medidas ignoram o batimento: 0,6 s so de batimento entre duas mensagens reais = silencio de ~0,6 s
def test_medidas_de_silencio_ignoram_batimento(monkeypatch):
    bloco = (10.0, lambda s: ("bloco", {"t": time.time(), "rss_mb": 100.0}))
    r, _dt, c = _rodar(monkeypatch, [bloco, BAT, REAL(0.6)], total=0.65, fator=6)
    assert r is None
    assert c._maior_gap >= 0.5 and c._reg is not None and c._reg["max_silencio_s"] >= 0.5


# (6) controles
def test_mudo_cortado_no_prazo_curto(monkeypatch):
    r, dt, _c = _rodar(monkeypatch, [], total=4.0, fator=10)  # teto 3 s: o corte vem do prazo curto
    assert r["motivo"] == "limite" and 0.25 <= dt < 2.0 and r["seg"] >= 0.25


def test_lenta_com_mensagens_reais_nao_e_cortada(monkeypatch):
    r, dt, _c = _rodar(monkeypatch, [REAL(0.1)], total=1.6)
    assert r is None and dt >= 1.5


def test_batimento_e_real_a_cada_menos_que_teto_nao_e_cortada(monkeypatch):
    r, dt, _c = _rodar(monkeypatch, [BAT, REAL(0.6)], total=2.5, fator=6)  # 0,6 s > prazo curto 0,3 s, < teto 1,8 s
    assert r is None and dt >= 2.4


def test_limite_none_desliga_os_dois_prazos(monkeypatch):
    r, dt, _c = _rodar(monkeypatch, [BAT], total=0.8, lim=None)
    assert r is None and dt >= 0.75


# (5) parar() nao trava com enviar bloqueado (pipe cheio)
def test_parar_batimento_nao_trava_com_envio_bloqueado():
    from obim_geometria.processo import iniciar_batimento
    solta, entrou = threading.Event(), threading.Event()
    parar = iniciar_batimento(lambda t, d: (entrou.set(), solta.wait(20)), 0.01)
    try:
        assert entrou.wait(5)
        aux = threading.Thread(target=parar, daemon=True)
        t0 = time.perf_counter()
        aux.start()
        aux.join(6)
        assert not aux.is_alive() and time.perf_counter() - t0 < 4, "parar() travou no join"
    finally:
        solta.set()
