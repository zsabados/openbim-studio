# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-PRE-T01 parte B: contrato de caminhos configuraveis (`openbim_app.caminhos`).

Mutantes cobertos:
- M1 (inverte env/arquivo): `test_precedencia_completa_projetos`, `test_precedencia_completa_recuperacao`.
- M2 (ignora JSON invalido): `test_config_json_invalido_levanta_erro_caminho`, `test_config_json_valor_nao_texto_levanta_erro_caminho`.
- M3 (`garantir` sem `parents`): `test_garantir_cria_pasta_aninhada_e_e_idempotente`, `test_caminho_longo_garantir_cria`.
- M4 (padrao fixo em `/home/x`): `test_padroes_seguem_path_home_dinamico` e testes de padrao por sistema.
- M5 (mensagem sem caminho): testes de `ErroCaminho` em `garantir` e `config.json`.
"""
from __future__ import annotations

import json, os, sys, unicodedata
from pathlib import Path

import pytest

from openbim_app import diario

_TERMOS_PT_BR = (
    "nao", "falha", "erro", "pasta", "caminho", "arquivo", "configuracao", "config", "criar",
    "invalido", "invalida", "texto", "permissao", "existe", "leitura", "diretorio", "impossivel",
    "acesso", "chave", "valor", "objeto",
)


def _caminhos():
    from openbim_app import caminhos
    return caminhos


def _sem_acento(texto: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(ch) != "Mn")


def _checar_erro_pt_br(exc: BaseException, caminho_esperado: Path) -> None:
    assert isinstance(exc, OSError), f"ErroCaminho deve ser subclasse de OSError, veio {type(exc)}"
    msg, alvo = str(exc), str(caminho_esperado)
    assert alvo in msg, f"mensagem deve citar o caminho completo {alvo!r}: {msg!r}"
    resto = msg.replace(alvo, "").strip(" :()[]-\n\t")
    assert len(resto) >= 5, f"mensagem deve explicar o motivo alem do caminho: {msg!r}"
    norm = _sem_acento(resto)
    assert any(t in norm for t in _TERMOS_PT_BR), f"mensagem deve estar em pt-BR: {msg!r}"


def _gravar_config(caminhos_mod, conteudo: dict | str | bytes) -> Path:
    pasta = caminhos_mod.pasta_configuracao()
    pasta.mkdir(parents=True, exist_ok=True)
    arq = pasta / "config.json"
    if isinstance(conteudo, bytes):
        arq.write_bytes(conteudo)
    elif isinstance(conteudo, str):
        arq.write_text(conteudo, encoding="utf-8")
    else:
        arq.write_text(json.dumps(conteudo, ensure_ascii=False), encoding="utf-8")
    return arq


@pytest.fixture(autouse=True)
def _ambiente_isolado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Isola variaveis de ambiente e diretorio atual para nunca escrever fora de `tmp_path`."""
    home, appdata, localappdata = tmp_path / "home", tmp_path / "appdata", tmp_path / "localappdata"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(localappdata))
    for chave in list(os.environ):
        if chave.startswith(("OBIM_", "XDG_")):
            monkeypatch.delenv(chave, raising=False)
    for chave in ("OBIM_PASTA_PROJETOS", "OBIM_PASTA_RECUPERACAO", "OBIM_PASTA_CONFIG", "OBIM_PASTA_LOCAL"):
        monkeypatch.delenv(chave, raising=False)
    monkeypatch.chdir(tmp_path)
    return {"raiz": tmp_path, "home": home, "appdata": appdata, "localappdata": localappdata}


def test_erro_caminho_e_subclasse_de_oserror():
    mod = _caminhos()
    assert issubclass(mod.ErroCaminho, OSError)


def test_funcoes_devolvem_path_e_nao_criam_nada(tmp_path, monkeypatch):
    mod = _caminhos()
    for fn in (mod.pasta_projetos, mod.pasta_recuperacao, mod.pasta_configuracao):
        p = fn()
        assert isinstance(p, Path) and not p.exists(), f"{fn.__name__} nao deve criar {p}"

    monkeypatch.setenv("OBIM_PASTA_PROJETOS", str(tmp_path / "env_proj"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "env_rec"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "env_cfg"))
    for fn in (mod.pasta_projetos, mod.pasta_recuperacao, mod.pasta_configuracao):
        p = fn()
        assert isinstance(p, Path) and not p.exists(), f"{fn.__name__} com env nao deve criar {p}"


