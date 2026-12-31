# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S07b C3a: o ímã do programa (cache da camada) ignora o rodapé; a aba sem planta comum desarma."""
from types import SimpleNamespace

import pytest

from openbim_app.planta2d import leve
from openbim_app.planta2d.ferramentas import PecasDaCamada
from test_f2_s05_ui1_oraculo import _caixa_malha
from openbim_app import novo_projeto as NP, paredes as PA, rodapes as RO, vistas_ifc as V
from openbim_app.planta2d.ferramentas import desl_xy
from openbim_app.planta2d.rodape_ferramenta import FerramentaRodape2D
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar


def test_ima_pela_camada_ignora_o_rodape():
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.adicionar({"parede": _caixa_malha(0, 0, 0.0, 4, 0.15, 2.8, "n0"),
                   "rodape": _caixa_malha(0, 0.15, 0.0, 4, 0.165, 0.07, "n0")._replace(eh_rodape=True)})
    assert PecasDaCamada(cam).segmentos()[:, [1, 3]].max() == pytest.approx(0.15, abs=1e-6)


@pytest.mark.parametrize("lig", [None, SimpleNamespace(_tipo="FORRO", ferramenta=None, camada=SimpleNamespace(nivel="n0"))])
def test_trocar_de_aba_desarma_o_rodape(lig):
    from openbim_app.coluna_ferramentas import ColunaFerramentas
    from openbim_app.main_window import MainWindow
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    coluna, barra, nada = ColunaFerramentas(), [], lambda *_: None
    coluna.definir_ferramenta("rodape")
    travar = SimpleNamespace(travar_nivel=nada)
    fake = SimpleNamespace(
        barra_parede=travar, barra_piso=travar, barra_forro=travar,
        ligacao_ativa=lambda: lig, _sincronizar_nivel_baixo=nada, _atualizar_barra_selecao=nada, coluna_ferramentas=coluna,
        vistas_3d=SimpleNamespace(gid=None), painel_modelo=SimpleNamespace(painel_vistas=SimpleNamespace(marcar=nada)),
        _ctrl_propriedades=SimpleNamespace(aba_mudou=nada), barra_estado=SimpleNamespace(definir_snap_ativo=nada), abas=SimpleNamespace(aba_3d_ativa=lambda: True),
        viewport_3d=SimpleNamespace(parede_ativa=lambda: False), _parar_ferramentas_planta=nada, _barra_rodape_visivel=barra.append)
    MainWindow._ao_mudar_aba_vistas(fake)
    assert barra == [False] and coluna.ferramenta() == "selecionar"


def test_painel_divide_e_troca_tipo_na_janela(tmp_path, monkeypatch):
    for v, p in (("OBIM_PASTA_LOCAL", "local"), ("OBIM_PASTA_CONFIG", "cfg")):
        monkeypatch.setenv(v, str(tmp_path / p))
    obra = tmp_path / "obra"
    obra.mkdir()
    arq = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, arq)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        s, h = w.projeto.sessao, w.projeto.historico
        with s.ler() as f:
            vp = next(v for v in V.listar_vistas(f) if v["tipo"] == "PLANTA" and v["nome"].endswith("Térreo"))
            n0 = next(n.GlobalId for n in f.by_type("IfcBuildingStorey") if n.Name == "Térreo")
        tp = PA.criar_tipo(s, h, "Alv 15", 0.15, "Alvenaria")
        q = ((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0))
        for a, b in zip(q, q[1:] + q[:1]):
            PA.criar(s, h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp))
        w.abrir_planta(vp)
        assert _aguardar(lambda: w.ligacao_ativa() is not None and w.ligacao_ativa().camada.nivel is not None, 10.0)
        with s.ler() as f:
            faces = RO.faces_do_comodo(f, n0, (1.5, 1.5))
        gs = RO.criar(s, h, faces, fabrica=RO.TIPOS_FABRICA[0])
        t2 = RO.criar_tipo(s, h, "Alto", "reto", 0.15, 0.02, 0.0, "MDF")
        painel = w.painel_propriedades.painel_rodape
        w._ctrl_propriedades.selecao_mudou(gs)
        painel.cmb_tipo.activated.emit(painel.cmb_tipo.findData(t2))
        with s.ler() as f:
            assert {RO.ler(f, g).tipo for g in gs} == {t2}
        w._ctrl_propriedades.selecao_mudou(gs[:1])
        painel.btn_dividir.click()
        ferr = w.ligacao_ativa().ferramenta
        assert isinstance(ferr, FerramentaRodape2D) and ferr._dividir_guid == gs[0]
        with s.ler() as f:
            a, b = RO.ler(f, gs[0]).trechos[0]
        dx, dy = desl_xy(w.ligacao_ativa())
        ferr.mouse_clicar((a[0] + b[0]) / 2 - dx, (a[1] + b[1]) / 2 - dy)
        with s.ler() as f:
            assert len(f.by_type("IfcCovering")) == 5
