# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7c (sonnet): barra de opcoes da parede, botao Parede na coluna, comando WA (spec F2-S04 §4.1, decisoes 4, 13, 17, 20).
Hoje: ImportError (parede_opcoes) / falta o botao e o ramo WA. So le o cartao+spec+este teste. CONTRATO.
Modulo novo `openbim_app.viewport.parede_opcoes` (sem import de obim_geometria; regra 9):
  NivelParede(guid, nome, cota) cota em METROS no mundo; TipoParede(guid, nome, espessura) espessura em metros;
  ALTURA_PADRAO = 2.80 (§4.1); FABRICA = ("Parede 15 cm", "Alvenaria") e ESPESSURA_FABRICA = 0.15 (§2.2: so sem tipo de 1 camada).
  LINHAS = ("eixo", "esquerda", "direita") (§4.1, decisao 4).
  nivel_padrao(niveis) -> guid | None: o de menor cota entre os >= 0; senao o de menor cota; lista vazia: None (§4.1).
  ler_niveis_validos(sessao) -> [NivelParede] por cota; [] se nao ha nivel ou algum nivel e invalido (`niveis.niveis_ok`); metros = z do
      placement do nivel / unidade do arquivo. ler_tipos(sessao) -> [TipoParede] por nome, so IfcWallType de exatamente 1 camada.
  BarraOpcoesParede(QWidget)(parent=None); objectName "BarraOpcoesParede"; `recarregar(niveis, tipos, simbolo="m")` (guarda a escolha
      de nivel/tipo/linha/topo/altura/encadear que ainda vale; nivel que sumiu: padrao); sinal `mudou()` a cada mudanca de escolha.
      nivel()/definir_nivel(g); tipo()/definir_tipo(g) (None se nao ha tipos; padrao = 1o por nome); linha()/definir_linha(k);
      encadear()/definir_encadear(b) (padrao True); topo_preso()/definir_topo_preso(b) (padrao False); altura() -> metros ou None se o texto
      e invalido; texto_altura(); digitar_altura(texto) (unidade do projeto, `unidades.ler_comprimento`); altura_valida();
      topo_preso_disponivel() (False no ultimo nivel) e motivo_topo() (texto nao vazio quando indisponivel; "" senao); com o topo
      indisponivel, topo_preso() e False (mudar para o ultimo nivel solta o topo); fabrica() -> FABRICA (via self.tr) se tipo() e None, senao None;
      molde() -> paredes.Geo(nivel, (0,0), (0,0), base 0.0, altura, espessura, linha, tipo) ou None (altura invalida sem topo preso;
      espessura = a do tipo, ou ESPESSURA_FABRICA); cota() -> metros do nivel.
Coluna: 3o botao exclusivo "Parede" (acao objectName "FerramentaParede", dica com "Parede" e "WA"), depois de Medir; `escolher_ferramenta("parede")`
  emite ferramenta_escolhida("parede"). Formato 76: Parede na 2a linha, x do Selecionar; 44 e 148: um embaixo do outro.
