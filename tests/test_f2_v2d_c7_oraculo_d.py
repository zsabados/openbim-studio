# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C7, parte d (Opus; so o autor do oraculo edita): nivel de cada peca (puro), faixa do nivel e imports tardios.
Contrato: docs/state/reports/F2-V2D/C7-api-oraculo.md. Hoje: test_01..03 e test_05 falham por ModuleNotFoundError
(openbim_app.planta2d.ligacao) ou AttributeError (w.ligacao_planta); test_04 e guarda (passa hoje e tem de continuar)."""
import ast
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s01_c1_oraculo import montar, nomes
from test_f2_v2d_c7_oraculo import _aguardar, _pastas_isoladas, com_cena, desenhados, erros, janela7  # noqa: F401

APP = Path(__file__).resolve().parent.parent / "app"


def _lig():
    from openbim_app.planta2d import ligacao
    return ligacao


@pytest.fixture
def modelo(tmp_path):
    """Modelo sintetico do F2-S01-C1 (paredes A B C e portas contidas no Terreo, escada agregada a um conjunto contido,
    sala agregada ao nivel) + janela num vao de B sem contencao propria + movel sem nivel."""
    import ifcopenshell
    import ifcopenshell.api
    montar(tmp_path / "m.ifc")
    f = ifcopenshell.open(str(tmp_path / "m.ifc"))
    run = lambda u, **k: ifcopenshell.api.run(u, f, **k)  # noqa: E731
    g = nomes(f)
    vao = run("root.create_entity", ifc_class="IfcOpeningElement", name="Vao3")
    run("feature.add_feature", feature=vao, element=f.by_guid(g["B"]))
    run("feature.add_filling", opening=vao, element=run("root.create_entity", ifc_class="IfcWindow", name="Janela"))
    run("root.create_entity", ifc_class="IfcFurniture", name="Movel")
    return f, nomes(f)


def test_01_nivel_de_cada_peca(modelo):
    f, g = modelo
    L = _lig()
    pav = g["Terreo"]
    niv = L.niveis_das_pecas(f)
    for n in ("A", "B", "C", "Porta1", "Conjunto"):
        assert niv[g[n]] == pav, f"{n}: contido no nivel"
    assert niv[g["Vao1"]] == pav and niv[g["Vao3"]] == pav, "vao herda do elemento que ele fura"
    assert niv[g["Janela"]] == pav, "janela sem contencao herda do hospedeiro (vao -> parede)"
    assert niv[g["Escada"]] == pav and niv[g["Lance1"]] == pav, "parte agregada herda do todo, recursivo"
    assert niv[g["Sala"]] == pav, "espaco agregado ao proprio nivel"
    assert g["Movel"] not in niv, "sem nivel: fora"
    assert L.niveis_das_pecas(f, [g["Lance2"], g["Janela"], "0" * 22]) == {g["Lance2"]: pav, g["Janela"]: pav}


def test_02_faixa_do_nivel_e_na_faixa(tmp_path):
    from test_f2_s03_c2_oraculo import casa, nivel
    L = _lig()
    f = casa()  # arquivo em mm
    ter, cob = nivel(f, "Térreo"), nivel(f, "Cobertura")
    import ifcopenshell.util.placement as U
    import ifcopenshell.util.unit as UU
    esc = UU.calculate_unit_scale(f)
    zt = float(U.get_local_placement(ter.ObjectPlacement)[2, 3]) * esc
    zc = float(U.get_local_placement(cob.ObjectPlacement)[2, 3]) * esc
    assert zc > zt
    z0, z1 = L.faixa_do_nivel(f, ter.GlobalId, 0.5)
    assert abs(z0 - (zt - 0.5)) < 1e-9 and abs(z1 - (zc - 0.5)) < 1e-9, "posicao do nivel x escala - desl, ate o nivel de cima"
    z0, z1 = L.faixa_do_nivel(f, cob.GlobalId, 0.0)
    assert abs(z0 - zc) < 1e-9 and z1 == float("inf"), "ultimo nivel: aberta em cima"
    fx = (0.0, 3.0)
    assert L.na_faixa(-0.2, 0.0, fx), "encosta na base: dentro (fechada embaixo)"
    assert L.na_faixa(2.0, 5.0, fx) and L.na_faixa(-3.0, 5.0, fx)
    assert not L.na_faixa(3.0, 3.2, fx), "aberta em cima"
    assert not L.na_faixa(-0.5, -0.1, fx)


def test_03_malhas_do_lote_respeitam_primeiro_vertice():
    from test_f2_v2d_c2_oraculo import _caixa
    from test_f2_v2d_c7_oraculo_b import lote
    L = _lig()
    a, b = _caixa(0, 0, 0, 1, 1, 1), _caixa(5, 5, 0, 7, 6, 2)
    m = L.malhas_do_lote(lote({"A" * 22: a, "B" * 22: b}, (100.0, 200.0, 3.0)))
    assert set(m) == {"A" * 22, "B" * 22}
    for g, (v0, t0) in (("A" * 22, a), ("B" * 22, b)):
        v, t = m[g]
        assert v.dtype == np.float64 and v.shape == v0.shape and np.asarray(t).shape == (len(t0), 3)
        assert np.allclose(v[np.asarray(t)], v0[t0], atol=1e-4), f"{g}: triangulos no espaco local, sem deslocamento"


def test_04_imports_tardios_na_janela():
    fonte = (APP / "openbim_app" / "main_window.py").read_text(encoding="utf-8")
    for n in ast.parse(fonte).body:  # so funcao pode importar planta2d/atualizacao_3d/obim_geometria
        if isinstance(n, (ast.Import, ast.ImportFrom, ast.ClassDef)):
            corpo = [n] if not isinstance(n, ast.ClassDef) else [x for x in n.body if isinstance(x, (ast.Import, ast.ImportFrom))]
            for x in corpo:
                d = ast.dump(x)
                assert "planta2d" not in d and "atualizacao_3d" not in d and "obim_geometria" not in d, d
    script = """