def test_padrao_projetos_e_recuperacao(_ambiente_isolado, tmp_path, monkeypatch):
    mod = _caminhos()
    assert mod.pasta_projetos() == _ambiente_isolado["home"] / "OpenBIM Studio"
    assert mod.pasta_recuperacao() == diario.pasta_base()

    xdg_data = tmp_path / "xdg_dados"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg_data))
    if sys.platform != "win32":
        assert mod.pasta_recuperacao() == xdg_data / "OpenBIMStudio"
    assert mod.pasta_recuperacao() == diario.pasta_base()

    local_forcada = tmp_path / "local_diario"
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(local_forcada))
    assert mod.pasta_recuperacao() == local_forcada == diario.pasta_base()


def test_padrao_configuracao_por_sistema(_ambiente_isolado, tmp_path, monkeypatch):
    mod = _caminhos()
    home, appdata = _ambiente_isolado["home"], _ambiente_isolado["appdata"]

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert mod.pasta_configuracao() == home / ".config" / "openbim-studio"

    monkeypatch.setenv("XDG_CONFIG_HOME", "")
    assert mod.pasta_configuracao() == home / ".config" / "openbim-studio"

    xdg_cfg = tmp_path / "xdg_cfg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_cfg))
    assert mod.pasta_configuracao() == xdg_cfg / "openbim-studio"

    monkeypatch.setattr(sys, "platform", "darwin")
    assert mod.pasta_configuracao() == home / "Library" / "Application Support" / "OpenBIM Studio"

    monkeypatch.setattr(sys, "platform", "win32")
    assert mod.pasta_configuracao() == appdata / "OpenBIM Studio"


def test_padroes_seguem_path_home_dinamico(tmp_path, monkeypatch):
    # Mata M4: padrao fixo em /home/x falha ao trocar HOME/USERPROFILE.
    mod = _caminhos()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)

    for nome in ("usuario_a", "usuario_b"):
        h = tmp_path / nome
        monkeypatch.setenv("HOME", str(h))
        monkeypatch.setenv("USERPROFILE", str(h))
        assert mod.pasta_projetos() == h / "OpenBIM Studio"
        assert mod.pasta_configuracao() == h / ".config" / "openbim-studio"
        assert mod.pasta_recuperacao() == h / ".local" / "share" / "OpenBIMStudio"

    monkeypatch.setattr(sys, "platform", "darwin")
    h_mac = tmp_path / "usuario_mac"
    monkeypatch.setenv("HOME", str(h_mac))
    monkeypatch.setenv("USERPROFILE", str(h_mac))
    assert mod.pasta_configuracao() == h_mac / "Library" / "Application Support" / "OpenBIM Studio"


def test_precedencia_completa_projetos(_ambiente_isolado, tmp_path, monkeypatch):
    # Mata M1: inverter precedencia env/arquivo faz falhar o passo final.
    mod = _caminhos()
    assert mod.pasta_projetos() == _ambiente_isolado["home"] / "OpenBIM Studio"

    do_arq = tmp_path / "proj_arquivo"
    _gravar_config(mod, {"pasta_projetos": str(do_arq)})
    assert mod.pasta_projetos() == do_arq and not do_arq.exists()

    da_env = tmp_path / "proj_env"
    monkeypatch.setenv("OBIM_PASTA_PROJETOS", str(da_env))
    assert mod.pasta_projetos() == da_env and not da_env.exists()


def test_precedencia_completa_recuperacao(tmp_path, monkeypatch):
    # Mata M1: inverter precedencia env/arquivo faz falhar o passo final.
    mod = _caminhos()
    assert mod.pasta_recuperacao() == diario.pasta_base()

    do_local = tmp_path / "rec_local"
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(do_local))
    assert mod.pasta_recuperacao() == do_local

    do_arq = tmp_path / "rec_arquivo"
    _gravar_config(mod, {"pasta_recuperacao": str(do_arq)})
    assert mod.pasta_recuperacao() == do_arq and not do_arq.exists()

    da_env = tmp_path / "rec_env"
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(da_env))
    assert mod.pasta_recuperacao() == da_env and not da_env.exists()


def test_pasta_configuracao_so_env_ou_padrao(tmp_path, monkeypatch):
    mod = _caminhos()
    padrao = mod.pasta_configuracao()
    _gravar_config(mod, {"pasta_configuracao": str(tmp_path / "ign1"), "pasta_config": str(tmp_path / "ign2")})
    assert mod.pasta_configuracao() == padrao

    cfg_env = tmp_path / "cfg_personalizada"
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(cfg_env))
    assert mod.pasta_configuracao() == cfg_env

    proj_custom = tmp_path / "proj_da_cfg_env"
    _gravar_config(mod, {"pasta_projetos": str(proj_custom)})
    assert mod.pasta_projetos() == proj_custom


