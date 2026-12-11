# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C1: formato do modelo de projeto, os 2 arquivos e a leitura (oraculo).

Contrato: os campos de `Modelo` tem o nome das chaves do JSON (itens internos: chave ou atributo).
Categorias de IfcMaterial: lista recomendada da buildingSMART no IFC 4.3, fechada e em minusculas:
https://raw.githubusercontent.com/buildingSMART/IFC4.3.x-development/master/docs/schemas/resource/IfcMaterialResource/Entities/IfcMaterial.md
A lista do IFC4 nao foi confirmada (a pagina deu 403).
"""
import copy
import json
import logging
from pathlib import Path

import pytest

from openbim_app import novo_projeto as np

CATEGORIAS = "concrete steel aluminium block brick stone wood glass gypsum plastic earth".split()
DOS_MODELOS = sorted("concrete block brick gypsum wood glass steel aluminium stone".split())
BASE = {
    "format": "obim-project-template", "version": 1, "name": {"en": "Test", "pt_BR": "Teste"},
    "region": None, "schema": "IFC4", "length_unit": "METRE", "display_unit": "cm",
    "site": "S", "building": "B",
    "storeys": [{"name": "A", "elevation": -3.0}, {"name": "B", "elevation": 0.0}],
    "materials": [{"name": "M", "category": "wood"}],
    "plan_views": {"name": "P {storey}", "scale": "1:100"},
}


def _c(item, chave):
    return item[chave] if isinstance(item, dict) else getattr(item, chave)


def _gravar(pasta, dados, nome="caso.json"):
    caminho = pasta / nome
    caminho.write_text(dados if isinstance(dados, str) else json.dumps(dados), encoding="utf-8")
    return caminho


def _mudado(chave, valor):
    """BASE com `chave` ("a.0.b") trocada por `valor`."""
    dados = copy.deepcopy(BASE)
    *caminho, fim = [int(p) if p.isdigit() else p for p in chave.split(".")]
    alvo = dados
    for parte in caminho:
        alvo = alvo[parte]
    alvo[fim] = valor
    return dados


def _pavimentos(*nomes):
    return [{"name": n, "elevation": float(i)} for i, n in enumerate(nomes)]


@pytest.mark.parametrize("arquivo, regiao, nomes", [
    ("brasil.json", "BR", {"pt_BR": ["Térreo", "Cobertura"]}),
    ("generico.json", None, {"pt_BR": ["Nível 0", "Nível 1"], "en": ["Level 0", "Level 1"]}),
])
def test_os_dois_arquivos(arquivo, regiao, nomes):
    m = np.ler_modelo(Path(np.__file__).parent / "modelos_projeto" / arquivo)
    assert (m.region, m.schema, m.length_unit, m.display_unit) == (regiao, "IFC4", "MILLIMETRE", "m")
    for idioma, esperado in nomes.items():
        assert [np.texto(_c(p, "name"), idioma) for p in m.storeys] == esperado
    assert [_c(p, "elevation") for p in m.storeys] == [0.0, 3.0]
    assert _c(m.plan_views, "scale") == "1:50"
    assert "{storey}" in np.texto(_c(m.plan_views, "name"), "pt_BR")
    assert sorted(_c(x, "category") for x in m.materials) == DOS_MODELOS
    assert all(np.texto(v, "pt_BR") for v in (m.name, m.site, m.building))
    with pytest.raises(AttributeError):
        m.region = "XX"  # dataclass congelada


def test_aceita_limites_e_todas_as_categorias(tmp_path):
    dados = _mudado("materials", [{"name": c, "category": c} for c in CATEGORIAS])
    dados["storeys"] = _pavimentos(*map(str, range(50)))
    m = np.ler_modelo(_gravar(tmp_path, dados))
    assert (len(m.storeys), len(m.materials)) == (50, len(CATEGORIAS))
    assert len(np.ler_modelo(_gravar(tmp_path, _mudado("storeys", _pavimentos("so")))).storeys) == 1


@pytest.mark.parametrize("chave, valor, campo", [
    ("extra", 1, "extra"), ("storeys.0.extra", 1, "extra"), ("materials.0.extra", 1, "extra"),
    ("plan_views.extra", 1, "extra"), ("format", "outro", "format"), ("version", 2, "version"),
    ("schema", "IFC2X3", "schema"), ("length_unit", "FOOT", "length_unit"),
    ("display_unit", "ft", "display_unit"), ("region", "BRA", "region"),
    ("storeys", [], "storeys"), ("storeys", _pavimentos(*map(str, range(51))), "storeys"),
    ("storeys.0.name", "", "name"), ("storeys", _pavimentos("A", "A"), "name"),
    ("storeys", _pavimentos({"en": "A", "pt_BR": "X"}, {"en": "B", "pt_BR": "X"}), "name"),
    ("storeys", _pavimentos("A", {"en": "A"}), "name"),
    ("storeys.0.elevation", float("nan"), "elevation"),
    ("storeys.1.elevation", float("inf"), "elevation"),
    ("storeys.0.elevation", "0", "elevation"),
    ("storeys.1.elevation", -3.0, "elevation"), ("storeys.1.elevation", -4.0, "elevation"),
    ("materials", [{"name": "M", "category": "wood"}] * 2, "name"),
    ("materials.0.category", "metal", "category"), ("materials.0.category", "Wood", "category"),
    ("plan_views.scale", "1/50", "scale"), ("plan_views.scale", "1:0", "scale"),
    ("plan_views.scale", "1:2.5", "scale"), ("plan_views.scale", "2:50", "scale"),
    ("plan_views.name", "Planta", "name"), ("site", {"pt_BR": "S"}, "site"),
])
def test_recusa(tmp_path, chave, valor, campo):
    with pytest.raises(np.ModeloInvalido) as erro:
        np.ler_modelo(_gravar(tmp_path, _mudado(chave, valor)))
    assert "caso.json" in str(erro.value) and campo in str(erro.value)


@pytest.mark.parametrize("conteudo", [
    "{quebrado", "[]", json.dumps({k: v for k, v in BASE.items() if k != "storeys"}),
])
def test_recusa_arquivo_sem_forma(tmp_path, conteudo):
    assert issubclass(np.ModeloInvalido, ValueError)
    with pytest.raises(np.ModeloInvalido, match="caso.json"):
        np.ler_modelo(_gravar(tmp_path, conteudo))


def test_texto():
    tres = {"en": "e", "pt": "p", "pt_BR": "b"}
    assert [np.texto(tres, i) for i in ("pt_BR", "pt_PT", "en", "fr_FR")] == ["b", "p", "e", "e"]
    assert np.texto({"en": "e", "pt_BR": "b"}, "pt_PT") == "e"
    assert np.texto("fixo", "pt_BR") == np.texto("fixo", "en") == "fixo"


def test_pasta_com_arquivo_ruim(tmp_path, caplog):
    _gravar(tmp_path, BASE, "bom.json")
    _gravar(tmp_path, "{quebrado", "ruim.json")
    _gravar(tmp_path, "nao e modelo", "leia.txt")
    with caplog.at_level(logging.WARNING):
        modelos = np.listar_modelos(tmp_path)
    assert [np.texto(m.name, "en") for m in modelos] == ["Test"]
    avisos = " ".join(r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)
    assert "ruim.json" in avisos and "leia.txt" not in avisos


def test_pasta_padrao_nao_depende_da_pasta_de_trabalho(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert sorted(m.region or "" for m in np.listar_modelos()) == ["", "BR"]


def test_nenhum_nome_de_modelo_no_codigo():
    codigo = Path(np.__file__).read_text(encoding="utf-8").casefold()
    assert not [n for n in ("Térreo", "Cobertura", "Concreto") if n.casefold() in codigo]
