# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP planta rapida: `Divergente` propaga e combinacoes sem `por_peca` seguem o caminho de sempre."""
import pytest

import obim_geometria.desenho as D
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_desemp_planta_oraculo import OP, Ajudantes, Casa, rapida


def test_divergente_de_um_ajudante_propaga(monkeypatch):
    base = {"ok": False, "erro": {"tipo": "Divergente", "mensagem": "x", "rastro": ""}}
    c = Casa()
    with pytest.raises(Exception, match="x"):
        rapida(monkeypatch, c.f, c.gid, type("A", (Ajudantes,), {"__call__": lambda *a, **k: base})(), **OP)


@pytest.mark.parametrize("op", [{"sem_projecao": False}, {"moveis_como_caixa": True}, {"componentes": False}])
def test_combinacao_fora_nao_usa_por_peca(monkeypatch, op):
    monkeypatch.setattr(D, "_planta_por_peca", lambda *a: pytest.fail("por peca"))
    c = Casa()
    assert rapida(monkeypatch, c.f, c.gid, **{**OP, **op})[0].svg
