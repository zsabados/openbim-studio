# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C3c (Opus; só o Opus edita): gravação do par que falhou não se completa sozinha depois.
Origem: item 1 de docs/state/reports/F2-S01-C4-revisao-opus.md; ADR-002 §4.5 (diário de gravação).
Contrato escolhido (opção A, DESFAZER NA HORA; sem pergunta nova na abertura):
  Se gravacao_par.gravar_par levanta exceção ao chamador (aqui via Autosave.gravar_normal), antes de levantar ele deixa:
  1. Casa.ifc e Casa.obim com os bytes de antes da chamada (se o IFC já tinha sido trocado, volta pelo .bak desta
     gravação); sem gravacao.json na pasta do projeto; sem Casa.ifc.tmp nem Casa.obim.tmp.
  2. Nenhum .bak com a edição: um .bak que sobrar tem os bytes do original (não apagar .bak para "limpar").
  3. Carimbo da memória revertido: pset OBIM_Project ausente se o IFC era de fora (ifc_de_fora volta a True; a tela
     do C4 abre o diálogo de arquivo de novo); SideId e Revision de antes se era nosso.
  4. A edição segue na memória e no diário (ifc_sujo e modificado True; diário com os mesmos bytes de antes do Salvar),
     para o usuário salvar de novo ou recuperar ao reabrir.
  Consequência: Descartar + reabrir não acha pendência (Projeto.pendencia == "sem_pendencia"), o IFC fica o original.
  Falha de UMA vez só (a 2a tentativa, a do resolvedor dentro de gravar_par, dá certo): conclui na hora e gravar_par
  devolve sucesso, como hoje.
  Regra sem teste aqui (para o implementador): se o próprio desfazer falhar, apagar primeiro os .tmp, para que o
  resolvedor da abertura só possa desfazer ou dar destino_alterado, nunca concluir.
Rodada 2 (item 1 de docs/state/reports/F2-S01-C3c-revisao-opus.md; sondas S2 e S6). Exceção ao item 1 acima:
  5. Se, quando o resolvedor de dentro de gravar_par levanta, Casa.ifc e Casa.obim JÁ batem os dois com o novo_sha256
     do gravacao.json (o resolvedor trocou o par; o ao_concluir pode ter rodado no todo ou em parte), gravar_par NÃO
     desfaz: não volta pelo .bak, não reverte o carimbo, não apaga o gravacao.json; só sobe o erro (ou devolve
     sucesso; os testes não exigem um nem outro). Logo: disco com a edição (A1) logo depois do erro; o 2o Ctrl+S na
     mesma sessão grava sem IfcAlteradoNaSessao falso; reabrir (recuperando) termina com A1 no disco e na memória, sem
     "diário descartado" (nenhum diario-descartado*.obimlog). Gatilhos testados: unlink do gravacao.json preso uma vez
     depois do ao_concluir (S6, o caso do Windows) e Diario.zerar falhando uma vez, antes ou depois de cortar (S2).
