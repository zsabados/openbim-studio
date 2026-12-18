# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-A-FIX2 A: IFC sem vistas (vindo de fora) deixava Vista > Plantas cinza; agora lista os pavimentos."""
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


def test_ifc_sem_vistas_lista_pavimentos_e_cria_a_planta_no_clique(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    construir = NP.construir

    def sem_vistas(*a, **k):  # como um IFC de fora: pavimentos, mas nenhuma vista
        f = construir(*a, **k)
        for v in V.listar_vistas(f):
            V.apagar_vista(f, v["gid"])
        return f
    monkeypatch.setattr(NP, "construir", sem_vistas)
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.menu_plantas.aboutToShow.emit()
        assert w.menu_plantas.isEnabled()
        acoes = [x for x in w.menu_plantas.actions() if not x.isSeparator()]
        assert [x.text() for x in acoes] == ["Térreo", "Cobertura"]
        acoes[0].trigger()
        QApplication.processEvents()
        assert w.abas.barra.count() == 2
        with w.projeto.sessao.ler() as arq:
            assert [v["tipo"] for v in V.listar_vistas(arq)] == ["PLANTA"]
            assert [p.Name for p in V.pavimentos_sem_planta(arq)] == ["Cobertura"]
