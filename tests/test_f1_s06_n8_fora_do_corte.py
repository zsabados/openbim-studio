# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S06-N8: oraculo do motivo ``fora_do_corte`` em Visibilidade, controlador e arvore.

Contrato (spec F1-S06 secoes 5.3 e 7 caso N8):
- ``Visibilidade.definir_fora_do_corte(guids)`` guarda o conjunto de GUIDs inteiramente fora
  do corte 3D (substitui o conjunto anterior; ``[]`` limpa). Nao entra em ``ocultos()``.
- ``Visibilidade.motivos(guid)`` inclui ``Motivo("fora_do_corte", "O elemento está fora do corte 3D.")``
  DEPOIS dos motivos atuais de ocultacao (categoria_oculta, elemento_oculto, isolamento).
- Peca parcialmente cortada ou com corte desligado nao recebe o motivo.
- ``Visibilidade.redefinir()`` nao apaga o conjunto de ``fora_do_corte``.
- ``ControladorVisibilidade`` conecta ``viewport.corte_mudou`` para recalcular os GUIDs via
  ``viewport.guid_fora_do_corte(guid)``, atualizar ``Visibilidade.definir_fora_do_corte`` e
  atualizar a arvore (``ModeloArvore``), exibindo o texto na dica (``ToolTipRole``).

Mutantes mortos:
- ausencia de ``definir_fora_do_corte`` ou do codigo ``fora_do_corte``;
- ``definir_fora_do_corte`` acumulando chamadas em vez de trocar ou nao limpando com ``[]``;
- ``fora_do_corte`` listado antes dos motivos de ocultacao;
- ``fora_do_corte`` entrando em ``Visibilidade.ocultos()``;
- ``redefinir()`` apagando o conjunto ``fora_do_corte``;
- controlador que nao liga ``corte_mudou``, ignora ``guid_fora_do_corte``, nao atualiza a
  arvore ou quebra com ``vis is None``;