import sys
sys.path.insert(0, sys.argv[1])
import openbim_app.main_window, openbim_app.vistas_abas
ruins = [m for m in sys.modules if m.startswith(("obim_geometria", "openbim_app.planta2d", "openbim_app.viewport.atualizacao_3d"))]
sys.exit(1 if ruins else 0)
"""
    r = subprocess.run([sys.executable, "-I", "-c", script, str(APP)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:] or r.stdout[-400:]


def test_05_ligacao_nao_puxa_a_janela():
    script = """
import sys
sys.path[:0] = sys.argv[1:]
import openbim_app.planta2d.ligacao as L
assert hasattr(L, "LigacaoPlanta") and L.LETRAS_SNAP == frozenset("EMIPCL")
sys.exit(1 if "openbim_app.main_window" in sys.modules else 0)
"""
    r = subprocess.run([sys.executable, "-I", "-c", script, str(APP), str(APP.parent / "geometria")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:] or r.stdout[-400:]


class FerramentaFalsa:
    def __init__(self):
        self.espera, self.letras = True, []

    def espera_ponto(self):
        return self.espera

    def tecla_snap(self, letra):
        self.letras.append(letra)


def test_06_letras_de_snap_vao_a_ferramenta_que_espera_ponto(com_cena):
    t, lig, w = com_cena, com_cena.lig, com_cena.w
    w.despachante_atalhos.restaurar_fabrica()
    movidos = []
    w._iniciar_mover = lambda gs: movidos.append(tuple(gs)) or True
    f = FerramentaFalsa()
    lig.definir_ferramenta(f)
    assert lig.ferramenta is f

    def teclar(*teclas, mods=Qt.KeyboardModifier.NoModifier, alvo=None):
        for k in teclas:
            QTest.keyClick(alvo or lig.widget, Qt.Key(ord(k)), mods)
        QApplication.processEvents()

    f.espera = False
    teclar("W")
    assert w.despachante_atalhos.pendente() == "W"
    f.espera = True
    teclar("M")
    assert f.letras == ["M"] and w.despachante_atalhos.pendente() == "", "M vai a ferramenta e limpa a letra pendente"
    teclar("M", "E", "I", "P")
    assert f.letras == ["M", "M", "E", "I", "P"] and movidos == [] and w.despachante_atalhos.pendente() == ""
    teclar("M", mods=Qt.KeyboardModifier.ControlModifier)
    assert f.letras == ["M", "M", "E", "I", "P"], "Ctrl+M nao e snap"
    f.espera = False
    teclar("M")
    assert w.despachante_atalhos.pendente() == "M" and f.letras[-1] == "P"
    teclar("M")
    assert movidos == [t.v.guids_selecionados()], "fora da espera, MM abre Mover"
    f.espera, movidos[:] = True, []
    w.abas.barra.setCurrentIndex(0)
    QApplication.processEvents()
    assert w.ligacao_ativa() is None
    teclar("M", "M", alvo=t.v)
    assert len(movidos) == 1 and f.letras == ["M", "M", "E", "I", "P"], "com a 3D na frente a ferramenta da planta nao rouba"
    assert lig.tecla_para_ferramenta(Qt.Key.Key_M, Qt.KeyboardModifier.NoModifier) is True and f.letras[-1] == "M"
    assert lig.tecla_para_ferramenta(Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier) is False
    lig.definir_ferramenta(None)
    assert lig.tecla_para_ferramenta(Qt.Key.Key_M, Qt.KeyboardModifier.NoModifier) is False


def test_07_ocultar_na_arvore_some_da_planta(com_cena):
    t, lig = com_cena, com_cena.lig
    cv = t.w.controle_visibilidade

    def ocultar():
        try:
            cv.vis.ocultar_elementos([t.B])
        except (KeyError, AttributeError):
            return False
        return True

    assert _aguardar(ocultar, 10.0), "peca nova nos mapas da visibilidade"
    cv.aplicar()
    QApplication.processEvents()
    assert t.B in t.v.escondidos() and t.B in lig.widget.escondidos()
    assert t.B not in desenhados(lig) and t.A in desenhados(lig, "corte")
    cv.vis.mostrar_elementos([t.B])
    cv.aplicar()
    QApplication.processEvents()
    assert t.B not in lig.widget.escondidos() and t.B in desenhados(lig, "corte")
