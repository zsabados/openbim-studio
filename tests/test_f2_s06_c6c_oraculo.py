# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C6 parte c (Opus, rodada 2 depois da revisão REV11; só o Opus edita): recálculo robusto do pilar preso.
Regras: spec F2-S06 §6; contrato do c6 e do c6b (importa de lá); LOTE_OPUS_REV11 itens 1, 2, 3, 4, 6 e 7.
Contrato novo (além do c6/c6b; metros na API):
  R1 Pilar importado editável SEM Axis, ou com Axis IfcIndexedPolyCurve, preso pelo mudar_pilar (altura igual: só grava o
     registro): mudar a cota do nível não levanta nada e o pilar acompanha como o resto (Depth novo, Axis do mesmo
     tamanho, editável, registro igual), em 1 passo "Editar níveis" (Ctrl+Z volta IFC e registro).
  R2 O recálculo regrava a peça como o _mudar faz (nada de mexer no Depth/Axis no lugar): Axis importado na ordem
     topo->base segue editável; ponto do eixo ou sólido dividido com outro pilar não muda o vizinho (editável e idêntico).
  R3 Altura do pilar preso acima de 100 m (limite da peça no ler_pilar) é tratada como a invertida: Depth e Axis ficam,
     "invertida": true, a prévia lista em invertidas; volta a false quando a altura cai para 0,01..100 m. O pilar não
     trava nem perde o vínculo pela própria altura (a parede também não perde). Exatamente 100 m: regrava.
     DÚVIDA AO PO: a parede (sem limite de altura) grava os 149,8 m; o pilar fica com a altura de antes e avisa. Outras
     saídas: gravar 100 m ("ajustada") ou subir o limite de 100 m da peça.
  R4 Registro só vale com |deslocamento_topo| <= 1000 (como base e deslocamento, spec §3). Fora disso = registro ruim:
     niveis.previa e niveis.aplicar não levantam, o registro sai no recálculo e o Depth fica. nan/inf não chegam ao
     registro: o lateral recusa na gravação (lateral.ObjetoInvalido, nada muda; conferido por sonda e fixado aqui).
  R6 niveis.previa sem nenhum registro "estrutura" não replaneja (N._planejar roda 1 vez só).
  R7 Pilar travado com registro: a prévia lista em soltas (como a parede) e o aplicar apaga o registro.
Hoje falha: R1 (KeyError/IndexError cru), R2 (eixo/sólido editado no lugar), R3 (trava e solta), R4 (RuntimeError ou
Depth de 1000 km), R6 e R7.
DÚVIDA AO PO (R3): o pilar acima de 100 m sai na lista "invertidas" da prévia (a Prévia não ganha campo, contrato c6b);
o texto da tela pode chamar de "invertida" um pilar alto demais. Aceitar ou pedir aviso próprio numa fatia de tela."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s04_c4a_oraculo import aplicar, nada, novo, passos, um_passo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, valido
from test_f2_s06_c6_oraculo import ESQ2, REGP, _nv, abrir, alt, corpo, forjar, gid, pil, reg


def _reps(m, g):
    return {r.RepresentationIdentifier: r for r in m.f.by_guid(g).Representation.Representations}


def _importar(m, g, modo):  # pilar como vem de outro programa (o motor só lê)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="importado"):
        pds, ax = m.f.by_guid(g).Representation, _reps(m, g)["Axis"]
        if modo == "sem_axis":
            pds.Representations = [r for r in pds.Representations if r != ax]
            m.f.remove(ax)  # representação solta reprova o validate
        elif modo == "indexado":
            lst = m.f.createIfcCartesianPointList3D([(0.0, 0.0, 0.0), (0.0, 0.0, float(corpo(m, g)[0].Depth))])
            ax.Items = [m.f.createIfcIndexedPolyCurve(lst, None, False)]
        else:  # invertido: topo -> base
            pts = ax.Items[0].Points
            ax.Items[0].Points = [pts[1], pts[0]]


