"""F2-FIX-S03 itens 1 e 2: caixa de confirmar de Níveis e motivo da cota."""
from PySide6.QtWidgets import QMessageBox

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (novo: fixture)
from test_f2_s03_c5a2_oraculo import COBERTURA, COTA, TERREO, _isolar, aberto, painel, qapp  # noqa: F401


def test_01_caixa_mover_tem_continuar_e_cancelar(novo, qapp, monkeypatch):
    m = novo(aberto(), 1000)
    d, _ = painel(m, qapp)
    vistos = []

    def exec_(self):
        vistos.append([b.text() for b in self.buttons()])
        self.buttons()[0].click()  # primeiro botão = aceitar

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    assert d._caixa_confirmar("3 elementos serão movidos. Continuar?") is True
    assert vistos == [["Continuar", "Cancelar"]]


def test_02_erro_de_cota_cita_o_nivel(novo, qapp):
    m = novo(aberto(), 1000)
    d, _ = painel(m, qapp)
    d.tabela_niveis.item(TERREO, COTA).setText("3,5")  # Térreo acima da Cobertura (+3,00)
    assert "Cobertura" in d.motivo(TERREO, COTA)
    d.tabela_niveis.item(TERREO, COTA).setText("0")
    d.tabela_niveis.item(COBERTURA, COTA).setText("-1")  # Cobertura abaixo do Térreo (0,00)
    assert "Térreo" in d.motivo(COBERTURA, COTA)
