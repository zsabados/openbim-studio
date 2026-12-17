# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C9, parte c (sonnet): ferramenta de pontos 2D reutilizavel (mover, medir, pilar, viga, piso), nivel travado na barra
e textos de interface so por tr. Contrato em test_f2_v2d_c9_oraculo.py. Os textos: (1) marcador: um tradutor que embrulha todo texto
traduzido em «...»; todo aviso da ferramenta tem de passar por tr na hora de emitir; (2) AST: nenhuma frase fixa fora de tr/QT_TR_NOOP
em ferramentas.py, planta2d/vista.py e nas funcoes _iniciar_parede*/_barra_parede* da janela."""
import ast
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QTranslator

from test_f2_v2d_c9_oraculo import (DESL, K, SEM, abrir, clicar_mundo, duplo_clique_mundo, enquadrar, erros, esperar, iniciar,  # noqa: F401
                                    janela9, mover_mouse, tecla, _pastas_isoladas)  # noqa: F401

_TR = {"tr", "QT_TR_NOOP", "QT_TRANSLATE_NOOP", "translate"}


def textos_fixos(caminho, funcoes=None):
    """Constantes str que parecem texto de interface (frase com espaco ou acento) fora de tr, docstring e comentario."""
    arvore = ast.parse(Path(caminho).read_text(encoding="utf-8"))
    liberados = set()
    for n in ast.walk(arvore):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(n, clean=False):
            liberados.add(id(n.body[0].value))
        if isinstance(n, ast.Call) and (getattr(n.func, "attr", None) or getattr(n.func, "id", None)) in _TR:
            liberados.update(id(x) for x in ast.walk(n))
    raizes = [arvore] if funcoes is None else [n for n in ast.walk(arvore) if isinstance(n, ast.FunctionDef) and n.name.startswith(funcoes)]
    assert raizes, f"nada para varrer em {caminho}"
    ruins = []
    for r in raizes:
        for n in ast.walk(r):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in liberados:
                v = n.value.strip()
                if any(ord(c) > 127 for c in v) or (" " in v and any(c.isalpha() for c in v)):
                    ruins.append((n.lineno, n.value))
    return ruins


def _fonte(nome):
    import openbim_app
    return Path(openbim_app.__file__).parent / nome


class _Marca(QTranslator):
    def translate(self, contexto, texto, desambiguacao=None, n=-1):
        return "«" + texto + "»"

    def isEmpty(self):
        return False


def test_11_ferramenta_de_pontos_serve_a_outros_desenhos_sem_codigo_de_parede(janela9):
    from openbim_app.planta2d.ferramentas import FerramentaPontos2D
    from openbim_app.viewport.parede_controle import DesenhoMover
    t = janela9
    lig = abrir(t, "Planta Térreo")
    d, vetores = DesenhoMover(0.0, "m"), []
    f = FerramentaPontos2D(lig, d, lambda: vetores.extend(d.vetores_pedidos))
    lig.definir_ferramenta(f)
    enquadrar(lig, 3.5, 3.0)
    assert f.ativa() and f.espera_ponto() and lig.tecla_para_ferramenta(K.Key_M, SEM) is True and f.snaps.letra == "M"
    tecla(lig, K.Key_Escape)
    assert f.snaps.letra is None
    clicar_mundo(lig, 1.0, 1.0)
    clicar_mundo(lig, 3.0, 2.0)
    assert vetores == [pytest.approx((2.0, 1.0, 0.0), abs=1e-6)], "mover: vetor = destino - base, em metros da planta"
    assert t.criadas == [], "nenhuma parede: a ferramenta nao conhece parede"
    f.parar()
    vetores.clear()
    assert not f.ativa() and lig.tecla_para_ferramenta(K.Key_M, SEM) is False
    clicar_mundo(lig, 5.0, 5.0)
    clicar_mundo(lig, 6.0, 5.0)
    assert vetores == [], "ferramenta parada nao despacha"


@pytest.mark.parametrize("planta", ["Planta Térreo", "Planta Cobertura"])
def test_12_barra_de_parede_na_planta_trava_o_nivel_da_planta(janela9, planta):
    t = janela9
    lig = abrir(t, planta)
    iniciar(t, lig)
    b = t.w.barra_parede
    assert t.w.barra_parede_visivel() and t.w.coluna_ferramentas.ferramenta() == "parede"
    assert b.nivel() == t.niveis[planta.removeprefix("Planta ")] == lig.camada.nivel
    assert not b._cb_n.isEnabled(), "Nivel travado enquanto a aba da planta esta na frente"


def test_13_avisos_da_ferramenta_passam_por_tr(janela9):
    t = janela9
    marca = _Marca()
    assert QCoreApplication.installTranslator(marca)
    try:
        lig = abrir(t, "Planta Térreo")
        n0 = len(t.avisos)
        f = iniciar(t, lig)
        enquadrar(lig, 3.5, 3.0)
        mover_mouse(lig, 3.0, 3.0)
        tecla(lig, K.Key_E)
        clicar_mundo(lig, 3.0, 3.0)  # E sem candidato: clique bloqueado com aviso
        tecla(lig, K.Key_Escape)
        tecla(lig, K.Key_Escape)
        assert not f.ativa()
        novos = [a for a in t.avisos[n0:] if a.strip()]
        assert novos, "o clique bloqueado avisou"
        assert all("«" in a and "»" in a for a in novos), novos
    finally:
        QCoreApplication.removeTranslator(marca)


def test_14_sem_frase_fixa_nos_arquivos_novos():
    import openbim_app.planta2d.ferramentas  # noqa: F401
    assert textos_fixos(_fonte("planta2d/ferramentas.py")) == []
    assert textos_fixos(_fonte("planta2d/vista.py")) == []
    assert textos_fixos(_fonte("main_window.py"), ("_iniciar_parede", "_barra_parede")) == []
