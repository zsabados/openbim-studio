# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C4 (Opus; só o Opus edita): tela do Salvar com IFC editado.
Regras: spec F2-S01 §4.3; cartão F2-S01-C4 critérios 1 a 5; notas das revisões C3a e C3b.
Contrato fixado (MainWindow; QFileDialog.getSaveFileName trocado por função, padrão F1-S08-C6b):
  Ctrl+S, IFC limpo: como hoje (só .obim, sem diálogo de arquivo).
  Ctrl+S, IFC sujo e nosso: grava o par (gravar_normal), sem diálogo de arquivo; IFC mudado no disco = o diálogo de hoje
      ("Modelo alterado fora do programa"); Cancelar não grava. _obim_confere_com_disco nunca diz "Nenhuma alteração" com IFC sujo.
  Ctrl+S, IFC sujo e de fora: 1 getSaveFileName com o nome atual sugerido. Mesmo caminho: grava por cima (.bak com o original),
      sem nenhuma QMessageBox (a confirmação de substituir é a do QFileDialog). Outro caminho: Salvar como em modo par.
      Cancelar: nada gravado, '*' continua. No fechar, "Salvar" segue a mesma rota; cancelar o diálogo de arquivo mantém a janela.
  Ctrl+Shift+S no mesmo caminho com IFC sujo: grava por cima, nunca autosave.salvar_como no próprio arquivo, nunca 2º diálogo.
  Sem laço: salvar_projeto no máximo 1 vez por ação; getSaveFileName exatamente 1 por ação que o abre.
  IFC sujo + Salvar como: nenhuma caixa "copiar o modelo do disco" (grava a memória, nota C3b).
  Durante a escrita do IFC: "Salvando" na barra e cursor de espera (QApplication.overrideCursor ou cursor da janela = WaitCursor);
      depois, cursor normal (sucesso e cancelar).