- texto do motivo ausente na dica da ``ModeloArvore``.
"""
import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import ModeloArvore, PainelModelo
from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_controle import ControladorVisibilidade

ELEM_CLASSE = {"a": "IfcWall", "b": "IfcWall", "c": "IfcDoor"}
ELEM_PAINEL = {
    "a": ("Parede 1", "IfcWall"),
    "b": ("Parede 2", "IfcWall"),
    "c": ("Porta 1", "IfcDoor"),
}
TEXTO_FORA_DO_CORTE = "O elemento está fora do corte 3D."


class VpFalsoCorte(QObject):
    """Duble de viewport com sinal ``corte_mudou`` e ``guid_fora_do_corte``."""

    corte_mudou = Signal()

    def __init__(self):
        super().__init__()
        self.ocultos = []
        self.transp = {}
        self.corte_ativo = False
        self.fora = set()
        self.consultados = []

    def definir_ocultos(self, guids):
        self.ocultos = list(guids)

    def definir_transparencias(self, itens):
        self.transp = dict(itens)

    def guid_fora_do_corte(self, guid):
        self.consultados.append(guid)
        return self.corte_ativo and guid in self.fora


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _raiz():
    def cat(classe, guids):
        return No(
            "categoria",
            classe,
            None,
            classe,
            len(guids),
            tuple(No("elemento", ELEM_PAINEL[g][0], g, classe, 1) for g in guids),
        )

    pav = No("pavimento", "Terreo", None, None, 3, (cat("IfcWall", "ab"), cat("IfcDoor", "c")))
    return No("projeto", "Casa", None, None, 3, (pav,))


def _vis():
    return Visibilidade(ELEM_CLASSE, com_desenho=("a", "b", "c"))


def _codigos(vis, guid):
    return [m.codigo for m in vis.motivos(guid)]


def _dica(modelo, guid):
    idx = modelo.indices_para_guids([guid])[0]
    return modelo.data(idx, Qt.ItemDataRole.ToolTipRole) or ""


def test_definir_fora_do_corte_troca_e_limpa():
    v = _vis()
    v.definir_fora_do_corte(["a"])
    assert _codigos(v, "a") == ["fora_do_corte"]
    assert v.motivos("a")[0].texto == TEXTO_FORA_DO_CORTE
    assert "a" not in v.ocultos()

    # Nova chamada substitui o conjunto anterior (nao acumula).
    v.definir_fora_do_corte(["b"])
    assert _codigos(v, "a") == ["nenhum"]
    assert _codigos(v, "b") == ["fora_do_corte"]

    # Lista vazia limpa completamente.
    v.definir_fora_do_corte([])
    assert _codigos(v, "b") == ["nenhum"]


def test_parcialmente_cortada_nao_ganha_motivo():
    v = _vis()
    v.definir_fora_do_corte(["a"])
    # "b" representa peca parcialmente cortada (nao entra no conjunto).
    assert _codigos(v, "b") == ["nenhum"]
    assert "fora_do_corte" not in _codigos(v, "b")


def test_motivo_fora_do_corte_vem_depois_dos_motivos_atuais():
    v = _vis()
    v.ocultar_categoria("IfcWall")
    v.ocultar_elementos(["a"])
    v.isolar(["c"])
    v.definir_fora_do_corte(["a"])
    assert _codigos(v, "a") == [
        "categoria_oculta",
        "elemento_oculto",
        "isolamento",
        "fora_do_corte",
    ]
    assert v.motivos("a")[-1].texto == TEXTO_FORA_DO_CORTE


def test_redefinir_nao_apaga_fora_do_corte():
    v = _vis()
    v.ocultar_elementos(["a"])
    v.definir_transparencia(["b"], 0.5)
    v.definir_fora_do_corte(["a", "c"])

    v.redefinir()

    assert v.ocultos() == frozenset()
    assert v.transparentes() == {}
    assert _codigos(v, "a") == ["fora_do_corte"]
    assert _codigos(v, "c") == ["fora_do_corte"]


def test_modelo_arvore_mostra_texto_fora_do_corte_na_dica(qapp):
    m = ModeloArvore()
    m.definir_raiz(_raiz())
    v = _vis()
    v.definir_fora_do_corte(["a"])
    m.definir_visibilidade(v)

    assert TEXTO_FORA_DO_CORTE in _dica(m, "a")
    assert TEXTO_FORA_DO_CORTE not in _dica(m, "b")

    v.ocultar_elementos(["a"])
    m.atualizar_visibilidade()
    dica_a = _dica(m, "a")
    assert "ocultado manualmente" in dica_a and TEXTO_FORA_DO_CORTE in dica_a
    assert dica_a.index("ocultado manualmente") < dica_a.index(TEXTO_FORA_DO_CORTE)


def test_controlador_liga_corte_mudou_e_atualiza_arvore(qapp):
    painel = PainelModelo()
    painel.definir_arvore(_raiz())
    vp = VpFalsoCorte()
    ctrl = ControladorVisibilidade(painel, vp)
    ctrl.definir_modelo(ELEM_PAINEL, com_desenho=ELEM_PAINEL)
    modelo = painel.modelo_arvore()

    try:
        # Corte ativo: "a" inteira fora; "b" parcial (fora=False); "c" dentro.
        vp.consultados.clear()
        vp.corte_ativo = True
        vp.fora = {"a"}
        vp.corte_mudou.emit()

        assert set(vp.consultados) >= {"a", "b", "c"}
        assert _codigos(ctrl.vis, "a") == ["fora_do_corte"]
        assert _codigos(ctrl.vis, "b") == ["nenhum"]
        assert TEXTO_FORA_DO_CORTE in _dica(modelo, "a")
        assert TEXTO_FORA_DO_CORTE not in _dica(modelo, "b")

        # Corte desligado: limpa o motivo na Visibilidade e na arvore.
        vp.corte_ativo = False
        vp.corte_mudou.emit()

        assert _codigos(ctrl.vis, "a") == ["nenhum"]
        assert TEXTO_FORA_DO_CORTE not in _dica(modelo, "a")

        # Sem modelo ativo (apos limpar), corte_mudou nao quebra.
        ctrl.limpar()
        vp.corte_ativo = True
        vp.corte_mudou.emit()
    finally:
        painel.close()
