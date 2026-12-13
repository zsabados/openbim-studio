# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C6d (Opus; só o Opus edita): 2ª revisão Opus do C6. Troca de projeto que FALHA ou é CANCELADA com a recarga
ainda pendente (cota editada, .ifc do disco ainda velho): o 3D do projeto que fica é redesenhado de uma CÓPIA DA SESSÃO
(parede A sobe 1 m), nunca do .ifc do disco; a cópia é apagada no fim; a base dos níveis (_niveis) é a lista nova, coerente
com o 3D (um _aplicar_resumo sem mudança não recarrega nem avisa). Mesma fixture `t` do c6 e carga lenta da cópia do c6c."""
import time
from pathlib import Path

import openbim_app.autosave as AS
import pytest
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s03_c6_oraculo import N, montar, t  # noqa: F401  (fixture)
from test_f2_s03_c6c_oraculo import _lento


@pytest.mark.parametrize("modo", ["falha", "cancelar"])
def test_troca_que_nao_vinga_redesenha_o_anterior_pela_sessao(t, tmp_path, monkeypatch, modo):
    outra = tmp_path / "obra2" / "Outra.ifc"
    outra.parent.mkdir()
    montar(outra)
    z0 = t.mundo("A")[0][2]
    _lento(monkeypatch, 1.0)  # a recarga da cópia ainda está pendente quando a troca começa

    def abrir(*a, **k):
        time.sleep(0.2 if modo == "falha" else 3.0)
        raise RuntimeError("falhou de propósito")
    monkeypatch.setattr(AS, "abrir_projeto", abrir)
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    t.w.abrir_projeto_ui(str(outra), ja_confirmado=True)
    if modo == "cancelar":
        _aguardar(lambda: False, 0.3)
        assert t.w.cancelar_abertura(), "controle: havia abertura cancelável"
    assert _aguardar(lambda: not t.w.abertura_em_curso(), 20)
    t.ocioso()
    _aguardar(lambda: False, 2.5)
    t.ocioso()
    assert Path(t.w.projeto.caminho).resolve() == t.casa.resolve(), "fica o projeto anterior"
    assert len(t.vp._caixas) == 3 and abs(t.mundo("A")[0][2] - (z0 + 1.0)) < 1e-4, \
        f"3D redesenhado com a cota velha do disco: cargas {[Path(c).name for c, _ in t.ab]}"
    assert _aguardar(lambda: not any(Path(c).exists() for c in t.copias()), 5), "cópia apagada no fim"
    assert {n.nome: n.cota for n in t.w._niveis[1]}["Terreo"] == 1.0, "base dos níveis = lista nova"
    n, avisos = len(t.ab), list(t.avisos)
    t.w._aplicar_resumo()
    t.ocioso()
    assert len(t.ab) == n and t.avisos == avisos, "base coerente: nada muda, nada recarrega"
