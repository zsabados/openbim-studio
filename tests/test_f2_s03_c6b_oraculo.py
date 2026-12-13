# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C6b (Opus; só o Opus edita): threads da recarga do 3D quando muda a cota do nível (spec §3.4, §5).
Mesmo contrato, modelo e fixture `t` do test_f2_s03_c6_oraculo.py (3D real, reserva qrhi em offscreen).
Casos: recarga por cima de recarga (a segunda cancela a primeira; vale a vista de antes da primeira), troca de projeto
durante a recarga (só peças do projeto novo, cópia apagada), falha na recarga (projeto aberto, histórico intacto, nada
do 3D antigo, cópia apagada, o passo seguinte recarrega certo)."""
from pathlib import Path

from openbim_app.viewport.viewport_qrhi import adaptador as AD
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s03_c6_oraculo import N, montar, t  # noqa: F401  (fixture)


def test_06_recarga_por_cima_de_recarga(t):  # threads: a segunda recarga cancela a primeira
    g = t.g
    t.plano(N.MudarCota(g["Terreo"], 1.0, False))
    t.plano(N.MudarCota(g["Terreo"], 2.0, False))
    t.ocioso(3)
    assert abs(t.mundo("A")[0][2] - 2.0) < 1e-3 and t.w.last_error is None
    t.w.action_desfazer.trigger(), t.w.action_desfazer.trigger()
    t.ocioso(5)
    assert abs(t.mundo("A")[0][2]) < 1e-3 and t.avisos == [1] * 4 and t.w.last_error is None
    assert _aguardar(lambda: not any(Path(c).exists() for c in t.copias()), 5)


def test_07_troca_de_projeto_durante_recarga(t, tmp_path):
    outra = tmp_path / "obra2" / "Outra.ifc"
    outra.parent.mkdir()
    montar(outra)
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    t.w.abrir_projeto_ui(str(outra), ja_confirmado=True)
    assert _aguardar(lambda: t.w.projeto is not None and Path(t.w.projeto.caminho).resolve() == outra.resolve(), 20)
    t.ocioso()
    assert set(t.vp._caixas) == set(t.g.get(n) for n in "ABD") == set(t.w._produtos_3d), "só peças do projeto novo"
    assert Path(t.vp._adaptador._ultimo[0]).resolve() == outra.resolve() and t.vp.guids_selecionados() == ()
    assert _aguardar(lambda: not any(Path(c).exists() for c in t.copias()), 5)


def test_08_falha_na_recarga_estado_coerente(t, monkeypatch):
    real = AD.CarregadorMalhas
    with monkeypatch.context() as mc:  # a cópia vira caminho inexistente: o carregador termina em erro
        mc.setattr(AD, "CarregadorMalhas", lambda c, **k: real(c if Path(c) == t.casa else str(c) + ".sumiu", **k))
        t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
        t.ocioso(2)
    w = t.w
    assert w.projeto is not None and w._edicao_ligada() and w.projeto.historico.pode_desfazer
    assert t.mundo("A") is None or abs(t.mundo("A")[0][2] - 1.0) < 1e-3, "nada do 3D antigo"
    assert _aguardar(lambda: not any(Path(c).exists() for c in t.copias()), 5)
    w.action_desfazer.trigger()
    t.ocioso(3)
    assert abs(t.mundo("A")[0][2]) < 1e-3, "o próximo passo recarrega certo"
