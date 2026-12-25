# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP-MOVER: resposta gravada pela versao anterior tinha `motor_pecas` falso em faixas; nao pode ser usada."""
from openbim_app.desenho import cache as C


def test_resposta_da_versao_anterior_nao_e_usada(monkeypatch, tmp_path):
    ifc = tmp_path / "a.ifc"
    ifc.write_text("x")
    cache, pedido = C.CacheDesenho(tmp_path / "c"), {"vista": {"tipo": "PLANTA"}}
    monkeypatch.setattr(C, "VERSAO_MODULO", "1")
    cache.guardar(cache.chave(None, pedido, arquivo=ifc), {"svg": "<svg/>", "motor_pecas": []})
    monkeypatch.undo()
    assert cache.obter(cache.chave(None, pedido, arquivo=ifc)) is None
