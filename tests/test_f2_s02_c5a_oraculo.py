# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S02-C5a (Opus; só o Opus edita): backend do projeto sem nome. Regras: spec F2-S02 §4.1 a §4.5.
API fixada:
  caminhos.pasta_sem_nome() = pasta_recuperacao() / "sem_nome"; não cria a pasta.
  novo_projeto.destino_ocupado(destino) -> bool (regra do criar_par: .ifc, .obim, .tmp, .bak, .bak.tmp; link conta).
  novo_projeto.e_sem_nome(caminho) -> bool (caminho resolvido dentro de pasta_sem_nome()).
  novo_projeto.criar_sem_nome(modelo, idioma, nome) -> Path = pasta_sem_nome()/<uuid4>/<nome>.ifc (via criar_par).
  novo_projeto.descartar_sem_nome(caminho_ifc): só aceita <pasta_sem_nome() resolvida>/<pasta>/<arquivo>.ifc,
      com a pasta real (não link); fora disso (comum, "..", link, na raiz, mais fundo) ValueError e nada mexe.
      O .ifc tem que ser arquivo comum: inexistente, pasta ou link (not is_file() or is_symlink()) dá ValueError
      antes de qualquer trava, nada mexe (rodada 2: nome errado na pasta de projeto aberto; link para obra real).
      Trava presa: trava.ProjetoJaAberto e nada mexe. Renomeia para <pasta>.descartado e apaga com shutil.rmtree
      (o teste troca shutil.rmtree); rmtree falhando não sobe erro. Nunca segue link para fora.
  novo_projeto.sem_nome_pendentes() -> list[Path]: spec §4.5; não cria pasta; não segue link ao limpar;
      .ifc que é link é ignorado (não lista, não trava, não limpa).
  Autosave.salvar_como(destino, primeiro_salvar=True): destino ocupado, dentro de pasta_sem_nome() ou chegando
      nela por link: novo_projeto.ProjetoJaExiste antes de travar (nada muda no disco). Nome do IfcProject =
      destino.stem fora do Ctrl+Z e do diário; sempre em modo par; falha na gravação volta o nome (mesmo se era None)
      e o destino fica vazio.
