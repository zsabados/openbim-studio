# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP planta rapida: `Divergente` propaga e combinacoes sem `por_peca` seguem o caminho de sempre."""
import pytest

import obim_geometria.desenho as D
import s06_t07_aux as S7
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_desemp_planta_oraculo import CORTE, OP, Ajudantes, Casa, _lido, rapida, referencia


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


def test_base_logo_acima_do_corte_nao_e_pedida(monkeypatch):
    c = Casa()
    e = S7.caixa(c.f, "IfcFurniture", "rente", 1, 9, CORTE + .005, .5, .5, .5)
    S7.conter(c.f, c.pav, e)
    ref, _ = referencia(monkeypatch, c.f, c.gid, **OP)
    p, _r, aj = rapida(monkeypatch, c.f, c.gid, **OP)
    assert e.GlobalId not in aj.pecas and _lido(p.svg) == _lido(ref.svg)
