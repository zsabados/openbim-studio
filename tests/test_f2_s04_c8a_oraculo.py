# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C8a parte 1 (sonnet): painel da parede (spec F2-S04 §5.1, decisoes 4, 13, 15). So le cartao+spec+este teste.
Hoje: ImportError. Topo, travada, invertida e robustez: test_f2_s04_c8a2_oraculo. Integracao (Propriedades, MainWindow, seta no 3D): test_f2_s04_c8a3_oraculo.
CONTRATO. Modulo novo `openbim_app.painel_parede`: `PainelParede(QWidget)`, sem dependencia da janela. Widgets publicos:
  cmb_tipo (QComboBox: texto = nome do IfcWallType, itemData = GlobalId; todos os tipos de `parede_opcoes.ler_tipos`, em ordem de
    nome; selecionado = tipo da parede), btn_editar_tipo, btn_novo_tipo, rad_fixa ("Altura fixa") + edt_altura (QLineEdit),
  rad_nivel (QRadioButton; o texto traz o nome do nivel do topo: o registro "topo_nivel" se presa, senao o nivel logo acima por
    cota), cmb_linha (itemData "eixo"|"esquerda"|"direita"), btn_inverter, lbl_motivo (travada), lbl_aviso (topo).
Sinais: editou(object) = Resumo do passo (so quando o passo existiu); seta_mudou(object) = None ou ((x,y,z),(x,y,z)): p1 e p2 da parede
  no MUNDO em metros, z = cota do nivel + base (so editavel; travada ou escondido = None); editar_tipo_pedido(str) = GlobalId do tipo
  da parede; novo_tipo_pedido() (a janela do tipo e o C8b; aqui so os pedidos).
API: mostrar(guid, sessao, historico, unidade=None) -> bool. `unidade` = (simbolo, metros por unidade, casas) de
  `unidades.escolhas(...)["comprimento"]`; None = ("m", 1.0, 2). True e painel visivel (`not isHidden()`) se guid e IfcWall
  existente; senao esconde, emite seta None e devolve False. limpar() = esconde + seta None. Chamar de novo refaz tudo do arquivo.
  Editavel/travada: `paredes.reconhecer_editavel(f, guid)` chamado pelo modulo (o teste o troca); editavel le com `paredes.ler`.