Os testes só escrevem em tmp_path: OBIM_PASTA_LOCAL e OBIM_PASTA_CONFIG isolados (config.json do usuário não vale)."""
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.root
import pytest

from openbim_app import caminhos, edicao as E, gravacao_par as GP, novo_projeto as np, obim_zip
from openbim_app import diario as D
from openbim_app.trava import ProjetoJaAberto, TravaProjeto
from test_f1_s08_c3_oraculo_a import RAIZ, _abrir_fechando, _tx_nota
from test_f2_s01_c3a_oraculo import _sha
from test_f2_s01_c3b_oraculo import _side_pset, _trocar


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    for var in ("OBIM_PASTA_RECUPERACAO", "OBIM_PASTA_PROJETOS"):
        monkeypatch.delenv(var, raising=False)


def _novo():
    return Path(np.criar_sem_nome(np.ler_modelo(np.PASTA_MODELOS / "brasil.json"), "pt_BR", "Sem nome"))


def _obra(tmp_path):
    (tmp_path / "obra").mkdir()
    return Path(np.criar_par(np.ler_modelo(np.PASTA_MODELOS / "brasil.json"), tmp_path / "obra" / "Casa.ifc", "pt_BR"))


def _disco(p, tipo="IfcProject", campo="Name"):
    f = ifcopenshell.open(str(p))  # guardar o arquivo: entidade solta perde os dados
    return [getattr(e, campo) for e in f.by_type(tipo)]


def _mem(pr, tipo="IfcProject", campo="Name"):
    with pr.sessao.ler() as f:
        return [getattr(e, campo) for e in f.by_type(tipo)]


def _gid(p):
    return _disco(p, campo="GlobalId")[0]


def _pasta(p, gid):
    return D.pasta_projeto(D.chave_local(p, gid), pasta_base=caminhos.pasta_recuperacao())


def _link(caminho, alvo):
    try:
        os.symlink(alvo, caminho, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        return False


def _foto(raiz):  # tudo abaixo de raiz: bytes, link (alvo) ou pasta; não entra em link
    out = {}
    for d, pastas, arqs in os.walk(raiz):
        for n in pastas + arqs:
            p = Path(d) / n
            if p.is_symlink() or n == "trava.lock":  # trava presa no Windows não se lê
                out[str(p.relative_to(raiz))] = os.readlink(p) if p.is_symlink() else "T"
            else:
                out[str(p.relative_to(raiz))] = p.read_bytes() if p.is_file() else "D"
    return out


def _res(caminhos_):
    return sorted(Path(q).resolve() for q in caminhos_)


def _abrir(p, perguntas=None, **kw):
    return _abrir_fechando(p, perguntar=lambda m: (perguntas is not None and perguntas.append(m)) and False, **kw)


def _reabre_limpo(p):
    perguntas = []
    with _abrir(p, perguntas, divergencia=True) as pr:
        assert perguntas == [] and pr.avisos == [] and pr.divergencia.caso == "D1"
        return _mem(pr)[0]


def test_01_criar_sem_nome_e_marca(tmp_path):
    raiz = caminhos.pasta_sem_nome()
    assert raiz == caminhos.pasta_recuperacao() / "sem_nome"
    assert np.sem_nome_pendentes() == [] and not raiz.exists(), "consulta não cria a pasta"
    p = _novo()
    assert p.name == "Sem nome.ifc" and p.parent.parent.resolve() == raiz.resolve() and uuid.UUID(p.parent.name).version == 4
    assert sorted(os.listdir(p.parent)) == ["Sem nome.ifc", "Sem nome.obim"]
    assert _novo().parent != p.parent, "uuid novo a cada projeto"
    obra = _obra(tmp_path)
    assert np.e_sem_nome(p) and np.e_sem_nome(p.parent / ".." / p.parent.name / p.name)
    assert not np.e_sem_nome(obra)
    assert not np.e_sem_nome(p.parent / ".." / ".." / ".." / "obra" / "Casa.ifc"), "'..' sai da pasta"
    if _link(raiz / "lnk", obra.parent):
        assert not np.e_sem_nome(raiz / "lnk" / "Casa.ifc"), "link para fora"
    assert _reabre_limpo(p) == "Sem nome"


def test_02_primeiro_salvar_sem_edicao_e_limpeza(tmp_path):
    p, irmao = _novo(), _novo()
    gid, ifc0, side0 = _gid(p), p.read_bytes(), _side_pset(p)
    dest = tmp_path / "projetos" / "Casa.ifc"
    with _abrir(p) as pr:
        r = pr.autosave.salvar_como(dest, primeiro_salvar=True)
        _trocar(pr, r)  # a tela solta a trava antiga antes de descartar
        assert _mem(pr)[0] == "Casa" and _disco(dest)[0] == "Casa" and _gid(dest) == gid
        man = obim_zip.ler(dest.with_suffix(".obim")).manifesto
        assert man["ifc_sha256"] == _sha(dest), "manifesto com o sha do IFC novo"
        assert r[2] == man["SideId"] == _side_pset(dest) and r[2] != side0, "modo par, lado novo"
        assert Path(r[0].caminho) == _pasta(dest, gid) / "trava.lock"
        regs, _ = D.ler_diario(str(_pasta(dest, gid) / "diario" / "diario.obimlog"))
        assert [x["tipo"] for x in regs] == ["base"] and regs[0]["ifc_sha256"] == _sha(dest), "diário sem operação"
        assert pr.historico.pode_desfazer is False, "o nome não entra no Ctrl+Z"
        assert pr.autosave.ifc_sujo is False and pr.autosave.modificado is False and p.read_bytes() == ifc0
        np.descartar_sem_nome(p)
        assert not p.parent.exists() and not _pasta(p, gid).exists()
        assert _res(caminhos.pasta_sem_nome().iterdir()) == _res([irmao.parent]), "só ele some, nada .descartado"
        assert _pasta(irmao, _gid(irmao)).is_dir() and _pasta(dest, gid).is_dir()
        assert _res(np.sem_nome_pendentes()) == _res([irmao]), "salvo não é pendente"
    assert _reabre_limpo(dest) == "Casa"


@pytest.mark.parametrize("edicao", ["renomear", "apagar"])
def test_03_primeiro_salvar_com_edicao(tmp_path, edicao):
    p = _novo()
    dest = tmp_path / "a" / "b" / "Casa.ifc"  # pasta nova
    with _abrir(p) as pr:
        terreo, cobertura = _mem(pr, "IfcBuildingStorey", "GlobalId")
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            if edicao == "renomear":
                t.ifc.by_guid(terreo).Name = "Piso"
            else:
                ifcopenshell.api.root.remove_product(t.ifc, product=t.ifc.by_guid(cobertura))
        _tx_nota(pr, "n1", "pasta")  # passo só do lateral
        passos = len(pr.arquivo.history)
        _trocar(pr, pr.autosave.salvar_como(dest, primeiro_salvar=True))
        assert pr.autosave.ifc_sujo is False and pr.autosave.modificado is False
        assert len(pr.arquivo.history) == passos, "o nome não entra no Ctrl+Z"
    assert _disco(dest) == ["Casa"]
    assert _disco(dest, "IfcBuildingStorey") == (["Piso", "Cobertura"] if edicao == "renomear" else ["Térreo"])
    assert obim_zip.ler(dest.with_suffix(".obim")).lateral.obter("notas", "n1") == {"texto": "pasta"}
    assert _reabre_limpo(dest) == "Casa"


@pytest.mark.parametrize("caso", ["Casa.ifc", "Casa.obim", "Casa.ifc.bak", "Casa.ifc.tmp", "sem_nome", "via_link"])
def test_04_destino_ocupado_recusa_sem_mexer(tmp_path, caso):
    p = _novo()
    ifc0 = p.read_bytes()
    (tmp_path / "obra").mkdir()
    if caso == "sem_nome":
        dest = caminhos.pasta_sem_nome() / "outro" / "Casa.ifc"
    elif caso == "via_link":
        if not _link(tmp_path / "atalho", caminhos.pasta_sem_nome()):
            pytest.skip("sem link simbólico")
        dest = tmp_path / "atalho" / "Casa.ifc"
    else:
        (tmp_path / "obra" / caso).write_bytes(b"ocupado")
        dest = tmp_path / "obra" / "Casa.ifc"
        assert np.destino_ocupado(dest)
    with _abrir(p) as pr:
        foto = _foto(tmp_path)
        with pytest.raises(np.ProjetoJaExiste):
            pr.autosave.salvar_como(dest, primeiro_salvar=True)
        assert _foto(tmp_path) == foto, "nada muda no disco, nem trava nova"
        assert _mem(pr)[0] == "Sem nome" and p.read_bytes() == ifc0
        ok = tmp_path / "ok" / "Casa.ifc"
        _trocar(pr, pr.autosave.salvar_como(ok, primeiro_salvar=True))
    assert _disco(ok)[0] == "Casa"


def _boom(*_a, **_k):
    raise OSError("falha injetada")


@pytest.mark.parametrize("ponto", ["ifc", "obim"])
def test_05_falha_na_gravacao_volta_tudo(tmp_path, monkeypatch, ponto):
    p = _novo()
    gid, ifc0, obim0 = _gid(p), p.read_bytes(), p.with_suffix(".obim").read_bytes()
    dest = tmp_path / "obra" / "Casa.ifc"
    with _abrir(p) as pr:
        with monkeypatch.context() as m:  # nunca monkeypatch.undo(): desfaria o isolamento das pastas
            m.setattr(*((ifcopenshell.file, "write") if ponto == "ifc" else (GP, "_escrever_obim")), _boom)
            with pytest.raises(Exception):
                pr.autosave.salvar_como(dest, primeiro_salvar=True)
        assert not dest.parent.exists() or list(dest.parent.iterdir()) == [], "nada sobra no destino"
        assert _mem(pr)[0] == "Sem nome" and pr.autosave.ifc_sujo is False
        assert p.read_bytes() == ifc0 and p.with_suffix(".obim").read_bytes() == obim0
        TravaProjeto.adquirir(_pasta(dest, gid)).soltar()  # trava do destino solta
        _trocar(pr, pr.autosave.salvar_como(dest, primeiro_salvar=True))
    assert _disco(dest)[0] == "Casa" and _reabre_limpo(dest) == "Casa"


@pytest.mark.parametrize("caso", ["comum", "ponto_ponto", "link_uuid", "na_raiz", "mais_fundo", "trava"])
def test_06_descartar_recusa_e_nao_apaga_nada(tmp_path, caso):
    alvo, obra = _novo(), _obra(tmp_path)
    gid, raiz = _gid(alvo), caminhos.pasta_sem_nome()
    trava = None
    if caso == "comum":
        caminho = obra
    elif caso == "ponto_ponto":
        caminho = alvo.parent / ".." / ".." / ".." / "obra" / "Casa.ifc"
    elif caso == "link_uuid":
        caminho = raiz / str(uuid.uuid4()) / "Casa.ifc"
        if not _link(caminho.parent, obra.parent):
            pytest.skip("sem link simbólico")
    elif caso == "na_raiz":
        caminho = raiz / alvo.name
        shutil.copy(alvo, caminho)
    elif caso == "mais_fundo":
        (caminho := alvo.parent / "sub" / alvo.name).parent.mkdir()
        shutil.copy(alvo, caminho)
    else:
        caminho, trava = alvo, TravaProjeto.adquirir(_pasta(alvo, gid))
    foto = _foto(tmp_path)
    with pytest.raises(ProjetoJaAberto if trava else ValueError):
        np.descartar_sem_nome(caminho)
    assert _foto(tmp_path) == foto, "nada apagado nem renomeado"
    if trava:
        trava.soltar()
    if caso != "mais_fundo":  # controle: o mesmo descarte apaga o sem nome de verdade, e só ele
        np.descartar_sem_nome(alvo)
        depois = _foto(tmp_path)
        sumiram = {Path(k) for k in set(foto) - set(depois)}
        dele = (alvo.parent.relative_to(tmp_path), _pasta(alvo, gid).relative_to(tmp_path))
        assert set(depois) <= set(foto) and all(depois[k] == foto[k] for k in depois)
        assert sumiram and all(any(s == d or d in s.parents for d in dele) for s in sumiram)


def test_07_descartar_nao_segue_link_e_rmtree_falhando(tmp_path, monkeypatch):
    (fora := tmp_path / "fora").mkdir()
    (fora / "sentinela.txt").write_bytes(b"do usuario")
    alvo = _novo()
    _link(alvo.parent / "atalho", fora)
    np.descartar_sem_nome(alvo)
    assert not alvo.parent.exists() and (fora / "sentinela.txt").read_bytes() == b"do usuario"
    alvo = _novo()
    with monkeypatch.context() as m:
        m.setattr(shutil, "rmtree", _boom)
        np.descartar_sem_nome(alvo)  # não sobe erro
    resto = alvo.parent.with_name(alvo.parent.name + ".descartado")
    assert not alvo.parent.exists() and resto.is_dir()
    assert np.sem_nome_pendentes() == [] and not any(caminhos.pasta_sem_nome().iterdir()), "busca apaga o .descartado"


_FILHO = """
import os, sys
sys.path[:0] = sys.argv[1:3]
from openbim_app import autosave as A, edicao as E
pr = A.abrir_projeto(sys.argv[3], perguntar=lambda _: False)
E.renomear(pr.sessao, pr.historico, pr.arquivo.by_type("IfcBuildingStorey")[0].GlobalId, "Caiu")
os._exit(0)
"""


def test_08_pendentes_apos_queda_recupera(tmp_path):
    p = _novo()
    r = subprocess.run([sys.executable, "-c", _FILHO, str(RAIZ / "app"), str(RAIZ / "geometria"), str(p)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert _res(np.sem_nome_pendentes()) == _res([p])
    with _abrir_fechando(p, perguntar=lambda _: True) as pr:
        assert pr.recuperado is True and _mem(pr, "IfcBuildingStorey")[0] == "Caiu", "a edição volta pelo diário"


def test_09_pendentes_pula_trava_e_limpa_descartado(tmp_path):
    a, b = _novo(), _novo()
    gid, raiz = _gid(a), caminhos.pasta_sem_nome()
    (fora := tmp_path / "fora").mkdir()
    (fora / "Sem nome.ifc").write_bytes(a.read_bytes())
    shutil.copytree(a.parent, lixo := raiz / "velho.descartado")
    _link(raiz / "ruim.descartado", fora)
    with _abrir(a):
        assert _res(np.sem_nome_pendentes()) == _res([b]), "aberto em outra janela"
        with pytest.raises(ProjetoJaAberto):
            TravaProjeto.adquirir(_pasta(a, gid))  # a busca soltou só a trava dela
    assert _res(np.sem_nome_pendentes()) == _res([a, b])
    assert not lixo.exists(), "*.descartado some"
    assert (fora / "Sem nome.ifc").read_bytes() == a.read_bytes(), "link não é seguido ao limpar"


@pytest.mark.parametrize("aberto", [True, False])
def test_10_descartar_ifc_inexistente_recusa(tmp_path, aberto):
    a, b = _novo(), _novo()
    errado = a.parent / "Outro.ifc"  # não existe; a pasta é de um sem nome de verdade
    if aberto:
        with _abrir(a):
            foto = _foto(tmp_path)
            with pytest.raises((ValueError, ProjetoJaAberto)):
                np.descartar_sem_nome(errado)
            assert _foto(tmp_path) == foto and a.exists(), "projeto aberto em outra janela não some"
    else:
        foto = _foto(tmp_path)
        with pytest.raises(ValueError):  # antes de qualquer trava
            np.descartar_sem_nome(errado)
        assert _foto(tmp_path) == foto, "nada mexe"
    assert _res(np.sem_nome_pendentes()) == _res([a, b])


def test_11_ifc_link_para_projeto_real(tmp_path):
    obra, b = _obra(tmp_path), _novo()
    (rec := _pasta(obra, _gid(obra))).mkdir(parents=True, exist_ok=True)
    (rec / "sentinela").write_bytes(b"diario da obra")
    (pasta := caminhos.pasta_sem_nome() / str(uuid.uuid4())).mkdir()
    try:
        os.symlink(obra, pasta / "Casa.ifc")
    except (OSError, NotImplementedError):
        pytest.skip("sem link simbólico")
    foto = _foto(tmp_path)
    with pytest.raises(ValueError):
        np.descartar_sem_nome(pasta / "Casa.ifc")
    assert _foto(tmp_path) == foto, "recuperação do projeto real intacta"
    foto_rec, foto_sn = _foto(rec), _foto(pasta)
    assert _res(np.sem_nome_pendentes()) == _res([b]), "link não é pendente"
    assert _foto(rec) == foto_rec and _foto(pasta) == foto_sn, "busca não trava nem limpa pelo link"
    assert (rec / "sentinela").read_bytes() == b"diario da obra" and obra.is_file()


def test_12_falha_volta_nome_none(tmp_path, monkeypatch):
    p = _novo()
    dest = tmp_path / "obra" / "Casa.ifc"
    with _abrir(p) as pr:
        with pr.sessao.escrever() as esc, pr.historico.fora_do_historico(esc):
            esc.arquivo.by_type("IfcProject")[0].Name = None
        with monkeypatch.context() as m:  # nunca monkeypatch.undo()
            m.setattr(ifcopenshell.file, "write", _boom)
            with pytest.raises(Exception):
                pr.autosave.salvar_como(dest, primeiro_salvar=True)
        assert _mem(pr) == [None], "o nome volta a None"
