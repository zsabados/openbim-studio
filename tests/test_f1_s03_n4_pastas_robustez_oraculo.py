# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo de robustez F1-S03-N4 (classe T3): fixa 6 invariantes de entrada, validacao e determinismo em
`app/openbim_app/pastas_projeto.py` (reaproveita fixtures/helpers de `test_f1_s03_n4_pastas_oraculo`).

Regras fixadas e mutantes derrubados:
1. `gravar_pastas(lado, X)` rejeita X fora de list/tuple de `Pasta` (str, bytes, dict, None, int) com `PastaInvalida`
   e `t.lado.ops == []` -> derruba M_R1 (iterar direto em str/dict vazio apaga tudo ou levanta TypeError).
2. `reordenar_pastas(lado, ids)` rejeita `ids` fora de list/tuple de str (str solta, bytes, dict, None, int, lista de
   listas, elemento nao-str) com `PastaInvalida` e nada escrito -> derruba M_R2 (`list(ids)`/`set(ids)` sem tipo).
3. `adicionar_itens`/`remover_itens` rejeitam `guids` fora de list/tuple (str/bytes/dict inclusive vazios, None, int)
   com `PastaInvalida` e nada escrito -> derruba M_R3 (iterar direto aceita ""/{} ou levanta TypeError).
4. Nome com caractere de controle em qualquer posicao (inclusive pontas: `"Favoritos\\n"`, `"\\tA\\r"`) e `PastaInvalida`;
   espacos comuns nas pontas continuam sendo removidos -> derruba M_R4 (`strip()` antes de checar controle).
5. `carregar_pastas` com nomes colidentes sem acento/maiuscula (`"Ação"` e `"Acao"`) levanta `NomeRepetido` citando os
   dois ids -> derruba M_R5 (carregar sem checar unicidade de nome).
6. `gravar_pastas(lado, [])` emite `apagar` em `t.lado.ops` na ordem estavel dos ids da colecao, independente de
   `PYTHONHASHSEED` -> derruba M_R6 (iterar sobre `set(lat.ids(COLECAO))`)."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from test_f1_s03_n4_pastas_oraculo import Pj, _limpa, base_ifc, novo, pp  # noqa: F401


def _recusar_sem_efeito(p, erro, fn):
    antes = p.lat.canonico()
    with p.s.escrever() as esc, p.h.transacao(esc) as t:
        with pytest.raises(erro):
            fn(t.lado)
        assert t.lado.ops == [], "mexeu no lateral antes de recusar"
    assert p.lat.canonico() == antes


def test_gravar_pastas_rejeita_nao_sequencia(novo):  # noqa: F811
    m, p = pp(), novo()
    p.tx(lambda lado, t: m.criar_pasta(lado, "Existente"))
    for invalido in ("", b"", {}, None, 42):
        _recusar_sem_efeito(p, m.PastaInvalida, lambda lado, x=invalido: m.gravar_pastas(lado, x))
    assert [x.nome for x in m.carregar_pastas(p.lat)] == ["Existente"]


def test_reordenar_pastas_rejeita_tipo_invalido(novo):  # noqa: F811
    m = pp()
    p = novo({"pastas": {
        "a": {"nome": "A", "ordem": 0, "ifc_guids": []},
        "b": {"nome": "B", "ordem": 1, "ifc_guids": []},
    }})
    for invalido in ("ba", b"ba", {"a": 0, "b": 1}, None, 42, [["a"], ["b"]], [1, "b"]):
        _recusar_sem_efeito(p, m.PastaInvalida, lambda lado, x=invalido: m.reordenar_pastas(lado, x))


def test_itens_rejeita_guids_nao_sequencia(novo):  # noqa: F811
    m, p = pp(), novo()
    _, a = p.tx(lambda lado, t: (lambda i: (m.adicionar_itens(lado, i, [p.g[0]]), i)[1])(m.criar_pasta(lado, "A")))
    for op in (m.adicionar_itens, m.remover_itens):
        for invalido in ("", b"", {}, {p.g[0]: 1}, None, 42):
            _recusar_sem_efeito(p, m.PastaInvalida, lambda lado, f=op, x=invalido: f(lado, a, x))


