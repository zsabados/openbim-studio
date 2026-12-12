# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S02-C5a2 (Opus; só o Opus edita): notas da revisão Opus 2 do C5a. Soma ao oráculo C5a.
API fixada (além da do C5a):
  novo_projeto.descartar_sem_nome(caminho_ifc): a pasta do projeto com mais de 1 entrada *.ifc (qualquer
      caixa: .ifc, .IFC; arquivo, pasta ou link) é recusada com ValueError ANTES de qualquer trava, e nada mexe
      (o descarte apaga a pasta inteira: um 2º .ifc posto à mão não pode levar junto um projeto aberto).
      Com 1 só .ifc travado: ProjetoJaAberto (C5a). Rename para .descartado falhando (PermissionError no
      Windows, antivírus): novo_projeto.DescarteFalhou(OSError), não ProjetoJaAberto, __cause__ = erro original,
      str() não vazia (a tela do C5c mostra); nada apagado nem meio-feito; a trava fica solta; repetir funciona.
  novo_projeto.sem_nome_pendentes(): só lista .ifc arquivo comum; pasta chamada x.ifc e link não entram."""
import os
import shutil
from pathlib import Path

import pytest

from openbim_app import caminhos, novo_projeto as np
from openbim_app.trava import ProjetoJaAberto, TravaProjeto
from test_f2_s02_c5a_oraculo import _abrir, _foto, _gid, _isolar, _novo, _obra, _pasta, _res  # noqa: F401


@pytest.mark.parametrize("caso", ["aberto_outro", "aberto_ele", "fechado", "maiuscula", "pasta_ifc"])
def test_13_descartar_pasta_com_mais_de_um_ifc_recusa(tmp_path, caso):
    a, b, obra = _novo(), _novo(), _obra(tmp_path)
    extra = a.parent / ("OUTRA.IFC" if caso == "maiuscula" else "Outra.ifc")
    if caso == "pasta_ifc":
        extra.mkdir()
    else:
        shutil.copy(obra, extra)  # IFC real de outro projeto, posto à mão
    alvo = extra if caso in ("aberto_outro", "maiuscula") else a
    if caso.startswith("aberto"):
        with _abrir(a):
            foto = _foto(tmp_path)
            with pytest.raises((ValueError, ProjetoJaAberto) if caso == "aberto_ele" else ValueError):
                np.descartar_sem_nome(alvo)
            assert _foto(tmp_path) == foto and a.is_file(), "projeto aberto em outra janela não some"
    else:
        foto = _foto(tmp_path)
        with pytest.raises(ValueError):
            np.descartar_sem_nome(alvo)
        assert _foto(tmp_path) == foto, "nada apagado nem renomeado"
    TravaProjeto.adquirir(_pasta(a, _gid(a))).soltar()  # nenhuma trava presa
    shutil.rmtree(extra) if extra.is_dir() else extra.unlink()
    np.descartar_sem_nome(a)  # controle: sem o extra, descarta
    assert not a.parent.exists() and b.is_file()


def test_14_pendentes_ignora_pasta_x_ifc_e_links(tmp_path):
    b, obra = _novo(), _obra(tmp_path)
    (pasta := caminhos.pasta_sem_nome() / "estranha").mkdir()
    (pasta / "x.ifc").mkdir()
    (pasta / "x.ifc" / "dentro.ifc").write_bytes(obra.read_bytes())
    (b.parent / "y.ifc").mkdir()  # ao lado de um sem nome de verdade
    try:
        os.symlink(obra, pasta / "link.ifc")
    except (OSError, NotImplementedError):
        pass
    foto = _foto(tmp_path)
    assert _res(np.sem_nome_pendentes()) == _res([b]), "pasta x.ifc e link não são pendentes"
    assert _foto(tmp_path) == foto, "a busca não apaga nem trava por eles"


def _negado(*_a, **_k):
    raise PermissionError(13, "Acesso negado (injetado)")


def test_15_rename_negado_no_windows_erro_tipado(tmp_path, monkeypatch):
    a, b = _novo(), _novo()
    gid = _gid(a)
    TravaProjeto.adquirir(_pasta(a, gid)).soltar()  # recuperação existe, como na tela
    foto = _foto(tmp_path)
    with monkeypatch.context() as m:  # nunca monkeypatch.undo(): desfaria o isolamento das pastas
        m.setattr(os, "rename", _negado)
        m.setattr(os, "replace", _negado)
        with pytest.raises(OSError) as ei:
            np.descartar_sem_nome(a)
    err = ei.value
    assert isinstance(err, getattr(np, "DescarteFalhou", ())), f"esperado np.DescarteFalhou, veio {type(err)!r}"
    assert not isinstance(err, ProjetoJaAberto) and isinstance(err.__cause__, PermissionError)
    assert str(err).strip(), "mensagem para a tela"
    assert _foto(tmp_path) == foto, "nada apagado nem meio-feito"
    assert not any(q.name.endswith(".descartado") for q in caminhos.pasta_sem_nome().iterdir())
    TravaProjeto.adquirir(_pasta(a, gid)).soltar()  # a trava ficou solta
    assert _res(np.sem_nome_pendentes()) == _res([a, b]), "continua pendente"
    np.descartar_sem_nome(a)  # repetir sem o erro funciona
    assert not a.parent.exists() and not _pasta(a, gid).exists() and b.is_file()
