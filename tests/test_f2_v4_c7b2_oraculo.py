# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C7b-2 (T3): leitura de materiais na LigacaoPlanta.

Mapa de mutantes mortos:
- M1 leitura fora do fio de fundo (tela / aplicar / passo): test_06, test_07, test_13
- M2 leitura fora de sessao.ler: test_06
- M3 aplicar nao tira remover antes de update: test_04, test_05
- M4 aplicar substitui dict inteiro em vez de update: test_10, test_11
- M5 peca sem material omitida em vez de chave None: test_02
- M6 excecao em materiais_das_pecas derruba o calculo: test_09
- M7 calculo velho (gl) ainda atualiza materiais: test_08
- M8 _ao_limpar nao zera materiais: test_10
- M9 chamada por peca (N vezes) em vez de lote: test_06
"""
from __future__ import annotations

import contextlib
import threading
import time

from openbim_app.planta2d import ligacao, materiais
from test_f2_v2d_c7_oraculo import abrir, mover, parede
from test_f2_v2d_c8c_oraculo import (  # noqa: F401
    _pastas_isoladas,
    erros,
    janela8,
)
from test_f2_v4_c14_oraculo_a import t14  # noqa: F401


def _capturar_calculo(lig, monkeypatch):
    """Registra os Calculos entregues a lig.aplicar sem alterar o comportamento."""
    vistos = []
    orig = lig.aplicar

    def embrulho(calc):
        vistos.append(calc)
        return orig(calc)

    monkeypatch.setattr(lig, "aplicar", embrulho)
    return vistos


def _trocar(c, **kw):
    return c._replace(**kw)


def _sem_materiais(calc):
    """Reconstroi Calculo omitindo o campo materiais (compatibilidade)."""
    return ligacao.Calculo(**{k: v for k, v in calc._asdict().items() if k != "materiais"})


def test_01_abrir_duas_paredes(t14, erros):
    """(a) 2 paredes reais: lig.materiais bate com materiais_das_pecas sob ler."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    assert set((g1, g2)).issubset(lig.materiais.keys())
    with t14.w.projeto.sessao.ler() as a:
        esperado = {
            g: materiais.materiais_das_pecas(a, [g])[g] for g in (g1, g2)
        }
    for g in (g1, g2):
        assert lig.materiais[g] == esperado[g]
        assert lig.material_de(g) == esperado[g]
        camadas = lig.materiais[g][2]
        assert len(camadas) == 1
        assert "Bloco cerâmico" in camadas[0][0]
    assert not erros


def test_02_peca_sem_material(t14, monkeypatch, erros):
    """(b) Mata M5: peca sem material fica como chave com valor None."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")
    orig = materiais.materiais_das_pecas

    def falso(ifc, guids):
        out = orig(ifc, guids)
        if g1 in out:
            out[g1] = None
        return out

    monkeypatch.setattr(materiais, "materiais_das_pecas", falso)
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    assert g1 in lig.materiais
    assert lig.materiais[g1] is None
    assert lig.material_de(g1) is None
    assert lig.material_de(g2) is not None
    assert "guid-inexistente" not in lig.materiais
    assert lig.material_de("guid-inexistente") is None
    assert not erros


def test_03_nivel_vazio(t14, erros):
    """(c) Planta sem pecas: lig.materiais vazio e sem excecao."""
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    assert lig.materiais == {}
    assert not erros


def test_04_trocar_material_parede(t14, monkeypatch, erros):
    """(d) Mata M3: peca refeita com novo material substitui o antigo sem duplicar."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    antes_g2 = lig.material_de(g2)
    novo = ("Parede 25 cm", "IfcWallType", [("Concreto", 0.25)], 0.0)
    orig = materiais.materiais_das_pecas

    def falso(ifc, guids):
        out = orig(ifc, guids)
        if g1 in guids:
            out[g1] = novo
        return out

    monkeypatch.setattr(materiais, "materiais_das_pecas", falso)
    mover(t14, [g1], 0.5)
    assert t14.w.aguardar_3d(15.0)
    assert lig.aguardar(15.0)
    assert lig.material_de(g1) == novo
    assert lig.material_de(g2) == antes_g2
    assert len(lig.materiais) == 2
    assert not erros


