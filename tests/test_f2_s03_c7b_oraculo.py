# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C7b (sonnet): eixos no 3D e Vista > Grade de eixos. Cartão C7b critérios 1 a 8; spec §3.3 (9 = prints, fora).
CONTRATO (nomes fixados aqui; o implementador não muda este arquivo):
  PainelViewport3D.definir_eixos(segmentos, cotas_niveis): segmentos = saída de eixos.segmentos (lista de (nome, a, b), metros no
      MUNDO, já repetida por nível); cotas_niveis = cotas z dos níveis em metros. None ou [] limpa. O painel guarda o mundo e
      subtrai o deslocamento do primeiro lote (lote.deslocamento; zero sem lote), em qualquer ordem (eixos antes ou depois do lote).
      Cada eixo vira pedaços tracejados feitos em Python (traço <= 0,50 m, vão 0,25 m), cor fixa só dos eixos (diferente da do
      corte e da medida), somados no MESMO definir_linhas de _atualizar_linhas (corte + medida + eixos, nunca um sem o outro).
  PainelViewport3D.definir_eixos_visiveis(bool) (padrão True): False tira linhas e rótulos; True devolve igual, sem novo definir_eixos.
  PainelViewport3D.rotulos_eixos() -> [(nome, (x, y, z))] metros no MUNDO: 1 por eixo, na ponta inicial, só no nível de menor
      cota (os widgets flutuantes mostram isto); [] se limpo ou oculto.
  enquadrar_tudo(duracao_ms=0) sem peças enquadra a caixa dos eixos (alvo = centro dela).
  MainWindow.acao_grade_eixos: QAction checável "Grade de eixos" no menu Vista, marcada desde o início; alternar chama
      viewport_3d.definir_eixos_visiveis(estado). MainWindow chama viewport_3d.definir_eixos(eixos.segmentos(arquivo), cotas em
      metros) ao abrir o projeto (sem grade: segmentos vazios) e em _aplicar_resumo() quando a grade ou as cotas mudaram.
  CarregadorMalhas.excluir inclui "IfcGrid" (não vira caixa nem 'peça sem desenho')."""
import numpy as np
import pytest
from PySide6.QtWidgets import QMenu

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo: fixture)
from test_f1_s07_n6a_oraculo import _CenaMedida, _LoteFalso, _construir, _fechar, qapp  # noqa: F401  (qapp: fixture)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from openbim_app import eixos as E, niveis as N

U = [("A", 0.0), ("B", 4.0), ("C", 8.0), ("D", 12.0)]
V = [("1", 0.0), ("2", 3.0), ("3", 6.0)]
ORIGEM = np.zeros(3)


def seg(z):  # grade 4 x 3 em 2 níveis: 14 segmentos, 7 nomes
    return [(n, (x0, y0, zz), (x1, y1, zz)) for zz in z for n, x0, y0, x1, y1 in
            [(n, p, 0.0, p, 6.0) for n, p in U] + [(n, 0.0, p, 12.0, p) for n, p in V]]


class _Lote(_LoteFalso):
    def __init__(self, desl):
        super().__init__(("a" * 22, (0.0, 0.0, 0.0), (2.0, 2.0, 2.0)))
        self.deslocamento = tuple(desl)


@pytest.fixture
def pn(qapp, tmp_path, monkeypatch):
    p = _construir(qapp, tmp_path, monkeypatch, com_lote=False)
    yield p
    _fechar(p)


def ultima(p):
    return p._cena.linhas_historico[-1]


def eixos_em(p, base=None, desl=ORIGEM):  # linhas só dos eixos (cor fora da base), no mundo
    s, c = ultima(p)
    cb = {tuple(x) for x in (base[1] if base is not None else [])}
    m = np.array([tuple(x) not in cb for x in c], bool) if len(c) else np.zeros(0, bool)
    assert len({tuple(x) for x in c[m]}) <= 1, "cor dos eixos é uma só"
    return s[m] + desl


def comprimento(s):
    return float(np.linalg.norm(s[:, 1] - s[:, 0], axis=1).sum())


def confere_tracejado(s, segs):
    assert len(s) and np.linalg.norm(s[:, 1] - s[:, 0], axis=1).max() <= 0.5 + 1e-6
    total = sum(np.linalg.norm(np.subtract(b, a)) for _, a, b in segs)
    assert 0.5 * total <= comprimento(s) <= 0.8 * total, "traço 0,50 / vão 0,25"
    for a, b in s:  # cada pedaço está sobre um segmento
        assert any(np.allclose(np.cross(np.subtract(q, p), np.subtract(a, p)), 0, atol=1e-5) and abs(a[2] - p[2]) < 1e-6
                   and min(p[0], q[0]) - 1e-5 <= a[0] <= max(p[0], q[0]) + 1e-5
                   and min(p[1], q[1]) - 1e-5 <= a[1] <= max(p[1], q[1]) + 1e-5 for _, p, q in segs)


def test_01_grade_em_dois_niveis_tracejada_com_7_rotulos_no_mais_baixo(pn):
    pn.definir_eixos(seg((0.0, 3.0)), [0.0, 3.0])
    s = eixos_em(pn)
    confere_tracejado(s, seg((0.0, 3.0)))
    assert {round(float(z), 6) for z in s[:, :, 2].ravel()} == {0.0, 3.0}
    r = pn.rotulos_eixos()
    assert sorted(n for n, _ in r) == sorted("ABCD123") and {round(p[2], 6) for _, p in r} == {0.0}
    assert dict(r)["B"][:2] == (4.0, 0.0) and dict(r)["2"][:2] == (0.0, 3.0)
    pn.definir_eixos(None, [])
    assert len(eixos_em(pn)) == 0 and pn.rotulos_eixos() == []
    pn.definir_eixos(seg((0.0,)), [0.0])
    pn.definir_eixos([], [])
    assert len(eixos_em(pn)) == 0 and pn.rotulos_eixos() == []


def test_02_corte_medida_e_eixos_somam(pn, monkeypatch):
    pn.adicionar_lote(_Lote((0, 0, 0)))
    pn.ligar_corte("caixa")
    base = ultima(pn)
    assert len(base[0]) > 0, "régua: o corte desenha linhas"
    monkeypatch.setattr(pn._medicao_ctrl, "ativo", lambda: True)
    monkeypatch.setattr(pn._medicao_ctrl, "linhas", lambda: (np.array([[[0, 0, 0], [1, 1, 1]]], float), np.array([[0.1, 0.9, 0.9]])))
    pn._atualizar_linhas()
    base = ultima(pn)
    n = len(pn._cena.linhas_historico)
    pn.definir_eixos(seg((0.0, 3.0)), [0.0, 3.0])
    s, c = ultima(pn)
    assert len(pn._cena.linhas_historico) == n + 1, "uma só chamada de definir_linhas"
    assert len(s) > len(base[0]) and np.allclose(s[:len(base[0])], base[0]) and np.allclose(c[:len(base[1])], base[1])
    confere_tracejado(eixos_em(pn, base), seg((0.0, 3.0)))


def test_03_desligar_e_ligar_grade(pn):
    pn.definir_eixos(seg((0.0, 3.0)), [0.0, 3.0])
    antes, rot = ultima(pn), pn.rotulos_eixos()
    pn.definir_eixos_visiveis(False)
    assert len(eixos_em(pn)) == 0 and pn.rotulos_eixos() == []
    pn.definir_eixos_visiveis(True)
    assert np.allclose(ultima(pn)[0], antes[0]) and pn.rotulos_eixos() == rot


def test_04_mudar_cota_acompanha(pn):
    pn.definir_eixos(seg((0.0, 3.0)), [0.0, 3.0])
    pn.definir_eixos(seg((0.0, 4.0)), [0.0, 4.0])  # Cobertura +1 m
    assert {round(float(z), 6) for z in eixos_em(pn)[:, :, 2].ravel()} == {0.0, 4.0}
    pn.definir_eixos(seg((0.0, 3.0)), [0.0, 3.0])  # Ctrl+Z
    assert {round(float(z), 6) for z in eixos_em(pn)[:, :, 2].ravel()} == {0.0, 3.0}
    assert len(pn.rotulos_eixos()) == 7


def test_06_deslocamento_da_cena(pn):
    desl = np.array([1000.0, -2000.0, 50.0])
    pn.definir_eixos(seg((0.0, 3.0)), [0.0, 3.0])  # eixos antes do lote; ao chegar o lote as linhas se refazem
    pn.adicionar_lote(_Lote(desl))
    s = eixos_em(pn, desl=desl)
    confere_tracejado(s, seg((0.0, 3.0)))
    pn.limpar()
    pn.adicionar_lote(_Lote(desl))
    pn.definir_eixos(seg((0.0,)), [0.0])  # eixos depois do lote
    confere_tracejado(eixos_em(pn, desl=desl), seg((0.0,)))
    assert dict(pn.rotulos_eixos())["C"] == (8.0, 0.0, 0.0), "rótulo informado no mundo"


def test_07_enquadrar_tudo_sem_pecas_enquadra_os_eixos(pn):
    pn.enquadrar_tudo(duracao_ms=0)
    antes = pn.estado_camera()
    pn.definir_eixos(seg((0.0,)), [0.0])
    pn.enquadrar_tudo(duracao_ms=0)
    cam = pn.estado_camera()
    assert np.allclose(cam.alvo, (6.0, 3.0, 0.0), atol=0.5) and cam.distancia != antes.distancia


def test_05_grade_fora_do_carregador_e_de_pecas_sem_desenho():
    from openbim_app.pecas_sem_desenho import listar_pecas_sem_desenho
    from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas
    assert "IfcGrid" in CarregadorMalhas("x.ifc").excluir
    r = type("R", (), {"simplificadas": [(1, "g1", "IfcGrid", "Grade", "x", 0)], "sem_malha": [(2, "g2", "IfcGrid", "x")]})()
    assert listar_pecas_sem_desenho(r, {}) == []


def test_08_janela_menu_abertura_e_niveis(tmp_path, monkeypatch, novo):
    m = novo(casa())
    E.aplicar_grade(m.s, m.h, U, V)
    ifc = tmp_path / "obra" / "Casa.ifc"
    ifc.parent.mkdir()
    m.f.write(str(ifc))
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        vp, chamadas, vis = w.viewport_3d, [], []
        monkeypatch.setattr(vp, "definir_eixos", lambda s, c: chamadas.append((list(s or []), sorted(c or []))), raising=False)
        monkeypatch.setattr(vp, "definir_eixos_visiveis", vis.append, raising=False)
        a = getattr(w, "acao_grade_eixos", None)
        assert a is not None and a.isCheckable() and a.isChecked() and a.text().replace("&", "") == "Grade de eixos"
        assert any(a in mn.actions() for mn in w.menuBar().findChildren(QMenu) if mn.title().replace("&", "") == "Vista")
        _abrir_e_esperar(w, ifc)
        assert _aguardar(lambda: chamadas, 10), "abrir o projeto chama definir_eixos"
        segs, cotas = chamadas[-1]
        assert len(segs) == 14 and cotas == [0.0, 3.0] and {round(s[1][2], 6) for s in segs} == {0.0, 3.0}
        pr = w.projeto
        cob = next(n for n in _niveis(pr) if n.nome == "Cobertura")
        assert N.aplicar(pr.sessao, pr.historico, [N.MudarCota(cob.guid, 4000.0, False)]) is not None
        w._aplicar_resumo()
        assert _aguardar(lambda: chamadas[-1][1] == [0.0, 4.0], 10) and {round(s[1][2], 6) for s in chamadas[-1][0]} == {0.0, 4.0}
        w.action_desfazer.trigger()
        assert _aguardar(lambda: chamadas[-1][1] == [0.0, 3.0], 10)
        a.trigger()
        assert vis == [False] and not a.isChecked()
        a.trigger()
        assert vis == [False, True]


def _niveis(pr):
    with pr.sessao.ler() as f:
        return N.ler_niveis(f)
