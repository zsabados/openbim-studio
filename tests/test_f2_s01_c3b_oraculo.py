# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C3b (Opus; só o Opus edita): Salvar como com IFC editado (modo par).
Regras: spec F2-S01 §4.2, §4.3; cartão F2-S01-C3 critérios 5 e 10.
API fixada:
  Autosave.salvar_como(destino) devolve (trava_nova, diario_novo, side_id_novo, extras) como hoje (main_window:801).
  IFC sujo: grava o modelo da memória no destino com carimbo e lado novo (SideId do pset = do manifesto = side_id_novo,
      diferente do de origem); .obim novo com os extras do .obim de ORIGEM (não os de um .obim velho no destino);
      ifc_sha256 do manifesto e base do diário novo = sha do IFC gravado. O par de origem fica byte a byte igual, sem .bak.
      Depois: ifc_sujo falso (a marca gravada é a do topo), ifc_de_fora falso, cache do IFC aponta para o destino
      (Ctrl+S só do .obim e gravar_normal seguintes gravam no destino sem IfcAlteradoNaSessao).
  IFC limpo: cópia de bytes, como hoje.
  Falha no meio: par de origem e diário antigo intactos, ifc_sujo verdadeiro, edição na memória e no diário
      (reabrir com recuperação traz a edição), trava do destino solta.
  Mesmo caminho (decisão 4 do PO, "grava por cima"): a rota é gravar_normal() (C4, _gravar_ifc_por_cima). salvar_como
      no próprio arquivo levanta e não mexe em nada (hoje: ProjetoJaAberto da própria trava)."""
import ifcopenshell
import ifcopenshell.util.element as UE
import pytest

from openbim_app import autosave as A
from openbim_app import diario as D
from openbim_app import obim_zip
from openbim_app.trava import TravaProjeto
from test_f1_s08_c3_oraculo_a import _abrir_fechando, _tx_nota
from test_f2_s01_c3a_oraculo import PA, PB, _casa, _mover, _pasta, _renomear, _sha

EXTRAS = {"previa/capa.png": b"\x89PNG origem"}


def _nome(caminho, guid):
    arq = ifcopenshell.open(str(caminho))  # guardar o arquivo: entidade de arquivo solto perde os dados
    return arq.by_guid(guid).Name


def _side_pset(caminho):
    arq = ifcopenshell.open(str(caminho))
    return UE.get_psets(arq.by_type("IfcProject")[0])["OBIM_Project"]["SideId"]


def _diario(casa, base, gid):
    return _pasta(casa, base, gid) / "diario" / "diario.obimlog"


def _trocar(pr, r):  # o que a tela faz depois do Salvar como (main_window.py:820)
    pr.trava.soltar()
    pr.trava, pr.diario = r[0], r[1]


def _obim_com_extras(casa, base):
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n1", "origem")
        pr.autosave.gravar_normal_somente_obim()
    lido = obim_zip.ler(casa.with_suffix(".obim"))
    obim_zip.escrever(casa.with_suffix(".obim"), lido.lateral, lido.manifesto, EXTRAS)


@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
def test_01_salvar_como_com_ifc_sujo_grava_a_memoria_no_destino(tmp_path, carimbo):
    # Critérios 5 e 10.
    casa, base, gid = _casa(tmp_path, carimbo=carimbo)
    _obim_com_extras(casa, base)
    ifc0, obim0 = casa.read_bytes(), casa.with_suffix(".obim").read_bytes()
    side0 = obim_zip.ler(casa.with_suffix(".obim")).manifesto["SideId"]
    dest = tmp_path / "nova" / "Casa2.ifc"
    dest.parent.mkdir()
    obim_zip.escrever(dest.with_suffix(".obim"), obim_zip.ler(casa.with_suffix(".obim")).lateral,
                      obim_zip.ler(casa.with_suffix(".obim")).manifesto, {"velho.bin": b"do destino"})
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert pr.ifc_de_fora is (not carimbo)
        _renomear(pr, PA, "A1")
        r = pr.autosave.salvar_como(dest)
        _trocar(pr, r)
        assert casa.read_bytes() == ifc0 and casa.with_suffix(".obim").read_bytes() == obim0
        assert not casa.with_suffix(".ifc.bak").exists()
        assert _nome(dest, PA) == "A1" and _sha(dest) != _sha(casa)
        lido = obim_zip.ler(dest.with_suffix(".obim"))
        assert lido.manifesto["ifc_sha256"] == _sha(dest), "manifesto com o sha do IFC novo"
        assert lido.extras == EXTRAS, "extras do .obim de origem"
        assert r[2] == lido.manifesto["SideId"] == _side_pset(dest) and r[2] not in (side0, None), "lado novo"
        regs, _ = D.ler_diario(str(_diario(dest, base, gid)))
        assert regs and regs[0]["ifc_sha256"] == _sha(dest), "diário novo com base no destino"
        assert pr.autosave.ifc_sujo is False and pr.ifc_de_fora is False and pr.autosave.modificado is False
        _mover(pr, True)
        assert pr.autosave.ifc_sujo is True, "desfazer depois do Salvar como: memória difere do destino"
        _mover(pr, False)
        assert pr.autosave.ifc_sujo is False
        _tx_nota(pr, "n2", "depois")  # Ctrl+S seguinte, só do .obim, no nosso próprio arquivo
        pr.autosave.gravar_normal_somente_obim()
        assert pr.autosave.modificado is False
        _renomear(pr, PB, "B1")
        pr.autosave.gravar_normal()
        assert pr.autosave.ifc_sujo is False
    assert casa.read_bytes() == ifc0 and _nome(dest, PB) == "B1" and _nome(dest, PA) == "A1"
    assert obim_zip.ler(dest.with_suffix(".obim")).extras == EXTRAS
    perg = []
    with _abrir_fechando(dest, perguntar=lambda m: (perg.append(m), True)[1], pasta_base=base, divergencia=True) as pr:
        assert perg == [] and pr.avisos == [] and pr.divergencia.caso == "D1"
        assert pr.ifc_de_fora is False and pr.autosave.ifc_sujo is False
        assert pr.lateral.obter("notas", "n2") == {"texto": "depois"}


def test_02_salvar_como_com_ifc_limpo_copia_os_bytes(tmp_path):
    # Spec §4.3: sem edição do IFC, como hoje.
    casa, base, _ = _casa(tmp_path, carimbo=True)
    dest = tmp_path / "nova" / "Casa2.ifc"
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n1", "so lateral")
        _trocar(pr, pr.autosave.salvar_como(dest))
    assert dest.read_bytes() == casa.read_bytes()


def _boom(*_a, **_k):
    raise OSError("falha injetada")


@pytest.mark.parametrize("ponto", ["escrita_ifc", "diario_novo"])
def test_03_falha_no_meio_nao_perde_edicao_nem_diario(tmp_path, monkeypatch, ponto):
    casa, base, gid = _casa(tmp_path, carimbo=True)
    ifc0, dia = casa.read_bytes(), _diario(casa, base, gid)
    dest = tmp_path / "nova" / "Casa2.ifc"
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        dia0, rev0 = dia.read_bytes(), A._revisao_pset(pr.arquivo)
        if ponto == "escrita_ifc":
            monkeypatch.setattr(ifcopenshell.file, "write", _boom)
        else:  # depois de o par do destino estar no disco
            monkeypatch.setattr(D.Diario, "abrir", _boom)
        with pytest.raises(Exception):
            pr.autosave.salvar_como(dest)
        monkeypatch.undo()
        assert casa.read_bytes() == ifc0 and not casa.with_suffix(".obim").exists()
        assert dia.read_bytes() == dia0, "diário antigo intacto"
        assert pr.autosave.ifc_sujo is True
        with pr.sessao.ler() as arq:
            assert arq.by_guid(PA).Name == "A1"
        if ponto == "escrita_ifc":
            assert A._revisao_pset(pr.arquivo) == rev0, "carimbo da memória revertido"
            assert not dest.exists()
        TravaProjeto.adquirir(_pasta(dest, base, gid), ifc_caminho=dest).soltar()  # trava do destino solta
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base) as pr:
        assert pr.recuperado is True and pr.autosave.ifc_sujo is True
        with pr.sessao.ler() as arq:
            assert arq.by_guid(PA).Name == "A1", "edição recuperada pelo diário"


def test_04_mesmo_nome_grava_por_cima_pelo_gravar_normal(tmp_path):
    # Decisão 4 do PO: IFC de fora, mesmo nome = grava por cima (.bak com o original).
    casa, base, gid = _casa(tmp_path)
    ifc0, dia = casa.read_bytes(), _diario(casa, base, gid)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        dia0 = dia.read_bytes()
        with pytest.raises(Exception):
            pr.autosave.salvar_como(casa)
        assert casa.read_bytes() == ifc0 and dia.read_bytes() == dia0 and pr.autosave.ifc_sujo is True
        pr.autosave.gravar_normal()
        assert pr.ifc_de_fora is False and pr.autosave.ifc_sujo is False
        _tx_nota(pr, "n1", "depois")
        pr.autosave.gravar_normal_somente_obim()
        assert pr.autosave.modificado is False
    assert casa.with_suffix(".ifc.bak").read_bytes() == ifc0 and _nome(casa, PA) == "A1"
