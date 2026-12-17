# SPDX-License-Identifier: AGPL-3.0-or-later
"""Medicao de desempenho da planta 2D (F2-V2D-A-C12, spec §6.5 e §10), com casas montadas por codigo.
Casas de 60, 120 e 200 m2 (ifcopenshell.api; nenhum arquivo do PO): paredes externas e internas, 8 portas, 10 janelas,
6 pilares, laje e 20 moveis; malhas do proprio IFC na CamadaLeve real e VistaPlanta real, num QApplication offscreen
(nunca na tela do PO). Mede p50, p95 e maximo, em ms, de: arrastar e soltar a parede (fantasma, transladar e repaint);
realce e snap no passar do mouse; criar (dois cliques) e apagar; maior intervalo entre quadros da tela no desenho
completo; trava do gerente (tempos[trava_max_s]) e a espera da edicao nessa janela.
Metas: p95 <= 200 ms nos movimentos; realce e snap <= 50 ms; quadro <= 100 ms e trava <= 100 ms. O completo usa o
GerenteDesenho de verdade, com cache novo por rodada (caminho de reserva quando nao ha obimcore).
Uso: PYTHONPATH="app:geometria" python tools/medir_v2d.py [--casas 60 120 200] [--repeticoes 50] [--json]"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # nunca na tela do PO

METAS = {"arrastar": 200.0, "soltar": 200.0, "criar": 200.0, "apagar": 200.0,
         "realce": 50.0, "snap": 50.0, "quadro": 100.0, "trava": 100.0}
LADO_CASA = {60: 7.75, 120: 11.0, 200: 14.15}
Z_C, FAIXA, ALTURA = 1.2, (0.0, 2.8), 2.8


def montar_casa(area, pasta):
    """Casa quadrada de `area` m2 escrita em IFC por codigo; devolve (caminho, gid da vista de planta, nivel)."""
    import ifcopenshell
    import ifcopenshell.api
    import numpy as np

    run = ifcopenshell.api.run
    f = ifcopenshell.file(schema="IFC4")
    proj = run("root.create_entity", f, ifc_class="IfcProject", name=f"Casa {area}")
    run("unit.assign_unit", f)
    corpo = run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW",
                parent=run("context.add_context", f, context_type="Model"))
    sitio, ed = run("root.create_entity", f, ifc_class="IfcSite", name="Terreno"), run("root.create_entity", f, ifc_class="IfcBuilding", name="Edificio")
    pav = run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Terreo")
    pav.Elevation = 0.0
    for filho, mae in ((sitio, proj), (ed, sitio), (pav, ed)):
        run("aggregate.assign_object", f, products=[filho], relating_object=mae)
    lx = ly = LADO_CASA[area]
    pecas = []

    def bloco(classe, nome, x, y, ang, comp, esp, altura, z=0.0):
        e = run("root.create_entity", f, ifc_class=classe, name=nome)
        run("geometry.assign_representation", f, product=e, representation=run(
            "geometry.add_wall_representation", f, context=corpo, length=comp, height=altura, thickness=esp))
        m = np.eye(4)
        m[:2, :2] = [[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]]
        m[:3, 3] = (x, y, z)
        run("geometry.edit_object_placement", f, product=e, matrix=m)
        pecas.append(e)

    for i, (x, y, ang) in enumerate(((0, 0, 0.0), (lx, 0, 1.5707963), (lx, ly, 3.1415927), (0, ly, -1.5707963))):
        bloco("IfcWall", f"Externa {i}", x, y, ang, lx if i % 2 == 0 else ly, 0.2, ALTURA)
    n = max(2, int(round(lx / 1.8)))  # paredes internas em grade: casa maior, mais paredes
    for k in range(1, n):
        bloco("IfcWall", f"Interna X{k}", lx * k / n, 0.0, 1.5707963, ly, 0.1, ALTURA)
        bloco("IfcWall", f"Interna Y{k}", 0.0, ly * k / n, 0.0, lx, 0.1, ALTURA)
    for i in range(8):
        bloco("IfcDoor", f"Porta {i}", 0.2 + i * lx / 11.0, ly * (0.25 + 0.5 * (i % 2)), 0.0, 0.8, 0.1, 2.1)
    for i in range(10):
        bloco("IfcWindow", f"Janela {i}", lx * (0.1 + 0.08 * i), 0.0, 1.5707963, 1.2, 0.1, 1.2, z=0.9)
    for i in range(6):
        bloco("IfcColumn", f"Pilar {i}", 0.5 + i * lx / 7.0, ly * 0.5, 0.0, 0.3, 0.3, ALTURA)
    bloco("IfcSlab", "Laje", 0, 0, 0.0, lx, ly, 0.2, z=-0.2)
    for i in range(20):
        bloco("IfcFurniture", f"Movel {i}", 0.6 + (i % 5) * lx / 5.5, 0.6 + (i // 5) * ly / 5.0, 0.0, 1.2, 0.6, 0.75)
    run("spatial.assign_container", f, products=pecas, relating_structure=pav)
    from openbim_app import vistas_ifc
    gid = vistas_ifc.criar_vista(f, "Terreo", "PLANTA")
    run("spatial.assign_container", f, products=[f.by_guid(gid)], relating_structure=pav)
    caminho = Path(pasta) / f"casa_{area}.ifc"
    f.write(str(caminho))
    return caminho, gid, pav.GlobalId


def malhas_do_ifc(caminho, nivel):
    """guid -> leve.Malha com as malhas do proprio IFC, em coordenadas do mundo."""
    import ifcopenshell
    import ifcopenshell.geom
    import numpy as np
    from openbim_app.planta2d import leve

    cfg = ifcopenshell.geom.settings()
    cfg.set("use-world-coords", True)
    cfg.set("weld-vertices", False)
    arq = ifcopenshell.open(str(caminho))  # referencia viva: o iterador nao segura o arquivo
    it, saida = ifcopenshell.geom.iterator(cfg, arq), {}
    if not it.initialize():
        return saida
    while True:
        forma = it.get()
        saida[forma.guid] = leve.Malha(np.asarray(forma.geometry.verts, float).reshape(-1, 3),
                                       np.asarray(forma.geometry.faces, int).reshape(-1, 3), nivel)
        if not it.next():
            return saida


def _vista(camada):
    from PySide6.QtWidgets import QApplication
    from openbim_app.planta2d.vista import VistaPlanta
    app = QApplication.instance() or QApplication([])
    v = VistaPlanta(camada)
    v.setFixedSize(1200, 800)
    v.show()
    v.enquadrar()
    app.processEvents()
    return v, app


def _pos(v, x, y):
    from PySide6.QtCore import QPointF
    px, py = v.mundo_para_tela(x, y)
    return QPointF(px, py)


def _enviar(v, tipo, pos, botao=None, botoes=None):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    b = Qt.NoButton if botao is None else botao
    QApplication.sendEvent(v, QMouseEvent(tipo, pos, pos, b, Qt.NoButton if botoes is None else botoes, Qt.NoModifier))


def _medir(v, fn):
    """Evento do usuario ate o fim do paintEvent que mostra o novo estado (ms)."""
    t0 = time.perf_counter()
    fn()
    v.repaint()
    return (time.perf_counter() - t0) * 1000.0


class _Ligacao:
    """O que a FerramentaPontos2D usa da LigacaoPlanta: camada, widget e a ferramenta da aba."""

    def __init__(self, camada, widget):
        self.camada, self.widget, self.ferramenta, self._v = camada, widget, None, None

    def definir_ferramenta(self, f):
        self.ferramenta = f


def _movimentos(v, camada, repeticoes):
    """arrastar, soltar, realce, snap, criar e apagar (ms), pelo caminho real da janela."""
    from PySide6.QtCore import QEvent, Qt
    from openbim_app.paredes import Geo
    from openbim_app.planta2d import ferramentas, leve
    from openbim_app.viewport import parede_desenho

    out = {k: [] for k in ("arrastar", "soltar", "realce", "snap", "criar", "apagar")}
    alvo = next((g for g in camada.guids() if len(camada.peca(g).segmentos)), None)
    if alvo is None:
        return out
    v.mover_pedido.connect(lambda gs, vetor: camada.transladar(gs, vetor))  # slot do _mover_arrastado
    v.definir_selecao((alvo,))
    for i in range(max(repeticoes, 2)):  # arrastar: aperto na peca, movimento perpendicular e solta
        px, py = camada.peca(alvo).segmentos[0][:2]
        p = _pos(v, px, py)
        _enviar(v, QEvent.MouseButtonPress, p, Qt.LeftButton, Qt.LeftButton)
        q = type(p)(p.x(), p.y() + (40.0 if i % 2 == 0 else -40.0))
        out["arrastar"].append(_medir(v, lambda q=q: _enviar(v, QEvent.MouseMove, q, Qt.NoButton, Qt.LeftButton)))
        out["soltar"].append(_medir(v, lambda q=q: _enviar(v, QEvent.MouseButtonRelease, q, Qt.LeftButton, Qt.NoButton)))
    x0, y0, x1, y1 = camada.peca(alvo).caixa
    for i in range(repeticoes):  # realce: passar o mouse, sem botao
        t = i / max(repeticoes - 1, 1)
        out["realce"].append(_medir(v, lambda t=t: _enviar(v, QEvent.MouseMove, _pos(v, x0 + (x1 - x0) * t, y0 + (y1 - y0) * (1 - t)))))
    lig = _Ligacao(camada, v)
    v.ligacao_ativa = lambda: lig  # a vista pergunta a janela qual e a ferramenta da aba (C9)
    d = parede_desenho.DesenhoParede(0.0, "m", False)
    molde = Geo("N", (0.0, 0.0), (1.0, 0.0), 0.0, ALTURA, 0.15, "eixo", None)
    criadas = []

    def despachar():  # o efeito do _parede_da_planta na camada leve
        for a, b in list(d.paredes_pedidas):
            d.paredes_pedidas.clear()
            try:
                camada.trocar_provisoria(gid := f"criada{len(criadas)}",
                                         leve.retangulo_parede(a[:2], b[:2], molde.espessura, molde.linha))
            except ValueError:
                return
            criadas.append(gid)

    f = ferramentas.FerramentaPontos2D(lig, d, despachar, molde=lambda: molde)
    lig.definir_ferramenta(f)
    for i in range(repeticoes):  # snap: ferramenta armada, mouse sobre a casa
        t = i / max(repeticoes - 1, 1)
        out["snap"].append(_medir(v, lambda t=t: _enviar(v, QEvent.MouseMove, _pos(v, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))))
    larg = (x1 - x0) * 0.3
    for i in range(max(repeticoes // 5, 3)):  # criar: dois cliques; o 2o grava e poe a provisoria
        ax, ay = x0 + larg * 0.2, y0 + (y1 - y0) * (0.1 + 0.04 * i)
        _enviar(v, QEvent.MouseButtonPress, _pos(v, ax, ay), Qt.LeftButton, Qt.LeftButton)  # 1o ponto
        _enviar(v, QEvent.MouseButtonRelease, _pos(v, ax, ay), Qt.LeftButton, Qt.NoButton)
        bx = ax + larg
        out["criar"].append(_medir(v, lambda: _enviar(v, QEvent.MouseButtonPress, _pos(v, bx, ay), Qt.LeftButton, Qt.LeftButton)))
        out["criar"].append(_medir(v, lambda: _enviar(v, QEvent.MouseButtonRelease, _pos(v, bx, ay), Qt.LeftButton, Qt.NoButton)))
    f.parar()
    for gid in criadas:
        out["apagar"].append(_medir(v, lambda g=gid: (camada.remover((g,)), v.update())))
    v.definir_selecao(())
    return out


def _timer(ms, fn):
    from PySide6.QtCore import QTimer
    t = QTimer()
    t.setInterval(ms)
    t.timeout.connect(fn)
    t.start()
    return t


def _completo(casa, gid, sessao, repeticoes, pasta):
    """quadro, trava e espera no pedido de plano inteiro ao GerenteDesenho (um gerente e um cache novos por rodada)."""
    from PySide6.QtCore import QEventLoop
    from openbim_app.desenho.cache import CacheDesenho
    from openbim_app.desenho.gerente import GerenteDesenho
    from openbim_app.sessao_modelo import ModeloOcupado

    saida = {k: [] for k in ("quadro", "trava", "espera", "pedido", "n_paths", "incompleta")}
    for r in range(max(repeticoes, 1)):
        ger = GerenteDesenho(cache=CacheDesenho(Path(pasta) / f"cache_{casa.stem}_{r}"))
        estado, marcas, esperas = {"d": None, "e": None}, [], []
        loop = QEventLoop()

        def terminar(dados=None, erro=None, _e=estado, _l=loop):
            _e["d"], _e["e"] = dados, erro
            _l.quit()

        def editar():  # o usuario tenta gravar enquanto o gerente le
            t0 = time.perf_counter()
            try:
                with sessao.escrever(espera=0.2):
                    pass
            except ModeloOcupado:
                pass
            esperas.append((time.perf_counter() - t0) * 1000.0)

        ger.pronto.connect(lambda _c, dados: terminar(dados=dados))  # o gerente morre no fim da rodada
        ger.falhou.connect(lambda _c, msg: terminar(erro=msg))
        tique = _timer(16, lambda: marcas.append(time.perf_counter()))
        pulso = _timer(5, editar)
        t0 = time.perf_counter()
        ger.pedir("planta", sessao._arquivo, gid, caminho_ifc=str(casa), revisao=1, revisao_salva=1, leitura=sessao.ler)
        loop.exec()
        saida["pedido"].append((time.perf_counter() - t0) * 1000.0)
        tique.stop()
        pulso.stop()
        d = estado["d"]
        if d is None:
            ger.fechar()
            raise RuntimeError(f"desenho completo falhou: {estado['e']}")
        out = [(marcas[i + 1] - marcas[i]) * 1000.0 for i in range(len(marcas) - 1)]
        saida["quadro"].append(max(out, default=0.0))
        saida["trava"].append(1000.0 * float((d.get("tempos") or {}).get("trava_max_s", 0.0)))
        saida["espera"].append(max(esperas, default=0.0))
        saida["n_paths"].append(d.get("n_paths"))
        saida["incompleta"].append(bool(d.get("incompleta")))
        ger.fechar()
    return saida


def _resumo(ms):
    s = sorted(ms)
    return {"n": len(s), "p50": round(statistics.median(s), 2) if s else None,
            "p95": round(s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))], 2) if s else None,
            "max": round(s[-1], 2) if s else None}


def medir(casas=(60, 120, 200), repeticoes=50, pasta=None, repetir_completo=3):
    """Roda a medicao e devolve {"casas", "metas", "veredito"} com os tempos em ms."""
    import ifcopenshell
    from openbim_app.planta2d.leve import CamadaLeve
    from openbim_app.sessao_modelo import SessaoModelo

    pasta = Path(pasta or tempfile.mkdtemp(prefix="obim_medir_v2d_"))
    try:
        import obimcore  # noqa: F401
        tem = True
    except Exception:
        tem = False
    resultado = {"casas": {}, "metas": METAS, "obimcore": tem}
    for area in casas:
        casa, gid, nivel = montar_casa(area, pasta)
        malhas = malhas_do_ifc(casa, nivel)
        camada = CamadaLeve(nivel, Z_C, FAIXA)
        camada.adicionar(malhas)
        v, app = _vista(camada)
        tempos = {k: _resumo(val) for k, val in _movimentos(v, camada, repeticoes).items()}
        comp = _completo(casa, gid, SessaoModelo(ifcopenshell.open(str(casa))), repetir_completo, pasta)
        for nome in ("quadro", "trava", "espera", "pedido"):
            tempos[nome] = _resumo(comp[nome])
        resultado["casas"][area] = {"pecas": len(malhas), "gid": gid, "paths": comp["n_paths"],
                                    "incompleta": comp["incompleta"], "tempos": tempos}
        v.close()
        v.deleteLater()
        app.processEvents()
    veredito = {}
    for nome, meta in METAS.items():
        p95 = max((c["tempos"][nome]["p95"] for c in resultado["casas"].values() if c["tempos"][nome]["p95"] is not None),
                  default=None)
        veredito[nome] = {"meta_ms": meta, "pior_p95_ms": p95, "ok": p95 is not None and p95 <= meta}
    resultado["veredito"] = veredito
    return resultado


def main(argv=None):
    p = argparse.ArgumentParser(description="medicao de desempenho da planta 2D (F2-V2D-A-C12)")
    p.add_argument("--casas", type=int, nargs="+", default=[60, 120, 200], choices=sorted(LADO_CASA))
    p.add_argument("--repeticoes", type=int, default=50)
    p.add_argument("--repetir-completo", type=int, default=3)
    p.add_argument("--pasta", default=None, help="onde gravar os IFCs gerados (padrao: temporario)")
    p.add_argument("--json", action="store_true", help="imprime o resultado em JSON (salve com > arquivo.json)")
    a = p.parse_args(argv)
    r = medir(tuple(a.casas), a.repeticoes, a.pasta, a.repetir_completo)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
        return 0
    print(f"obimcore: {'sim' if r['obimcore'] else 'nao (desenho completo pelo caminho de reserva)'}")
    for area, c in r["casas"].items():
        print(f"casa {area} m2: {c['pecas']} pecas, {c['paths'][0]} paths no completo")
    print(f"{'movimento':<14}{'p50':>9}{'p95':>9}{'max':>9}{'meta':>8}  veredito")
    for nome, meta in METAS.items():
        ts = [c["tempos"][nome] for c in r["casas"].values() if c["tempos"][nome]["p95"] is not None]
        nums = "".join(f"{max(t[k] for t in ts):>9.2f}" for k in ("p50", "p95", "max")) if ts else "        -        -        -"
        print(f"{nome:<14}{nums}{meta:>8.0f}  {('ok' if max(t['p95'] for t in ts) <= meta else 'NAO') if ts else 'sem medida'}")
    print(f"(espera da edicao na trava do gerente, pior p95: {max(c['tempos']['espera']['p95'] for c in r['casas'].values()):.2f} ms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