Edicao: cada controle chama `paredes.mudar(sessao, historico, guid, ...)` (1 passo "Editar parede"), emite editou(resumo), e o
  painel se refaz (mostrar de novo) e emite seta_mudou. Aplica so por ACAO DO USUARIO: edt_altura.returnPressed, cmb_tipo e cmb_linha
  `activated(int)` (nunca currentIndexChanged: popular o painel nao edita), rad_*.clicked, btn_inverter.clicked.
  Altura: texto na unidade do projeto (`unidades.ler_comprimento(texto, simbolo)` x metros por unidade = metros; mostra
  `unidades.numero(altura/mpu, simbolo, casas)`). Invalido (nao numero ou `ParedeInvalida`, ex.: 0, negativo, > 100 m):
  edt_altura.property("invalido") = True, nada grava, nenhum sinal; valido ou refeito: False.
  Topo: rad_nivel.clicked = mudar(topo_preso=True); rad_fixa.clicked = mudar(topo_preso=False) (o Depth fica). Presa: rad_nivel
  marcado e edt_altura desligado. Sem nivel acima: rad_nivel desligado e lbl_aviso com "Não há nível acima.".
  Linha: btn_inverter so ligado com linha != eixo (inverter no eixo nao muda nada). Invertida (registro "invertida" true): lbl_aviso com
  "O topo ficou abaixo da base; altura mantida." (le o registro como paredes.mudar: historico._lat.obter("paredes", id)).
  Travada: todos os controles desligados, valores vazios, lbl_motivo nao vazio (abertura: "porta ou janela"; qualquer outro motivo,
  texto geral), seta None, nada grava. Editavel: lbl_motivo vazio. Textos novos com self.tr."""
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import paredes
from openbim_app.estado_projeto import codificar_guid_id
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo = fixture)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

CM = ("cm", 0.01, 1)
FAB = ("Parede 15 cm", "Alvenaria")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def m(novo):
    return novo(casa(unidade="MILLIMETRE"), k=1000)  # Terreo 0 m, Cobertura 3 m


def _nivel(m, nome):
    with m.s.ler() as f:
        return next(n.GlobalId for n in f.by_type("IfcBuildingStorey") if n.Name == nome)


def _parede(m, nivel="Térreo", base=0.0, p1=(0.0, 0.0), p2=(4.0, 0.0)):
    return paredes.criar(m.s, m.h, paredes.Geo(_nivel(m, nivel), p1, p2, base, 2.8, 0.15, "eixo", None), fabrica=FAB)


class P:  # painel + o que ele emitiu
    def __init__(self, m, g, unidade=CM):
        from openbim_app.painel_parede import PainelParede
        self.m, self.g, self.u, self.w = m, g, unidade, PainelParede()
        self.res, self.seta = [], []
        self.w.editou.connect(self.res.append)
        self.w.seta_mudou.connect(self.seta.append)
        self.mostrar()

    def mostrar(self):
        return self.w.mostrar(self.g, self.m.s, self.m.h, self.u)

    def geo(self):
        with self.m.s.ler() as f:
            return paredes.ler(f, self.g)

    def esc(self, cb, dado):
        i = cb.findData(dado)
        assert i >= 0, dado
        cb.setCurrentIndex(i)
        cb.activated.emit(i)

    def altura(self, txt):
        self.w.edt_altura.setText(txt)
        self.w.edt_altura.returnPressed.emit()

    def desfazer(self):
        with self.m.s.escrever() as esc:
            self.m.h.desfazer(esc)
        self.mostrar()

    def controles(self):
        w = self.w
        return [w.cmb_tipo, w.btn_editar_tipo, w.btn_novo_tipo, w.rad_fixa, w.edt_altura, w.rad_nivel, w.cmb_linha, w.btn_inverter]


def _seta(p, a, b):
    assert list(p.seta[-1][0]) == pytest.approx(a) and list(p.seta[-1][1]) == pytest.approx(b)


def test_so_parede_existente_aparece(qapp, m):
    g = _parede(m)
    p = P(m, g)
    assert p.mostrar() and not p.w.isHidden() and p.seta[-1] is not None
    p.w.limpar()
    assert p.w.isHidden() and p.seta[-1] is None
    for outro in (_nivel(m, "Térreo"), "0" * 22):  # nao e IfcWall / nao existe
        p.g = outro
        assert p.mostrar() is False and p.w.isHidden() and p.seta[-1] is None


def test_campos_editavel_na_unidade_do_projeto(qapp, m):
    paredes.criar_tipo(m.s, m.h, "Parede 25 cm", 0.25, "Alvenaria")
    p = P(m, _parede(m))
    w = p.w
    assert [w.cmb_tipo.itemText(i) for i in range(w.cmb_tipo.count())] == ["Parede 15 cm", "Parede 25 cm"]
    assert w.cmb_tipo.currentText() == "Parede 15 cm" and w.cmb_tipo.currentData() == p.geo().tipo
    assert w.rad_fixa.isChecked() and w.edt_altura.text() == "280,0" and w.cmb_linha.currentData() == "eixo"
    assert "Cobertura" in w.rad_nivel.text() and all(c.isEnabled() for c in p.controles() if c is not w.btn_inverter)
    assert not w.btn_inverter.isEnabled() and w.lbl_motivo.text() == "" and w.lbl_aviso.text() == ""
    p.u = None  # padrao: metros, 2 casas
    p.mostrar()
    assert w.edt_altura.text() == "2,80"
    _seta(p, (0, 0, 0), (4, 0, 0))


def test_altura_um_passo_e_desfazer(qapp, m):
    p = P(m, _parede(m))
    antes = m.h.rotulo_desfazer
    p.altura("300")  # cm
    assert p.geo().altura == pytest.approx(3.0) and m.h.rotulo_desfazer == "Editar parede" and len(p.res) == 1
    assert p.res[0].alterados and p.w.edt_altura.text() == "300,0"
    p.altura("300")  # igual: sem passo, sem sinal
    assert len(p.res) == 1
    p.desfazer()
    assert p.geo().altura == pytest.approx(2.8) and m.h.rotulo_desfazer == antes and p.w.edt_altura.text() == "280,0"


@pytest.mark.parametrize("txt", ["abc", "", "0", "-5", "10001"])
def test_altura_invalida_fica_vermelha_e_nao_grava(qapp, m, txt):
    p = P(m, _parede(m))
    antes, n = m.h.rotulo_desfazer, len(p.res)
    p.altura(txt)
    assert p.w.edt_altura.property("invalido") is True and p.geo().altura == pytest.approx(2.8)
    assert len(p.res) == n and m.h.rotulo_desfazer == antes
    p.altura("250")
    assert p.w.edt_altura.property("invalido") is False and p.geo().altura == pytest.approx(2.5)


def test_linha_inverter_e_seta(qapp, m):
    p = P(m, _parede(m))
    p.esc(p.w.cmb_linha, "esquerda")
    g = p.geo()
    assert g.linha == "esquerda" and m.h.rotulo_desfazer == "Editar parede" and p.w.btn_inverter.isEnabled()
    _seta(p, (*g.p1, 0.0), (*g.p2, 0.0))
    n = len(p.res)
    p.w.btn_inverter.click()
    assert p.geo().linha == "direita" and len(p.res) == n + 1 and p.w.cmb_linha.currentData() == "direita"
    p.w.btn_inverter.click()
    assert p.geo().linha == "esquerda"
    p.desfazer()
    assert p.geo().linha == "direita"  # 1 passo por clique


def test_seta_z_e_cota_do_nivel_mais_base(qapp, m):
    p = P(m, _parede(m, "Cobertura", base=0.5, p1=(1.0, 2.0), p2=(1.0, 6.0)))
    _seta(p, (1.0, 2.0, 3.5), (1.0, 6.0, 3.5))


def test_trocar_tipo_um_passo_e_pedidos_de_tipo(qapp, m, monkeypatch):
    from openbim_app import painel_parede  # guarda (C8b): o painel abre a janela do tipo; aqui ela nao pode bloquear (exec modal)
    monkeypatch.setattr(painel_parede, "DialogoTipoParede", type("Falso", (), {"__init__": lambda self, *a, **k: None, "exec": lambda self: 0}))
    novo_t = paredes.criar_tipo(m.s, m.h, "Parede 25 cm", 0.25, "Alvenaria")
    p = P(m, _parede(m))
    tipo0, pedidos = p.geo().tipo, []
    p.w.editar_tipo_pedido.connect(pedidos.append)
    p.w.novo_tipo_pedido.connect(lambda: pedidos.append("novo"))
    p.w.cmb_tipo.setCurrentIndex(p.w.cmb_tipo.findData(novo_t))  # por codigo (nao `activated`): nao edita
    p.w.cmb_linha.setCurrentIndex(p.w.cmb_linha.findData("direita"))
    assert not p.res and p.geo().tipo == tipo0 and p.geo().linha == "eixo"
    p.mostrar()
    p.w.btn_editar_tipo.click()
    p.w.btn_novo_tipo.click()
    assert pedidos == [tipo0, "novo"] and not p.res
    p.esc(p.w.cmb_tipo, novo_t)
    assert p.geo().tipo == novo_t and p.geo().espessura == pytest.approx(0.25) and m.h.rotulo_desfazer == "Editar parede" and len(p.res) == 1
    assert p.w.cmb_tipo.currentData() == novo_t
    p.desfazer()
    assert p.geo().tipo == tipo0
