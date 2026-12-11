# SPDX-License-Identifier: AGPL-3.0-or-later
"""D2 na recuperação com "usar .obim": o modelo editado não volta; o diário fica guardado e há aviso."""
from openbim_app import autosave as A
from test_f2_s01_c3a_oraculo import PA, _casa, _pasta, _renomear
from test_f2_s01_c4_oraculo import _mudar_fora


def test_d2_usar_obim_guarda_o_diario(tmp_path):
    casa, base, gid = _casa(tmp_path)
    pr = A.abrir_projeto(casa, perguntar=lambda _: False, pasta_base=base)
    pr.autosave.gravar_normal_somente_obim()
    _renomear(pr, PA, "A1")
    pr.diario.fechar(), pr.historico.encerrar(), pr.trava.soltar()  # queda
    _mudar_fora(casa)
    pr = A.abrir_projeto(casa, lambda _: True, True, pasta_base=base, escolher_divergencia=lambda _: "usar_obim")
    try:
        assert list(_pasta(casa, base, gid).glob("diario-descartado-*"))
        assert any("não voltam" in a for a in pr.avisos)
    finally:
        pr.diario.fechar(), pr.historico.encerrar(), pr.trava.soltar()