Fora: prints (critério 6), aviso D2 "usar .obim antigo" (nota C3a), ifc_de_fora sem ler()."""
import hashlib

import ifcopenshell
import ifcopenshell.guid
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from openbim_app import autosave as A
from openbim_app import diario as D
from openbim_app import gravacao_par as GP
from openbim_app import obim_zip
from openbim_app.main_window import MainWindow
from openbim_app.trava import ProjetoJaAberto, TravaProjeto
from test_f1_s08_c3_oraculo_a import _abrir_fechando, _tx_nota
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _trava_esta_livre
from test_f1_s08_c6a3_oraculo import _texto_completo
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _botao_sem, _janela_c6b, _sem_dialogo, _texto_barra
from test_f2_s01_c3a_oraculo import PA, PB, _casa, _mover, _pasta, _renomear, _sha
from test_f2_s01_c3b_oraculo import _boom, _diario, _nome, _trocar

FILTRO = "Arquivos IFC (*.ifc)"


def _contar_salvar(monkeypatch):  # antes de criar a janela; a ação chama self.salvar_projeto()
    n, orig = [0], MainWindow.salvar_projeto

    def contado(self):
        n[0] += 1
        assert n[0] <= 2, "laço Salvar <-> Salvar como (defeito 4)"
        return orig(self)

    monkeypatch.setattr(MainWindow, "salvar_projeto", contado)
    return n


def _seletor(monkeypatch, *respostas):
    chamadas = []

    def falso(*a, **kw):
        chamadas.append([x for x in (*a, *kw.values()) if isinstance(x, str)])
        return respostas[len(chamadas) - 1] if len(chamadas) <= len(respostas) else ("", "")

    monkeypatch.setattr(QFileDialog, "getSaveFileName", falso)
    return chamadas


def _espera(w):
    cur = QApplication.overrideCursor()
    return (cur is not None and cur.shape() == Qt.CursorShape.WaitCursor) or w.cursor().shape() == Qt.CursorShape.WaitCursor


def _espiar_escrita(monkeypatch, w, avisos):
    vistos, orig = [], ifcopenshell.file.write

    def esp(self, *a, **kw):
        vistos.append((_espera(w), "salvando" in _texto_barra(w, avisos).casefold()))
        return orig(self, *a, **kw)

    monkeypatch.setattr(ifcopenshell.file, "write", esp)
    return vistos


def _mudar_fora(casa):
    arq = ifcopenshell.open(str(casa))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="De fora")
    arq.write(str(casa))
    return casa.read_bytes()


def _sujar(w, guid=PA, nome="A1"):
    _renomear(w.projeto, guid, nome)
    assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)


def test_01_de_fora_mesmo_nome_grava_por_cima_e_vira_nosso(tmp_path, monkeypatch):
    # Critérios 1 e 4; barra "Salvando..." e cursor de espera.
    casa, _, _ = _casa(tmp_path)
    ifc0, n = casa.read_bytes(), _contar_salvar(monkeypatch)
    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos):
        _abrir_e_esperar(w, casa)
        assert w.projeto.ifc_de_fora is True
        _sujar(w)
        sel = _seletor(monkeypatch, (str(casa), FILTRO))
        escritas = _espiar_escrita(monkeypatch, w, avisos)
        n[0] = 0
        with _sem_dialogo():
            w.action_save.trigger()
        assert len(sel) == 1 and any(s.endswith("Casa.ifc") for s in sel[0]), f"nome atual sugerido: {sel}"
        assert n[0] <= 1
        assert casa.with_suffix(".ifc.bak").read_bytes() == ifc0 and _nome(casa, PA) == "A1"
        assert "*" not in w.windowTitle() and w.projeto.ifc_de_fora is False and w.projeto.autosave.ifc_sujo is False
        assert obim_zip.ler(casa.with_suffix(".obim")).manifesto["ifc_sha256"] == _sha(casa)
        assert escritas and all(e == (True, True) for e in escritas), f"(cursor de espera, 'Salvando'): {escritas}"
        assert not _espera(w), "cursor volta ao normal"
        _sujar(w, PB, "B1")  # agora é nosso: Ctrl+S grava direto
        n[0] = 0
        with _sem_dialogo():
            w.action_save.trigger()
        assert len(sel) == 1 and n[0] <= 1 and _nome(casa, PB) == "B1" and "*" not in w.windowTitle()


@pytest.mark.parametrize("disco_mudou", [False, True], ids=["disco_igual", "disco_mudou"])
def test_02_de_fora_outro_nome_salva_como_em_modo_par(tmp_path, monkeypatch, disco_mudou):
    # Critério 2; nota C3b: com IFC sujo não há caixa "copiar do disco".
    casa, _, _ = _casa(tmp_path)
    dest = tmp_path / "nova" / "Casa2.ifc"
    dest.parent.mkdir()
    n = _contar_salvar(monkeypatch)
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        _sujar(w)
        ifc0 = _mudar_fora(casa) if disco_mudou else casa.read_bytes()
        assert "Casa.ifc" in w.windowTitle()
        sel = _seletor(monkeypatch, (str(dest), FILTRO))
        n[0] = 0
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "continuar", "salvar como", "ok")) as vistos:
            w.action_save.trigger()
            _app().processEvents()
        assert not any("disco" in _texto_completo(v).casefold() and "copi" in _texto_completo(v).casefold() for v in vistos), vistos
        assert disco_mudou or vistos == []
        assert len(sel) == 1 and n[0] <= 1
        assert casa.read_bytes() == ifc0 and not casa.with_suffix(".ifc.bak").exists(), "original intacto"
        assert _nome(dest, PA) == "A1" and obim_zip.ler(dest.with_suffix(".obim")).manifesto["ifc_sha256"] == _sha(dest)
        assert w.projeto.caminho.resolve() == dest.resolve()
        assert "Casa2.ifc" in w.windowTitle() and "*" not in w.windowTitle() and not _espera(w)


def test_03_cancelar_nao_grava_e_no_fechar_mantem_a_janela(tmp_path, monkeypatch):
    # Critério 3; fechar com "Salvar" segue a mesma rota.
    casa, base, gid = _casa(tmp_path)
    ifc0, n = casa.read_bytes(), _contar_salvar(monkeypatch)
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        _sujar(w)
        sel = _seletor(monkeypatch, ("", ""), ("", ""), (str(casa), FILTRO))
        n[0] = 0
        with _sem_dialogo():
            assert w.salvar_projeto() is False
        assert len(sel) == 1 and n[0] == 1 and not _espera(w)
        assert casa.read_bytes() == ifc0 and not casa.with_suffix(".ifc.bak").exists() and not casa.with_suffix(".obim").exists()
        assert "*" in w.windowTitle() and w.projeto.autosave.ifc_sujo is True
        w.show()
        _app().processEvents()
        salvar = lambda _b, btns: _botao_sem(btns, "como", "salvar")
        n[0] = 0
        with _responder_dialogo(salvar) as vistos:
            w.close()
            assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
            _app().processEvents()
        assert len(vistos) == 1 and len(sel) == 2 and n[0] == 1, "só a pergunta de fechar e um diálogo de arquivo"
        assert w.isVisible() and w.projeto is not None and "*" in w.windowTitle()
        assert casa.read_bytes() == ifc0 and not _trava_esta_livre(_pasta(casa, base, gid), casa)
        n[0] = 0
        with _responder_dialogo(salvar) as vistos:  # agora escolhe o mesmo nome: grava e fecha
            w.close()
            assert _aguardar(lambda: len(vistos) >= 1 and not w.isVisible(), timeout=10.0)
        assert len(sel) == 3 and n[0] == 1 and _nome(casa, PA) == "A1" and casa.with_suffix(".ifc.bak").read_bytes() == ifc0


def test_04_nosso_sujo_grava_direto_e_guarda_ifc_alterado(tmp_path, monkeypatch):
    # Spec §4.3 "sujo e nosso"; defeito 2 (_obim_confere_com_disco com IFC sujo).
    casa, _, _ = _casa(tmp_path, carimbo=True)
    ifc0 = casa.read_bytes()
    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos):
        _abrir_e_esperar(w, casa)
        assert w.projeto.ifc_de_fora is False
        _sujar(w)
        sel = _seletor(monkeypatch)
        with _sem_dialogo():
            w.action_save.trigger()
        assert sel == [] and _nome(casa, PA) == "A1" and casa.with_suffix(".ifc.bak").read_bytes() == ifc0
        assert "*" not in w.windowTitle() and not _espera(w)
        _mover(w.projeto, True)  # desfazer: lateral igual ao disco, IFC diferente
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0) and w.projeto.autosave.ifc_sujo is True
        avisos.clear()
        with _sem_dialogo():
            w.action_save.trigger()
        assert "nenhuma altera" not in _texto_barra(w, avisos).casefold()
        assert _nome(casa, PA) == "A" and w.projeto.autosave.ifc_sujo is False and "*" not in w.windowTitle()
        _sujar(w, PB, "B1")
        ext = _mudar_fora(casa)
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar")) as vistos:
            w.action_save.trigger()
            _app().processEvents()
        assert [v["titulo"] for v in vistos] == ["Modelo alterado fora do programa"]
        assert casa.read_bytes() == ext and "*" in w.windowTitle() and w.projeto.autosave.ifc_sujo is True
        # "Salvar no IFC novo" com IFC sujo (padrão adotado): grava a memória por cima; o externo vai ao .bak
        with _responder_dialogo(lambda _b, btns: _botao_sem(btns, "como", "ifc novo")) as vistos:
            assert w.salvar_projeto() is True
            _app().processEvents()
        assert len(vistos) == 1 and w.projeto.autosave.ifc_sujo is False and "*" not in w.windowTitle()
        assert _nome(casa, PB) == "B1" and casa.with_suffix(".ifc.bak").read_bytes() == ext
        with w.projeto.sessao.ler() as arq:
            assert arq.by_guid(PB).Name == "B1"
        assert sel == [] and not _espera(w)


@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
def test_05_salvar_como_no_proprio_arquivo_com_ifc_sujo_grava_por_cima(tmp_path, monkeypatch, carimbo):
    # Nota C3b: Salvar como no próprio arquivo dá erro no motor; a tela grava por cima. Critério 4.
    casa, _, _ = _casa(tmp_path, carimbo=carimbo)
    ifc0, n = casa.read_bytes(), _contar_salvar(monkeypatch)
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        _sujar(w)
        monkeypatch.setattr(A.Autosave, "salvar_como", lambda *a, **k: pytest.fail("salvar_como no próprio arquivo"))
        sel = _seletor(monkeypatch, (str(casa), FILTRO))
        n[0] = 0
        with _sem_dialogo():
            w.action_save_as.trigger()
        assert len(sel) == 1 and n[0] <= 1
        assert _nome(casa, PA) == "A1" and casa.with_suffix(".ifc.bak").read_bytes() == ifc0
        assert "*" not in w.windowTitle() and w.projeto.ifc_de_fora is False and not _espera(w)


def test_06_ifc_limpo_como_hoje(tmp_path, monkeypatch):
    # Critério 5: IFC de fora só com lateral: Ctrl+S só .obim, IFC byte a byte; Salvar como copia bytes.
    casa, _, _ = _casa(tmp_path)
    ifc0, dest = casa.read_bytes(), tmp_path / "nova" / "Casa2.ifc"
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        _tx_nota(w.projeto, "n1", "so lateral")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        sel = _seletor(monkeypatch, (str(dest), FILTRO))
        with _sem_dialogo():
            w.action_save.trigger()
        assert sel == [] and casa.read_bytes() == ifc0 and casa.with_suffix(".obim").exists()
        assert not casa.with_suffix(".ifc.bak").exists() and "*" not in w.windowTitle()
        with _sem_dialogo():
            w.action_save_as.trigger()
        assert len(sel) == 1 and dest.read_bytes() == ifc0


@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
def test_07_motor_salvar_como_sujo_revisao_sha_do_lateral_trava_e_reversao(tmp_path, monkeypatch, carimbo):
    # Reforço das notas C3b: carimbo revertido na falha do diário, _revisao, sha do lateral, trava.
    casa, base, gid = _casa(tmp_path, carimbo=carimbo)
    dest = tmp_path / "nova" / "Casa2.ifc"
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        carimbo0, rev0 = GP._ler_carimbo(pr.sessao), A._revisao_pset(pr.arquivo)
        monkeypatch.setattr(D.Diario, "abrir", _boom)
        with pytest.raises(Exception):
            pr.autosave.salvar_como(dest)
        monkeypatch.undo()
        assert GP._ler_carimbo(pr.sessao) == carimbo0 and A._revisao_pset(pr.arquivo) == rev0, "carimbo revertido"
        assert pr.ifc_de_fora is (not carimbo) and pr.autosave.ifc_sujo is True
        assert _trava_esta_livre(_pasta(dest, base, gid), dest)
        r = pr.autosave.salvar_como(dest)
        with pytest.raises(ProjetoJaAberto):
            TravaProjeto.adquirir(_pasta(dest, base, gid), ifc_caminho=dest)
        _trocar(pr, r)
        assert _trava_esta_livre(_pasta(casa, base, gid), casa)
        lido = obim_zip.ler(dest.with_suffix(".obim"))
        regs, _ = D.ler_diario(str(_diario(dest, base, gid)))
        assert regs[0]["obim_sha256"] == hashlib.sha256(lido.lateral.canonico()).hexdigest(), "base = lateral gravado"
        assert lido.manifesto["Revision"] == A._revisao_pset(ifcopenshell.open(str(dest)))
        _tx_nota(pr, "n2", "depois")
        pr.autosave.gravar_normal_somente_obim()
        assert obim_zip.ler(dest.with_suffix(".obim")).manifesto["Revision"] == A._revisao_pset(ifcopenshell.open(str(dest)))
