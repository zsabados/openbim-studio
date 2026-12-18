# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8a, parte c (Opus; so o autor do oraculo edita): tempo de trava na casa montada de 200 m2 (criterio 4).
Casa da spec §10 (14,0 x 14,3 m; 4 paredes externas e 6 internas pelo app, 8 portas e 10 janelas em aberturas, 6 pilares,
laje e 20 moveis), gerador real (`_motor_padrao` -> gerar_planta, CacheDesenho, IFC reduzido, refino de 2 pecas pesadas);
so o processo filho e falso (parte a), porque o tempo dele nao conta: a trava e solta antes dele.
20 pedidos, cada um depois de mover um movel (a chave muda: sem acerto de cache, o IFC reduzido e refeito toda vez).
Meta (spec §6.3): p95 das janelas de leitura <= 100 ms. Se passar: o teste FALHA com "PRECISA_PO" (sem pular, sem xfail):
o lider leva ao PO as opcoes da spec (reduzido incremental ou copia por thread). Nao tirar leitura da trava para passar.
Hoje: falha porque pedir nao aceita `leitura`."""
import os
import sys

import ifcopenshell.guid
import pytest
import s06_t07_aux as S7
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, plantas
from test_f2_v2d_c8a_oraculo import app, chegou, mover, preparar_mundo  # noqa: F401

# Limite provisorio do Windows do CI ate o cartao "chave incremental do cache" (F2-CI-C2-CHAVE) fechar, prazo 31/12/2026,
# autorizado pelo PO em 17/12/2026; Linux e maquina de referencia seguem em 100 ms.
META_P95_S = 0.130 if (sys.platform == "win32" and os.environ.get("CI")) else 0.100
N_PEDIDOS = 20
L, P = 14.0, 14.3  # 200,2 m2


def montar_200():
    from types import SimpleNamespace

    from openbim_app import estrutura as E
    from openbim_app import paredes
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    f = casa("IFC4", "MILLIMETRE")
    n, k = nivel(f, "Térreo"), 1000.0
    s = SessaoModelo(f)
    h = Historico(s, Lateral())
    ext = [((0, 0), (L, 0)), ((L, 0), (L, P)), ((L, P), (0, P)), ((0, P), (0, 0))]
    inn = [((5, 0), (5, P)), ((10, 0), (10, P)), ((0, 5), (5, 5)), ((5, 7), (10, 7)), ((10, 9), (L, 9)), ((0, 10), (5, 10))]
    try:
        G = lambda a, b: paredes.Geo(n.GlobalId, a, b, 0.0, 2.8, 0.15, "eixo", None)  # noqa: E731
        gp = [paredes.criar(s, h, G(a, b), fabrica=("Parede 15 cm", "Reboco")) for a, b in ext + inn]
        for x, y in ((0, 0), (5, 0), (10, 0), (0, P), (5, P), (10, P)):
            E.criar_pilar(s, h, E.GeoPilar(nivel=n.GlobalId, ponto=(x, y), base=0.0, altura=2.8, forma="retangular", rotacao=0.0,
                                           estrutural=True, tipo=None, largura=0.25, profundidade=0.25, diametro=None),
                          fabrica=("Pilar retangular", "Concreto"))
    finally:
        h.encerrar()
    cx = lambda cls, nm, x, y, zb, dx, dy, dz: S7.caixa(f, cls, nm, x * k, y * k, zb * k, dx * k, dy * k, dz * k)  # noqa: E731
    novos = [cx("IfcSlab", "Laje", 0.0, 0.0, -0.1, L, P, 0.1)]
    # portas nas paredes internas x=5 e x=10 (4 cada); janelas nas externas y=0 e y=P (5 cada)
    vaos = [("IfcDoor", gp[4 + i // 4], (5.0 if i < 4 else 10.0) - 0.075, 1.0 + 3.2 * (i % 4), 0.0, 0.15, 0.9, 2.1) for i in range(8)]
    vaos += [("IfcWindow", gp[0 if i < 5 else 2], 0.8 + 2.6 * (i % 5), (0.0 if i < 5 else P) - 0.075, 1.0, 1.2, 0.15, 1.2)
             for i in range(10)]
    for cls, gparede, x, y, zb, dx, dy, dz in vaos:
        o, e = cx("IfcOpeningElement", "V", x, y, zb, dx, dy, dz), cx(cls, cls[3:], x, y, zb, dx, dy, dz)
        novos.append(e)
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=f.by_guid(gparede),
                        RelatedOpeningElement=o, **S7.kw(f))
        f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(), RelatingOpeningElement=o,
                        RelatedBuildingElement=e, **S7.kw(f))
    moveis = [cx(S7.MOVEL[f.schema], f"M{i}", 0.6 + 2.6 * (i % 5), 1.0 + 3.0 * (i // 5), 0.0, 0.8, 0.5, 0.75) for i in range(20)]
    S7.conter(f, n, *novos, *moveis)
    return SimpleNamespace(f=f, s=s, vista=plantas(f, n)[0].GlobalId, pecas=moveis, paredes=gp)


@pytest.fixture
def casa200(app, tmp_path, monkeypatch):
    w = preparar_mundo(montar_200(), tmp_path, monkeypatch)
    yield w
    w.g.fechar()


def test_c1_casa_tem_o_tamanho_da_spec(casa200):
    w = casa200
    conta = {c: len(w.f.by_type(c)) for c in ("IfcWall", "IfcDoor", "IfcWindow", "IfcColumn", "IfcSlab", S7.MOVEL[w.f.schema])}
    assert conta == {"IfcWall": 10, "IfcDoor": 8, "IfcWindow": 10, "IfcColumn": 6, "IfcSlab": 1, S7.MOVEL[w.f.schema]: 20}, conta
    assert L * P >= 200.0
    w.pedir(rev=1)
    assert chegou(w, limite=30), w.falhas
    assert len(w.filho.principais()[0]["elementos"]) >= 55, "a planta nao pegou a casa inteira"


def test_c2_trava_p95_ate_100ms_na_casa_de_200m2(casa200):  # criterio 4
    w = casa200
    w.filho.pesados = [(m.GlobalId, m.id()) for m in w.pecas[:2]]
    for i in range(N_PEDIDOS):
        mover(w, w.pecas[2 + i % 18], 10.0)
        w.pedir(rev=i + 1)
        assert chegou(w, i + 1, limite=30), w.falhas
    assert len(w.sonda.janelas) == 3 * N_PEDIDOS, f"esperava 3 janelas por pedido (1 + 2 pecas do refino), veio {len(w.sonda.janelas)}"
    jan = sorted(dt for _, dt in w.sonda.janelas)
    j1 = sorted(dt for jid, dt in w.sonda.janelas if (jid - 1) % 3 == 0)  # janela 1 de cada pedido (pedidos em serie)

    def p(v, q):
        return v[int(round(q * (len(v) - 1)))]
    resumo = (f"janela 1: p50={p(j1, 0.5) * 1000:.1f} p95={p(j1, 0.95) * 1000:.1f} max={j1[-1] * 1000:.1f} ms (n={len(j1)}); "
              f"todas: p95={p(jan, 0.95) * 1000:.1f} max={jan[-1] * 1000:.1f} ms (n={len(jan)})")
    print(f"\nC8a trava na casa de 200 m2: {resumo}")
    if p(j1, 0.95) > META_P95_S or p(jan, 0.95) > META_P95_S:  # a janela 1 e a que a edicao espera: p95 dela, nao diluido no refino
        pytest.fail(f"PRECISA_PO: trava de leitura do gerente passou da meta de {META_P95_S * 1000:.0f} ms (spec §6.3): {resumo}. "
                    "Opcoes ao PO: IFC reduzido incremental ou copia por thread. Nao contornar.")
    assert max(d["tempos"]["trava_max_s"] for _, d in w.prontos) <= jan[-1] + 1e-6
