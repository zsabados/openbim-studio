# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C6b, parte 3 (rodada 2, após a revisão reprovada; só o autor do oráculo edita). Fixture `c6`, `espiao` e
auxiliares nos oráculos c6b e c6b2. Fixado aqui (vermelho no código da rodada 1):
  Troca de projeto (w._ligar_projeto(outro)) com parcial em curso: nada do projeto velho fica pendente (aguardar_3d volta
      True na hora) e o primeiro passo no projeto novo leva só o Resumo dele (o do velho nunca vai à cena nova).
  Recarga inteira (cota de nível pelo _seguir_niveis, ou viewport_3d.carga_em_curso() no pedido): o parcial em curso fica
      obsoleto; o resultado dele nunca vai à cena e nada fica pendente.
  Peça apagada, outra criada, Ctrl+Z, Ctrl+Z: a apagada volta à cena, à árvore, aos mapas da visibilidade e a
      w._produtos_3d (classe certa).
  w._pedir_parcial(pr, resumo) (chamada direta): a thread de uma geração já obsoleta, ao conseguir o ler(), confere a
      geração e não gera malha (nem afetados nem lote_parcial); só a última gera, com todos os pendentes.
  w._seguir_niveis() -> bool sempre (False quando nada mudou; nunca None).
Fora deste oráculo (não é comportamento): anotação -> Resumo | None de SessaoPastas.desfazer/refazer."""
import shutil
import threading

from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  (fixtures)
from test_f2_s04_c6b2_oraculo import espiao  # noqa: F401  (fixture)
from test_f2_s04_c6b_oraculo import _vis_tem, c6, gl, guid, laje, mover, ok, passo  # noqa: F401  (c6 = fixture)


def _escrever(pr, fn):
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        fn(tx.ifc)
    return tx.resumo


def _escrever_em_thread(pr, fn, solta):
    """Escrita do usuário enquanto o parcial segura ler(): solta o espião e espera a escrita terminar."""
    res = {}
    th = threading.Thread(target=lambda: res.setdefault("r", _escrever(pr, fn)))
    th.start()
    solta.set()
    th.join(15.0)
    assert not th.is_alive(), "escrita não terminou"
    return res["r"]


def _escoar(s=1.0):  # deixa chegar à tela o resultado de qualquer thread velha
    _aguardar(lambda: False, s)


def _fechar_os_dois(w):
    ant, w._projeto_anterior = w._projeto_anterior, None
    if ant is not None and ant is not w.projeto:
        w._encerrar_projeto(ant)
    w._fechar_projeto_atual()


def _nivel_com_posicao(c6):
    """O modelo do S01 nasce com o nível sem posição (níveis inválidos): dá uma, como no c6b test_05. Sem malha: sem parcial."""
    ter = guid(c6, "Terreo")

    def posicao(f):
        s = f.by_guid(ter)
        s.ObjectPlacement, s.Elevation = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint((0.0, 0.0, 0.0)))), 0.0
    passo(c6, posicao)
    ok(c6)
    return ter


def _parcial_preso_e_troca(c6, espiao, tmp_path):
    """Projeto A com parcial (apaga B, move A) preso no espião; liga a cópia como projeto novo e solta a thread."""
    from openbim_app import autosave
    w = c6.w
    espiao.sessao, espiao.solta = w.projeto.sessao, threading.Event()
    b_ = guid(c6, "B")
    passo(c6, lambda f: (mover("A")(f), f.remove(f.by_guid(b_))))
    assert _aguardar(lambda: bool(espiao.chamadas), 10)
    ifc_b = tmp_path / "proj_b.ifc"
    shutil.copy2(w.projeto.caminho, ifc_b)  # mesmos GlobalId (Salvar como / v2)
    pr_b = autosave.abrir_projeto(ifc_b, perguntar=lambda *a: "descartar")
    w._ligar_projeto(pr_b)
    espiao.solta.set()
    _escoar(0.5)
    return pr_b, b_


# ---------------------------------------------------------------- vermelhos na rodada 1

def test_r1_troca_de_projeto_nao_deixa_parcial_pendente(c6, espiao, tmp_path):
    w = c6.w
    try:
        _parcial_preso_e_troca(c6, espiao, tmp_path)
        assert w.aguardar_3d(0.4), "projeto novo esperando o parcial do projeto velho"
    finally:
        _fechar_os_dois(w)


def test_r2_primeiro_passo_no_projeto_novo_so_com_o_resumo_dele(c6, espiao, tmp_path):
    w = c6.w
    try:
        pr_b, b_ = _parcial_preso_e_troca(c6, espiao, tmp_path)
        w._produtos_3d = {g: ("IfcWall", g) for g in c6.cena.guids}  # a carga do projeto novo (abrir_ifc é falso)
        c6.cena.at.clear()
        espiao.sessao = pr_b.sessao
        passo(c6, mover("A"))
        ok(c6)
        _escoar(0.5)
        assert all(b_ not in rem for _, rem, _ in c6.cena.at), "Resumo do projeto velho apagou B no projeto novo"
        assert b_ in c6.cena.guids
        assert c6.cena.at and guid(c6, "A") in gl(c6.cena.at[-1][0]), "o passo do projeto novo não chegou à cena"
    finally:
        _fechar_os_dois(w)


def test_r3_cota_de_nivel_torna_o_parcial_em_curso_obsoleto(c6, espiao):
    from openbim_app import niveis as N
    w = c6.w
    pr, ter = w.projeto, _nivel_com_posicao(c6)
    c6.cena.at.clear()
    espiao.sessao, espiao.solta = pr.sessao, threading.Event()
    passo(c6, mover("A"))
    assert _aguardar(lambda: bool(espiao.chamadas), 10)
    res = {}
    th = threading.Thread(target=lambda: res.setdefault("r", N.aplicar(pr.sessao, pr.historico, [N.MudarCota(ter, 1.0, False)])))
    th.start()
    espiao.solta.set()
    th.join(15.0)
    assert not th.is_alive()
    w._aplicar_resumo(res["r"])  # o resultado velho ainda está na fila do sinal
    assert _aguardar(lambda: bool(c6.lotes), 10), "cota de nível: recarga de hoje"
    assert w.aguardar_3d(2.0), "parcial obsoleto continua pendente depois da recarga"
    _escoar()
    assert c6.cena.at == [], "parcial velho aplicado depois da recarga inteira por cota"


def test_r4_carga_em_curso_torna_o_parcial_em_curso_obsoleto(c6, espiao, monkeypatch):
    w = c6.w
    pr = w.projeto
    espiao.sessao, espiao.solta = pr.sessao, threading.Event()
    passo(c6, mover("A"))
    assert _aguardar(lambda: bool(espiao.chamadas), 10)
    em_curso = [True]
    monkeypatch.setattr(w.viewport_3d, "carga_em_curso", lambda: em_curso[0])
    r2 = _escrever_em_thread(pr, laje, espiao.solta)
    w._aplicar_resumo(r2)  # carga em curso: recarga inteira, sem parcial
    em_curso[0] = False  # a carga termina antes do resultado velho chegar à tela
    assert w.aguardar_3d(2.0), "parcial obsoleto continua pendente depois da recarga"
    _escoar()
    assert c6.cena.at == [], "parcial velho aplicado depois da recarga inteira por carga em curso"


def test_r5_apagar_criar_desfazer_desfazer_volta_a_arvore_e_visibilidade(c6):
    w = c6.w
    b_ = guid(c6, "B")
    w.apagar_guids([b_])
    ok(c6)
    passo(c6, laje)  # árvore e visibilidade remontam (já sem B)
    ok(c6)
    assert _aguardar(lambda: _vis_tem(w, guid(c6, "Laje"), "IfcSlab"), 10)
    w.action_desfazer.trigger()
    ok(c6)
    w.action_desfazer.trigger()
    ok(c6)
    assert b_ in c6.cena.guids, "Ctrl+Z do apagar devolve B à cena"
    assert _aguardar(lambda: bool(w.painel_modelo.modelo_arvore().indices_para_guids([b_])), 10), "B fora da árvore"
    assert _aguardar(lambda: _vis_tem(w, b_, "IfcWall"), 10), "B fora dos mapas da visibilidade"
    assert w._produtos_3d.get(b_, ("",))[0] == "IfcWall"


def test_r6_geracao_obsoleta_nao_gera_malha(c6, espiao):
    w = c6.w
    pr = w.projeto
    espiao.sessao = pr.sessao
    r1, r2 = _escrever(pr, mover("A")), _escrever(pr, mover("B"))
    with pr.sessao.escrever():  # as duas threads esperam o ler(); quando entram, a 1ª já é obsoleta
        w._pedir_parcial(pr, r1)
        _aguardar(lambda: False, 0.2)  # a thread 1 já espera o ler(): conferir a geração só ao nascer não basta
        w._pedir_parcial(pr, r2)
        _aguardar(lambda: False, 0.2)
    ok(c6)
    _escoar(0.5)
    assert len(espiao.chamadas) == 1, f"geração obsoleta gerou malha: {len(espiao.chamadas)} chamadas"
    assert len(c6.cena.at) == 1 and {guid(c6, "A"), guid(c6, "B")} <= gl(c6.cena.at[0][0])


def test_r7_seguir_niveis_devolve_bool(c6):
    w = c6.w
    _nivel_com_posicao(c6)
    assert w._niveis is not None, "níveis válidos depois de dar posição ao nível"
    assert w._seguir_niveis() is False, "nada mudou: False, não None"


# ---------------------------------------------------------------- guardas (verdes na rodada 1)

def test_g1_resultado_do_projeto_velho_nunca_vai_a_cena_nova(c6, espiao, tmp_path):
    w = c6.w
    try:
        _parcial_preso_e_troca(c6, espiao, tmp_path)
        _escoar()
        assert c6.cena.at == []
    finally:
        _fechar_os_dois(w)


def test_g2_apagar_tudo_e_desfazer(c6):
    w = c6.w
    todos = sorted(c6.cena.guids)
    w.apagar_guids(todos)
    ok(c6)
    assert c6.cena.guids == set()
    w.action_desfazer.trigger()
    ok(c6)
    assert c6.cena.guids == set(todos)


def test_g3_apagar_e_desfazer_volta_a_arvore_e_visibilidade(c6):
    w = c6.w
    b_ = guid(c6, "B")
    w.apagar_guids([b_])
    ok(c6)
    w.action_desfazer.trigger()
    ok(c6)
    assert b_ in c6.cena.guids
    assert _aguardar(lambda: bool(w.painel_modelo.modelo_arvore().indices_para_guids([b_])), 10)
    assert _aguardar(lambda: _vis_tem(w, b_, "IfcWall"), 10)


def test_g4_desfazer_da_sessao_devolve_o_resumo(c6):
    from openbim_app.transacao import Resumo
    passo(c6, mover("A"))
    ok(c6)
    assert isinstance(c6.w.painel_modelo.sessao_pastas.desfazer(), Resumo)
