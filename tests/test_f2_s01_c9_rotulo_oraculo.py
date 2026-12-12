# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C9 (sonnet; o implementador não edita): rótulo do passo em edicao.apagar e edicao.renomear, sem Qt.
Contrato: as duas passam `rotulo=` a historico.transacao, então Historico.rotulo_desfazer / rotulo_refazer trazem o texto (menu Editar, C6).
  apagar: "Apagar <lista>"; item = "<n> <nome da classe em NOMES_CLASSES_PT, minúsculas>", plural da tabela; n == 1 usa o singular
  (Paredes -> parede, Portas -> porta); vários tipos na ordem da tabela, separados por ", " e o último por " e ": "Apagar 1 parede e 2 portas".
  renomear: "Renomear <nome antigo>". Passo que não muda nada (nada apagável, nome igual) não cria passo nem rótulo.
Modelo e fixtures: os do C1."""
from test_f2_s01_c1_oraculo import _ed, abrir, apagar, casa, m  # noqa: F401  (fixtures)


def test_apagar_rotulo_plural_e_singular(m):
    apagar(m, "B", "C")
    assert m.h.rotulo_desfazer == "Apagar 2 paredes"
    m.desfazer()
    assert m.h.rotulo_desfazer is None
    apagar(m, "Porta1")
    assert m.h.rotulo_desfazer == "Apagar 1 porta"


def test_apagar_rotulo_varios_tipos(m):
    apagar(m, "A")  # parede com 2 portas: a cascata leva as portas dos vãos
    assert m.h.rotulo_desfazer == "Apagar 1 parede e 2 portas"


def test_renomear_rotulo_e_refazer(m):
    _ed().renomear(m.s, m.h, m.g["A"], "Parede nova")
    assert m.h.rotulo_desfazer == "Renomear A"
    m.desfazer()
    assert m.h.rotulo_refazer == "Renomear A" and m.h.rotulo_desfazer is None
    apagar(m, "B", "C")
    m.desfazer()
    assert m.h.rotulo_refazer == "Apagar 2 paredes"


def test_sem_efeito_sem_rotulo(m):
    assert apagar(m, "Sala").resumo is None  # IfcSpace não é apagável
    assert _ed().renomear(m.s, m.h, m.g["Terreo"], "Terreo") is None  # nome igual
    assert m.h.rotulo_desfazer is None and not m.h.pode_desfazer
