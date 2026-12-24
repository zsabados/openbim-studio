# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C7c (T3): hachura calculada na camada leve (leve.py + ligacao.py).
Contrato: docs/state/reports/F2-V4-C7c-decisoes.md e docs/state/reports/F2-V4/spec.md (C7, C7c)."""
from __future__ import annotations

import threading

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.planta2d import hachura as H, leve, materiais
from test_f2_v2d_c2_oraculo import NV, OUTRO, _caixa
from test_f2_v2d_c7_oraculo import abrir, mover, parede
from test_f2_v2d_c8c_oraculo import _pastas_isoladas, erros, janela8  # noqa: F401
from test_f2_v4_c14_oraculo_a import t14  # noqa: F401

BAIXO = "NIVEL_BAIXO"


def _cam(escala=100.0, **kw):
    return leve.CamadaLeve(NV, 1.2, (0.0, 3.0), escala_denominador=escala, **kw)

def _parede_malha(x0=0.0, y0=0.0, x1=2.0, y1=1.0, z0=0.0, z1=3.0, nivel=NV):
    return leve.Malha(*_caixa(x0, y0, z0, x1, y1, z1), nivel)

def _esperado(peca, cat, escala):
    return H.linhas_hachura(peca.aneis, H.PADROES[cat], escala)

def _igual(a, b):
    assert a is not None and a.ndim == 2 and a.shape[1] == 4 and a.dtype.kind == "f"
    assert a.shape == b.shape and np.allclose(a, b, atol=1e-9, rtol=0)


def test_01_escala_denominador_construtor_e_peca_compat():
    assert leve.ESCALA_PADRAO == 100.0
    for entrada, esp in (
        ("1:50", 50.0), ("1/25", 25.0), (" 1 : 200 ", 200.0), ("2:100", 50.0), (None, 100.0), ("", 100.0),
        ("invalida", 100.0), ("1:0", 100.0), ("0:50", 100.0), ("-1:50", 100.0), ("1:-50", 100.0),
        ("1:nan", 100.0), ("1:inf", 100.0), ("1:2:3", 100.0), ("1e-308:1e308", 100.0), ("1e308:1e-308", 100.0),
    ):
        assert leve.escala_denominador(entrada) == pytest.approx(esp)
    assert leve.CamadaLeve(NV, 1.2, (0.0, 3.0)).escala_denominador == 100.0 and _cam(50.0).escala_denominador == 50.0
    for bad in (float("nan"), float("inf"), float("-inf"), 0.0, -50.0):
        with pytest.raises(ValueError): _cam(bad)
    assert leve.Peca(NV, np.zeros((0, 4)), (), np.zeros((0, 4)), (0, 0, 1, 1), False, False, None).hachura is None


def test_02_peca_cortada_padroes_e_sem_material():
    c = _cam(100.0)
    malhas = {g: _parede_malha(i * 4, 0, i * 4 + 2, 1) for i, g in enumerate(("conc", "alv", "aco", "nulo", "omit"))}
    mats = {
        "conc": ("Concreto C25", None, [("Concreto C25", 1.0)], 0.0),
        "alv": ("Bloco cerâmico", None, [("Bloco cerâmico", 1.0)], 0.0),
        "aco": ("Tijolo", "Steel", [("Tijolo", 1.0)], 0.0),  # categoria IFC vence nome
        "nulo": None,
    }
    c.adicionar(malhas, mats)
    for g, cat in (("conc", "concreto"), ("alv", "alvenaria"), ("aco", "aco"), ("nulo", "generica"), ("omit", "generica")):
        p, esp = c.peca(g), _esperado(c.peca(g), cat, 100.0)
        assert len(esp) > 0, g
        _igual(p.hachura, esp)
    assert not np.array_equal(c.peca("conc").hachura, c.peca("alv").hachura)
    assert c.peca("alv").hachura.shape != c.peca("nulo").hachura.shape or not np.allclose(
        c.peca("alv").hachura, c.peca("nulo").hachura
    )


def test_03_escala_muda_espacamento_no_mundo():
    c50, c100 = _cam(50.0), _cam(100.0)
    m, mat = {"w": _parede_malha(0, 0, 4, 2)}, {"w": ("Bloco cerâmico", None, [("Bloco cerâmico", 2.0)], 0.0)}
    c50.adicionar(m, mat); c100.adicionar(m, mat)
    p50, p100 = c50.peca("w"), c100.peca("w")
    _igual(p50.hachura, _esperado(p50, "alvenaria", 50.0))
    _igual(p100.hachura, _esperado(p100, "alvenaria", 100.0))
    assert len(p50.hachura) > len(p100.hachura) * 1.5


def test_04_sem_hachura_em_vista_referencia_e_provisoria():
    c = _cam(100.0, max_triangulos=11, niveis_referencia=(BAIXO,))
    v_ok, t_ok = _caixa(0, 0, 0, 1, 1, 3)  # 12 tris > max_triangulos
    c_ok = _cam(100.0, niveis_referencia=(BAIXO,))
    malhas_ref = {
        "vista": _parede_malha(0, 0, 2, 1, z0=-0.2, z1=0.0, nivel=NV),
        "ref": _parede_malha(3, 0, 5, 1, z0=-3.0, z1=-0.5, nivel=BAIXO),
        "outro_corte": _parede_malha(6, 0, 8, 1, z0=-2.0, z1=3.0, nivel=OUTRO),
        "dup": leve.Malha(v_ok, np.vstack([t_ok, t_ok]), NV),
    }
    mats = {g: ("Concreto", None, [("Concreto", 1.0)], 0.0) for g in malhas_ref}
    c_ok.adicionar(malhas_ref, mats)
    assert c_ok.peca("vista").hachura is None and c_ok.peca("ref").hachura is None
    assert c_ok.peca("dup").provisoria and c_ok.peca("dup").hachura is None
    _igual(c_ok.peca("outro_corte").hachura, _esperado(c_ok.peca("outro_corte"), "concreto", 100.0))
    c.adicionar({"grande": leve.Malha(v_ok, t_ok, NV), "sem_v": leve.Malha(None, None, NV, (5, 5, 0, 6, 7, 3))}, mats)
    assert c.peca("grande").provisoria and c.peca("grande").hachura is None
    assert c.peca("sem_v").provisoria and c.peca("sem_v").hachura is None


def test_05_readicionar_trocar_provisoria_copia_e_eixo():
    c = _cam(100.0)
    c.adicionar({"a": _parede_malha(0, 0, 2, 1)}, {"a": ("Concreto", None)})
    h_orig = c.peca("a").hachura.copy()
    assert len(h_orig) > 0
    c.eixos("a", ((0, 0.5), (2, 0.5))); _igual(c.peca("a").hachura, h_orig)
    p = c.peca("a"); p.hachura[:] = -999.0; _igual(c.peca("a").hachura, h_orig)  # copia defensiva
    ret = np.array([(0, 0, 2, 0), (2, 0, 2, 1), (2, 1, 0, 1), (0, 1, 0, 0)], float)
    c.trocar_provisoria("a", ret); assert c.peca("a").hachura is None
    c.trocar_provisoria("nova", ret); assert c.peca("nova").hachura is None
    c.adicionar({"a": _parede_malha(0, 0, 2, 1)}, {"a": ("Bloco cerâmico", None)})
    _igual(c.peca("a").hachura, _esperado(c.peca("a"), "alvenaria", 100.0))
    c.adicionar({"a": _parede_malha(0, 0, 2, 1, z0=-1.0, z1=0.0)}, {"a": ("Bloco cerâmico", None)})
    assert c.peca("a").hachura is None


def test_06_transladar_desloca_sem_recalcular_e_volta(monkeypatch):
    c = _cam(100.0)
    monkeypatch.setitem(H.PADROES, "generica", H.Padrao("vazio", (), 0.0, 0.0))
    c.adicionar(
        {"a": _parede_malha(0, 0, 2, 1), "v": _parede_malha(4, 0, 6, 1, z0=-1.0, z1=0.0), "z": _parede_malha(8, 0, 10, 1)},
        {"a": ("Bloco cerâmico", None), "v": ("Bloco cerâmico", None), "z": None},
    )
    h0, hz0 = c.peca("a").hachura.copy(), c.peca("z").hachura
    assert len(h0) > 0 and c.peca("v").hachura is None and hz0 is not None and hz0.shape == (0, 4)
    chamadas, orig = [], H.linhas_hachura
    monkeypatch.setattr(H, "linhas_hachura", lambda *a, **kw: (chamadas.append(1), orig(*a, **kw))[1])
    c.transladar(["a", "v", "z", "ausente"], (1.5, -0.75))
    assert chamadas == [] and c.peca("v").hachura is None
    _igual(c.peca("a").hachura, h0 + (1.5, -0.75, 1.5, -0.75))
    hz = c.peca("z").hachura
    assert hz is not None and hz.shape == (0, 4) and hz.dtype.kind == "f"
    c.transladar(["a"], (-1.5, 0.75))
    assert chamadas == []
    _igual(c.peca("a").hachura, h0)


def test_07_hachura_nao_entra_em_segmentos_e_padrao_vazio(monkeypatch):
    c = _cam(100.0)
    c.adicionar({"a": _parede_malha(0, 0, 4, 2)}, {"a": ("Bloco cerâmico", None)})
    assert len(c.peca("a").hachura) > 4 and len(c.segmentos()) == 4
    monkeypatch.setitem(H.PADROES, "generica", H.Padrao("vazio", (), 0.0, 0.0))
    c.adicionar({"z": _parede_malha(6, 0, 8, 1)}, {"z": None})
    hz = c.peca("z").hachura
    assert hz is not None and hz.shape == (0, 4) and hz.dtype.kind == "f"


def test_08_preparar_puro_nao_toca_camada_e_erro_isolado(monkeypatch):
    c, chamadas, orig = _cam(100.0), [], H.linhas_hachura

    def vigiar(aneis, padrao, esc):
        chamadas.append(1)
        if any(float(np.asarray(a)[:, 0].min()) > 5.0 for a in aneis):
            raise RuntimeError("falha simulada")
        return orig(aneis, padrao, esc)

    monkeypatch.setattr(H, "linhas_hachura", vigiar)
    prep = c.preparar({"ok": _parede_malha(0, 0, 2, 1), "ruim": _parede_malha(6, 0, 8, 1)}, {"ok": ("Aço", None), "ruim": ("Aço", None)})
    assert c.peca("ok") is None and c.peca("ruim") is None and len(chamadas) == 2
    c.aplicar(prep)
    assert len(chamadas) == 2  # aplicar nao recalcula
    _igual(c.peca("ok").hachura, _esperado(c.peca("ok"), "aco", 100.0))
    assert c.peca("ruim").provisoria and c.peca("ruim").hachura is None


def test_09_ligacao_calcula_no_fundo_com_material_real(t14, monkeypatch, erros):
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    g2 = parede(t14, (0.0, 3.0), (4.0, 3.0), nivel="Térreo")
    orig_m, orig_h = materiais.materiais_das_pecas, H.linhas_hachura

    def falso_mat(ifc, guids):
        out = orig_m(ifc, guids)
        if g1 in out: out[g1] = ("Concreto C25", None, [("Concreto C25", 0.15)], 0.0)
        if g2 in out: out[g2] = None
        return out

    loc, regs, tr = threading.local(), [], threading.Lock()

    def espiao(*a, **kw):
        if not hasattr(loc, "c"):
            loc.c = [threading.current_thread() is threading.main_thread(), 0]
            with tr:
                regs.append(loc.c)
        loc.c[1] += 1
        return orig_h(*a, **kw)

    monkeypatch.setattr(materiais, "materiais_das_pecas", falso_mat)
    monkeypatch.setattr(H, "linhas_hachura", espiao)
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0) and regs and all(not m for m, _ in regs) and sum(n for _, n in regs) >= 2
    esc = leve.escala_denominador(t14.vistas["Planta Térreo"].get("escala"))
    assert lig.camada.escala_denominador == pytest.approx(esc)
    _igual(lig.camada.peca(g1).hachura, _esperado(lig.camada.peca(g1), "concreto", esc))
    _igual(lig.camada.peca(g2).hachura, _esperado(lig.camada.peca(g2), "generica", esc))
    assert not erros


def test_10_ligacao_referencia_desligar_religar_e_escala_25(t14, monkeypatch, erros):
    vista = t14.vistas["Planta Cobertura"]
    with t14.w.projeto.sessao.escrever() as esc_ctx, t14.w.projeto.historico.transacao(esc_ctx) as tr:
        a = tr.ifc
        for rel in a.by_guid(vista["gid"]).IsDefinedBy:
            if rel.is_a("IfcRelDefinesByProperties") and rel.RelatingPropertyDefinition.Name == "EPset_Drawing":
                for prop in rel.RelatingPropertyDefinition.HasProperties:
                    if prop.Name in ("HumanScale", "Scale"):
                        prop.NominalValue = a.create_entity("IfcLabel", "1:25" if prop.Name == "HumanScale" else "1/25")
    vista["escala"] = "1:25"
    g_l = parede(t14, (0.0, 0.0), (4.0, 0.0), altura=2.5, nivel="Térreo")
    g_t = parede(t14, (0.0, 3.0), (4.0, 3.0), altura=5.0, nivel="Térreo")
    g_c = parede(t14, (0.0, 6.0), (4.0, 6.0), altura=2.8, nivel="Cobertura")
    assert t14.w.aguardar_3d(15.0)
    entrou, liberar = threading.Event(), threading.Event()
    estado = {"t": ("Concreto C30", None, [("Concreto C30", 0.15)], 0.0), "travar": False}
    chamadas_mat, orig_m = [], materiais.materiais_das_pecas

    def falso_mat(ifc, guids):
        chamadas_mat.append(list(guids))
        if estado["travar"] and g_l in guids:
            estado["travar"] = False
            entrou.set()
            liberar.wait(10.0)
        out = orig_m(ifc, guids)
        if g_t in out: out[g_t] = estado["t"]
        if g_c in out: out[g_c] = ("Aço S275", None, [("Aço S275", 0.15)], 0.0)
        return out

    monkeypatch.setattr(materiais, "materiais_das_pecas", falso_mat)
    lig = abrir(t14, vista["nome"])
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    assert (
        lig.aguardar(15.0) and lig.camada.escala_denominador == 25.0 and lig.camada.peca(g_l).hachura is None
    )
    _igual(lig.camada.peca(g_t).hachura, _esperado(lig.camada.peca(g_t), "concreto", 25.0))
    _igual(lig.camada.peca(g_c).hachura, _esperado(lig.camada.peca(g_c), "aco", 25.0))
    # Edicao do material de peca em guarda antes de desligar/religar (mata setdefault em _mats_guarda)
    estado["t"] = ("Aço S275", None, [("Aço S275", 0.15)], 0.0)
    lig._carga_inicial()  # rele g_t sem remover antes (o lote do mover remove e mascara o setdefault)
    assert lig.aguardar(15.0)
    _igual(lig.camada.peca(g_t).hachura, _esperado(lig.camada.peca(g_t), "aco", 25.0))
    n_mat, salvo = len(chamadas_mat), lig.materiais.pop(g_t)  # distingue _mats_guarda de self.materiais
    try:
        for ligar, presente in ((False, False), (True, True)):
            lig.definir_nivel_baixo(ligar)
            assert lig.aguardar(15.0) and len(chamadas_mat) == n_mat and (lig.camada.peca(g_l) is not None) is presente
            if presente: assert lig.camada.peca(g_l).hachura is None
            _igual(lig.camada.peca(g_t).hachura, _esperado(lig.camada.peca(g_t), "aco", 25.0))
    finally:
        lig.materiais[g_t] = salvo
    lig._ao_lote(None, (g_t,))  # mata remover _mats_guarda.pop
    assert lig.aguardar(15.0) and g_t not in lig._mats_guarda and g_t not in lig._guarda
    assert g_l in lig._mats_guarda
    lig._ao_limpar()  # mata remover _mats_guarda.clear
    assert lig._mats_guarda == {} and lig._guarda == {}
    estado["travar"] = True  # mata remover guarda gl == self._gl em _trabalho
    try:
        mover(t14, [g_l], 0.25)
        for _ in range(1000):
            QApplication.processEvents()
            if entrou.wait(0.01):
                break
        assert entrou.is_set()
        lig._ao_limpar()
    finally:
        liberar.set()
    assert t14.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert lig._mats_guarda == {} and lig._guarda == {} and not erros


def test_11_ligacao_editar_material_atualiza_hachura(t14, monkeypatch, erros):
    g1 = parede(t14, (0.0, 0.0), (4.0, 0.0), nivel="Térreo")
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    esc = lig.camada.escala_denominador
    _igual(lig.camada.peca(g1).hachura, _esperado(lig.camada.peca(g1), "alvenaria", esc))
    orig_m, atual = materiais.materiais_das_pecas, {"m": ("Concreto C25", None, [("Concreto C25", 0.15)], 0.0)}

    def trocar(ifc, guids):
        out = orig_m(ifc, guids)
        if g1 in out: out[g1] = atual["m"]
        return out

    monkeypatch.setattr(materiais, "materiais_das_pecas", trocar)
    mover(t14, [g1], 0.5)
    assert t14.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    _igual(lig.camada.peca(g1).hachura, _esperado(lig.camada.peca(g1), "concreto", esc))
    atual["m"] = None  # perda de material na edicao volta para generica
    mover(t14, [g1], 0.5)
    assert t14.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    _igual(lig.camada.peca(g1).hachura, _esperado(lig.camada.peca(g1), "generica", esc))
    assert lig.material_de(g1) is None and not erros


def test_12_ligacao_calcular_aceita_materiais(t14, erros):
    lig = abrir(t14, "Planta Térreo")
    assert lig.aguardar(15.0)
    m = {"x": leve.Malha(*_caixa(0, 0, -3.0, 2, 1, 0.0), t14.niveis["Térreo"])}
    mat_aco = ("Aço", None, [("Aço", 1.0)], 0.0)
    c_com, c_sem = lig.calcular(m, materiais={"x": mat_aco}), lig.calcular(m)
    esc = lig.camada.escala_denominador
    lig.aplicar(c_com)
    _igual(lig.camada.peca("x").hachura, _esperado(lig.camada.peca("x"), "aco", esc))
    assert lig.material_de("x") == mat_aco
    lig.aplicar(c_sem)
    _igual(lig.camada.peca("x").hachura, _esperado(lig.camada.peca("x"), "generica", esc))
    assert lig.material_de("x") is None and not erros


# --- Achado 1 da revisao Opus (volta 2): teto de segmentos de hachura por peca ---
# N_TESTE e teto do oraculo, nao a constante do codigo: o teto real pode ser menor, nunca maior.
# Casos extremos escolhidos para falhar barato antes da correcao (<= ~2 M segmentos, sem estourar memoria).
N_TESTE = 500_000
_LOG = "openbim_app.planta2d.leve"


def _laje_extrema_ok(c, g, caplog, mat, t_max=1.0):
    import time
    caplog.clear()
    t0 = time.perf_counter()
    c.adicionar({g: _parede_malha(0, 0, 20, 20)}, {g: mat})  # z 0..3: cruza o plano 1,2
    dt = time.perf_counter() - t0
    p = c.peca(g)
    assert p is not None and not p.provisoria and p.outro_nivel is False  # peca segue com corte real
    assert len(p.aneis) == 1 and leve._area_anel(p.aneis[0]) == pytest.approx(400.0)
    assert len(c.segmentos()) == 4  # contorno real do corte
    h = p.hachura
    assert h is None or (h.ndim == 2 and h.shape[1] == 4 and h.dtype.kind == "f" and len(h) <= N_TESTE), \
        None if h is None else h.shape
    avisos = [r for r in caplog.records if r.name == _LOG and r.levelname == "WARNING"]
    assert avisos and all(not r.exc_info for r in avisos)  # aviso proprio, nao excecao engolida pelo try/except
    assert dt < t_max, dt
    return h


def test_13_teto_hachura_pontos_em_escala_extrema(caplog):
    caplog.set_level("WARNING", logger=_LOG)
    # concreto (pontos) a 1:5 numa laje 20 x 20: ~1,8 M segmentos hoje
    h = _laje_extrema_ok(_cam(5.0), "laje", caplog, ("Concreto C25", None, [("Concreto C25", 0.2)], 0.0))
    if h is not None and len(h):  # se caiu no padrao generico, a hachura e a generica, nao pontos truncados
        c_ref = _cam(5.0)
        c_ref.adicionar({"r": _parede_malha(0, 0, 20, 20)}, {"r": None})
        _igual(h, c_ref.peca("r").hachura)


def test_14_teto_hachura_generica_tambem_estoura_omite(caplog):
    caplog.set_level("WARNING", logger=_LOG)
    c = _cam(0.01)  # "100:1": denominador 0,01; alvenaria ~1,1 M linhas, generica ~0,7 M (> N_TESTE)
    assert c.escala_denominador == 0.01
    h = _laje_extrema_ok(c, "laje", caplog, ("Bloco cerâmico", None, [("Bloco cerâmico", 0.2)], 0.0), t_max=2.0)
    assert h is None or len(h) <= N_TESTE


def test_15_casos_comuns_seguem_com_hachura_completa(caplog):
    # Passa antes e depois da correcao: trava que o teto nao corta parede nem laje comum.
    caplog.set_level("WARNING", logger=_LOG)
    concreto = ("Concreto C25", None, [("Concreto C25", 0.15)], 0.0)
    for esc in (20.0, 50.0, 100.0):
        c = _cam(esc)
        malhas = {cat: _parede_malha(0, i * 2.0, 5.0, i * 2.0 + 0.15) for i, cat in enumerate(H.PADROES)}
        mats = {cat: (cat, cat_ifc, [(cat, 0.15)], 0.0) for cat, cat_ifc in
                (("concreto", None), ("alvenaria", None), ("aco", "Steel"), ("generica", None))}
        c.adicionar({k: malhas[k] for k in mats}, mats)
        for g in mats:
            p = c.peca(g)
            esp = _esperado(p, H.categoria_de(mats[g][0], mats[g][1]), esc)
            assert len(esp) > 0, (g, esc)
            _igual(p.hachura, esp)
    c = _cam(50.0)  # laje 20 x 20 concreto a 1:50 (~18 mil segmentos): completa
    c.adicionar({"laje": _parede_malha(0, 0, 20, 20)}, {"laje": concreto})
    p = c.peca("laje")
    _igual(p.hachura, _esperado(p, "concreto", 50.0))
    assert len(p.hachura) > 10_000
    assert not [r for r in caplog.records if r.name == _LOG and r.levelname == "WARNING"]
