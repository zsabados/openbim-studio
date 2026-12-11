# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C3: gravar o par do projeto novo (oraculo, Opus).

Contrato: `novo_projeto.criar_par(modelo, destino_ifc, idioma) -> Path` (o `.ifc` gravado), sem Qt.
Fixado aqui alem do cartao: `ProjetoJaExiste` e `FileExistsError`; recusar nao cria nem a pasta de
recuperacao; nome do `IfcProject` = nome do arquivo sem extensao (spec §3); SideId e uuid4; o lateral
tem `preferencias_projeto` com a unidade do modelo e atalhos vazios; a pasta de recuperacao e a do
`autosave` (base de `caminhos.pasta_recuperacao()`, chave `chave_local(ifc, GlobalId)`), sem
`gravacao.json` no fim; destino dentro da area de dados (pasta provisoria do C5) vale. Falha que
persiste depois do diario de gravacao: o `gravar_par` sozinho deixa o IFC novo e o `.obim.tmp`;
`criar_par` tem de limpar o que ele mesmo criou. Os testes so escrevem em `tmp_path`.
"""
import dataclasses
import os
import uuid
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element as UE
import pytest

from openbim_app import autosave as A, diario as D, gravacao_atomica as GA, novo_projeto as np, obim_zip
from openbim_app.estado_projeto import ler_estado_do_lateral

PASTA = Path(np.__file__).parent / "modelos_projeto"


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    for var in ("OBIM_PASTA_RECUPERACAO", "OBIM_PASTA_PROJETOS"):
        monkeypatch.delenv(var, raising=False)


def _modelo(arquivo="brasil.json", **troca):
    m = np.ler_modelo(PASTA / arquivo)
    return dataclasses.replace(m, **troca) if troca else m


def _base():
    return Path(os.environ["OBIM_PASTA_LOCAL"])


def _carimbo(ifc):
    proj = ifc.by_type("IfcProject")[0]
    return proj, UE.get_psets(proj).get("OBIM_Project", {})


def _abrir(destino):
    perguntas = []
    pr = A.abrir_projeto(destino, perguntar=lambda t: perguntas.append(t) or False, divergencia=True)
    try:
        return pr, perguntas, ler_estado_do_lateral(pr.lateral)
    finally:
        pr.autosave and pr.autosave.parar()
        pr.diario and pr.diario.fechar()
        pr.historico.encerrar()
        getattr(pr, "trava", None) and pr.trava.soltar()


def _pasta_recuperacao(destino, gid):
    return D.pasta_projeto(D.chave_local(destino, gid), pasta_base=_base())


@pytest.mark.parametrize("arquivo,idioma,unidade", [("brasil.json", "pt_BR", None),
                                                    ("generico.json", "en", "cm")],
                         ids=["brasil", "generico-en-cm"])
def test_cria_par_coerente_e_reabre_limpo(tmp_path, arquivo, idioma, unidade):
    m = _modelo(arquivo, **({"display_unit": unidade} if unidade else {}))
    (destino := tmp_path / "obra" / "Casa.ifc").parent.mkdir()
    assert Path(np.criar_par(m, destino, idioma)).resolve() == destino.resolve()
    obim = destino.with_suffix(".obim")
    assert destino.is_file() and obim.is_file()
    assert sorted(p.name for p in destino.parent.iterdir()) == ["Casa.ifc", "Casa.obim"]  # sem .tmp/.bak

    ifc = ifcopenshell.open(str(destino))
    proj, pset = _carimbo(ifc)
    assert proj.Name == "Casa"
    assert [s.Name for s in ifc.by_type("IfcBuildingStorey")] == [np.texto(s["name"], idioma) for s in m.storeys]
    man = obim_zip.ler(obim).manifesto
    assert man["ifc_sha256"] == A._sha256(destino) and man["ifc_size"] == destino.stat().st_size
    assert man["ifc_project_globalid"] == proj.GlobalId
    assert man["SideId"] == pset["SideId"] and uuid.UUID(pset["SideId"]).version == 4
    assert man["Revision"] == 1 and pset["Revision"] == 1
    assert "autosave" not in man and "provisorio" not in man

    rec = _pasta_recuperacao(destino, proj.GlobalId)
    assert rec.is_dir() and not (rec / "gravacao.json").exists() and not (rec / "gravacao.json.tmp").exists()

    pr, perguntas, estado = _abrir(destino)
    assert perguntas == [] and pr.recuperado is False and pr.pendencia == "sem_pendencia"
    assert pr.divergencia.caso == "D1" and pr.divergencia.aviso is None and pr.divergencia.vinculado
    assert pr.lateral_alheio is None and pr.abriu_sem_obim is False and pr.avisos == []
    assert getattr(pr, "ifc_de_fora", False) is False
    assert pr.lado_id == pset["SideId"]
    assert estado.preferencias["unidade_comprimento"] == m.display_unit
    assert estado.preferencias["atalhos"] == {}


@pytest.mark.parametrize("existe", ["ifc", "obim", "ambos"])
def test_recusa_projeto_existente_sem_tocar(tmp_path, existe):
    assert issubclass(np.ProjetoJaExiste, FileExistsError)
    destino = (pasta := tmp_path / "obra") / "Casa.ifc"
    pasta.mkdir()
    if existe in ("ifc", "ambos"):
        destino.write_bytes(b"ISO-10303-21; conteudo antigo do usuario")
    if existe in ("obim", "ambos"):
        destino.with_suffix(".obim").write_bytes(b"PK lateral antigo")
    def _tudo():  # nomes e bytes de tudo na pasta do usuario e na area de dados
        return {p: p.read_bytes() for d in (pasta, _base()) if d.exists() for p in d.rglob("*") if p.is_file()}
    antes = _tudo()
    with pytest.raises(np.ProjetoJaExiste):
        np.criar_par(_modelo(), destino, "pt_BR")
    assert _tudo() == antes
    assert not (_base() / "projetos").exists()  # nem a pasta de recuperacao nasce


def _falha_preparar_obim(mp):  # antes do diario de gravacao
    real = GA.preparar

    def falso(destino, *a, **k):
        if Path(destino).suffix == ".obim":
            raise OSError("disco cheio (simulado)")
        return real(destino, *a, **k)
    mp.setattr(GA, "preparar", falso)


def _falha_trocar_obim(mp, vezes=None):  # depois do diario: o IFC ja trocou, o .obim nao (vezes=None: sempre)
    real, conta = os.replace, [0]

    def falso(origem, alvo, *a, **k):
        if Path(alvo).name == "Casa.obim" and (vezes is None or conta[0] < vezes):
            conta[0] += 1
            raise OSError("troca recusada (simulado)")
        return real(origem, alvo, *a, **k)
    mp.setattr(os, "replace", falso)


def _recuperacao_vazia():  # nenhuma pasta de recuperacao sobra, nem vazia
    return not any((_base() / "projetos").glob("*"))


def _restos_de_gravacao():
    return [p for p in _base().rglob("*") if p.is_file() and p.name.startswith("gravacao.json")]


@pytest.mark.parametrize("falha", [_falha_preparar_obim, _falha_trocar_obim], ids=["preparar", "os.replace"])
def test_falha_na_gravacao_nao_deixa_nada(tmp_path, falha):
    # falha que persiste: o resolvedor do gravar_par nao consegue concluir; criar_par limpa o que criou
    destino = (pasta := tmp_path / "obra") / "Casa.ifc"
    pasta.mkdir()
    with pytest.MonkeyPatch.context() as mp:
        falha(mp)
        with pytest.raises(Exception, match="simulado"):  # o erro original sobe
            np.criar_par(_modelo(), destino, "pt_BR")
    assert list(pasta.iterdir()) == []
    assert _restos_de_gravacao() == [] and _recuperacao_vazia()
    np.criar_par(_modelo(), destino, "pt_BR")  # o nome continua livre
    assert destino.is_file() and destino.with_suffix(".obim").is_file()


def test_falha_passageira_conclui_ou_nao_deixa_nada(tmp_path):
    # uma so falha na troca: o resolvedor pode concluir (ADR-002 4.5); entao o par tem de estar inteiro
    destino = (pasta := tmp_path / "obra") / "Casa.ifc"
    pasta.mkdir()
    criar, subiu = np.criar_par, False  # sem criar_par aqui, o teste falha (nao conta como "subiu")
    with pytest.MonkeyPatch.context() as mp:
        _falha_trocar_obim(mp, vezes=1)
        try:
            criar(_modelo(), destino, "pt_BR")
        except Exception:
            subiu = True
    assert _restos_de_gravacao() == []
    if subiu:
        assert list(pasta.iterdir()) == []
    else:
        assert sorted(p.name for p in pasta.iterdir()) == ["Casa.ifc", "Casa.obim"]
        pr, perguntas, _ = _abrir(destino)
        assert perguntas == [] and pr.divergencia.caso == "D1" and pr.avisos == []


def test_dois_projetos_seguidos_tem_lado_e_pasta_proprios(tmp_path):
    pasta = tmp_path / "obra"
    pasta.mkdir()
    ids = []
    for nome in ("A.ifc", "B.ifc"):
        destino = np.criar_par(_modelo(), pasta / nome, "pt_BR")
        proj, pset = _carimbo(ifcopenshell.open(str(destino)))
        ids.append((proj.GlobalId, pset["SideId"], _pasta_recuperacao(destino, proj.GlobalId)))
    assert all(x != y for x, y in zip(*ids)) and ids[0][2].is_dir() and ids[1][2].is_dir()


@pytest.mark.parametrize("onde,nome", [("usuario", "Casa Ação"), ("usuario", "Edificação São João"),
                                       ("dados", "Projeto novo")], ids=["acento", "acento-2", "pasta-provisoria"])
def test_nome_com_acento_e_pasta_provisoria(tmp_path, onde, nome):
    # "dados": pasta provisoria do projeto sem nome (PO, C5), na area de dados do programa, nao no temporario
    pasta = tmp_path / "Pasta com espaço é" if onde == "usuario" else _base() / "sem_nome" / str(uuid.uuid4())
    pasta.mkdir(parents=True)
    destino = np.criar_par(_modelo(), pasta / f"{nome}.ifc", "pt_BR")
    assert Path(destino).name == f"{nome}.ifc" and Path(destino).with_suffix(".obim").is_file()
    assert ifcopenshell.open(str(destino)).by_type("IfcProject")[0].Name == nome
    pr, perguntas, _ = _abrir(destino)
    assert perguntas == [] and pr.divergencia.caso == "D1" and pr.avisos == []


# Revisao Opus (C3 1-3), so em novo_projeto.py: (1) recusa se existe X.ifc, X.obim ou .tmp/.bak/.bak.tmp deles; (2)
# reserva X.ifc e X.obim vazios (O_CREAT|O_EXCL, fechados) antes de `construir`; (3) reserva nao vazia antes de gravar
# = ProjetoJaExiste; (4) limpeza so apaga reserva vazia ou arquivo com nosso SideId; (5) no sucesso, .bak vazio some.
ALHEIO = b"arquivo de outro programa"


@pytest.mark.parametrize("sobra", ["ifc.tmp", "ifc.bak", "ifc.bak.tmp", "obim.tmp", "obim.bak", "obim.bak.tmp"])
def test_recusa_com_temporario_ou_copia_alheia(tmp_path, sobra):
    (pasta := tmp_path / "obra").mkdir()
    (pasta / f"Casa.{sobra}").write_bytes(ALHEIO)
    with pytest.raises(np.ProjetoJaExiste):
        np.criar_par(_modelo(), pasta / "Casa.ifc", "pt_BR")
    assert {p.name: p.read_bytes() for p in pasta.iterdir()} == {f"Casa.{sobra}": ALHEIO}
    assert not (_base() / "projetos").exists()


def _par_alheio(destino):  # outro programa grava por cima, sem criacao exclusiva
    for p in (destino, destino.with_suffix(".obim")):
        p.write_bytes(ALHEIO + p.suffix.encode())


def test_reserva_os_nomes_antes_de_construir(tmp_path, monkeypatch):
    destino, real, vistos = tmp_path / "Casa.ifc", np.construir, []

    def espiao(*a, **k):
        for p in (destino, destino.with_suffix(".obim")):
            with pytest.raises(FileExistsError):  # outro OpenBIM (criacao exclusiva) e recusado
                open(p, "xb")
            vistos.append(p.stat().st_size)
        return real(*a, **k)
    monkeypatch.setattr(np, "construir", espiao)
    np.criar_par(_modelo(), destino, "pt_BR")
    assert vistos == [0, 0] and sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["Casa.ifc", "Casa.obim"]


@pytest.mark.parametrize("quando", ["construir", "preparar"])
def test_corrida_nunca_apaga_nem_substitui_alheio(tmp_path, monkeypatch, quando):
    destino, real_c, real_p, erro, padrao = tmp_path / "Casa.ifc", np.construir, GA.preparar, np.ProjetoJaExiste, None
    if quando == "construir":  # aparece antes do gravar_par: recusa
        monkeypatch.setattr(np, "construir", lambda *a, **k: (_par_alheio(destino), real_c(*a, **k))[1])
    else:  # aparece durante a gravacao, que falha antes do diario
        def falso(alvo, *a, **k):
            if Path(alvo).suffix == ".obim":
                _par_alheio(destino)
                raise OSError("disco cheio (simulado)")
            return real_p(alvo, *a, **k)
        monkeypatch.setattr(GA, "preparar", falso)
        erro, padrao = OSError, "simulado"
    with pytest.raises(erro, match=padrao):
        np.criar_par(_modelo(), destino, "pt_BR")
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()} == {
        "Casa.ifc": ALHEIO + b".ifc", "Casa.obim": ALHEIO + b".obim"}
    assert _restos_de_gravacao() == [] and _recuperacao_vazia()
