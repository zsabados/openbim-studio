# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela: PI na planta de forro desarma o Forro; Ctrl+Z com a ferramenta armada; aviso de mover forro/piso."""
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from openbim_app import forros, novo_projeto as NP, paredes as PA, pisos, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import _niveis
from test_f2_s07b_forro_oraculo_ui import _barra, _ferramenta

RET = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))


def test_pi_desarma_ctrl_z_e_aviso_de_mover(tmp_path, monkeypatch):
    for v, p in (("OBIM_PASTA_LOCAL", "local"), ("OBIM_PASTA_CONFIG", "cfg"), ("OBIM_PASTA_RECUPERACAO", "rec")):
        monkeypatch.setenv(v, str(tmp_path / p))
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    titulos = []
    monkeypatch.setattr(QMessageBox, "exec", lambda cx: titulos.append(cx.windowTitle()) or 0)  # 0 = nao confirma
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        with w.projeto.sessao.ler() as f:
            vp = next(v for v in V.listar_vistas(f) if v["tipo"] == "PLANTA" and v["nome"].endswith("Térreo"))
            n0 = min(f.by_type("IfcBuildingStorey"), key=lambda n: n.Elevation).GlobalId
        w.abrir_planta(vp)
        assert _aguardar(lambda: w.ligacao_ativa() is not None and w.ligacao_ativa().camada.nivel is not None, 10.0)
        armada = lambda: w.ligacao_ativa() is not None and w.ligacao_ativa().ferramenta is not None
        w._acionar_comando("forro")  # cria a planta de forro
        assert _aguardar(armada, 10.0)
        w.desfazer_global()  # com a ferramenta armada: nao pode levantar
        QApplication.processEvents()
        w.desfazer_global(refazer=True)
        w._acionar_comando("forro")
        assert _aguardar(armada, 10.0) and w.ligacao_ativa()._tipo == "FORRO"
        with w.projeto.sessao.ler() as f:
            assert sum(v["tipo"] == "FORRO" for v in V.listar_vistas(f)) == 1
        w.desfazer_global(refazer=True)  # nada a refazer, com a ferramenta armada
        w._acionar_comando("piso")
        QApplication.processEvents()
        lig = w.ligacao_ativa()
        assert lig is not None and lig.ferramenta is None and w.coluna_ferramentas.ferramenta() == "selecionar"

        s, h = w.projeto.sessao, w.projeto.historico
        ret = (pisos.Regiao(RET, ()),)
        tpa = PA.criar_tipo(s, h, "Alv 15", 0.15, "Alvenaria")
        pa = PA.criar(s, h, PA.Geo(n0, (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", tpa))
        vinculo = pisos.Vinculo("eixo", (pa,), ())
        g = forros.criar(s, h, forros.GeoForro(n0, ret, 2.6, None), vinculo=vinculo, fabrica=forros.TIPOS_FABRICA[0])
        tp = pisos.criar_tipo(s, h, "Laje", [("Concreto", 0.1, "estrutura")])
        p = pisos.criar(s, h, pisos.GeoPiso(n0, ret, 0.0, tp, False), vinculo=vinculo)
        rev = h.revisao
        for guids in ((g,), (g, p), (p,)):
            assert w._confirmar_destravar_pisos(guids) is False  # cancelado
        assert titulos == ["Mover forro", "Mover piso e forro", "Mover piso"] and h.revisao == rev
        antes = forros.ler(s._arquivo, g).regioes
        monkeypatch.setattr(w, "_confirmar_destravar_pisos", lambda _g: True)
        w._mover_paredes((g,), (1.0, 0.0, 0.0))
        assert forros.ler(s._arquivo, g).regioes != antes and forros.ler_vinculo(h, g) is None


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def test_contorno_invalido_nao_cria_segundo_forro(novo):  # revisao Opus C2, achado 1
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    b = _barra(x, n0)
    b.definir_forma("contorno")
    ferr, criados = _ferramenta(x, n0, b)
    g = forros.criar(x.s, x.h, forros.GeoForro(n0, (pisos.Regiao(RET, ()),), 2.6, None), fabrica=b.fabrica())
    ferr.iniciar_contorno(g)
    assert ferr._criar_piso(((0.0, 0.0), (4.0, 3.0), (4.0, 0.0), (0.0, 3.0)), None) is None  # cruzado
    assert ferr._criar_piso(((0.0, 0.0), (5.0, 0.0), (5.0, 3.0), (0.0, 3.0)), None) == g
    assert len(f.by_type("IfcCovering")) == 1 and criados == [g]
