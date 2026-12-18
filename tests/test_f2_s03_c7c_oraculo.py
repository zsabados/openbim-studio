# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C7c (sonnet): consertos da revisão Opus do C7b (eixos no 3D). Reusa dubles do oráculo C7b.
CONTRATO (soma ao do C7b):
  1. NivelInvalido ao enviar eixos (abrir ou _seguir_niveis): MainWindow chama definir_eixos(eixos.segmentos(arquivo), []), ou seja,
     a grade do PRÓPRIO arquivo (z de cada nível lido do IFC, sem cotas); sem grade = vazio. Nunca fica a grade do projeto anterior.
     _limpar_interface_projeto e _fechar_projeto_atual chamam definir_eixos([], []).
  2. Rótulo de eixo some quando o ponto projetado cai fora de _superficies[0].rect() (como a medida).
  3. _eixos_ao_abrir engole qualquer Exception de eixos.segmentos: abrir termina sem erro e o 3D fica sem eixos.
  4. Custo: o tracejado vem de PainelViewport3D._gerar_tracejado_eixos() (nome fixado), chamada só quando _eixos, o deslocamento
     ou a visibilidade mudam; _atualizar_linhas repetida não regera.
  5. fechar() esconde os rótulos."""
import ifcopenshell
import ifcopenshell.api as api
import numpy as np

from test_f2_s03_c7b_oraculo import U, V, pn, seg, _Lote  # noqa: F401  (pn: fixture)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f1_s07_n6a_oraculo import qapp  # noqa: F401
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from s05_conteudo_aux import _limpa  # noqa: F401
from openbim_app import eixos as E


def visiveis(p):
    return [w for w in p.__dict__.get("_rotulos_w", []) if w.isVisible()]


def _arquivos(tmp_path, novo, grade_b):
    ma = novo(casa())
    E.aplicar_grade(ma.s, ma.h, U, V)
    a = tmp_path / "a" / "Casa.ifc"
    a.parent.mkdir()
    ma.f.write(str(a))
    mb = novo(casa())
    if grade_b:
        E.aplicar_grade(mb.s, mb.h, [("X", 0.0), ("Y", 5.0)], [("9", 0.0)])
    b = tmp_path / "b" / "Casa.ifc"
    b.parent.mkdir()
    mb.f.write(str(b))
    f = ifcopenshell.open(str(b))  # 2 IfcBuilding: ler_niveis levanta NivelInvalido
    ed = api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Anexo")
    api.run("aggregate.assign_object", f, products=[ed], relating_object=f.by_type("IfcSite")[0])
    f.write(str(b))
    return a, b


def _a_depois_b(tmp_path, monkeypatch, novo, grade_b):
    a, b = _arquivos(tmp_path, novo, grade_b)
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, a)
        assert _aguardar(lambda: len(w.viewport_3d._eixos) > 0, 10)
        _abrir_e_esperar(w, b)
        _aguardar(lambda: False, 2)
        return {n for n, _a, _b in w.viewport_3d._eixos}, [n for n, _ in w.viewport_3d.rotulos_eixos()]


def test_01a_niveis_invalidos_sem_grade_nao_herda_a_do_anterior(tmp_path, monkeypatch, novo):
    assert _a_depois_b(tmp_path, monkeypatch, novo, False) == (set(), [])


def test_01b_niveis_invalidos_com_grade_mostra_a_propria(tmp_path, monkeypatch, novo):
    nomes, rot = _a_depois_b(tmp_path, monkeypatch, novo, True)
    assert nomes == {"X", "Y", "9"} and sorted(rot) == ["9", "X", "Y"]


def test_01c_limpar_e_fechar_projeto_limpam_eixos(tmp_path, monkeypatch, novo):
    a, _b = _arquivos(tmp_path, novo, False)
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, a)
        assert _aguardar(lambda: len(w.viewport_3d._eixos) > 0, 10)
        w._fechar_projeto_atual()
        assert w.viewport_3d._eixos == []
        w.viewport_3d.definir_eixos(seg((0.0,)), [0.0])
        w._limpar_interface_projeto()
        assert w.viewport_3d._eixos == [] and w.viewport_3d.rotulos_eixos() == []


def _espalhar(fora=lambda i: False):  # rotulo i em x = 40 + 70*i (nao se tocam); fora(i) -> x = -50
    return lambda pts: np.c_[[-50.0 if fora(i) else 40.0 + 70.0 * i for i in range(len(pts))], np.full(len(pts), 50.0)]


def test_02_rotulo_fora_da_superficie_some(pn):
    # F2-FIX-S03C: posicoes espalhadas; rotulos empilhados agora contam 1 (oraculo em test_f2_fix_s03c_oraculo.py)
    pn.definir_eixos(seg((0.0,)), [0.0])
    n = len(pn.rotulos_eixos())
    assert 40.0 + 70.0 * (n - 1) < pn._superficies[0].rect().width() - 20, "superficie pequena para o caso"
    pn._cena.projetar = _espalhar(fora=lambda i: i % 2 == 1)
    pn._reposicionar_rotulos_eixos()
    assert len(visiveis(pn)) == (n + 1) // 2, "x<0 some, x dentro fica"
    pn._cena.projetar = lambda p: np.c_[np.full(len(p), pn._superficies[0].rect().width() + 50.0), np.full(len(p), 50.0)]
    pn._reposicionar_rotulos_eixos()
    assert visiveis(pn) == [], "x > largura some"
    pn._cena.projetar = _espalhar()
    pn._reposicionar_rotulos_eixos()
    assert len(visiveis(pn)) == n


def test_03_grade_estranha_nao_escapa_na_abertura(tmp_path, monkeypatch, novo):
    a, _b = _arquivos(tmp_path, novo, False)
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, a)
        monkeypatch.setattr(E, "segmentos", lambda arq: (_ for _ in ()).throw(ValueError("grade estranha")))
        w._eixos_ao_abrir()  # não pode levantar
        assert w.viewport_3d._eixos == []


def test_04_tracejado_so_regera_quando_algo_muda(pn, monkeypatch):
    assert hasattr(pn, "_gerar_tracejado_eixos"), "nome do gerador fixado no contrato"
    n, orig = [0], pn._gerar_tracejado_eixos
    monkeypatch.setattr(pn, "_gerar_tracejado_eixos", lambda *a, **k: (n.__setitem__(0, n[0] + 1), orig(*a, **k))[1])
    pn.definir_eixos(seg((0.0, 3.0)), [0.0, 3.0])
    base = n[0]
    assert base >= 1
    for _ in range(5):
        pn._atualizar_linhas()
    assert n[0] == base
    pn.definir_eixos(seg((0.0,)), [0.0])
    assert n[0] > base


def test_05_fechar_esconde_rotulos(pn):
    pn.definir_eixos(seg((0.0,)), [0.0])
    pn._cena.projetar = _espalhar()  # todos dentro da superficie e separados (F2-FIX-S03C)
    pn._reposicionar_rotulos_eixos()
    assert len(visiveis(pn)) == 7
    pn._cena.parar = lambda: None  # duble sem parar()
    pn.fechar()
    assert visiveis(pn) == []
