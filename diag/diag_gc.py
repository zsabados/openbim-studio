# SPDX-License-Identifier: AGPL-3.0-or-later
"""Procura involucro velho do shiboken registrado no endereco de um item vivo da arvore de propriedades."""
import gc, os
import shiboken6 as S
_t = ["?"]
def _diz(x):
    with open("colisao.txt", "a", encoding="utf-8") as f:
        f.write(x + "\n")
def _procura(pp, onde):
    from PySide6.QtGui import QStandardItem
    m, itens = pp._modelo, []
    for r in range(m.rowCount()):
        g = m.item(r, 0)
        itens.append(g)
        itens += [g.child(i, c) for i in range(g.rowCount()) for c in range(3)]
    end = {S.getCppPointer(i)[0]: id(i) for i in itens if i is not None}
    for o in S.getAllValidWrappers():
        for a in S.getCppPointer(o):
            if a in end and id(o) != end[a]:
                _diz(f"COLISAO {onde} {type(o).__name__} {_t[0]}")
                if type(o) is not QStandardItem:
                    _diz(S.dump(o) + " REFS " + str([type(x).__name__ for x in gc.get_referrers(o)][:6]))
def pytest_runtest_logstart(nodeid, location):
    _t[0] = nodeid
def pytest_collection_finish(session):
    if not os.environ.get('VELHO'):
        return
    from openbim_app.propriedades_painel import PainelPropriedades as P
    orig = P._reconstruir_modelo
    def novo(self, *a):
        _procura(self, "antes")
        orig(self)
        _procura(self, "depois")
    P._reconstruir_modelo = novo
