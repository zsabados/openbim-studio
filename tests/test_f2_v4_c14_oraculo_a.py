# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C14, parte a (Opus; so o autor do oraculo edita): nivel de baixo como referencia na planta.
Spec: docs/state/reports/F2-V4/spec.md, secao C14. Parte b: clique/Tab/caixa/Delete/mover, menu e completo; tabela dos mutantes.
Contrato fixado aqui:
  leve.CamadaLeve(nivel, z_c, faixa, *, max_triangulos=..., niveis_referencia=())  (sempre por nome). Atributo
      `niveis_referencia` (colecao de gids; vazio por padrao = comportamento de antes, oraculos C2/C7 intactos). A ligacao
      troca esse atributo na camada viva junto com nivel/z_c/faixa. Em _montar: peca de nivel em niveis_referencia que NAO
      cruza o plano entra como arestas de vista (segmentos vazios), outro_nivel=True, nivel = o dela; se cruza, corte como
      hoje; acima de max_triangulos, retangulo provisorio com outro_nivel. Peca de outro nivel fora de niveis_referencia
      que nao cruza: so entra, tambem como vista, se estiver entre o fundo da faixa e o corte (F2-AJ-MOV, PO 30/12); senao fora (None).
  ligacao.faixa_referencia(arquivo, nivel_gid, desl_z) -> (gid_baixo, faixa) | None: o nivel de cota imediatamente
      abaixo e faixa = faixa_do_nivel(arquivo, gid_baixo, desl_z). O nivel mais baixo: None.
  LigacaoPlanta: pede malha de quem esta na faixa do nivel OU na faixa de referencia (carga inicial e todo lote).
      lig.nivel_baixo_ligado() -> bool (PO 24/12: False ao nascer, padrao Nenhum); lig.definir_nivel_baixo(bool) refaz a
      camada pelo fundo (o teste chama lig.aguardar). Desligado = exatamente o comportamento de antes do C14 (camada com
      niveis_referencia vazio): a peca de baixo que cruza o plano continua cortada e esmaecida. Ligar de novo NAO pede
      malha ao 3D outra vez (a ligacao guarda as malhas da faixa de referencia, tambem as que chegam desligada).
      Ligar/desligar nao muda o historico, nao grava nada e nao pede o desenho completo.
  Escolha (parte b): lista "Subjacência" do popover Camadas (PO 24/12; antes, item do menu Vista).