Fora deste oráculo (pergunta aberta ao líder): erro em etapa "ao_concluir" (os dois arquivos já trocados, o zerar do
  diário falha) e interrupção (KeyboardInterrupt). Falha simulada: PermissionError em gravacao_atomica._trocar (o caso
  real do Windows, arquivo aberto em outro programa); o .tmp fica, como na sonda S1 da revisão."""
import os
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A
from openbim_app import gravacao_atomica as GA
from openbim_app import gravacao_par as GP
from test_f1_s08_c3_oraculo_a import _abrir_fechando, _tx_nota
from test_f2_s01_c3a_oraculo import PA, _casa, _pasta, _renomear
from test_f2_s01_c3b_oraculo import _nome


def _falha_trocar(monkeypatch, alvo, vezes):
    """Liga falha no _trocar de `alvo`; vezes=None = sempre (persistente). Devolve o dict de controle."""
    ctl = {"ligado": True, "alvo": Path(alvo).resolve(), "resta": vezes}
    original = GA._trocar

    def falso(origem, destino):
        if ctl["ligado"] and Path(destino).resolve() == ctl["alvo"] and ctl["resta"] != 0:
            if ctl["resta"] is not None:
                ctl["resta"] -= 1
            raise PermissionError(13, "arquivo em uso (falha injetada)", str(destino))
        return original(origem, destino)

    monkeypatch.setattr(GA, "_trocar", falso)
    return ctl


def _par(casa):  # bytes do par; obim ausente = None
    o = casa.with_suffix(".obim")
    return casa.read_bytes(), (o.read_bytes() if o.exists() else None)


def _baks(casa):
    return {p.name: p.read_bytes() for p in casa.parent.glob("*.bak")}


def _preparar(tmp_path, carimbo):
    casa, base, gid = _casa(tmp_path, carimbo=carimbo)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n0", "antes")
        pr.autosave.gravar_normal_somente_obim()  # par com .obim real nos dois casos; o IFC não muda
    return casa, base, gid


def _diario(casa, base, gid):
    return _pasta(casa, base, gid) / "diario" / "diario.obimlog"


def _sem_restos(casa, base, gid):
    assert not (_pasta(casa, base, gid) / "gravacao.json").exists(), "gravacao.json ficou: a abertura concluiria"
    assert not Path(str(casa) + ".tmp").exists() and not Path(str(casa.with_suffix(".obim")) + ".tmp").exists(), ".tmp ficou"


PONTOS = {"escrita_ifc": None, "confirmar_ifc": ".ifc", "confirmar_obim": ".obim"}


def _ligar(monkeypatch, casa, ponto, vezes=None):
    if ponto == "escrita_ifc":  # antes do diário de gravação: regressão (já desfaz hoje)
        ctl = {"ligado": True}
        original = ifcopenshell.file.write

        def falso(self, *a, **k):
            if ctl["ligado"]:
                raise OSError("falha injetada na escrita")
            return original(self, *a, **k)

        monkeypatch.setattr(ifcopenshell.file, "write", falso)
        return ctl
    return _falha_trocar(monkeypatch, casa.with_suffix(PONTOS[ponto]), vezes)


@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
@pytest.mark.parametrize("ponto", list(PONTOS))
def test_01_falha_persistente_desfaz_na_hora_e_descartar_mantem_o_original(tmp_path, monkeypatch, ponto, carimbo):
    # Casos 1 a 4 do cartão.
    casa, base, gid = _preparar(tmp_path, carimbo)
    par0, dia = _par(casa), _diario(casa, base, gid)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        carimbo0, fora0 = GP._ler_carimbo(pr.sessao), pr.ifc_de_fora
        assert fora0 is (not carimbo)
        _renomear(pr, PA, "A1")
        dia0 = dia.read_bytes()
        ctl = _ligar(monkeypatch, casa, ponto)
        with pytest.raises(Exception):
            pr.autosave.gravar_normal()
        ctl["ligado"] = False
        assert _par(casa) == par0, "disco diferente do original depois do erro"
        _sem_restos(casa, base, gid)
        baks = _baks(casa)
        assert all(b == par0[0] for n, b in baks.items() if n.endswith(".ifc.bak")), ".ifc.bak com a edição"
        assert GP._ler_carimbo(pr.sessao) == carimbo0, "carimbo da memória não revertido"
        assert pr.ifc_de_fora is fora0, "IFC de fora virou 'nosso': o próximo Ctrl+S pularia o diálogo"
        assert pr.autosave.ifc_sujo is True and pr.autosave.modificado is True
        with pr.sessao.ler() as arq:
            assert arq.by_guid(PA).Name == "A1", "edição perdida da memória"
        assert dia.read_bytes() == dia0, "diário mexido pelo erro"
    # Descartar = fechar sem salvar; reabrir sem recuperar
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert pr.pendencia == "sem_pendencia", f"a abertura resolveu uma pendência ({pr.pendencia})"
        assert pr.avisos == []
        assert pr.ifc_de_fora is fora0 and GP._ler_carimbo(pr.sessao) == carimbo0
        with pr.sessao.ler() as arq:
            assert arq.by_guid(PA).Name == "A"
    assert _par(casa) == par0 and _nome(casa, PA) == "A", "edição descartada foi ao IFC"
    assert _baks(casa) == baks, ".bak novo na reabertura"


@pytest.mark.parametrize("ponto", ["confirmar_ifc", "confirmar_obim"])
def test_02_depois_do_erro_reabrir_recupera_a_edicao_pelo_diario(tmp_path, monkeypatch, ponto):
    # O desfazer não pode apagar o diário: a edição volta se o usuário escolher recuperar.
    casa, base, gid = _preparar(tmp_path, True)
    par0 = _par(casa)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        ctl = _ligar(monkeypatch, casa, ponto)
        with pytest.raises(Exception):
            pr.autosave.gravar_normal()
        ctl["ligado"] = False
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base) as pr:
        assert pr.pendencia == "sem_pendencia" and pr.recuperado is True and pr.autosave.ifc_sujo is True
        with pr.sessao.ler() as arq:
            assert arq.by_guid(PA).Name == "A1"
    assert _par(casa) == par0


@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
@pytest.mark.parametrize("ponto", ["confirmar_ifc", "confirmar_obim"])
def test_03_proximo_ctrl_s_passa_pela_verificacao_normal(tmp_path, monkeypatch, ponto, carimbo):
    # Caso 6. Nosso: a guarda do disco segue valendo e a revisão sobe 1 só. De fora: ifc_de_fora True (a tela pergunta).
    casa, base, gid = _preparar(tmp_path, carimbo)
    par0 = _par(casa)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        lado0, rev0 = GP._ler_carimbo(pr.sessao)[1:]
        _renomear(pr, PA, "A1")
        ctl = _ligar(monkeypatch, casa, ponto)
        with pytest.raises(Exception):
            pr.autosave.gravar_normal()
        ctl["ligado"] = False
        assert pr.ifc_de_fora is (not carimbo), "carimbo do erro ficou: a tela pularia o diálogo de arquivo"
        casa.write_bytes(par0[0] + b"\n")  # outro programa mexeu no IFC
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal()
        assert casa.read_bytes() == par0[0] + b"\n"
        casa.write_bytes(par0[0])
        pr.autosave.gravar_normal()  # o usuário salva de novo (de fora: confirmou o mesmo nome no diálogo)
        assert pr.ifc_de_fora is False and pr.autosave.ifc_sujo is False
    assert _nome(casa, PA) == "A1" and Path(str(casa) + ".bak").read_bytes() == par0[0]
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert pr.pendencia == "sem_pendencia" and pr.avisos == []
        lado, rev = GP._ler_carimbo(pr.sessao)[1:]
        assert rev == (rev0 + 1 if carimbo else 1), "revisão subiu duas vezes: carimbo do erro ficou"
        if carimbo:
            assert lado == lado0


@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
@pytest.mark.parametrize("ponto", ["confirmar_ifc", "confirmar_obim"])
def test_04_falha_de_uma_vez_so_conclui_na_hora(tmp_path, monkeypatch, ponto, carimbo):
    # Caso 5 (regressão): o resolvedor dentro de gravar_par termina a gravação.
    casa, base, gid = _preparar(tmp_path, carimbo)
    ifc0 = casa.read_bytes()
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        ctl = _ligar(monkeypatch, casa, ponto, vezes=1)
        pr.autosave.gravar_normal()
        assert ctl["resta"] == 0, "a falha não foi exercitada"
        assert pr.ifc_de_fora is False and pr.autosave.ifc_sujo is False
        _sem_restos(casa, base, gid)
    assert _nome(casa, PA) == "A1" and Path(str(casa) + ".bak").read_bytes() == ifc0
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert pr.pendencia == "sem_pendencia" and pr.avisos == []


def test_05_linha_de_base_descartar_sem_salvar(tmp_path):
    # Regressão: editar, fechar sem salvar, reabrir sem recuperar = o mesmo estado que o teste 01 exige depois do erro.
    casa, base, gid = _preparar(tmp_path, False)
    par0 = _par(casa)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert pr.pendencia == "sem_pendencia" and pr.avisos == [] and pr.ifc_de_fora is True
    assert _par(casa) == par0 and _baks(casa) == {}
    assert not os.path.exists(_pasta(casa, base, gid) / "gravacao.json")


def _depois_do_resolvedor_concluir(tmp_path, monkeypatch, carimbo, gatilho, seguir):
    """Item 5: falha 1x ao confirmar o .obim; o resolvedor de dentro de gravar_par troca o par e então `gatilho` falha."""
    casa, base, gid = _preparar(tmp_path, carimbo)
    obim0 = _par(casa)[1]
    pasta_diario = _diario(casa, base, gid).parent
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        ctl = _ligar(monkeypatch, casa, "confirmar_obim", vezes=1)
        cls = type(pr.autosave._diario)
        zerar0, unlink0 = cls.zerar, os.unlink
        st = {"zerar": 0, "json": 0}

        def zerar(self, *a, **k):
            st["zerar"] += 1
            if gatilho == "zerar_depois" and st["zerar"] == 1:
                zerar0(self, *a, **k)  # corta e rebaseia o diário, depois falha
            if gatilho in ("zerar_antes", "zerar_depois") and st["zerar"] == 1:
                raise OSError("zerar falhou (falha injetada)")
            return zerar0(self, *a, **k)

        def unlink(p, *a, **k):  # gravacao.json preso uma vez (antivírus) depois do ao_concluir
            if gatilho == "json_preso" and st["zerar"] and not st["json"] and str(p).endswith("gravacao.json"):
                st["json"] += 1
                raise PermissionError(13, "gravacao.json em uso (falha injetada)", str(p))
            return unlink0(p, *a, **k)

        monkeypatch.setattr(cls, "zerar", zerar)
        monkeypatch.setattr(os, "unlink", unlink)
        try:
            pr.autosave.gravar_normal()
        except Exception:  # noqa: BLE001  (subir ou não o erro fica livre; o que conta é não desfazer)
            pass
        ctl["ligado"] = False
        assert ctl["resta"] == 0 and st["zerar"] >= 1, "o resolvedor não chegou ao ao_concluir"
        assert gatilho != "json_preso" or st["json"] == 1, "a falha do gravacao.json não foi exercitada"
        assert _nome(casa, PA) == "A1" and _par(casa)[1] != obim0, "par já concluído foi desfeito: a edição saiu do disco"
        if seguir == "ctrl_s":
            _renomear(pr, PA, "A2")
            pr.autosave.gravar_normal()  # sem IfcAlteradoNaSessao falso
            assert pr.autosave.ifc_sujo is False
    final = "A2" if seguir == "ctrl_s" else "A1"
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base) as pr:
        assert pr.pendencia in ("sem_pendencia", "concluido"), f"reabertura: {pr.pendencia} {pr.avisos}"
        assert not any("descartado" in str(a) for a in pr.avisos), f"diário descartado: {pr.avisos}"
        with pr.sessao.ler() as arq:
            assert arq.by_guid(PA).Name == final, "edição perdida na reabertura"
    assert _nome(casa, PA) == final
    assert list(pasta_diario.glob("diario-descartado*")) == [], "o diário foi descartado: edição perdida"


@pytest.mark.parametrize("seguir", ["reabrir", "ctrl_s"])
@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
def test_06_json_preso_depois_do_resolvedor_concluir_nao_desfaz(tmp_path, monkeypatch, carimbo, seguir):
    # Sonda S6 da revisão: o caso real do Windows.
    _depois_do_resolvedor_concluir(tmp_path, monkeypatch, carimbo, "json_preso", seguir)


@pytest.mark.parametrize("seguir", ["reabrir", "ctrl_s"])
@pytest.mark.parametrize("gatilho", ["zerar_antes", "zerar_depois"])
@pytest.mark.parametrize("carimbo", [True, False], ids=["nosso", "de_fora"])
def test_07_zerar_falha_depois_do_resolvedor_trocar_nao_desfaz(tmp_path, monkeypatch, carimbo, gatilho, seguir):
    # Sonda S2 da revisão: aceitar_ifc_atual já rodou; desfazer daria IfcAlteradoNaSessao falso ou diário descartado.
    _depois_do_resolvedor_concluir(tmp_path, monkeypatch, carimbo, gatilho, seguir)
