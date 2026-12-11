# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-PORTAO-C1 (T3), parte com processo filho DE VERDADE (gancho OBIM_TESTE_PECA_LENTA, limite 1 s).

CONTRATO (nao mudar sem revisao Opus):
- Modelo com paredes sem item mapeado (familia None): so o bloco da lenta e adiado.
- Ordem: todo filho de conversao normal (`params["isolado"]` falso) nasce antes do primeiro isolado; toda peca de bloco que
  nao falhou sai (lote) antes de qualquer peca do bloco adiado, inclusive a caixa da lenta.
- Registro (logger "openbim.viewport", nivel WARNING): (a) ao matar um filho por limite, uma linha com a palavra "limite";
  (b) quando uma peca vira caixa por limite, uma linha com "caixa" e o id_step OU o GlobalId da peca. (a) vem antes de (b).
"""
import logging
import multiprocessing.context
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_s04_abertura import LENTA_S, _laranjas  # noqa: E402
from test_viewport_carregador import _caixa, _novo  # noqa: E402
from test_viewport_processo import _lentas, _regra_de_ouro, _tempo_carga, sem_filhos_sobrando  # noqa: E402,F401


def test_filho_real_resto_antes_da_lenta_e_registro(tmp_path, monkeypatch, caplog):
    f, corpo = _novo()
    prods = [_caixa(f, corpo, "IfcWall", (k * 4.0, 0.0, 0.0))[0] for k in range(12)]
    caminho = tmp_path / "portao.ifc"
    f.write(str(caminho))
    ids = [p.id() for p in prods]
    assert ids == sorted(ids)
    b1, resto = ids[:4], ids[4:]
    lenta, guid = prods[1].id(), prods[1].GlobalId
    _lentas(monkeypatch, (guid, LENTA_S))
    nasceram, original = [], multiprocessing.context.SpawnProcess.start

    def espiao(self):
        params = self._args[1] if len(self._args) > 1 and isinstance(self._args[1], dict) else {}
        if "isolado" in params:
            nasceram.append(bool(params["isolado"]))
        return original(self)

    with mock.patch.object(multiprocessing.context.SpawnProcess, "start", espiao), \
            caplog.at_level(logging.WARNING, logger="openbim.viewport"):
        lotes, r, _ = _tempo_carga(caminho, limite_peca_s=1.0, tamanho_bloco=4)
    assert r.estado == "concluido", f"estado {r.estado}: {r.erro}"
    _regra_de_ouro(r)
    ordem = [int(i) for lt in lotes for i in lt.objetos["id_step"]]
    assert len(ordem) == len(set(ordem)) == 12, "peca perdida ou entregue duas vezes"
    assert _laranjas(lotes) == {lenta} and [s[0] for s in r.simplificadas] == [lenta]
    assert max(ordem.index(i) for i in resto) < min(ordem.index(i) for i in b1), \
        f"o resto do modelo tinha de sair antes do bloco da lenta: {ordem}"
    assert True in nasceram and False not in nasceram[nasceram.index(True):], f"filho normal depois de isolado: {nasceram}"
    linhas = [rec.getMessage() for rec in caplog.records if rec.name == "openbim.viewport" and rec.levelno == logging.WARNING]
    morto = [k for k, x in enumerate(linhas) if "limite" in x.lower()]
    caixa = [k for k, x in enumerate(linhas) if "caixa" in x.lower() and (str(lenta) in x or guid in x)]
    assert morto, f"sem aviso de filho morto por limite no registro: {linhas}"
    assert caixa, f"sem aviso de peca que virou caixa (id {lenta} ou {guid}): {linhas}"
    assert morto[0] < caixa[0]
