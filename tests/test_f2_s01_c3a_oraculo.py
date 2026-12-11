# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C3a (Opus; só o Opus edita): IFC sujo, autosave com IFC editado (P6 padrão b), Ctrl+S com guarda.
Regras: spec F2-S01 §4.2, §4.3 (sem tela), §4.4; cartão F2-S01-C3 critérios 1 a 4, 6, 8, 9.
API fixada (nomes que o implementador cria):
  transacao.Historico.marca_ifc  identidade do passo com operação do IFC no topo da pilha, ou None. Passo só do
      lateral (pilha do ifcopenshell recebe transação vazia) não conta: a marca fica a do passo do IFC abaixo dele.
  autosave.Autosave.ifc_sujo (property)  True se marca_ifc != marca da última gravação do IFC, ou se a abertura
      recuperou operações do IFC. Desliga só com gravar_normal() bem-sucedido.
  autosave.IfcSujo(RuntimeError)  gravar_normal_somente_obim e confirmar_confere_disco com IFC sujo: nada grava, diário intacto.
  autosave.Projeto.ifc_de_fora  True se o Casa.ifc aberto não tinha pset OBIM_Project; False depois de gravar_normal (no
      mesmo objeto, a tela do C4 depende disso) e ao reabrir. Pode ser campo atualizado ou property.
  Autosave.salvar_somente_obim() com IFC sujo: devolve False, não grava nem zera o diário; _loop fica calado (sem erro).
  Autosave.gravar_normal(): guarda IfcAlteradoNaSessao (a de gravar_normal_somente_obim) antes de gravar; depois de
      gravar atualiza ifc_meta (sha, tamanho), tamanho e mtime guardados do IFC e a revisão (Revision do pset novo).
Passo só do lateral usa a coleção "notas" (vale antes e depois do C2). Edição do IFC: Name dentro da transação, ou edicao.apagar."""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid
import pytest

from openbim_app import autosave as A
from openbim_app import diario as D
from openbim_app import obim_zip
from test_f1_s08_c3_oraculo_a import RAIZ, _abrir_fechando, _criar_ifc, _tx_nota

PA, PB = (ifcopenshell.guid.compress("%032x" % i) for i in (0xA, 0xB))


def _casa(tmp_path, carimbo=False):
    casa, meta = _criar_ifc(tmp_path / "obra", paredes=((PA, "A"), (PB, "B")),
                            pset=("6f1c3a00-0000-4000-8000-000000000001", 3) if carimbo else None)
    casa = casa.resolve()
    return casa, tmp_path / "rec", meta["ifc_project_globalid"]


def _pasta(casa, base, gid):
    return D.pasta_projeto(D.chave_local(casa, gid), pasta_base=base)


def _renomear(pr, guid, nome):  # edição do IFC num passo
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        t.ifc.by_guid(guid).Name = nome


def _mover(pr, desfazer):
    with pr.sessao.escrever() as esc:
        return (pr.historico.desfazer if desfazer else pr.historico.refazer)(esc)


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _existe(casa, guid):
    try:
        ifcopenshell.open(str(casa)).by_guid(guid)
        return True
    except RuntimeError:
        return False


_FILHO = """
import os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from openbim_app import autosave as A, edicao as E
casa, base, auto = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
pr = A.abrir_projeto(casa, perguntar=lambda _: False, pasta_base=base)
pr.autosave._intervalo_s = 0.05
with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
    t.lado.criar("notas", "n1", {"texto": "antes"})
pr.autosave.iniciar()
prazo = time.monotonic() + 5
while not auto.exists() and time.monotonic() < prazo:
    time.sleep(0.02)
if not auto.exists():
    os._exit(2)
time.sleep(0.2)
antes = (auto.read_bytes(), os.stat(auto).st_ino, os.stat(auto).st_mtime_ns)
E.apagar(pr.sessao, pr.historico, [sys.argv[5]])
time.sleep(0.5)
try:
    pr.autosave.parar()
except BaseException:
    os._exit(3)
