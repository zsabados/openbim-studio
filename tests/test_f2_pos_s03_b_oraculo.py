"""Oraculo F2-POS-S03-B: vigia por progresso (nao por relogio total) na carga da biblioteca.

CONTRATO NOVO (a criar em app/openbim_app/viewport/viewport_qrhi/carregador.py):
    class VigiaProgresso:
        def __init__(self, limite_s, agora=time.perf_counter): ...   # `agora`: relogio injetavel
        def progresso(self): ...      # a carga avisa que andou (batimento do filho); zera a contagem
        def estourou(self) -> bool:   # True se agora() - ultimo progresso >= limite_s
    limite_s=None desliga (estourou() sempre False). A contagem comeca na criacao.
O implementador deve ligar o `_executar` ao VigiaProgresso (batimento do filho = progresso), sem mexer neste teste.
Sem sleep real: relogio e carga sao falsos.
"""
import pytest

from openbim_app.viewport.viewport_qrhi.carregador import VigiaProgresso


class Relogio:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def carga(vigia, relogio, passos, dt, avisa):
    """Roda `passos` passos de `dt` s; devolve o instante do corte ou None se terminou."""
    for _ in range(passos):
        relogio.t += dt
        if avisa:
            vigia.progresso()
        if vigia.estourou():
            return relogio.t
    return None


def test_lenta_mas_com_progresso_nao_e_cortada():
    r = Relogio()
    v = VigiaProgresso(20.0, agora=r)
    # 100 passos de 5 s = 500 s no total (muito acima do prazo de 20 s), sempre avisando
    assert carga(v, r, 100, 5.0, avisa=True) is None
    assert r.t == 500.0


def test_sem_progresso_e_cortada_no_prazo():
    r = Relogio()
    v = VigiaProgresso(20.0, agora=r)
    assert carga(v, r, 100, 5.0, avisa=False) == 20.0


def test_rapida_passa():
    r = Relogio()
    v = VigiaProgresso(20.0, agora=r)
    assert carga(v, r, 3, 1.0, avisa=False) is None


def test_prazo_conta_do_ultimo_progresso():
    r = Relogio()
    v = VigiaProgresso(20.0, agora=r)
    r.t = 15.0
    v.progresso()
    r.t = 34.9  # 19,9 s desde o progresso (34,9 s desde o inicio)
    assert not v.estourou()
    r.t = 35.0
    assert v.estourou()


def test_limite_none_desliga():
    r = Relogio()
    v = VigiaProgresso(None, agora=r)
    r.t = 1e6
    assert not v.estourou()