def test_variavel_ambiente_vazia_conta_como_ausente(_ambiente_isolado, tmp_path, monkeypatch):
    mod = _caminhos()
    cfg_padrao = mod.pasta_configuracao()
    monkeypatch.setenv("OBIM_PASTA_CONFIG", "")
    assert mod.pasta_configuracao() == cfg_padrao

    proj_arq, rec_arq = tmp_path / "proj_de_config", tmp_path / "rec_de_config"
    _gravar_config(mod, {"pasta_projetos": str(proj_arq), "pasta_recuperacao": str(rec_arq)})

    monkeypatch.setenv("OBIM_PASTA_PROJETOS", "")
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", "")
    assert mod.pasta_projetos() == proj_arq and mod.pasta_recuperacao() == rec_arq

    (cfg_padrao / "config.json").unlink()
    assert mod.pasta_projetos() == _ambiente_isolado["home"] / "OpenBIM Studio"
    assert mod.pasta_recuperacao() == diario.pasta_base()


def test_caminho_relativo_e_til_na_variavel_de_ambiente(_ambiente_isolado, tmp_path, monkeypatch):
    mod = _caminhos()
    home = _ambiente_isolado["home"]

    monkeypatch.setenv("OBIM_PASTA_PROJETOS", "rel/projetos")
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", "rel/recuperacao")
    monkeypatch.setenv("OBIM_PASTA_CONFIG", "rel/config")
    assert mod.pasta_projetos() == (tmp_path / "rel" / "projetos").absolute()
    assert mod.pasta_recuperacao() == (tmp_path / "rel" / "recuperacao").absolute()
    assert mod.pasta_configuracao() == (tmp_path / "rel" / "config").absolute()
    assert mod.pasta_projetos().is_absolute()

    monkeypatch.setenv("OBIM_PASTA_PROJETOS", "~/meus_projetos")
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", "~/minha_recuperacao")
    monkeypatch.setenv("OBIM_PASTA_CONFIG", "~/minha_config")
    assert mod.pasta_projetos() == (home / "meus_projetos").absolute()
    assert mod.pasta_recuperacao() == (home / "minha_recuperacao").absolute()
    assert mod.pasta_configuracao() == (home / "minha_config").absolute()
    assert "~" not in str(mod.pasta_projetos())


def test_caminho_relativo_e_til_no_config_json(_ambiente_isolado, tmp_path):
    mod = _caminhos()
    home = _ambiente_isolado["home"]

    _gravar_config(mod, {"pasta_projetos": "sub/proj", "pasta_recuperacao": "sub/rec"})
    assert mod.pasta_projetos() == (tmp_path / "sub" / "proj").absolute()
    assert mod.pasta_recuperacao() == (tmp_path / "sub" / "rec").absolute()

    _gravar_config(mod, {"pasta_projetos": "~/cfg_proj", "pasta_recuperacao": "~/cfg_rec"})
    assert mod.pasta_projetos() == (home / "cfg_proj").absolute()
    assert mod.pasta_recuperacao() == (home / "cfg_rec").absolute()
    assert "~" not in str(mod.pasta_projetos())


def test_nomes_com_espacos_e_acentos(tmp_path, monkeypatch):
    mod = _caminhos()
    com_acento = tmp_path / "Projetos Ação ção" / "Área Técnica"
    rec_acento = tmp_path / "Recuperação Diária" / "Sessão Única"

    _gravar_config(mod, {"pasta_projetos": str(com_acento), "pasta_recuperacao": str(rec_acento)})
    assert mod.pasta_projetos() == com_acento and mod.pasta_recuperacao() == rec_acento
    criada = mod.garantir(mod.pasta_projetos())
    assert criada == com_acento and criada.is_dir()

    env_acento = tmp_path / "Configuração Geral" / "Projetos Ação ção"
    monkeypatch.setenv("OBIM_PASTA_PROJETOS", str(env_acento))
    assert mod.pasta_projetos() == env_acento and mod.garantir(mod.pasta_projetos()).is_dir()


def test_config_json_chave_desconhecida_e_objeto_vazio_ignorados(_ambiente_isolado, tmp_path):
    mod = _caminhos()
    _gravar_config(mod, {})
    assert mod.pasta_projetos() == _ambiente_isolado["home"] / "OpenBIM Studio"
    assert mod.pasta_recuperacao() == diario.pasta_base()

    alvo = tmp_path / "proj_valido"
    _gravar_config(mod, {"pasta_projetos": str(alvo), "chave_desconhecida": 123, "extra": ["a", "b"]})
    assert mod.pasta_projetos() == alvo and mod.pasta_recuperacao() == diario.pasta_base()