def test_05_remover_peca(t14, monkeypatch, erros):
    """(e) Mata M3: aplicar com guid em remover sem novo material tira de lig.materiais."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    vistos = _capturar_calculo(lig, monkeypatch)
    mover(t14, [g1], 0.2)
    assert t14.w.aguardar_3d(15.0)
    assert lig.aguardar(15.0)
    assert vistos
    base = vistos[-1]
    assert lig.aplicar(_trocar(base, remover=(g1,), materiais={}))
    assert g1 not in lig.materiais
    assert lig.material_de(g1) is None
    assert g2 in lig.materiais
    assert not erros


def test_06_thread_trava_e_lote(t14, monkeypatch, erros):
    """(f) Mata M1, M2, M9: 1 chamada em lote, em thread de fundo, sob sessao.ler."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")
    principal = threading.current_thread()
    sessao = t14.w.projeto.sessao
    orig_ler = sessao.ler
    prof = threading.local()
    prof.n = 0
    chamadas = []

    @contextlib.contextmanager
    def ler_espiado(*args, **kwargs):
        prof.n = getattr(prof, 'n', 0) + 1
        try:
            with orig_ler(*args, **kwargs) as a:
                yield a
        finally:
            prof.n -= 1

    orig_mat = materiais.materiais_das_pecas

    def mat_espiado(ifc, guids):
        chamadas.append((threading.current_thread(), getattr(prof, 'n', 0), list(guids)))
        return orig_mat(ifc, guids)

    monkeypatch.setattr(sessao, "ler", ler_espiado)
    monkeypatch.setattr(materiais, "materiais_das_pecas", mat_espiado)
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    assert chamadas
    assert all(th is not principal and p >= 1 and len(gs) == len(set(gs)) for th, p, gs in chamadas)
    assert any({g1, g2} <= set(gs) for _, _, gs in chamadas), "lote: 1 chamada com as duas pecas"
    assert not erros


def test_07_tela_nao_espera_trava(t14, erros):
    """(g) Mata M1: thread principal volta em < 0.5 s com a trava ocupada; materiais chegam depois."""
    from openbim_app import paredes as P
    pr = t14.w.projeto
    geo = P.Geo(t14.niveis["Térreo"], (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None)
    g1 = P.criar(pr.sessao, pr.historico, geo, fabrica=("Parede 15 cm", "Bloco cerâmico"))
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    segura = threading.Event()

    def escritor():
        with pr.sessao.escrever():
            segura.set()
            time.sleep(1.0)

    th = threading.Thread(target=escritor, daemon=True)
    th.start()
    assert segura.wait(5.0)
    t0 = time.monotonic()
    t14.w._parede_criada(g1)
    assert time.monotonic() - t0 < 0.5, "a tela nao espera a trava"
    th.join(5.0)
    assert t14.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert g1 in lig.materiais
    assert not erros


def test_08_geracao_velha_e_ordem_fifo(t14, monkeypatch, erros):
    """(h) Mata M7: FIFO vence o ultimo; calculo de geracao velha nao toca materiais."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    vistos = _capturar_calculo(lig, monkeypatch)
    mover(t14, [g1], 0.3)
    assert t14.w.aguardar_3d(15.0)
    assert lig.aguardar(15.0)
    base = vistos[-1]
    mat_a = ("A", "IfcWallType", [("Mat A", 0.1)], 0.0)
    mat_b = ("B", "IfcWallType", [("Mat B", 0.2)], 0.0)
    assert lig.aplicar(_trocar(base, remover=(g1,), materiais={g1: mat_a}))
    assert lig.aplicar(_trocar(base, remover=(g1,), materiais={g1: mat_b}))
    assert lig.material_de(g1) == mat_b
    lig._ao_limpar()
    assert lig.materiais == {}
    assert lig.aplicar(_trocar(base, remover=(), materiais={g1: mat_a})) is False
    assert lig.materiais == {}
    assert not erros


def test_09_excecao_em_materiais_nao_derruba_calculo(t14, monkeypatch, erros):
    """(i) Mata M6: excecao em materiais_das_pecas deixa camada intacta e materiais vazio."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")

    def quebrar(ifc, guids):
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(materiais, "materiais_das_pecas", quebrar)
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    assert set(lig.materiais) == {g1, g2} and not any(lig.materiais.values()), "falha: None, nunca material velho"
    assert lig.camada.peca(g1) is not None
    assert lig.camada.peca(g2) is not None
    assert not erros


