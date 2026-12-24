# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sonda F2-V2D-B0: tempo, memoria e parada da tela do motor do corte (preparar_corte). Sem codigo de produto. So Linux.

Uso (um IFC e um motor por processo): OBIM_VISIB_NATIVO=1|0 PYTHONPATH=app:geometria:<obimcore>:<obimvisib>
    QT_QPA_PLATFORM=offscreen python tools/sonda_corte2d.py arquivo.ifc [--reps 3]
Malhas pelo carregador do 3D; dois cortes pelo meio (olhando +y e -x) ate o fim do predio, 5 m de folga em z.
Imprime uma linha JSON por corte: 1a rodada (com imports) e mediana das demais. So le o IFC.
Casas sinteticas: montar_casa() do tools/medir_v2d.py (ramo v2d-c12)."""
import argparse
import json
import os
import statistics
import threading
import time

import numpy as np


def mem_mb(campo):
    with open("/proc/self/status") as f:
        return next(int(x.split()[1]) for x in f if x.startswith(campo + ":")) / 1024


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ifc")
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()

    import ifcopenshell
    from obim_geometria import visibilidade
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.main import preparar_motor_visib
    from openbim_app.planta2d import corte2d, leve, materiais
    from openbim_app.planta2d.ligacao import malhas_do_lote
    from openbim_app.planta2d.vista import VistaPlanta
    from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga
    from openbim_app.vistas_ifc import QuadroCorte
    from PySide6.QtCore import Qt, QTimer

    app = criar_aplicacao([])
    motor = preparar_motor_visib()["motor"]

    car, malhas = CarregadorMalhas(a.ifc), {}
    car.iniciar()
    while not isinstance(x := car.obter(timeout=0.05), ResumoCarga):
        if x is not None:
            malhas.update({g: leve.Malha(v, t, None) for g, (v, t) in malhas_do_lote(x).items()})
    car.aguardar(timeout=30)
    mats = materiais.materiais_das_pecas(ifcopenshell.open(a.ifc), list(malhas))

    lo = np.min([m.verts.min(0) for m in malhas.values() if len(m.verts)], axis=0)
    hi = np.max([m.verts.max(0) for m in malhas.values() if len(m.verts)], axis=0)
    cx, cy, _ = (lo + hi) / 2
    z0, alt = lo[2] - 5, hi[2] - lo[2] + 10
    cortes = {"+y": QuadroCorte((lo[0], cy, z0), (1, 0, 0), (0, 0, 1), (0, -1, 0), (0, hi[0] - lo[0], 0, alt), hi[1] - cy, True),
              "-x": QuadroCorte((cx, lo[1], z0), (0, 1, 0), (0, 0, 1), (1, 0, 0), (0, hi[1] - lo[1], 0, alt), cx - lo[0], True)}

    parcial = {}

    def cronometrar(nome):  # preparar_corte importa dentro da funcao: trocar no modulo basta
        real = getattr(visibilidade, nome)

        def fn(*args, **kw):
            t = time.perf_counter()
            try:
                return real(*args, **kw)
            finally:
                parcial[nome] = parcial.get(nome, 0) + time.perf_counter() - t
        setattr(visibilidade, nome, fn)
    cronometrar("secao_plana")
    cronometrar("linhas_visiveis_vista")

    batidas = []
    relogio = QTimer(timerType=Qt.PreciseTimer)
    relogio.timeout.connect(lambda: batidas.append(time.perf_counter()))
    relogio.start(5)

    def girar(vivo):
        batidas[:] = [time.perf_counter()]
        while vivo():
            app.processEvents()
            time.sleep(0.001)
        return max(np.diff([*batidas, time.perf_counter()])) * 1000

    fim = time.perf_counter() + 1
    parada_ociosa = girar(lambda: time.perf_counter() < fim)

    for nome, quadro in cortes.items():
        vista = VistaPlanta(leve.CamadaLeve(None, 0.0, (-1e9, 1e9)))
        vista.setFixedSize(1200, 800)
        vista.show()
        rodadas = []
        for _ in range(a.reps):
            parcial.clear()
            saida = {}
            antes = mem_mb("VmRSS")
            with open("/proc/self/clear_refs", "w") as f:
                f.write("5")  # zera o VmHWM
            th = threading.Thread(target=lambda: saida.update(d=corte2d.preparar_corte(malhas, quadro, mats)))
            t = time.perf_counter()
            th.start()
            parada = girar(th.is_alive)
            total = time.perf_counter() - t
            pico = mem_mb("VmHWM")
            t = time.perf_counter()
            vista.camada.aplicar(saida["d"])
            vista.enquadrar()
            vista.repaint()
            aplicar = (time.perf_counter() - t) * 1000
            rodadas.append({"total_s": total, "secao_s": parcial.get("secao_plana", 0),
                            "linhas_s": parcial.get("linhas_visiveis_vista", 0), "parada_ms": parada,
                            "aplicar_ms": aplicar, "base_mb": antes, "pico_mb": pico, "delta_mb": pico - antes})
        d = [x for x in saida["d"].values() if x]
        cortadas, linhas = sum(bool(x["aneis"]) for x in d), sum(len(x["ar"]) for x in d)
        assert cortadas and linhas, "corte vazio: o tempo nao vale"
        resto = rodadas[1:] or rodadas
        print(json.dumps({"corte": nome, "motor": motor, "pecas": len(malhas), "tris": int(sum(len(m.tris) for m in malhas.values())),
                          "aparecem": len(d), "cortadas": cortadas, "segs": int(sum(len(x["segs"]) for x in d)), "linhas": int(linhas),
                          "envoltorio_m": [round(float(v), 1) for v in hi - lo], "parada_ociosa_ms": round(parada_ociosa, 1),
                          "primeira": {k: round(float(v), 3) for k, v in rodadas[0].items()},
                          "mediana": {k: round(float(statistics.median(r[k] for r in resto)), 3) for k in rodadas[0]},
                          "parada_max_ms": round(float(max(r["parada_ms"] for r in rodadas)), 1),
                          "carga_1min": os.getloadavg()[0]}), flush=True)
        vista.close()


if __name__ == "__main__":
    main()