def _foto_peca(m, g):  # tudo o que o vizinho não pode perder
    sol, eixo = corpo(m, g)
    return (sol.Depth, tuple(p.Coordinates for p in eixo.Points), _es().ler_pilar(m.f, g))


@pytest.mark.parametrize("modo,esquema,unidade", [
    ("sem_axis", "IFC4", "MILLIMETRE"), ("sem_axis", "IFC2X3", "METRE"), ("indexado", "IFC4", "MILLIMETRE"),
    ("invertido", "IFC4", "MILLIMETRE"), ("invertido", "IFC2X3", "METRE")])
def test_importado_preso_acompanha(novo, modo, esquema, unidade):  # R1 e R2 (eixo invertido)
    E, N, m = _es(), _nv(), abrir(novo, esquema, unidade)
    p = pil(m, preso=False, base=0.0, altura=3.0)  # vai exatamente do Térreo ao Cobertura
    _importar(m, p, modo)
    assert E.reconhecer_editavel_pilar(m.f, p).estado == "editavel", "a montagem do caso falhou"
    E.mudar_pilar(m.s, m.h, p, topo_preso=True)  # altura igual: só o registro
    assert reg(m, p) == REGP(m, "Cobertura")
    for cota in (3.5, 2.5):
        antes = m.foto()
        aplicar(m, N.MudarCota(gid(m, "Cobertura"), cota * m.k, False))  # não levanta (nem KeyError, nem IndexError)
        um_passo(m, antes, "Editar níveis")
        alt(m, p, cota)  # Depth regravado, Axis do mesmo tamanho, editável
        assert reg(m, p) == REGP(m, "Cobertura"), "segue preso"
    E.mudar_pilar(m.s, m.h, p, rotacao=0.5)  # continua editável pela API
    alt(m, p, 2.5)
    valido(m.f)


