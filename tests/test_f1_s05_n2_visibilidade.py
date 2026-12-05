# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N2: oraculo do motor de visibilidade (escrito pelo lider). Modulo puro, sem Qt.

Decisoes do PO (05/12): ocultar e isolar (elemento ou categoria) sao temporarios; Redefinir volta tudo;
"Por que nao vejo isto?" mostra a regra que esconde o elemento.
"""
import pytest

from openbim_app.visibilidade import Visibilidade

# guid -> classe IFC
ELEM = {"a": "IfcWall", "b": "IfcWall", "c": "IfcDoor", "d": "IfcSlab"}


def _v(com_desenho=("a", "b", "c", "d")):
    return Visibilidade(ELEM, com_desenho=com_desenho)


def codigos(v, g):
    return [m.codigo for m in v.motivos(g)]


def test_comeca_tudo_visivel():
    v = _v()
    assert v.ocultos() == frozenset()
    assert codigos(v, "a") == ["nenhum"]
    assert not v.alterada()


def test_ocultar_elementos_e_mostrar():
    v = _v()
    v.ocultar_elementos(["a", "c"])
    assert v.ocultos() == {"a", "c"}
    assert codigos(v, "a") == ["elemento_oculto"]
    v.mostrar_elementos(["a"])
    assert v.ocultos() == {"c"}
    assert v.alterada()


def test_ocultar_categoria_pega_todos_da_classe():
    v = _v()
    v.ocultar_categoria("IfcWall")
    assert v.ocultos() == {"a", "b"}
    assert codigos(v, "b") == ["categoria_oculta"]
    v.mostrar_categoria("IfcWall")
    assert v.ocultos() == frozenset()


def test_isolar_esconde_o_resto():
    v = _v()
    v.isolar(["a"])
    assert v.ocultos() == {"b", "c", "d"}
    assert codigos(v, "c") == ["isolamento"]
    assert codigos(v, "a") == ["nenhum"]


def test_isolar_categoria():
    v = _v()
    v.isolar_categoria("IfcDoor")
    assert v.ocultos() == {"a", "b", "d"}


def test_motivos_acumulam_na_ordem_fixa():
    v = _v()
    v.ocultar_categoria("IfcWall")
    v.ocultar_elementos(["a"])
    v.isolar(["c"])
    assert codigos(v, "a") == ["categoria_oculta", "elemento_oculto", "isolamento"]


def test_oculto_e_isolado_continua_oculto():
    v = _v()
    v.isolar(["a", "b"])
    v.ocultar_elementos(["a"])
    assert v.ocultos() == {"a", "c", "d"}


def test_redefinir_volta_tudo():
    v = _v()
    v.ocultar_categoria("IfcWall")
    v.isolar(["c"])
    v.definir_transparencia(["d"], 0.5)
    v.redefinir()
    assert v.ocultos() == frozenset() and v.transparentes() == {} and not v.alterada()


def test_sem_desenho_e_motivo_proprio():
    v = _v(com_desenho=("a", "b", "c"))
    assert codigos(v, "d") == ["sem_geometria"]
    assert "d" not in v.ocultos()  # nao e regra de visibilidade, nao entra no conjunto de ocultos


def test_guid_desconhecido_e_recusado():
    v = _v()
    with pytest.raises(KeyError):
        v.ocultar_elementos(["zzz"])
    with pytest.raises(KeyError):
        v.motivos("zzz")
    with pytest.raises(KeyError):
        v.ocultar_categoria("IfcBeam")
    assert v.ocultos() == frozenset()  # nada mudou


def test_transparencia_valida_e_remove():
    v = _v()
    v.definir_transparencia(["a", "b"], 0.4)
    assert v.transparentes() == {"a": 0.4, "b": 0.4}
    v.definir_transparencia(["a"], 1.0)  # 1.0 = opaco = remove
    assert v.transparentes() == {"b": 0.4}
    for ruim in (0.0, -0.1, 1.5, float("nan")):
        with pytest.raises(ValueError):
            v.definir_transparencia(["a"], ruim)
    assert v.transparentes() == {"b": 0.4}


def test_versao_sobe_so_quando_muda():
    v = _v()
    x = v.versao
    v.ocultar_elementos(["a"])
    assert v.versao == x + 1
    v.ocultar_elementos(["a"])  # nada novo
    assert v.versao == x + 1
    v.redefinir()
    assert v.versao == x + 2
    v.redefinir()  # ja limpo
    assert v.versao == x + 2


def test_textos_dos_motivos_em_portugues_e_nao_vazios():
    v = _v()
    v.ocultar_categoria("IfcWall")
    m = v.motivos("a")[0]
    assert m.texto and "IfcWall" in m.texto or "Paredes" in m.texto
