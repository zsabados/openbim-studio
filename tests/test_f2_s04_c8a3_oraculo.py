# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C8a parte 3 (sonnet): painel da parede dentro do Propriedades + seta no 3D (spec F2-S04 §5.1, decisao 15).
Parte 1 (o widget `openbim_app.painel_parede.PainelParede`): test_f2_s04_c8a_oraculo (+c8a2). So le cartao+spec+este teste. Hoje: AttributeError.
CONTRATO.
  PainelPropriedades.painel_parede = PainelParede(), no layout acima do campo de busca e da arvore; escondido de inicio;
    `PainelPropriedades.limpar()` chama `painel_parede.limpar()`.
  ControladorPropriedades.fonte_edicao: atributo (None de inicio), chamavel sem argumento -> (sessao, historico) ou None. Em
    `selecao_mudou(guids)`, DEPOIS do que ja faz, com EXATAMENTE 1 guid e fonte devolvendo algo: `painel_parede.mostrar(guid, sessao,
    historico, unidade)` (unidade = self._unidade["comprimento"] ou None); caso contrario (0 ou varios guids, fonte None ou sem
    fonte, edicao desligada) `painel_parede.limpar()`. A decisao nao depende de haver modelo na ficha. `definir_sessao` e `definir_modelo`
    tambem limpam. `refrescar()` e `definir_unidades()` ja chamam selecao_mudou: o painel acompanha Ctrl+Z e a unidade.
  MainWindow: `_ctrl_propriedades.fonte_edicao` devolve (projeto.sessao, projeto.historico) se `self._edicao_ligada()` (chamado na hora),
    senao None. `painel_parede.editou` -> `self._aplicar_resumo(resumo)` (buscado em self na hora da chamada).
    `painel_parede.seta_mudou` -> `self.viewport_3d.definir_seta_parede(par)` (buscado na hora). editar_tipo_pedido/novo_tipo_pedido: C8b.
  PainelViewport3D.definir_seta_parede(par): par None limpa; par = (a, b), pontos no MUNDO em metros (z = linha de localizacao).
    Entra em `_atualizar_linhas` junto do resto (corte, medida, fantasma, eixos) e fica ate novo par/None. Desenha, na cor
    `painel_3d.COR_SETA_SELECAO` (diferente do corte, dos eixos e de parede_controle.COR_FANTASMA), no espaco da cena (mundo menos
    `_eixos_desl`): a linha a->b e a seta do fantasma (C7b): 2 segmentos saindo do meio c para tras, 1 de cada lado, com
    u = (b-a)/L, n = (-u_y, u_x, 0), k = min(0,3 m, L/4): c, c - u*k + n*k/2 e c, c - u*k - n*k/2. L < 1e-9: nada.
  Escopo de arquivos: o cartao nao lista painel_3d.py; e preciso (ver retorno do autor do oraculo)."""
import numpy as np
import pytest

from openbim_app import paredes, unidades
from test_f2_s04_c7b_oraculo import tem
from test_f2_s04_c7c2_oraculo import Tela, m, tela  # noqa: F401  (fixtures)
from test_f2_s04_c7c_oraculo import qapp  # noqa: F401
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)


def _parede(m):
    with m.s.ler() as f:
        ter = next(n.GlobalId for n in f.by_type("IfcBuildingStorey") if n.Name == "Térreo")
    return paredes.criar(m.s, m.h, paredes.Geo(ter, (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", None), fabrica=("Parede 15 cm", "Alvenaria"))


@pytest.fixture
def t(tela, m):
    w = tela.w
    tela.pp, tela.g, tela.resumos, tela.setas = w.painel_propriedades.painel_parede, _parede(m), [], []
    tela.mp.setattr(w, "_aplicar_resumo", lambda r=None, **k: tela.resumos.append(r))
    tela.mp.setattr(w.viewport_3d, "definir_seta_parede", tela.setas.append)
    return tela


def test_so_com_uma_parede_e_edicao_ligada(t, m):
    w, pp = t.w, t.pp
    assert pp.isHidden() and w._ctrl_propriedades.fonte_edicao is not None  # a janela ligou a fonte
    for guids in ((), (t.g, t.g + "x"), ("0" * 22,)):
        w._ctrl_propriedades.selecao_mudou(guids)
        assert pp.isHidden(), guids
    w._ctrl_propriedades.selecao_mudou((t.g,))
    assert not pp.isHidden() and t.setas[-1] is not None
    t.mp.setattr(w, "_edicao_ligada", lambda: False)  # edicao desligada: escondido, sem seta
    w._ctrl_propriedades.selecao_mudou((t.g,))
    assert pp.isHidden() and t.setas[-1] is None
    t.mp.setattr(w, "_edicao_ligada", lambda: True)
    w._ctrl_propriedades.selecao_mudou((t.g,))
    w.painel_propriedades.limpar()
    assert pp.isHidden() and t.setas[-1] is None
    w._ctrl_propriedades.selecao_mudou((t.g,))
    w._ctrl_propriedades.definir_sessao(None)
    assert pp.isHidden()


def test_unidade_edicao_resumo_e_desfazer(t, m):
    w, pp, c = t.w, t.pp, t.w._ctrl_propriedades
    c.definir_unidades(unidades.escolhas({"unidade_comprimento": "cm"}, m.f))
    c.selecao_mudou((t.g,))
    assert pp.edt_altura.text() == "280,0"
    pp.edt_altura.setText("300")
    pp.edt_altura.returnPressed.emit()
    assert len(t.resumos) == 1 and t.resumos[0].alterados and m.h.rotulo_desfazer == "Editar parede" and pp.edt_altura.text() == "300,0"
    assert t.setas[-1] is not None
    with m.s.escrever() as esc:  # Ctrl+Z de fora: refrescar (o _aplicar_resumo real o chama) refaz o painel
        m.h.desfazer(esc)
    c.refrescar()
    assert pp.edt_altura.text() == "280,0"


class _Cena:
    def __init__(self):
        self.hist = []

    def definir_linhas(self, seg, cor):
        self.hist.append((np.asarray(seg, float).reshape(-1, 2, 3).copy(), np.asarray(cor, float).reshape(-1, 3).copy()))

    def __getattr__(self, nome):
        return lambda *a, **k: None


def _seta(cena):
    from openbim_app.viewport import painel_3d as P3
    s, c = cena.hist[-1]
    return s[np.all(np.isclose(c, P3.COR_SETA_SELECAO), axis=1)]


def test_seta_no_3d(qapp, monkeypatch):
    from openbim_app.main_window import MainWindow
    from openbim_app.viewport import painel_3d as P3, parede_controle as PC
    w = MainWindow()
    v, cena = w.viewport_3d, _Cena()
    monkeypatch.setattr(v, "_cena", cena)
    monkeypatch.setattr(v, "_eixos_desl", np.array((1000.0, -2000.0, 3.0)))
    assert tuple(P3.COR_SETA_SELECAO) not in {(1.0, 0.85, 0.2), (0.93, 0.31, 0.62), tuple(PC.COR_FANTASMA)}
    v.definir_seta_parede(((1002.0, -1998.0, 4.0), (1006.0, -1998.0, 4.0)))
    s = _seta(cena)
    assert len(s) == 3 and tem(s, (2, 2, 1), (6, 2, 1)) and tem(s, (4, 2, 1), (3.7, 2.15, 1)) and tem(s, (4, 2, 1), (3.7, 1.85, 1))
    v.definir_seta_parede(((1002.0, -1998.0, 4.0), (1002.4, -1998.0, 4.0)))  # curta: k = L/4 = 0,1
    assert tem(_seta(cena), (2.2, 2, 1), (2.1, 2.05, 1)) and tem(_seta(cena), (2.2, 2, 1), (2.1, 1.95, 1))
    v._atualizar_linhas()  # outra coisa pede linhas: a seta continua
    assert len(_seta(cena)) == 3
    v.definir_seta_parede(None)
    assert len(_seta(cena)) == 0
    w.close()