os._exit(4 if (auto.read_bytes(), os.stat(auto).st_ino, os.stat(auto).st_mtime_ns) != antes else 87)
"""


def test_01_autosave_com_ifc_sujo_nao_zera_e_a_recuperacao_marca_sujo(tmp_path):
    # Critérios 1 e 3. Hoje o _loop zera o diário na base do Casa.ifc original e a parede volta (defeito 1).
    casa, base, gid = _casa(tmp_path)
    original = casa.read_bytes()
    auto = _pasta(casa, base, gid) / "autosave" / "Casa.obim"
    r = subprocess.run([sys.executable, "-c", _FILHO, str(RAIZ / "app"), str(casa), str(base), str(auto), PB],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 87, f"filho: 2 = _loop não rodou limpo; 3 = parar() levantou; 4 = gravou com IFC sujo\n{r.stderr}"
    assert casa.read_bytes() == original
    perg = []
    with _abrir_fechando(casa, perguntar=lambda m: (perg.append(m), True)[1], pasta_base=base) as pr:
        assert perg and pr.recuperado is True
        with pr.sessao.ler() as arq:
            assert not [e for e in arq.by_type("IfcWall") if e.GlobalId == PB], "a parede apagada voltou"
        assert pr.autosave.ifc_sujo is True, "recuperação com operação do IFC abre suja"
        assert pr.ifc_de_fora is True
        pr.autosave.gravar_normal()
        assert pr.autosave.ifc_sujo is False and pr.ifc_de_fora is False
        assert Path(str(casa) + ".bak").read_bytes() == original
        regs, _ = D.ler_diario(str(_pasta(casa, base, gid) / "diario" / "diario.obimlog"))
        assert len(regs) == 1 and regs[0]["ifc_sha256"] == _sha(casa), "diário zerado na base nova"
    assert not _existe(casa, PB) and _existe(casa, PA)
    perg.clear()
    with _abrir_fechando(casa, perguntar=lambda m: (perg.append(m), True)[1], pasta_base=base) as pr:
        assert perg == [] and pr.recuperado is False and pr.ifc_de_fora is False
        assert pr.autosave.ifc_sujo is False


def test_02_recuperacao_so_do_lateral_nao_suja(tmp_path):
    casa, base, _ = _casa(tmp_path, carimbo=True)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert pr.ifc_de_fora is False
        _tx_nota(pr, "n1", "so lateral")
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base) as pr:
        assert pr.recuperado is True and pr.lateral.obter("notas", "n1") == {"texto": "so lateral"}
        assert pr.autosave.ifc_sujo is False


def test_03_matriz_do_sujo(tmp_path):
    # Critério 2 e spec §4.2: a marca segue o passo do IFC no topo; passo novo sobre ponto desfeito nunca volta a limpo.
    casa, base, _ = _casa(tmp_path, carimbo=True)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        au, h = pr.autosave, pr.historico
        assert au.ifc_sujo is False and h.marca_ifc is None
        _renomear(pr, PA, "A1")
        assert au.ifc_sujo is True and h.marca_ifc is not None
        _mover(pr, True)
        assert au.ifc_sujo is False and h.marca_ifc is None
        _mover(pr, False)
        assert au.ifc_sujo is True
        au.gravar_normal()
        assert au.ifc_sujo is False and au.modificado is False
        m = h.marca_ifc
        _tx_nota(pr, "n1", "pasta")  # transação vazia na pilha do ifcopenshell
        assert au.modificado is True and au.ifc_sujo is False and h.marca_ifc == m
        _mover(pr, True)
        assert au.ifc_sujo is False and h.marca_ifc == m
        _mover(pr, True)  # desfaz o renomear gravado
        assert au.ifc_sujo is True and au.modificado is True
        _mover(pr, False)
        assert au.ifc_sujo is False, "refazer volta ao ponto gravado"
        _mover(pr, True)
        _renomear(pr, PB, "B1")  # passo novo sobre o ponto desfeito
        assert au.ifc_sujo is True
        _mover(pr, True)
        assert au.ifc_sujo is True, "o ponto gravado saiu da pilha: fica sujo"


def test_04_ifc_de_fora_so_lateral_ctrl_s_mantem_bytes(tmp_path):
    # Critério 2, último caso (decisão 2 da F1-S08).
    casa, base, _ = _casa(tmp_path)
    original = casa.read_bytes()
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert pr.ifc_de_fora is True
        _tx_nota(pr, "n1", "pasta")
        assert pr.autosave.ifc_sujo is False
        pr.autosave.gravar_normal_somente_obim()
        assert pr.autosave.modificado is False and pr.ifc_de_fora is True
    assert casa.read_bytes() == original


def test_05_gravar_normal_com_ifc_trocado_no_disco_nao_grava(tmp_path):
    # Critério 4.
    casa, base, gid = _casa(tmp_path, carimbo=True)
    diario = _pasta(casa, base, gid) / "diario" / "diario.obimlog"
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        alheio = casa.read_bytes() + b"/* outro programa */\n"
        casa.write_bytes(alheio)
        st = os.stat(casa)
        os.utime(casa, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        dia, rev = diario.read_bytes(), A._revisao_pset(pr.arquivo)
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal()
        assert A._revisao_pset(pr.arquivo) == rev, "guarda antes do carimbo na memória"
        assert casa.read_bytes() == alheio and not Path(str(casa) + ".bak").exists()
        assert not casa.with_suffix(".obim").exists() and diario.read_bytes() == dia
        assert pr.autosave.ifc_sujo is True


def test_06_somente_obim_e_confere_disco_recusam_ifc_sujo(tmp_path):
    # Critério 6 e P6 (b): nada zera o diário enquanto o IFC está sujo.
    casa, base, gid = _casa(tmp_path, carimbo=True)
    original = casa.read_bytes()
    diario = _pasta(casa, base, gid) / "diario" / "diario.obimlog"
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        assert issubclass(A.IfcSujo, RuntimeError)
        _renomear(pr, PA, "A1")
        dia = diario.read_bytes()
        with pytest.raises(A.IfcSujo):
            pr.autosave.gravar_normal_somente_obim()
        with pytest.raises(A.IfcSujo):
            pr.autosave.confirmar_confere_disco()
        assert pr.autosave.salvar_somente_obim() is False
        assert diario.read_bytes() == dia and pr.autosave.ifc_sujo is True
        assert not casa.with_suffix(".obim").exists() and casa.read_bytes() == original
        assert not (_pasta(casa, base, gid) / "autosave" / "Casa.obim").exists()


def test_07_ctrl_s_do_obim_depois_de_gravar_o_ifc(tmp_path):
    # Critérios 8 e 9: o cache do IFC (sha, tamanho, mtime, revisão) segue o arquivo recém-gravado.
    casa, base, _ = _casa(tmp_path, carimbo=True)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        from openbim_app import edicao as E
        E.apagar(pr.sessao, pr.historico, [PB])
        pr.autosave.gravar_normal()
        _tx_nota(pr, "n1", "ocultar")
        pr.autosave.gravar_normal_somente_obim()  # sem IfcAlteradoNaSessao no nosso próprio arquivo
        assert pr.autosave.modificado is False
    man = obim_zip.ler(casa.with_suffix(".obim")).manifesto
    assert man["ifc_sha256"] == _sha(casa)
    assert man["Revision"] == A._revisao_pset(ifcopenshell.open(str(casa))) > 3
    perg = []
    with _abrir_fechando(casa, perguntar=lambda m: (perg.append(m), True)[1], pasta_base=base, divergencia=True) as pr:
        assert perg == [] and pr.avisos == [] and pr.divergencia.caso == "D1"
        assert pr.lateral.obter("notas", "n1") == {"texto": "ocultar"}
        with pr.sessao.ler() as arq:
            assert not [e for e in arq.by_type("IfcWall") if e.GlobalId == PB]


def test_08_recuperacao_d2_usar_obim_so_lateral_fica_limpa(tmp_path):
    # Revisão Opus item 1: IFC trocado na queda, "usar_obim", só lateral reaplicado: memória = disco, Ctrl+S do .obim grava.
    casa, base, gid = _casa(tmp_path)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _tx_nota(pr, "n1", "antes")
        assert pr.autosave.salvar_somente_obim() is True
        _tx_nota(pr, "n2", "depois")
    _criar_ifc(casa.parent, globalid=gid, paredes=((PA, "A_v2"),))  # outro programa trocou o IFC
    esc = []
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base,
                         escolher_divergencia=lambda r: (esc.append(r.caso), "usar_obim")[1]) as pr:
        assert esc == ["D2"] and pr.recuperado is True and pr.lateral.obter("notas", "n2") == {"texto": "depois"}
        assert pr.autosave.ifc_sujo is False, "só o lateral foi reaplicado: IFC limpo"
        pr.autosave.gravar_normal_somente_obim()
        assert pr.autosave.modificado is False
    assert obim_zip.ler(casa.with_suffix(".obim")).lateral.obter("notas", "n2") == {"texto": "depois"}


def test_09_poda_do_passo_gravado_fica_sujo(tmp_path):
    # Revisão Opus item 2 (spec §4.2): a poda tira A da pilha; desfazer B não volta ao disco.
    casa, base, _ = _casa(tmp_path, carimbo=True)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        _renomear(pr, PB, "B1")
        pr.historico.limite_bytes = 1
        assert pr.historico.descartados == 1
        _mover(pr, True)
        assert pr.autosave.ifc_sujo is True, "A1 só na memória"


def test_10_recuperar_de_autosave_legado_com_ifc_fica_sujo(tmp_path):
    # Revisão Opus item 3 (spec §4.2): partiu de autosave com IFC (modo par), sem registro novo do IFC no diário.
    casa, base, gid = _casa(tmp_path, carimbo=True)
    with _abrir_fechando(casa, perguntar=lambda _: False, pasta_base=base) as pr:
        _renomear(pr, PA, "A1")
        assert pr.autosave.salvar() is True
    assert (_pasta(casa, base, gid) / "autosave" / "Casa.ifc").exists()
    with _abrir_fechando(casa, perguntar=lambda _: True, pasta_base=base) as pr:
        assert pr.recuperado is True
        with pr.sessao.ler() as arq:
            assert arq.by_guid(PA).Name == "A1"
        assert pr.autosave.ifc_sujo is True
