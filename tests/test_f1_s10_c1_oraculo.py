# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C1: carregador (fase, produtos), adaptador (etapa, produtos, cancelar_carga) e PainelViewport3D."""
from __future__ import annotations

import multiprocessing
import sys
import time
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal
from PySide6.QtWidgets import QApplication

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

from gerar_modelo_grande import TRIANGULOS_POR_PAREDE, gerar  # noqa: E402
from openbim_app.viewport.painel_3d import PainelViewport3D  # noqa: E402
from openbim_app.viewport.viewport_qrhi import adaptador as adaptador_mod  # noqa: E402
from openbim_app.viewport.viewport_qrhi.adaptador import AdaptadorCarga  # noqa: E402
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga  # noqa: E402


class _ViewportFalso(QObject):
    contexto_perdido = Signal()

    def __init__(self, ao_lote=None):
        super().__init__()
        self.lotes = []
        self.caixas = {}
        self.enquadros = 0
        self.limpezas = 0
        self._ao_lote = ao_lote

    def limpar(self):
        self.lotes = []
        self.caixas = {}
        self.limpezas += 1

    def adicionar_lote(self, lote):
        self.lotes.append(lote)
        for o in lote.objetos:
            g = bytes(o["guid"]).rstrip(b"\0").decode("ascii")
            self.caixas[g] = (o["caixa_min"], o["caixa_max"])
        if self._ao_lote is not None:
            self._ao_lote(lote)

    def enquadrar(self):
        self.enquadros += 1

    def triangulos(self):
        return sum(len(x.indices) // 3 for x in self.lotes)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def m600(tmp_path_factory):
    c = tmp_path_factory.mktemp("s10_c1_m600") / "m600.ifc"
    gerar(c, paredes=600, por_andar=200)
    return c


@pytest.fixture(scope="module")
def m3000(tmp_path_factory):
    c = tmp_path_factory.mktemp("s10_c1_m3000") / "m3000.ifc"
    gerar(c, paredes=3000, por_andar=500)
    return c


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _esperar(cond, limite_s=60.0):
    fim = time.perf_counter() + limite_s
    while not cond() and time.perf_counter() < fim:
        QCoreApplication.processEvents()
    return bool(cond())


def _drenar(duracao_s=0.25):
    fim = time.perf_counter() + duracao_s
    while time.perf_counter() < fim:
        QCoreApplication.processEvents()
        time.sleep(0.005)


def _guids_paredes(caminho, qtd=3):
    arq = ifcopenshell.open(str(caminho))
    return [(p.GlobalId, p.is_a(), p.Name) for p in arq.by_type("IfcWall")[:qtd]]


def test_carregador_fase_e_produtos_api(m600):
    car = CarregadorMalhas(str(m600))
    assert car.fase is None
    assert car.produtos() == {}
    with pytest.raises(AttributeError):
        car.fase = "abrindo"

    car.iniciar()
    fases = []
    resumo = None
    fim = time.perf_counter() + 60.0
    while resumo is None and time.perf_counter() < fim:
        f = car.fase
        if f is not None and (not fases or fases[-1] != f):
            fases.append(f)
        x = car.obter(timeout=0.005)
        if isinstance(x, ResumoCarga):
            resumo = x
    assert resumo is not None and resumo.estado == "concluido"
    assert car.aguardar(timeout=5.0)
    assert "convertendo" in fases

    prods = car.produtos()
    assert len(prods) == 600
    g0, c0, n0 = _guids_paredes(m600, 1)[0]
    assert prods[g0] == (c0, n0)
    prods["FAKE_GUID"] = ("IfcWall", "Falsa")
    assert "FAKE_GUID" not in car.produtos()


def test_c1_etapa_ordem_sem_repetir(qapp, m3000):
    etapas, fins, eventos = [], [], []
    vp = _ViewportFalso(ao_lote=lambda lt: eventos.append(("lote", lt.indice_lote)))
    ad = AdaptadorCarga(vp)
    ad.etapa.connect(lambda f: (etapas.append(f), eventos.append(("etapa", f))))
    ad.terminou.connect(fins.append)
    ad.abrir(m3000)
    try:
        assert _esperar(lambda: bool(fins), 90.0)
        assert fins[0].estado == "concluido"
    finally:
        ad.cancelar()

    assert None not in etapas
    assert all(a != b for a, b in zip(etapas, etapas[1:])), f"etapa repetida seguida: {etapas}"
    assert etapas == ["abrindo", "listando", "convertendo"], f"ordem inesperada: {etapas}"
    idx_etapa = next(i for i, (t, _) in enumerate(eventos) if t == "etapa")
    idx_lote = next(i for i, (t, _) in enumerate(eventos) if t == "lote")
    assert idx_etapa < idx_lote


def test_c1_etapa_nao_emite_none_nem_repete_sem_lote(qapp, monkeypatch):
    class _CarFalso:
        def __init__(self, *_a, **_kw):
            self._seq = iter([None, "abrindo", "abrindo", "listando", "convertendo", "convertendo", "caixa", "caixa"])
            self._atual = None

        @property
        def fase(self):
            return self._atual

        def iniciar(self):
            pass

        def produtos(self):
            return {}

        def obter(self, timeout=0.0):
            try:
                self._atual = next(self._seq)
                return None
            except StopIteration:
                return ResumoCarga("concluido", None)

        def cancelar(self):
            pass

        def aguardar(self, timeout=None):
            return True

    monkeypatch.setattr(adaptador_mod, "CarregadorMalhas", _CarFalso)
    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    etapas, fins = [], []
    ad.etapa.connect(etapas.append)
    ad.terminou.connect(fins.append)
    ad.abrir("/tmp/falso.ifc")
    try:
        assert _esperar(lambda: bool(fins), 5.0)
    finally:
        ad.cancelar()
    assert etapas == ["abrindo", "listando", "convertendo", "caixa"]


def test_c2_produtos_uma_vez_antes_do_primeiro_lote(qapp, m600):
    eventos, recebidos, fins = [], [], []
    vp = _ViewportFalso(ao_lote=lambda lt: eventos.append(("lote", lt)))
    ad = AdaptadorCarga(vp)
    ad.produtos.connect(lambda p: (recebidos.append(p), eventos.append(("produtos", p))))
    ad.terminou.connect(fins.append)
    ad.abrir(m600)
    try:
        assert _esperar(lambda: bool(fins), 60.0)
        assert fins[0].estado == "concluido"
    finally:
        ad.cancelar()

    assert len(recebidos) == 1
    idx_prod = next(i for i, (t, _) in enumerate(eventos) if t == "produtos")
    idx_lote = next(i for i, (t, _) in enumerate(eventos) if t == "lote")
    assert idx_prod < idx_lote

    prods = recebidos[0]
    guids_lotes = {bytes(o["guid"]).rstrip(b"\0").decode("ascii") for lt in vp.lotes for o in lt.objetos}
    assert guids_lotes and guids_lotes.issubset(prods.keys())
    for guid, classe, nome in _guids_paredes(m600, 3):
        assert prods[guid] == (classe, nome)


@pytest.mark.parametrize("fase_alvo", ["abrindo", "listando", "convertendo", "caixa"])
def test_c3_cancelar_carga_em_cada_fase(qapp, m600, m3000, monkeypatch, fase_alvo):
    caminho = m600 if fase_alvo == "caixa" else m3000
    opcoes = {}
    if fase_alvo == "convertendo":
        g0 = _guids_paredes(caminho, 1)[0][0]
        monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{g0}=5")
    elif fase_alvo == "caixa":
        g0 = _guids_paredes(caminho, 1)[0][0]
        monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{g0}=5")
        opcoes = {"limite_peca_s": 0.3, "max_espera_s": 0.1}

    etapas, fins = [], []
    lotes_apos_cancelar = 0
    cancelado = False

    def _ao_lote(_lt):
        nonlocal lotes_apos_cancelar
        if cancelado:
            lotes_apos_cancelar += 1

    vp = _ViewportFalso(ao_lote=_ao_lote)
    ad = AdaptadorCarga(vp)
    ad.etapa.connect(etapas.append)
    ad.terminou.connect(fins.append)
    ad.abrir(caminho, **opcoes)
    assert _esperar(lambda: fase_alvo in etapas or bool(fins), 30.0)
    assert fase_alvo in etapas, f"nao atingiu fase {fase_alvo!r}; vistas={etapas}, fins={fins}"

    cancelado = True
    ok = ad.cancelar_carga()
    _drenar(0.25)

    assert ok is True
    assert vp.lotes == [] and vp.caixas == {}
    assert vp.limpezas >= 2
    assert lotes_apos_cancelar == 0
    assert fins == []
    assert multiprocessing.active_children() == []


def test_c3_cancelar_carga_limpa_mesmo_se_espera_falhar(qapp, monkeypatch):
    class _CarTravado:
        fase = "convertendo"

        def __init__(self, *_a, **_kw):
            self.cancelado = False

        def iniciar(self):
            pass

        def produtos(self):
            return {}

        def obter(self, timeout=0.0):
            return None

        def cancelar(self):
            self.cancelado = True

        def aguardar(self, timeout=None):
            return False

    car = _CarTravado()
    monkeypatch.setattr(adaptador_mod, "CarregadorMalhas", lambda *_a, **_kw: car)
    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    fins = []
    ad.terminou.connect(fins.append)
    ad.abrir("/tmp/qualquer.ifc")
    vp.lotes.append("lote_antigo")
    vp.caixas["g1"] = (0, 1)

    ok = ad.cancelar_carga()
    assert ok is False
    assert car.cancelado is True
    assert vp.limpezas == 2 and vp.lotes == [] and vp.caixas == {}
    assert fins == []
    vp.contexto_perdido.emit()
    _drenar(0.1)
    assert vp.limpezas == 2 and fins == []


def test_c4_cancelar_e_reabrir_mesmo_arquivo(qapp, m600, monkeypatch):
    g0 = _guids_paredes(m600, 1)[0][0]
    monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{g0}=5")
    etapas, fins = [], []
    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    ad.etapa.connect(etapas.append)
    ad.terminou.connect(fins.append)

    ad.abrir(m600)
    assert _esperar(lambda: "convertendo" in etapas, 30.0)
    assert ad.cancelar_carga() is True
    assert fins == []

    monkeypatch.delenv("OBIM_TESTE_PECA_LENTA", raising=False)
    ad.abrir(m600)
    try:
        assert _esperar(lambda: bool(fins), 60.0)
        assert fins[0].estado == "concluido"
        assert vp.triangulos() == 600 * TRIANGULOS_POR_PAREDE
    finally:
        ad.cancelar()


def test_c5_cancelar_carga_sem_carga(qapp):
    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    fins, etapas = [], []
    ad.terminou.connect(fins.append)
    ad.etapa.connect(etapas.append)

    assert ad.cancelar_carga() is True
    _drenar(0.1)
    assert fins == [] and etapas == []


def test_c6_contexto_perdido_apos_cancelar_nao_reabre(qapp, m600, monkeypatch):
    g0 = _guids_paredes(m600, 1)[0][0]
    monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{g0}=5")
    etapas, fins = [], []
    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    ad.etapa.connect(etapas.append)
    ad.terminou.connect(fins.append)

    ad.abrir(m600)
    assert _esperar(lambda: "convertendo" in etapas, 30.0)
    assert ad.cancelar_carga() is True
    limpezas_antes = vp.limpezas
    etapas.clear()

    vp.contexto_perdido.emit()
    _drenar(0.25)

    assert vp.limpezas == limpezas_antes
    assert vp.lotes == [] and fins == [] and etapas == []
    assert ad.carregador is None


def test_c7_painel_3d_sinais_cancelar_e_carga_em_curso(qapp, m600, monkeypatch):
    painel = PainelViewport3D()
    etapas, produtos_lista, fins = [], [], []
    try:
        painel.carga_etapa.connect(etapas.append)
        painel.carga_produtos.connect(produtos_lista.append)
        painel.carga_terminou.connect(fins.append)
        assert painel.carga_em_curso() is False
        painel.abrir_ifc(m600)
        assert painel.carga_em_curso() is True
        assert _esperar(lambda: bool(fins), 60.0)
        assert fins[0].estado == "concluido"
        assert painel.carga_em_curso() is False
        assert "convertendo" in etapas
        assert len(produtos_lista) == 1 and len(produtos_lista[0]) == 600

        g0 = _guids_paredes(m600, 1)[0][0]
        monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{g0}=5")
        etapas.clear()
        fins.clear()
        painel.abrir_ifc(m600)
        assert painel.carga_em_curso() is True
        assert _esperar(lambda: "convertendo" in etapas, 30.0)
        painel.definir_ocultos([g0])
        painel.definir_transparencias({g0: 0.4})

        assert painel.cancelar_carga() is True
        _drenar(0.25)
        assert painel.carga_em_curso() is False
        assert painel._caixas == {}
        assert painel._guids_ocultos == ()
        assert painel._transparencias == {}
        assert fins == []
        assert multiprocessing.active_children() == []
    finally:
        painel.fechar()
