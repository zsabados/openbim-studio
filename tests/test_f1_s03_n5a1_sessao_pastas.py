# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do motor de pastas na sessão em memória (`SessaoPastas`)."""
import pytest

from openbim_app.pastas_projeto import NomeRepetido, PastaInexistente, PastaInvalida
from openbim_app.pastas_sessao import SessaoPastas

GUID_A = "0" * 21 + "a"
GUID_B = "0" * 21 + "b"
GUID_C = "0" * 21 + "c"


def test_criar_listar_e_ouvintes():
    sessao = SessaoPastas()
    chamadas = []
    sessao.ouvintes.append(lambda: chamadas.append("n"))

    assert sessao.pastas() == []
    assert not sessao.pode_desfazer
    assert not sessao.pode_refazer

    id_a = sessao.criar("Estrutural")
    id_b = sessao.criar("Hidráulica")

    pastas = sessao.pastas()
    assert [(p.id, p.nome, p.ordem) for p in pastas] == [
        (id_a, "Estrutural", 0),
        (id_b, "Hidráulica", 1),
    ]
    assert len(chamadas) == 2


def test_nome_repetido_e_erros_nao_notificam():
    sessao = SessaoPastas()
    sessao.criar("Área Técnica")
    chamadas = []
    sessao.ouvintes.append(lambda: chamadas.append("n"))

    with pytest.raises(NomeRepetido):
        sessao.criar("area tecnica")
    with pytest.raises(PastaInvalida):
        sessao.criar("   ")
    with pytest.raises(PastaInexistente):
        sessao.renomear("nao_existe", "Outra")

    assert [p.nome for p in sessao.pastas()] == ["Área Técnica"]
    assert chamadas == []


def test_renomear_e_apagar_com_desfazer_refazer():
    sessao = SessaoPastas()
    chamadas = []
    sessao.ouvintes.append(lambda: chamadas.append("n"))

    id_p = sessao.criar("Paredes")
    sessao.renomear(id_p, "Alvenaria")
    assert [p.nome for p in sessao.pastas()] == ["Alvenaria"]

    sessao.desfazer()
    assert [p.nome for p in sessao.pastas()] == ["Paredes"]
    sessao.refazer()
    assert [p.nome for p in sessao.pastas()] == ["Alvenaria"]

    sessao.apagar(id_p)
    assert sessao.pastas() == []

    sessao.desfazer()
    assert [p.nome for p in sessao.pastas()] == ["Alvenaria"]
    sessao.refazer()
    assert sessao.pastas() == []

    sessao.desfazer()
    sessao.desfazer()
    sessao.desfazer()
    assert sessao.pastas() == []
    assert not sessao.pode_desfazer
    assert sessao.pode_refazer
    assert len(chamadas) == 10


def test_itens_sem_duplicar_remover_desfazer_refazer():
    sessao = SessaoPastas()
    id_p = sessao.criar("Vigas")

    sessao.adicionar_itens(id_p, [GUID_A, GUID_B, GUID_C])
    sessao.adicionar_itens(id_p, [GUID_B, GUID_A])
    assert sessao.pastas()[0].ifc_guids == (GUID_A, GUID_B, GUID_C)

    sessao.desfazer()
    assert sessao.pastas()[0].ifc_guids == (GUID_A, GUID_B, GUID_C)
    sessao.desfazer()
    assert sessao.pastas()[0].ifc_guids == ()
    sessao.refazer()
    assert sessao.pastas()[0].ifc_guids == (GUID_A, GUID_B, GUID_C)

    sessao.remover_itens(id_p, [GUID_B])
    assert sessao.pastas()[0].ifc_guids == (GUID_A, GUID_C)

    sessao.desfazer()
    assert sessao.pastas()[0].ifc_guids == (GUID_A, GUID_B, GUID_C)
    sessao.refazer()
    assert sessao.pastas()[0].ifc_guids == (GUID_A, GUID_C)


def test_reordenar_com_desfazer_refazer():
    sessao = SessaoPastas()
    id_1 = sessao.criar("Um")
    id_2 = sessao.criar("Dois")
    id_3 = sessao.criar("Tres")

    sessao.reordenar([id_3, id_1, id_2])
    assert [p.id for p in sessao.pastas()] == [id_3, id_1, id_2]

    sessao.desfazer()
    assert [p.id for p in sessao.pastas()] == [id_1, id_2, id_3]
    sessao.refazer()
    assert [p.id for p in sessao.pastas()] == [id_3, id_1, id_2]


def test_nova_acao_apos_desfazer_limpa_refazer_e_pilha_vazia():
    sessao = SessaoPastas()
    chamadas = []
    sessao.ouvintes.append(lambda: chamadas.append("n"))

    sessao.desfazer()
    sessao.refazer()
    assert chamadas == []

    sessao.criar("A")
    sessao.criar("B")
    assert sessao.pode_desfazer
    assert not sessao.pode_refazer

    sessao.desfazer()
    assert sessao.pode_desfazer
    assert sessao.pode_refazer

    sessao.criar("C")
    assert sessao.pode_desfazer
    assert not sessao.pode_refazer
    assert [p.nome for p in sessao.pastas()] == ["A", "C"]
    assert len(chamadas) == 4


def test_reiniciar_zera_pastas_e_historico_e_notifica():
    sessao = SessaoPastas()
    sessao.criar("Favoritos")
    sessao.criar("Revisar")
    sessao.desfazer()
    assert sessao.pode_desfazer
    assert sessao.pode_refazer

    chamadas = []
    sessao.ouvintes.append(lambda: chamadas.append("n"))

    sessao.reiniciar()

    assert sessao.pastas() == []
    assert not sessao.pode_desfazer
    assert not sessao.pode_refazer
    assert len(chamadas) == 1
