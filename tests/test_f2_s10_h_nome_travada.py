# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10-H: porta/janela travada fica com a medida antiga, logo com o nome antigo (revisao-opus-tipo-nome, item 2)."""
import pytest

from openbim_app import esquadrias as ES
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s10_h_nome_oraculo import CAT, _nomes, _tipo, _tres, _vaos
from test_f2_s04c_oraculo import _abrir


@CAT
def test_travada_guarda_o_nome_antigo(novo, fab, monkeypatch):  # noqa: F811
    x = _abrir(novo)
    p, q, _ = _tres(x, fab)
    monkeypatch.setattr(ES, "desenho_proprio", lambda o: o.GlobalId == p)  # desenho próprio: trava
    antigo, vao = fab[0], _vaos(x, p)
    ES.editar_tipo(x.s, x.h, _tipo(x, q), nome="Tipo novo", largura=0.9, continuar_travadas=True)
    assert _nomes(x, p, q) == [antigo, "Entrada"] and _vaos(x, p) == vao
    assert _nomes(x, _tipo(x, p), _tipo(x, q)) == [f"{antigo} (dimensão antiga)", "Tipo novo"]
