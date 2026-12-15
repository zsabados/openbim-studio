# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4h (Opus): invariante previa == aplicar por sorteio de planos (respec C4 rodada 5; regras no c4g).
Prévia e aplicar decidem cada parede pelas MESMAS funções: `paredes._presa` sobre o estado de ANTES do plano (o aplicar
ainda relê a parede depois, para o z) e `paredes._topo` sobre as cotas de depois. Invariantes, para todo plano sorteado (semente fixa):
  - previa levanta NivelInvalido  <=>  aplicar levanta NivelInvalido; nesse caso nada muda e não há passo;
  - aplicar sem efeito (None)  =>  prévia sem invertidas nem soltas;
  - soltas da prévia = paredes que ainda existem, tinham registro e ficaram sem ele (Depth delas igual ao de antes);
  - invertidas da prévia = paredes com registro "invertida": True depois do aplicar;
  - desfazer volta tudo.
Cenário: Subsolo, Térreo, Cobertura e Ático; paredes presas em cada andar, uma dependente de dois níveis (c4g R2), uma
travada (Location "$") e uma com registro ruim.
A dependente dupla tem base 2,5 m (topo a 0,5 m): o dz em dobro na prévia vira invertida falsa. Estrago opcional em outro nível/edifício (c4g R1/R3): tudo recusa.
Mais: parede travada que o Apagar(origem, destino) reescreve (o _rebase dá posição nova) continua solta nos dois lados.
Hoje falha: dz em dobro na prévia (R2); nível singular não recusa o plano (R3); no Apagar com destino, prévia solta x
aplicar presa."""
import random

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover, nivel
from test_f2_s04_c1_oraculo import _pa
from test_f2_s04_c4a_oraculo import ESQ, NOME, _nv, alt, aplicar, cod, nada, novo, parede, passos, reg, um_passo  # noqa: F401
from test_f2_s04_c4g_oraculo import dupla, estragar

DZ = (-3.0, -1.5, -0.5, -0.005, 0.005, 0.5, 1.5, 3.0)


def _travar(m, g):  # Location "$" na posição da parede (c4f): travada; o _rebase a reescreve
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        m.f.by_guid(g).ObjectPlacement.RelativePlacement.Location = None


def cenario(m, esquema):
    N, k = _nv(), m.k
    t, c = nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    aplicar(m, N.Inserir(c, True, "Ático", 6.0 * k), N.Inserir(t, False, "Subsolo", -3.0 * k))
    ws = [parede(m, "Térreo", preso=True), parede(m, "Cobertura", preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0)),
          parede(m, "Subsolo", preso=True, base=0.5, p1=(0.0, 1.0), p2=(3.0, 1.0)),
          parede(m, "Térreo", preso=True, base=2.5, p1=(0.0, 2.0), p2=(3.0, 2.0)), parede(m, "Térreo", preso=True, p1=(0.0, 3.0), p2=(3.0, 3.0)),
          parede(m, "Térreo", preso=True, p1=(0.0, 4.0), p2=(3.0, 4.0)), parede(m, "Cobertura", p1=(0.0, 5.0), p2=(3.0, 5.0))]
    dupla(m, esquema, ws[3])
    _travar(m, ws[4])
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="registro ruim") as tr:
        tr.lado.alterar("paredes", cod(ws[5]), {"versao": 1})
    return ws


def sortear(rng, f, k):
    N = _nv()
    ns = {n.GlobalId: (n.Elevation or 0.0) for n in f.by_type("IfcBuildingStorey")}
    gs, plano = sorted(ns), []
    for i in range(rng.randint(1, 3)):
        a, tipo = rng.choice(gs), rng.choice(("cota", "cota", "cota", "apagar", "inserir", "renomear"))
        if tipo == "cota":
            plano.append(N.MudarCota(a, ns[a] + rng.choice(DZ) * k, rng.random() < 0.5))
        elif tipo == "apagar":
            plano.append(N.Apagar(a, rng.choice([None, *[g for g in gs if g != a]])))
        elif tipo == "inserir":
            acima = rng.random() < 0.5
            plano.append(N.Inserir(a, acima, f"Novo {i}", ns[a] + (1.0 if acima else -1.0) * rng.choice((0.4, 1.2, 2.0)) * k))
        else:
            plano.append(N.Renomear(a, f"Nome {rng.randint(0, 3)}"))
    return plano


def conferir(m, plano, ws):  # 1 = aplicou; 0 = recusa ou sem efeito
    N, P = _nv(), _pa()
    antes, n = m.foto(), passos(m)
    regs, d0 = {g: reg(m, g) for g in ws}, {g: alt(m, g) for g in ws}
    try:
        pv = N.previa(m.f, plano, lateral=m.lat)
    except N.NivelInvalido:
        with pytest.raises(N.NivelInvalido):
            aplicar(m, *plano)
        nada(m, antes, n)
        return 0
    if aplicar(m, *plano) is None:
        nada(m, antes, n)
        assert pv.invertidas == () and pv.soltas == (), f"{plano}: sem efeito, prévia {pv}"
        return 0
    vivas = [g for g in ws if P.existe(m.f, g)]
    soltas = tuple(sorted((g, NOME) for g in vivas if regs[g] is not None and reg(m, g) is None))
    inv = tuple(sorted((g, NOME) for g in vivas if (reg(m, g) or {}).get("invertida") is True))
    assert (pv.soltas, pv.invertidas) == (soltas, inv), f"{plano}: prévia {pv} x aplicar {soltas} {inv}"
    assert all(alt(m, g) == d0[g] for g, _ in soltas), f"{plano}: solta mudou o Depth"
    assert mover(m, True) is not None and R.diferencas(antes, m.foto()) == [], f"{plano}: desfazer"
    return 1


@pytest.mark.parametrize("estrago", ["nenhum", "singular", "sem_posicao", "segundo_edificio"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_previa_igual_aplicar_sorteio(novo, esquema, unidade, estrago):
    m = novo(esquema, unidade)
    ws = cenario(m, esquema)
    if estrago != "nenhum":
        estragar(m, estrago)
    rng = random.Random(f"c4h-{esquema}-{estrago}")
    feitos = sum(conferir(m, sortear(rng, m.f, m.k), ws) for _ in range(40))
    assert feitos >= 12 if estrago == "nenhum" else feitos == 0, f"planos aplicados: {feitos}"


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_apagar_com_destino_nao_destrava(novo, esquema, unidade):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, t = m.k, nivel(m.f, "Térreo").GlobalId
    g = parede(m, preso=True)
    aplicar(m, N.Inserir(t, True, "Mezanino", 1.5 * k))
    _travar(m, g)
    assert P.reconhecer_editavel(m.f, g).estado == "travada"
    d0, plano = alt(m, g), [N.Apagar(t, nivel(m.f, "Mezanino").GlobalId)]
    pv = N.previa(m.f, plano, lateral=m.lat)
    antes = m.foto()
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert pv.soltas == ((g, NOME),) and reg(m, g) is None and alt(m, g) == d0, f"prévia {pv}, registro {reg(m, g)}"