@pytest.mark.parametrize("modo", ["ponto", "solido"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_dividido_nao_muda_vizinho(novo, esquema, unidade, modo):  # R2: arquivo otimizado (entidades deduplicadas)
    N, m = _nv(), abrir(novo, esquema, unidade)
    p, q = pil(m, base=0.2), pil(m, preso=False, base=0.2, altura=2.8, ponto=(5.0, 5.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="dedup"):
        if modo == "ponto":  # o topo do eixo de q é o mesmo IfcCartesianPoint do de p
            ap, aq = corpo(m, p)[1], corpo(m, q)[1]
            aq.Points = [aq.Points[0], ap.Points[-1]]
        else:  # q usa o mesmo IfcExtrudedAreaSolid de p (mesmo perfil e altura, posição local)
            _reps(m, q)["Body"].Items = [corpo(m, p)[0]]
    alt(m, q, 2.8)
    fq = _foto_peca(m, q)
    antes = m.foto()
    aplicar(m, N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False))
    um_passo(m, antes, "Editar níveis")
    alt(m, p, 3.3)
    alt(m, q, 2.8)
    assert _foto_peca(m, q) == fq, "o vizinho fixo mudou"
    assert reg(m, q) is None and reg(m, p) == REGP(m, "Cobertura")
    valido(m.f)


def test_acima_de_100m_nao_solta(novo):  # R3
    E, N, m = _es(), _nv(), abrir(novo, "IFC4", "MILLIMETRE")
    p = pil(m)  # base 0,2 no Térreo, topo preso no Cobertura
    c, nome = gid(m, "Cobertura"), m.f.by_guid(p).Name
    aplicar(m, N.MudarCota(c, 100.2 * m.k, True))
    alt(m, p, 100.0)  # exatamente 100 m: regrava
    assert reg(m, p) == REGP(m, "Cobertura")
    for cota in (100.25, 150.0):  # 150 digitado no lugar de 1,50
        plano = [N.MudarCota(c, cota * m.k, True)]
        antes, n = m.foto(), passos(m)
        assert N.previa(m.f, plano, lateral=m.lat).invertidas == ((p, nome),), "a prévia avisa"
        nada(m, antes, n)
        aplicar(m, *plano)
        um_passo(m, antes, "Editar níveis")
        alt(m, p, 100.0)  # Depth e Axis de antes; segue editável
        assert reg(m, p) == REGP(m, "Cobertura", inv=True), "marca, não solta"
    aplicar(m, N.MudarCota(c, 3.0 * m.k, True))
    alt(m, p, 2.8)
    assert reg(m, p) == REGP(m, "Cobertura"), "ida e volta não perde o vínculo"
    E.mudar_pilar(m.s, m.h, p, rotacao=0.5)
    valido(m.f)


@pytest.mark.parametrize("d,fica", [(1e306, False), (1e6, False), (1000.001, False), (-1000.001, False),
                                    (1000.0, True), (-1000.0, True)])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_deslocamento_absurdo(novo, esquema, unidade, d, fica):  # R4 (limite 1000 m, borda inclusa)
    N, m = _nv(), abrir(novo, esquema, unidade)
    p = pil(m)
    forjar(m, p, deslocamento_topo=d)
    plano = [N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False)]
    antes, n = m.foto(), passos(m)
    N.previa(m.f, plano, lateral=m.lat)  # não levanta
    nada(m, antes, n)
    aplicar(m, *plano)  # não levanta
    um_passo(m, antes, "Editar níveis")
    alt(m, p, 2.8)  # registro ruim: vira fixa; registro bom: invertida (abaixo de 0,01 ou acima de 100 m), Depth fica
    assert reg(m, p) == (REGP(m, "Cobertura", d, True) if fica else None)
    aplicar(m, N.MudarCota(gid(m, "Cobertura"), 3.0 * m.k, False))  # o recálculo seguinte também passa
    valido(m.f)


@pytest.mark.parametrize("d", [float("nan"), float("inf"), float("-inf")])
def test_deslocamento_nao_finito_nao_grava(novo, d):  # R4: o lateral barra antes do recálculo
    from openbim_app.lateral import ObjetoInvalido
    m = abrir(novo, "IFC4", "MILLIMETRE")
    p = pil(m)
    antes, n = m.foto(), passos(m)
    with pytest.raises(ObjetoInvalido):
        forjar(m, p, deslocamento_topo=d)
    nada(m, antes, n)
    assert reg(m, p) == REGP(m, "Cobertura")


def test_previa_sem_registro_nao_replaneja(novo, monkeypatch):  # R6
    N, m = _nv(), abrir(novo, "IFC4", "MILLIMETRE")
    pil(m, preso=False)
    orig, chamadas = N._planejar, []
    monkeypatch.setattr(N, "_planejar", lambda *a, **kw: chamadas.append(1) or orig(*a, **kw))
    assert N.previa(m.f, [N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False)], lateral=m.lat)[3:] == ((), ())
    assert len(chamadas) == 1, "sem registro estrutura: não planeja de novo"


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_travado_com_registro_solta_na_previa(novo, esquema, unidade):  # R7
    E, N, m = _es(), _nv(), abrir(novo, esquema, unidade)
    p = pil(m)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="importado"):
        corpo(m, p)[0].ExtrudedDirection = m.f.createIfcDirection((0.5, 0.0, 1.0))
    assert E.reconhecer_editavel_pilar(m.f, p).estado == "travada", "a montagem do caso falhou"
    plano = [N.MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False)]
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    assert pv.soltas == ((p, m.f.by_guid(p).Name),) and pv.invertidas == (), "a prévia avisa como na parede"
    nada(m, antes, n)
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert reg(m, p) is None and corpo(m, p)[0].Depth == pytest.approx(2.8 * m.k), "vira fixa, Depth fica"
    valido(m.f)
