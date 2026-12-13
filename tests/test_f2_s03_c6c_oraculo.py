# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C6c (Opus; só o Opus edita): consertos da revisão Opus do C6 (recarga do 3D quando muda a cota).
Mesmo contrato, modelo e fixture `t` do test_f2_s03_c6_oraculo.py. Casos (número da revisão):
  1 corte gravado no lateral (_persistir_corte) continua no mesmo lugar no mundo depois da recarga, do Ctrl+Z e de reabrir
    depois de salvar (o lateral guarda o corte no espaço do lote: a recarga tem de gravá-lo no espaço novo);
  2 reabrir o MESMO projeto com recarga em curso: abertura termina e o 3D tem as peças;
  3 trocar de projeto com recarga em curso (troca lenta): recarga velha que falha não derruba a abertura nova; que termina
    bem não conta como desenho da abertura nova;
  4 fechar o projeto com recarga pendente apaga a cópia temporária;
  5 peça apagada, nível renomeado (árvore remonta sem recarga), dois Ctrl+Z: a peça volta à árvore e ao 3D;
  8 perda de contexto sem recarga antes: no máximo 1 carga a mais (não duas encadeadas)."""
import glob
import tempfile
import time
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QFileDialog

import openbim_app.autosave as AS
from openbim_app.viewport.viewport_qrhi import adaptador as AD
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _responder_dialogo
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s03_c6_oraculo import N, montar, t  # noqa: F401  (fixture)


def _lento(monkeypatch, atraso, erro=False):  # só a carga da cópia (obim_*.ifc) demora `atraso` s; erro: termina em erro
    real = AD.CarregadorMalhas

    class Lento(real):
        def __init__(self, c, **k):
            super().__init__(str(c) + (".sumiu" if erro else ""), **k)
            self._fim = time.time() + atraso

        def obter(self, timeout=0.0):
            return None if time.time() < self._fim else super().obter(timeout)
    monkeypatch.setattr(AD, "CarregadorMalhas", lambda c, **k: Lento(c, **k) if Path(c).name.startswith("obim_") else real(c, **k))


def _copias_tmp():
    return set(glob.glob(str(Path(tempfile.gettempdir()) / "obim_*.ifc")))


def _canto(t):  # canto mínimo da caixa de corte, no mundo
    return np.array(t.vp.estado_corte_completo()["caixa"]["min"]) + t.d[0]


def test_1_corte_gravado_fica_no_mundo_com_ctrl_z_e_ao_reabrir(t, tmp_path, monkeypatch):
    w, vp = t.w, t.vp
    d0 = t.d[0].copy()
    vp.restaurar_corte({"versao": 1, "ativo": True, "modo": "caixa", "plano": None,
                        "caixa": {"min": list(np.array((-1.0, -1.0, -1.0)) - d0), "max": list(np.array((5.0, 5.0, 2.0)) - d0)}})
    vp._persistir_corte()
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    t.ocioso(2)
    assert np.allclose(_canto(t), (-1, -1, -1), atol=1e-5)
    w.action_desfazer.trigger()
    t.ocioso(3)
    assert np.allclose(_canto(t), (-1, -1, -1), atol=1e-5), "Ctrl+Z não devolve o corte velho do lateral"
    w.action_refazer.trigger()
    t.ocioso(4)
    salvo = tmp_path / "salvo" / "Casa.ifc"  # IFC de fora: Salvar pede destino
    salvo.parent.mkdir()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(salvo), ""))
    assert w.salvar_projeto()
    w._fechar_projeto_atual()
    _abrir_e_esperar(w, salvo)
    t.ocioso()
    assert vp.estado_corte_completo()["ativo"] and np.allclose(_canto(t), (-1, -1, -1), atol=1e-5), "reaberto depois de salvar"


def test_2_reabrir_o_mesmo_projeto_com_recarga_em_curso(t, monkeypatch):
    _lento(monkeypatch, 1.0)
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    with _responder_dialogo(lambda _b, bs: _botao_contendo(bs, "sim")):  # "Recuperar trabalho?" de hoje
        t.w.abrir_projeto_ui(str(t.casa), ja_confirmado=True)
        assert _aguardar(lambda: t.w.projeto is not None and not t.w.abertura_em_curso(), 15), "abertura nunca termina"
    t.ocioso()
    assert len(t.vp._caixas) == 3 and t.w.last_error is None


def _trocar_devagar(t, tmp_path, monkeypatch, erro):
    outra = tmp_path / "obra2" / "Outra.ifc"
    outra.parent.mkdir()
    montar(outra)
    _lento(monkeypatch, 0.3, erro)
    ap = AS.abrir_projeto
    monkeypatch.setattr(AS, "abrir_projeto", lambda *a, **k: (time.sleep(1.5), ap(*a, **k))[1])
    vistos = []  # (arquivo da carga que terminou, desenho_pronto da abertura em curso depois dela)
    t.vp.carga_terminou.connect(lambda _r: vistos.append(
        (Path(t.ab[-1][0]).name, t.w._abertura_s10 and t.w._abertura_s10["desenho_pronto"])))
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    t.w.abrir_projeto_ui(str(outra), ja_confirmado=True)
    ok = _aguardar(lambda: t.w.projeto is not None and Path(t.w.projeto.caminho).resolve() == outra.resolve()
                   and not t.w.abertura_em_curso(), 20)
    t.ocioso()
    assert ok and t.w.last_error is None, t.w.last_error
    assert set(t.vp._caixas) == set(t.g.get(n) for n in "ABD"), "3D do projeto novo"
    assert not [v for v in vistos if v[0].startswith("obim_") and v[1]], f"recarga velha contou como desenho novo: {vistos}"


def test_3a_troca_com_recarga_velha_que_falha(t, tmp_path, monkeypatch):
    _trocar_devagar(t, tmp_path, monkeypatch, True)


def test_3b_troca_com_recarga_velha_que_termina(t, tmp_path, monkeypatch):
    _trocar_devagar(t, tmp_path, monkeypatch, False)


def test_4_fechar_com_recarga_pendente_apaga_a_copia(t, monkeypatch):
    _lento(monkeypatch, 30.0)
    antes = _copias_tmp()
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    novas = _copias_tmp() - antes
    assert novas, "controle: cópia criada no temporário"
    t.w._fechar_projeto_atual()
    _aguardar(lambda: False, 0.5)
    sobra = [c for c in novas if Path(c).exists()]
    for c in sobra:  # não deixa lixo na máquina mesmo falhando
        Path(c).unlink()
    assert not sobra, f"cópia vazou: {sobra}"


def test_5_apagada_volta_depois_de_remontar_a_arvore_sem_recarga(t):
    w, g = t.w, t.g
    w.apagar_guids([g["D"]])
    t.plano(N.Renomear(g["Terreo"], "Chao"))
    t.ocioso()
    w.action_desfazer.trigger(), w.action_desfazer.trigger()
    t.ocioso()
    assert _aguardar(lambda: bool(w.painel_modelo.modelo_arvore().indices_para_guids([g["D"]])), 5), "D volta à árvore"
    assert g["D"] in t.vp._caixas and g["D"] not in t.vp.escondidos(), "D volta ao 3D"


def test_8_perda_de_contexto_sem_recarga_uma_carga_so(t):
    t.vp._alvo.contexto_perdido.emit()
    _aguardar(lambda: False, 1.5)
    t.ocioso()
    assert len(t.ab) == 2, [Path(c).name for c, _ in t.ab]
    assert len(t.vp._caixas) == 3