Cotas (brasil.json): Terreo 0, Cobertura 3; DESL z = 3, entao em z local: faixa do Terreo [-3, 0), da Cobertura [0, inf).
Hoje: falha por TypeError (niveis_referencia), AttributeError (faixa_referencia, nivel_baixo_ligado) ou peca de
referencia ausente da camada."""
from collections import Counter

import numpy as np
import pytest

from test_f2_v2d_c2_oraculo import NV, OUTRO, _anel_eh, _caixa, _rect
from test_f2_v2d_c7_oraculo import abrir, ligar_cena, mover, parede
from test_f2_v2d_c7_oraculo_c import _faixa
from test_f2_v2d_c8c_oraculo import DESL, _pastas_isoladas, erros, janela8, leve_de  # noqa: F401  (fixtures)

BAIXO, TERCEIRO = "NIVEL_BAIXO", "NIVEL_SUBSOLO"
TUDO = (-1e3, -1e3, 1e3, 1e3)


def _cam(**kw):
    from openbim_app.planta2d import leve
    return leve.CamadaLeve(NV, 1.2, (0.0, 3.0), **kw)


def _ref(lig, g, nivel):
    p = lig.camada.peca(g)
    assert p is not None, f"{g}: peca do nivel de baixo fora da camada"
    assert p.outro_nivel and p.nivel == nivel and len(p.arestas) and not len(p.segmentos), "referencia = vista esmaecida"
    return p


def _subsolo(t):
    """Nivel Subsolo a -3 m, antes de abrir qualquer planta (a ligacao le os niveis ao nascer)."""
    from openbim_app import niveis as N, vistas_ifc as V
    pr = t.w.projeto
    with pr.sessao.ler() as a:
        cob = next(n.cota for n in N.ler_niveis(a) if n.guid == t.niveis["Cobertura"])  # 3 m na unidade do arquivo
    assert N.aplicar(pr.sessao, pr.historico, [N.Inserir(t.niveis["Térreo"], False, "Subsolo", -cob)]) is not None
    t.w._aplicar_resumo()
    with pr.sessao.ler() as a:
        t.vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
        t.niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
    assert "Planta Subsolo" in t.vistas


@pytest.fixture
def t14(janela8, monkeypatch):
    t = janela8
    t.v._eixos_desl = np.array(DESL)
    ligar_cena(t, monkeypatch)  # cena do C7: registra geometria() em t.cena.pedidos
    return t


def _cobertura(t):
    """_faixa do C7 em y=6 mais T: parede do Terreo alta (0..5 m) que cruza o corte da Cobertura."""
    p = _faixa(t, "1", 6.0)
    p["T"] = parede(t, (0.0, 11.0), (4.0, 11.0), altura=5.0)
    assert t.w.aguardar_3d(15.0)
    return p


# ---------- (a) camada pura ----------
def test_01_camada_padrao_sem_referencia():
    from openbim_app.planta2d import leve
    c = leve.CamadaLeve(NV, 1.2, (0.0, 3.0))
    assert set(c.niveis_referencia) == set(), "padrao vazio: comportamento de hoje"
    c.adicionar({"baixo": leve.Malha(*_caixa(2, 0, -3, 3, 1, -0.5), OUTRO)})
    assert c.peca("baixo") is None


def test_02_camada_com_referencia():
    from openbim_app.planta2d import leve
    c = _cam(niveis_referencia=(BAIXO,))
    assert set(c.niveis_referencia) == {BAIXO}
    c.adicionar({"baixo": leve.Malha(*_caixa(2, 0, -3, 3, 1, -0.5), BAIXO),  # inteira abaixo do plano
                 "corta": leve.Malha(*_caixa(0, 0, -3, 0.3, 0.3, 3), BAIXO),  # cruza o plano
                 "cima": leve.Malha(*_caixa(5, 0, -3, 6, 1, -0.5), OUTRO),  # outro nivel, nao referencia
                 "sub": leve.Malha(*_caixa(7, 0, -3, 8, 1, -0.5), TERCEIRO),  # 3o nivel, nao referencia
                 "meu": leve.Malha(*_caixa(9, 0, 0, 10, 1, 3), NV)})
    b = c.peca("baixo")
    assert b is not None and b.outro_nivel and b.nivel == BAIXO and not b.provisoria
    assert len(b.arestas) and not len(b.segmentos) and not len(b.aneis)
    assert np.allclose(b.caixa, (2, 0, 3, 1), atol=1e-6)
    k = c.peca("corta")
    assert k.outro_nivel and len(k.aneis) == 1 and not len(k.arestas), "referencia que cruza: cortada, como hoje"
    _anel_eh(k.aneis[0], _rect(0, 0, 0.3, 0.3))
    assert c.peca("cima") is None and c.peca("sub") is None, "so o nivel de referencia entra sem cruzar"
    assert not c.peca("meu").outro_nivel and len(c.peca("meu").aneis) == 1
    assert set(c.consultar_caixa(*TUDO)) == {"baixo", "corta", "meu"}
    assert set(c.consultar_caixa(1.9, 0.4, 2.1, 0.6)) == {"baixo"}, "referencia no indice"


def test_03_referencia_acima_do_limite_vira_retangulo_esmaecido():
    from openbim_app.planta2d import leve
    c = _cam(niveis_referencia={BAIXO}, max_triangulos=1)
    c.adicionar({"g": leve.Malha(*_caixa(2, 0, -3, 3, 1, -0.5), BAIXO)})
    p = c.peca("g")
    assert p is not None and p.provisoria and p.outro_nivel and len(p.arestas) == 4 and not len(p.segmentos)


# ---------- faixa_referencia ----------
def test_04_faixa_referencia_e_o_nivel_imediatamente_abaixo(t14):
    from openbim_app.planta2d import ligacao as LG
    t = t14
    with t.w.projeto.sessao.ler() as a:
        assert LG.faixa_referencia(a, t.niveis["Térreo"], DESL[2]) is None, "nivel mais baixo: sem referencia"
        g, f = LG.faixa_referencia(a, t.niveis["Cobertura"], DESL[2])
        assert g == t.niveis["Térreo"] and np.allclose(f, (-3.0, 0.0), atol=1e-9)
        assert tuple(f) == tuple(LG.faixa_do_nivel(a, g, DESL[2]))
    _subsolo(t)
    with t.w.projeto.sessao.ler() as a:
        n = t.niveis
        assert LG.faixa_referencia(a, n["Cobertura"], DESL[2])[0] == n["Térreo"], "imediatamente abaixo, nao o mais baixo"
        g, f = LG.faixa_referencia(a, n["Térreo"], DESL[2])
        assert g == n["Subsolo"] and np.allclose(f, (-6.0, -3.0), atol=1e-9)
        assert LG.faixa_referencia(a, n["Subsolo"], DESL[2]) is None


# ---------- (b) Cobertura sobre Terreo; (f) nivel mais baixo ----------
def test_05_cobertura_mostra_o_terreo_e_pede_so_a_faixa_dele(t14, erros):
    from openbim_app.planta2d.vista import OPACIDADE_OUTRO_NIVEL
    t = t14
    _subsolo(t)
    s = parede(t, (0.0, 20.0), (4.0, 20.0), nivel="Subsolo")  # z -3..-0,2: fora da faixa do Terreo
    p = _cobertura(t)
    lig = abrir(t, "Planta Cobertura")
    baixo = {p["N1"], p["L1"], s}
    assert not lig.nivel_baixo_ligado() and set(lig.camada.niveis_referencia) == set(), "padrao Nenhum"
    assert not baixo & set(t.cena.pedidos) and not baixo & set(lig.camada.guids()), "Nenhum: nem desenhado nem pedido"
    _ref(lig, p["H1"], t.niveis["Térreo"])  # do Terreo, mas dentro da faixa da Cobertura: aparece sem subjacencia (F2-AJ-MOV)
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    ter = t.niveis["Térreo"]
    assert lig.nivel_baixo_ligado() and set(lig.camada.niveis_referencia) == {ter}
    assert {p["N1"], p["L1"], p["H1"]} <= set(t.cena.pedidos), "malha da faixa do nivel de baixo"
    assert s not in t.cena.pedidos and lig.camada.peca(s) is None, "3o nivel: nem pedido nem desenhado"
    for k in ("N1", "L1", "H1"):
        _ref(lig, p[k], ter)
        cmds = leve_de(lig, p[k])
        assert cmds and all(c.opacidade == OPACIDADE_OUTRO_NIVEL for c in cmds), f"{k}: esmaecida"
    assert not lig.camada.peca(p["C1"]).outro_nivel and len(lig.camada.peca(p["C1"]).aneis) == 1
    x = lig.camada.peca(p["T"])
    assert x.outro_nivel and len(x.aneis) == 1, "Terreo que cruza o corte: cortado e esmaecido, como hoje"
    n0 = Counter(t.cena.pedidos)
    lig_t = abrir(t, "Planta Térreo")  # Terreo agora tem o Subsolo embaixo
    lig_t.definir_nivel_baixo(True)
    assert lig_t.aguardar(15.0)
    assert set(lig_t.camada.niveis_referencia) == {t.niveis["Subsolo"]}
    _ref(lig_t, s, t.niveis["Subsolo"])
    assert lig_t.camada.peca(p["C1"]) is None and p["C1"] not in (Counter(t.cena.pedidos) - n0), "nivel de cima nao e referencia"
    n1 = Counter(t.cena.pedidos)
    lig_s = abrir(t, "Planta Subsolo")  # nivel mais baixo
    lig_s.definir_nivel_baixo(True)  # nada embaixo para ligar
    assert lig_s.aguardar(15.0)
    assert set(lig_s.camada.niveis_referencia) == set()
    assert set(Counter(t.cena.pedidos) - n1) <= {s, p["L1"]}, "nivel mais baixo: so a faixa dele (L1 encosta em 0)"
    assert all(not lig_s.camada.peca(g).outro_nivel for g in lig_s.camada.guids()) and p["N1"] not in lig_s.camada.guids()
    assert erros == []


def test_06_terreo_sem_nivel_de_baixo_fica_como_hoje(t14, erros):
    t = t14
    p = _cobertura(t)
    lig = abrir(t)  # Planta Terreo
    assert not lig.nivel_baixo_ligado() and lig.niveis_abaixo() == []
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    assert not lig.nivel_baixo_ligado() and set(lig.camada.niveis_referencia) == set(), "sem nivel de baixo: segue Nenhum"
    assert p["C1"] not in t.cena.pedidos and p["H1"] not in t.cena.pedidos, "sem pedido da faixa de cima"
    assert lig.camada.peca(p["C1"]) is None and lig.camada.peca(p["H1"]) is None
    assert lig.camada.peca(p["X1"]).outro_nivel and len(lig.camada.peca(p["X1"]).aneis) == 1
    assert erros == []


# ---------- (c) desligar e religar ----------
def test_07_desligar_tira_da_camada_e_do_indice_religar_devolve_sem_pedir_de_novo(t14, monkeypatch, erros):
    from openbim_app.planta2d import ligacao as LG
    monkeypatch.setattr(LG, "ATRASO_COMPLETO_MS", 600_000)  # o completo depois do passo da parede Z nao sai no teste
    t = t14
    p = _cobertura(t)
    lig = abrir(t, "Planta Cobertura")
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    h, ter, refs = t.w.projeto.historico, t.niveis["Térreo"], [p[k] for k in ("N1", "L1", "H1")]
    for g in refs:
        _ref(lig, g, ter)
    rev, n0, ped0 = h.revisao, len(h._lh), len(t.ger.pedidos)
    lig.definir_nivel_baixo(False)
    assert lig.aguardar(15.0) and not lig.nivel_baixo_ligado()
    assert (h.revisao, len(h._lh)) == (rev, n0), "desligar nao e passo"
    assert set(lig.camada.niveis_referencia) == set()
    _ref(lig, p["H1"], ter)  # dentro da faixa da Cobertura: fica sem a subjacencia (F2-AJ-MOV)
    abaixo = [p["N1"], p["L1"]]
    for g in abaixo:
        assert lig.camada.peca(g) is None and g not in lig.camada.guids(), "desligada: sai da camada"
    vivos = set(lig.camada.consultar_caixa(*TUDO))
    assert not vivos & set(abaixo), "desligada: sai do indice"
    assert {p["C1"], p["X1"], p["T"], p["H1"]} <= vivos and lig.camada.peca(p["T"]).outro_nivel, "o resto como antes do C14"
    z = parede(t, (0.0, 30.0), (4.0, 30.0))  # Terreo novo com a referencia desligada (chega por lote)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0) and lig.camada.peca(z) is None
    antes, rev = Counter(t.cena.pedidos), h.revisao
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0) and lig.nivel_baixo_ligado() and set(lig.camada.niveis_referencia) == {ter}
    for g in (*refs, z):
        _ref(lig, g, ter)
    novos = Counter(t.cena.pedidos) - antes
    assert not any(novos[g] for g in refs), "religar nao pede de novo a malha que ja veio"
    assert novos[z] <= 1 and t.cena.pedidos.count(z) <= 1
    assert h.revisao == rev and len(h._lh) == n0 + 1, "ligar nao e passo (o +1 e a parede Z)"
    assert len(t.ger.pedidos) == ped0, "ligar/desligar nao pede o desenho completo"
    assert erros == []


# ---------- (e) lote parcial depois de aberta ----------
def test_08_lote_parcial_traz_e_move_a_referencia_sem_reabrir(t14, erros):
    t = t14
    _cobertura(t)
    lig = abrir(t, "Planta Cobertura")
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0)
    ter = t.niveis["Térreo"]
    g = parede(t, (0.0, 40.0), (4.0, 40.0))  # Terreo, depois de aberta
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert t.w.ligacao_planta(lig.gid) is lig
    x0 = _ref(lig, g, ter).caixa
    mover(t, [g], 1.0)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    x1 = _ref(lig, g, ter).caixa
    assert np.allclose(np.subtract(x1, x0), (1.0, 0.0, 1.0, 0.0), atol=1e-4), "referencia segue o passo"
    assert erros == []