def test_nome_controle_nas_pontas_invalido(novo):  # noqa: F811
    from openbim_app.lateral import Lateral
    m, p = pp(), novo()
    _, a = p.tx(lambda lado, t: m.criar_pasta(lado, "Base"))
    for ruim in ("Favoritos\n", "\tA\r", "\x0bX", "Y\x85"):
        _recusar_sem_efeito(p, m.PastaInvalida, lambda lado, n=ruim: m.criar_pasta(lado, n))
        _recusar_sem_efeito(p, m.PastaInvalida, lambda lado, n=ruim: m.renomear_pasta(lado, a, n))
        with pytest.raises(m.PastaInvalida):
            m.carregar_pastas(Lateral({"pastas": {"p1": {"nome": ruim, "ordem": 0, "ifc_guids": []}}}))
    _, b = p.tx(lambda lado, t: m.criar_pasta(lado, "  Com Espaco  "))
    assert p.lat.obter("pastas", b)["nome"] == "Com Espaco"


def test_carregar_pastas_recusa_nome_repetido():
    from openbim_app.lateral import Lateral
    m = pp()
    lat = Lateral({"pastas": {
        "p1": {"nome": "Ação", "ordem": 0, "ifc_guids": []},
        "p2": {"nome": "Acao", "ordem": 1, "ifc_guids": []},
    }})
    with pytest.raises(m.NomeRepetido) as exc:
        m.carregar_pastas(lat)
    msg = str(exc.value)
    assert "p1" in msg and "p2" in msg, f"esperava ids p1 e p2 na mensagem: {msg!r}"


def test_gravar_pastas_apagar_ordem_estavel():
    m = pp()
    raiz_app = str(Path(m.__file__).resolve().parents[1])
    codigo = (
        "import json; "
        "from openbim_app.lateral import Lateral; "
        "from openbim_app.transacao import _Lado; "
        "import openbim_app.pastas_projeto as m; "
        "lat = Lateral({'pastas': {f'p{k}': {'nome': f'P{k}', 'ordem': k, 'ifc_guids': []} for k in range(8)}}); "
        "lado = _Lado(lat); "
        "m.gravar_pastas(lado, []); "
        "print(json.dumps(lado.ops))"
    )
    saidas = []
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": raiz_app + os.pathsep + os.environ.get("PYTHONPATH", "")}
        proc = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, check=True, env=env)
        saidas.append(json.loads(proc.stdout))
    assert saidas[0] == saidas[1], f"ordem de apagar variou com PYTHONHASHSEED: {saidas[0]} vs {saidas[1]}"
    assert [op[1] for op in saidas[0]] == [f"p{k}" for k in range(8)]


def test_nome_espaco_unicode_rejeitado_e_colisao(novo):  # noqa: F811
    from openbim_app.lateral import Lateral
    m, p = pp(), novo()
    _, fav = p.tx(lambda lado, t: m.criar_pasta(lado, "Favoritos"))
    _, outra = p.tx(lambda lado, t: m.criar_pasta(lado, "Outra"))
    for ruim in ("\u00a0", "\u3000", "\u2028"):
        _recusar_sem_efeito(p, m.PastaInvalida, lambda lado, n=ruim: m.criar_pasta(lado, n))
        _recusar_sem_efeito(p, m.PastaInvalida, lambda lado, n=ruim: m.renomear_pasta(lado, outra, n))
        with pytest.raises(m.PastaInvalida):
            m.carregar_pastas(Lateral({"pastas": {"p1": {"nome": ruim, "ordem": 0, "ifc_guids": []}}}))
    colidente = "\u00a0Favoritos\u00a0"
    _recusar_sem_efeito(p, m.NomeRepetido, lambda lado: m.criar_pasta(lado, colidente))
    _recusar_sem_efeito(p, m.NomeRepetido, lambda lado: m.renomear_pasta(lado, outra, colidente))
    with pytest.raises(m.NomeRepetido):
        m.carregar_pastas(Lateral({"pastas": {
            "p1": {"nome": "Favoritos", "ordem": 0, "ifc_guids": []},
            "p2": {"nome": colidente, "ordem": 1, "ifc_guids": []},
        }}))
    assert p.lat.obter("pastas", fav)["nome"] == "Favoritos"