MainWindow: `barra_parede` (BarraOpcoesParede, nasce uma vez e vive a sessao: o nivel escolhido e lembrado); `_acionar_comando("parede")` =
  clique no botao: `_iniciar_parede()`. Com edicao ligada e niveis validos: barra.recarregar, barra visivel (`barra_parede_visivel() -> bool`; barra em QToolBar no topo, nunca sobre a janela nativa do 3D) e
  viewport_3d.iniciar_parede(sessao, historico, barra.molde(), cota=barra.cota(), simbolo=<unidade do projeto>, encadear=,
  topo_preso=, fabrica=barra.fabrica()); nunca `definir_ferramenta("parede")`. Sem edicao, sem nivel valido, altura invalida,
  ModeloOcupado ou iniciar_parede False: aviso (ms > 0), nao entra, coluna volta a Selecionar, barra oculta. `ferramenta_mudou`
  (Esc) e outra ferramenta na coluna escondem a barra; outra ferramenta chama viewport_3d.definir_ferramenta(nome) (desliga a
  parede). Barra muda com a ferramenta ativa (`parede_ativa()`): chama iniciar_parede de novo (recomendacao; duvida ao PO).
  Chame `parede_opcoes.ler_niveis_validos` pelo modulo (o teste a troca por monkeypatch). Texto novo: `self.tr`.
  Ctrl+Z (`desfazer_global`) com parede_ativa(): encerrar_cadeia_parede() ANTES de desfazer; sem parede ativa nao chama."""
import ast
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo = fixture)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

APP = Path(__file__).resolve().parent.parent / "app" / "openbim_app"


def _po():
    from openbim_app.viewport import parede_opcoes
    return parede_opcoes


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def m(novo):
    return novo(casa(unidade="MILLIMETRE"), k=1000)  # Terreo 0 m, Cobertura 3 m


def _sem_niveis(m):
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="t"):
        for n in esc.arquivo.by_type("IfcBuildingStorey"):
            esc.arquivo.remove(n)


def _barra(m, **kw):
    P = _po()
    b = P.BarraOpcoesParede()
    b.recarregar(P.ler_niveis_validos(m.s), P.ler_tipos(m.s), **kw)
    return b


def test_niveis_tipos_e_padrao(m):
    P = _po()
    ns = P.ler_niveis_validos(m.s)
    assert [(n.nome, n.cota) for n in ns] == [("Térreo", 0.0), ("Cobertura", 3.0)]
    assert P.ler_tipos(m.s) == []
    from openbim_app import paredes
    g = paredes.criar_tipo(m.s, m.h, "Parede 20", 0.2, "Concreto")
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="t"):  # tipo sem camada fica de fora
        esc.arquivo.create_entity("IfcWallType", GlobalId=__import__("ifcopenshell").guid.new(), Name="Vazio", PredefinedType="STANDARD")
    [t] = P.ler_tipos(m.s)
    assert (t.guid, t.nome, round(t.espessura, 9)) == (g, "Parede 20", 0.2)
    N = lambda *c: [P.NivelParede(f"G{i}", f"n{i}", v) for i, v in enumerate(c)]  # noqa: E731
    assert P.nivel_padrao(N(-3.0, 0.0, 3.0)) == "G1" and P.nivel_padrao(N(-3.0, 2.0, 5.0)) == "G1"
    assert P.nivel_padrao(N(-6.0, -3.0)) == "G0" and P.nivel_padrao(N(5.0, 2.0)) == "G1" and P.nivel_padrao([]) is None
    _sem_niveis(m)
    assert P.ler_niveis_validos(m.s) == []


def test_padroes_e_molde(qapp, m):
    P = _po()
    b = _barra(m)
    assert b.objectName() == "BarraOpcoesParede" and P.LINHAS == ("eixo", "esquerda", "direita")
    assert (b.altura(), b.linha(), b.encadear(), b.topo_preso(), b.tipo()) == (P.ALTURA_PADRAO, "eixo", True, False, None)
    assert P.ALTURA_PADRAO == 2.8 and b.nivel() == P.ler_niveis_validos(m.s)[0].guid and b.cota() == 0.0
    assert b.fabrica() == ("Parede 15 cm", "Alvenaria") and P.ESPESSURA_FABRICA == 0.15
    g = b.molde()
    assert (g.nivel, g.base, g.altura, g.espessura, g.linha, g.tipo) == (b.nivel(), 0.0, 2.8, 0.15, "eixo", None)
    b.definir_linha("esquerda")
    assert b.molde().linha == "esquerda"
    from openbim_app import paredes
    tg = paredes.criar_tipo(m.s, m.h, "Parede 20", 0.2, "Concreto")
    b.recarregar(P.ler_niveis_validos(m.s), P.ler_tipos(m.s))
    g = b.molde()
    assert b.tipo() == tg and g.tipo == tg and round(g.espessura, 9) == 0.2 and b.fabrica() is None and b.linha() == "esquerda"


def test_topo_preso_altura_e_sinal(qapp, m):
    b = _barra(m)
    ter, cob = (n.guid for n in _po().ler_niveis_validos(m.s))
    avisos = []
    b.mudou.connect(lambda: avisos.append(1))
    assert b.topo_preso_disponivel() and b.motivo_topo() == ""
    b.definir_topo_preso(True)
    assert b.topo_preso() and avisos
    b.definir_nivel(cob)  # ultimo nivel: sem nivel de cima (§4.1, decisao 13)
    assert not b.topo_preso_disponivel() and b.motivo_topo() and not b.topo_preso()
    b.definir_topo_preso(True)
    assert not b.topo_preso() and b.cota() == 3.0
    b.definir_nivel(ter)
    b.digitar_altura("3,2")
    assert b.altura() == 3.2 and b.altura_valida() and b.molde().altura == 3.2
    b.digitar_altura("abc")
    assert b.altura() is None and not b.altura_valida() and b.molde() is None
    b.definir_topo_preso(True)
    assert b.molde() is not None  # altura nao conta com topo preso
    b.recarregar(_po().ler_niveis_validos(m.s), [], simbolo="cm")
    b.digitar_altura("300")
    assert b.altura() == 3.0


def test_recarregar_guarda_escolha(qapp, m):
    P = _po()
    b = _barra(m)
    ter, cob = (n.guid for n in P.ler_niveis_validos(m.s))
    b.definir_nivel(cob)
    b.definir_encadear(False)
    b.recarregar(P.ler_niveis_validos(m.s), [])
    assert b.nivel() == cob and not b.encadear()
    b.recarregar([n for n in P.ler_niveis_validos(m.s) if n.guid == ter], [])
    assert b.nivel() == ter


def test_botao_parede_na_coluna(qapp):
    from openbim_app.coluna_ferramentas import ColunaFerramentas
    c = ColunaFerramentas()
    acoes = [a.objectName() for a in c.actions() if a.objectName().startswith("Ferramenta")]
    assert acoes == [
        "FerramentaSelecionar", "FerramentaMedir",
        "FerramentaMover", "FerramentaCopiar", "FerramentaGirar",
        "FerramentaEspelhar", "FerramentaAlinhar", "FerramentaAparar/Estender",
        "FerramentaParede", "FerramentaPorta", "FerramentaJanela", "FerramentaPiso", "FerramentaForro", "FerramentaRodapé", "FerramentaEstrutura", "FerramentaLinha", "FerramentaÁrea",
    ]
    a = next(x for x in c.actions() if x.objectName() == "FerramentaParede")
    assert a.isCheckable() and a.text() == "Parede" and "WA" in a.toolTip()
    escolhidas = []
    c.ferramenta_escolhida.connect(escolhidas.append)
    c.escolher_ferramenta("parede")
    assert escolhidas == ["parede"] and c.ferramenta() == "parede" and not c._acoes["selecionar"].isChecked()
    for largura in (148, 44, 76):
        c.definir_largura(largura)
        c.show()
        QTest.qWait(30)
        pos = {n: c.widgetForAction(c._acoes[n]).geometry().topLeft() for n in ("selecionar", "medir", "mover", "parede")}
        assert pos["parede"].x() == pos["selecionar"].x() and pos["parede"].y() > pos["selecionar"].y()
        assert pos["parede"].y() > pos["medir"].y() and (pos["medir"].y() == pos["mover"].y()) == (largura == 76)  # 76: 2 por linha
    c.close()


def test_import_de_geometria_so_tardio():
    for nome in ("main_window.py", "viewport/parede_opcoes.py"):
        topo = [n for n in ast.parse((APP / nome).read_text(encoding="utf-8")).body if isinstance(n, (ast.Import, ast.ImportFrom))]
        assert not [n for n in topo if "obim_geometria" in ast.dump(n)], nome
    r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path[:0] = [sys.argv[1]]; import openbim_app.viewport.parede_opcoes; "
                        "sys.exit('obim_geometria' in sys.modules)", str(APP.parent)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-300:]