def test_10_limpar_e_referencia(t14, monkeypatch, erros):
    """(j) Mata M4, M8: _ao_limpar zera; definir_nivel_baixo nao apaga nem reler."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    assert g1 in lig.materiais
    antes = dict(lig.materiais)
    chamadas = []
    orig = materiais.materiais_das_pecas

    def contar(ifc, guids):
        chamadas.append(list(guids))
        return orig(ifc, guids)

    monkeypatch.setattr(materiais, "materiais_das_pecas", contar)
    lig.definir_nivel_baixo(False)
    assert lig.aguardar(15.0)
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    assert chamadas == []
    assert lig.materiais == antes
    lig._ao_limpar()
    assert lig.materiais == {}
    assert not erros


def test_11_calculo_antigo_sem_materiais(t14, monkeypatch, erros):
    """(k) Mata M4: Calculo construido sem materiais (default {}) nao apaga existentes."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    vistos = _capturar_calculo(lig, monkeypatch)
    mover(t14, [g1], 0.1)
    assert t14.w.aguardar_3d(15.0)
    assert lig.aguardar(15.0)
    antigo = _sem_materiais(vistos[-1])
    assert not antigo.materiais
    antes = dict(lig.materiais)
    assert lig.aplicar(_trocar(antigo, remover=()))
    assert lig.materiais == antes
    assert lig.aplicar(_trocar(antigo, remover=(g1,)))
    assert g1 not in lig.materiais
    assert g2 in lig.materiais
    assert not erros


def test_12_peca_referencia_cobertura(t14, erros):
    """(l) Peca do Terreo vista em Planta Cobertura tem material lido."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    lig = abrir(t14, "Planta Cobertura")
    assert lig.aguardar(15.0)
    assert g1 in lig.materiais
    assert lig.material_de(g1) is not None
    assert not erros


def test_13_sem_leitura_na_tela(t14, monkeypatch, erros):
    """(m) Mata M1: aplicar e passo nunca chamam materiais_das_pecas na tela."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    vistos = _capturar_calculo(lig, monkeypatch)
    mover(t14, [g1], 0.25)
    assert t14.w.aguardar_3d(15.0)
    assert lig.aguardar(15.0)
    principal = threading.current_thread()
    na_tela = []
    orig = materiais.materiais_das_pecas

    def vigiar(ifc, guids):
        if threading.current_thread() is principal:
            na_tela.append(list(guids))
        return orig(ifc, guids)

    monkeypatch.setattr(materiais, "materiais_das_pecas", vigiar)
    lig.aplicar(vistos[-1])
    assert na_tela == []
    assert not erros

def test_14_mudar_tipo_real_troca_material(t14, erros):
    """(d) Mata M3/tipo ignorado: Ajustes troca o tipo da parede e o proximo Resumo traz o material novo."""
    from openbim_app import paredes as P
    pr = t14.w.projeto
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    geo = P.Geo(t14.niveis["Térreo"], (0.0, 3.0), (4.0, 3.0), 0.0, 2.8, 0.25, "eixo", None)
    g2 = P.criar(pr.sessao, pr.historico, geo, fabrica=("Parede 25 cm", "Concreto"))
    t14.w._parede_criada(g2)
    assert t14.w.aguardar_3d(15.0)
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    antes = lig.material_de(g1)
    assert lig.material_de(g2)[2][0][0] == "Concreto" and antes != lig.material_de(g2)
    with pr.sessao.ler() as a:
        tipo2 = a.by_guid(g2).IsTypedBy[0].RelatingType.GlobalId
    r = P.mudar(pr.sessao, pr.historico, g1, tipo=tipo2)
    t14.w._aplicar_resumo(r)
    assert t14.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert lig.material_de(g1)[2][0][0] == "Concreto"
    assert len(lig.materiais) == 2
    assert not erros


def test_15_referencia_desligada_e_religada_mantem_material(t14, erros):
    """Achado da revisao: desligar o nivel de baixo tira a peca da camada mas nao pode perder o material (religar nao le de novo)."""
    r = parede(t14, (0.0, 6.0), (4.0, 6.0), nivel="Térreo")
    assert t14.w.aguardar_3d(15.0)
    lig = abrir(t14, "Planta Cobertura")
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    assert r in lig.materiais
    antes = lig.materiais[r]
    lig.definir_nivel_baixo(False)
    assert lig.aguardar(15.0)
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    assert lig.material_de(r) == antes and lig.camada.peca(r) is not None
    assert not erros


def test_16_excecao_na_edicao_nao_deixa_material_velho(t14, monkeypatch, erros):
    """Revisao Helium alto: leitura falha ao editar peca existente -> sem material velho (M10: pop/None omitido)."""
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0) and lig.material_de(g1)

    def quebrar(ifc, guids):
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(materiais, "materiais_das_pecas", quebrar)
    mover(t14, [g1], 0.3)
    assert t14.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert lig.material_de(g1) is None and lig.camada.peca(g1) is not None
    assert not erros
