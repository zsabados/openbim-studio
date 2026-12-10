# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b N1: sem pasta de recuperacao + IFC alterado + 'Abrir sem o .obim' -> Ctrl+S pede confirmacao e cria .bak."""
from __future__ import annotations

import ifcopenshell

from openbim_app import caminhos, obim_zip, pastas_projeto
from openbim_app.caminhos import ErroCaminho
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _botao_sem, _janela_c6b


def test_n1_sem_pasta_recuperacao_apos_abrir_sem_obim_ctrl_s_confirma_e_cria_bak(tmp_path, monkeypatch):
    # Sem pasta de recuperacao (ErroCaminho, autosave=None) + IFC alterado + 'Abrir sem o .obim':
    # Ctrl+S deve pedir 'Substituir documentacao antiga'; recusar mantem .obim intacto; confirmar cria .bak.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaAntiga")
    obim_antigo_bytes = obim.read_bytes()
    obim_bak = obim.with_name(obim.name + ".bak")

    arq = ifcopenshell.open(str(casa))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Alterada N1")
    arq.write(str(casa))

    def _falhar_pasta_recuperacao():
        raise ErroCaminho("pasta de recuperacao indisponivel")

    monkeypatch.setattr(caminhos, "pasta_recuperacao", _falhar_pasta_recuperacao)

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "sem")) as vistos_d2:
            _abrir_e_esperar(w, casa)
        assert len(vistos_d2) >= 1
        assert w.projeto.autosave is None and w.projeto.somente_leitura is False

        w.painel_modelo.sessao_pastas.criar("PastaNovaN1")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        # 1) Recusar na confirmacao 'Substituir documentacao antiga' nao grava e mantem .obim intacto.
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos_cancel:
            w.action_save.trigger()
        assert len(vistos_cancel) >= 1, "Ctrl+S sem autosave apos 'Abrir sem o .obim' deve pedir confirmacao"
        titulo_cancel = vistos_cancel[0]["titulo"].casefold()
        assert "substituir" in titulo_cancel and "antiga" in titulo_cancel
        assert obim.read_bytes() == obim_antigo_bytes
        assert not obim_bak.exists()
        assert "*" in w.windowTitle()

        # 2) Confirmar substituicao grava novo .obim e cria .obim.bak com os bytes antigos.
        with _responder_dialogo(lambda _b, btns: _botao_sem(btns, "como", "substituir", "sobrescrever", "salvar", "sim")) as vistos_ok:
            w.action_save.trigger()
        assert len(vistos_ok) >= 1
        assert "*" not in w.windowTitle()
        assert obim_bak.exists() and obim_bak.read_bytes() == obim_antigo_bytes
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim).lateral)] == ["PastaNovaN1"]
