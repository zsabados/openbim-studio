# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-S13 correção: "Novo tipo…" alcançável em Ajustes."""
from PySide6.QtWidgets import QApplication

from openbim_app import dialogo_tipo_parede, novo_projeto as NP, paredes as PA
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar


def test_novo_tipo_alcancavel_em_ajustes(tmp_path, monkeypatch):
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), tmp_path / "Casa.ifc", "pt_BR")
    abertos = []
    monkeypatch.setattr(dialogo_tipo_parede.DialogoTipoParede, "exec", lambda self: abertos.append(self.windowTitle()) or 0)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show()
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), 10.0)
        with w.projeto.sessao.ler() as f:
            n0 = f.by_type("IfcBuildingStorey")[0].GlobalId
        g = PA.criar(w.projeto.sessao, w.projeto.historico, PA.Geo(n0, (0, 0), (4, 0), 0.0, 3.0, 0.20, "eixo", None),
                     fabrica=("Parede 20 cm", "Alvenaria"))
        w._aplicar_resumo()
        w._ctrl_propriedades.selecao_mudou([g])
        QApplication.processEvents()
        pc = w.painel_propriedades.painel_campos
        assert pc.btn_mais_tipo.isVisibleTo(w.painel_propriedades)
        pc.menu_tipo.aboutToShow.emit()
        assert pc.act_novo_tipo.isEnabled()
        pc.act_novo_tipo.trigger()
        assert abertos == ["Novo tipo de parede"]