@pytest.mark.parametrize("conteudo", ["{json quebrado", "[1, 2, 3]", b"\xff\xfe\x00"])
def test_config_json_invalido_levanta_erro_caminho(conteudo):
    # Mata M2 (ignora JSON invalido em silencio) e M5 (mensagem sem caminho).
    mod = _caminhos()
    arq = _gravar_config(mod, conteudo)
    for fn in (mod.pasta_projetos, mod.pasta_recuperacao):
        with pytest.raises(mod.ErroCaminho) as info:
            fn()
        _checar_erro_pt_br(info.value, arq)


@pytest.mark.parametrize("valor_ruim", [123, ["a"], {"p": "x"}, True, None])
def test_config_json_valor_nao_texto_levanta_erro_caminho(valor_ruim):
    # Mata M2 (ignora valor invalido em silencio) e M5 (mensagem sem caminho).
    mod = _caminhos()
    arq = _gravar_config(mod, {"pasta_projetos": valor_ruim})
    with pytest.raises(mod.ErroCaminho) as info_p:
        mod.pasta_projetos()
    _checar_erro_pt_br(info_p.value, arq)

    arq = _gravar_config(mod, {"pasta_recuperacao": valor_ruim})
    with pytest.raises(mod.ErroCaminho) as info_r:
        mod.pasta_recuperacao()
    _checar_erro_pt_br(info_r.value, arq)


def test_garantir_cria_pasta_aninhada_e_e_idempotente(tmp_path):
    # Mata M3: garantir sem parents falha ao criar subpastas aninhadas.
    mod = _caminhos()
    alvo = tmp_path / "nivel1" / "nivel2" / "nivel3"
    assert not alvo.parent.exists()

    criada = mod.garantir(alvo)
    assert isinstance(criada, Path) and criada == alvo and criada.is_dir()

    sentinela = criada / "ok.txt"
    sentinela.write_text("preservado", encoding="utf-8")
    assert mod.garantir(alvo) == alvo and sentinela.read_text(encoding="utf-8") == "preservado"


def test_caminho_longo_garantir_cria(tmp_path):
    # Roda em todas as plataformas sem skip; tambem mata M3.
    mod = _caminhos()
    alvo = tmp_path.joinpath(*(f"segmento_{i:02d}_" + "a" * 30 for i in range(6)))
    assert len(str(alvo)) > 200
    criada = mod.garantir(alvo)
    assert isinstance(criada, Path) and criada.is_dir()


@pytest.mark.skipif(sys.platform != "win32", reason="prefixo de caminho longo \\\\?\\ especifico do Windows")
def test_caminho_longo_prefixo_windows(tmp_path):
    mod = _caminhos()
    alvo = tmp_path.joinpath(*(f"seg_{i:02d}_" + "w" * 40 for i in range(6))).resolve()
    assert len(str(alvo)) > 200
    criada = mod.garantir(Path("\\\\?\\" + str(alvo)))
    assert isinstance(criada, Path) and criada.is_dir()


def test_garantir_em_cima_de_arquivo_levanta_erro_caminho(tmp_path):
    # Mata M5: mensagem deve estar em pt-BR e conter o caminho completo e o motivo.
    mod = _caminhos()
    arq = tmp_path / "arquivo_existente"
    arq.write_text("conteudo", encoding="utf-8")

    with pytest.raises(mod.ErroCaminho) as info_direto:
        mod.garantir(arq)
    _checar_erro_pt_br(info_direto.value, arq)

    filha = arq / "subpasta"
    with pytest.raises(mod.ErroCaminho) as info_pai:
        mod.garantir(filha)
    _checar_erro_pt_br(info_pai.value, filha)


def test_garantir_em_pasta_somente_leitura_levanta_erro_caminho(tmp_path):
    # Mata M5: mensagem deve estar em pt-BR e conter o caminho completo e o motivo.
    if sys.platform == "win32":
        pytest.skip("no Windows o chmod nao impede criar pasta dentro de outra; a falha de criacao fica coberta pelos testes de arquivo no caminho")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("teste de pasta somente leitura nao se aplica rodando como root")
    mod = _caminhos()
    trancada = tmp_path / "somente_leitura"
    trancada.mkdir()
    trancada.chmod(0o555)
    alvo = trancada / "bloqueada"
    try:
        with pytest.raises(mod.ErroCaminho) as info:
            mod.garantir(alvo)
        _checar_erro_pt_br(info.value, alvo)
    finally:
        trancada.chmod(0o755)


def test_isolamento_todas_pastas_padrao_ficam_em_tmp_path(tmp_path):
    mod = _caminhos()
    for fn in (mod.pasta_projetos, mod.pasta_recuperacao, mod.pasta_configuracao):
        p = fn().resolve()
        assert tmp_path.resolve() in p.parents or p == tmp_path.resolve()
