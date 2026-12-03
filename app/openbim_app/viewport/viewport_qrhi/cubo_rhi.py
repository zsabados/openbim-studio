# SPDX-License-Identifier: AGPL-3.0-or-later
"""Único arquivo com o desenho de baixo nível (QRhi): cubo colorido girando.

Se a API do Qt mudar entre versões, só este arquivo precisa de ajuste.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import numpy as np
from ..formato_malha import BYTES_VERTICE
from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QMatrix4x4,
    QRhiBuffer,
    QRhiCommandBuffer,
    QRhiDepthStencilClearValue,
    QRhiGraphicsPipeline,
    QRhiShaderResourceBinding,
    QRhiShaderStage,
    QRhiVertexInputAttribute,
    QRhiVertexInputBinding,
    QRhiVertexInputLayout,
    QRhiScissor,
    QRhiViewport,
    QShader,
)
from PySide6.QtWidgets import QRhiWidget

from .camera import Camera
from .destaque import COR_CONTORNO, COR_DESTAQUE, ESPESSURA_CONTORNO_PX
from .selecao import CaixasObjetos, Malha, pick as _pick, pick_caixas as _pick_caixas
from .viewport import Viewport

log = logging.getLogger("openbim")
SHADERS = Path(__file__).resolve().parent / "shaders"
FLOATS_POR_VERTICE = 6  # x, y, z, r, g, b
BYTES_VERTICE_MALHA = BYTES_VERTICE  # pos 3xf32, normal 3xf32, cor 4xu8 (formato_malha.py)


def cubo_padrao() -> tuple[np.ndarray, np.ndarray]:
    """Cubo de aresta 1 centrado na origem, uma cor por face (24 vértices)."""
    faces = [  # (normal, cor, u, v) com u x v = normal (anti-horário visto de fora)
        ((0, 0, 1), (1.0, 0.2, 0.2), (1, 0, 0), (0, 1, 0)),
        ((0, 0, -1), (0.2, 1.0, 0.2), (0, 1, 0), (1, 0, 0)),
        ((1, 0, 0), (0.2, 0.4, 1.0), (0, 1, 0), (0, 0, 1)),
        ((-1, 0, 0), (1.0, 1.0, 0.2), (0, 0, 1), (0, 1, 0)),
        ((0, 1, 0), (1.0, 0.2, 1.0), (0, 0, 1), (1, 0, 0)),
        ((0, -1, 0), (0.2, 1.0, 1.0), (1, 0, 0), (0, 0, 1)),
    ]
    verts, idx = [], []
    for n, cor, u, v in faces:
        n, u, v = (np.array(a, dtype=np.float32) for a in (n, u, v))
        base = len(verts)
        for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            pos = 0.5 * n + 0.5 * su * u + 0.5 * sv * v
            verts.append([*pos, *cor])
        idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    return np.array(verts, dtype=np.float32), np.array(idx, dtype=np.uint32)


class CuboViewport(QRhiWidget, Viewport):
    """Widget 3D (QRhiWidget) que mostra uma malha colorida girando."""

    clicado = Signal(object)  # id do objeto clicado (ou None) após clique esquerdo sem arrasto
    contexto_perdido = Signal()  # a placa foi trocada e lotes liberados não voltam: quem carregou deve recarregar

    def __init__(self, parent=None, api: QRhiWidget.Api | None = None, girar: bool = True,
                 liberar_apos_envio: bool = True):
        super().__init__(parent)
        if api is not None:
            self.setApi(api)  # antes de mostrar a janela
        self._vertices, self._indices = cubo_padrao()
        self._malha_nova = True
        self._selecao = None
        self._caixas_sel = None  # CaixasObjetos dos lotes (cache; None = refazer)
        self._angulo = 0.0
        self._girar = girar
        self._pronto = False
        self._pipeline = None
        self._rhi_antigo = None
        self._cubo = True  # False depois de limpar()/adicionar_lote: só os lotes aparecem
        self._lotes: list[dict] = []
        # Depois do envio à placa, o lote perde vértices e índices na memória do programa (só a placa os
        # guarda); ficam os objetos (caixas e ids) e as contagens. Se a placa for perdida, esses lotes não voltam.
        self._liberar = bool(liberar_apos_envio)
        self.lotes_perdidos = 0
        self._buffers_criados = 0
        self._caixa = None  # (min, max) de tudo o que foi adicionado, no espaço do lote
        self._id_trabalho = None  # durante o pick por pixel: candidatos a desenhar no passe de ID
        self._avisou_id = False
        self._cap_id, self._n_lotes_id, self._pip_id, self._ubuf_id, self._sbuf_id, self._srb_id = 0, 0, None, None, None, None
        self._destaque: frozenset = frozenset()  # guids das peças selecionadas (pintadas por cima, só se não vazio)
        self.camera = Camera()
        self._ultimo: QPointF | None = None
        if girar:
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._passo)
            self._timer.start(16)

    # --- interface Viewport ---
    def set_mesh(self, vertices, indices) -> None:
        self._vertices = np.ascontiguousarray(vertices, dtype=np.float32).reshape(-1, FLOATS_POR_VERTICE)
        self._indices = np.ascontiguousarray(indices, dtype=np.uint32).reshape(-1)
        self._malha_nova = True
        self._selecao = None  # malha de objetos para o pick; None = um objeto único (id 1) com esta malha
        self._cubo = True
        self.update()

    # --- lotes de malha: 1 lote = 2 buffers na placa, no máximo 1 lote enviado por quadro ---
    def limpar(self) -> None:
        for e in self._lotes:
            self._soltar(e)
        self._lotes, self._caixa, self._cubo, self._caixas_sel = [], None, False, None
        self.update()

    @staticmethod
    def _soltar(e: dict) -> None:
        for k in ("vbuf", "ibuf"):
            if e[k] is not None:
                e[k].deleteLater()
                e[k] = None

    def adicionar_lote(self, lote) -> None:
        """Guarda o lote (a seleção usa `objetos`, `pos` e `indices`); o envio à placa é no próximo desenho."""
        self._cubo, self._caixas_sel = False, None
        self._lotes.append({"lote": lote, "vbuf": None, "ibuf": None, "n_idx": int(lote.indices.size),
                            "n_vert": int(lote.vertices.size), "bytes": int(lote.vertices.nbytes + lote.indices.nbytes),
                            "livre": False})
        if len(lote.objetos):
            lo, hi = lote.objetos["caixa_min"].min(axis=0), lote.objetos["caixa_max"].max(axis=0)
            if self._caixa is not None:
                lo, hi = np.minimum(lo, self._caixa[0]), np.maximum(hi, self._caixa[1])
            self._caixa = (lo.astype(np.float64), hi.astype(np.float64))
        self.update()

    def definir_destaque(self, guids) -> None:
        """Guarda uma cópia dos guids a destacar (vazio limpa) e pede um quadro."""
        self._destaque = frozenset(guids)
        self.update()

    def guids_destaque(self) -> frozenset:
        return self._destaque

    def enquadrar(self) -> None:
        if self._caixa is None:
            return
        lo, hi = self._caixa
        self.camera.alvo = (lo + hi) / 2
        raio = max(float(np.linalg.norm(hi - lo)) / 2, 0.1)
        self.camera.distancia = float(np.clip(raio / np.sin(np.radians(self.camera.fov) / 2) * 1.05, 0.1, 10000.0))
        self.update()

    def estatisticas(self) -> dict:
        enviados = [e for e in self._lotes if e["vbuf"] is not None]
        return {
            "lotes": len(self._lotes),
            "triangulos": sum(e["n_idx"] // 3 for e in self._lotes),
            "vertices": sum(e["n_vert"] for e in self._lotes),
            "bytes_gpu": sum(e["bytes"] for e in enviados),
            "buffers_criados": self._buffers_criados,
            "pendentes": len(self._lotes) - len(enviados),
        }

    def set_objetos(self, malha: Malha) -> None:
        """Define os objetos (com id) usados pelo `pick`; não muda o que é desenhado."""
        self._selecao = malha

    def pick_objeto(self, x: float, y: float):
        """Modo de lotes: (id_step, guid) da peça desenhada no pixel (x, y lógicos), ou None.

        Com placa: caixas só acham candidatos; passe de ID (cor = índice do candidato) dos candidatos, leitura
        síncrona de 5x5 px; o centro vence, senão o pixel mais perto (até 2 px). Sem placa (ou com lote ainda
        não enviado à placa): só caixas.
        """
        if self._caixas_sel is None:
            self._caixas_sel = CaixasObjetos(
                replace(e["lote"], deslocamento=np.zeros(3, dtype=np.float64)) for e in self._lotes)
        if self.rhi() is None or self._pip_id is None or any(e["vbuf"] is None for e in self._lotes):  # sem placa, ou lote ainda não enviado: caixas
            return _pick_caixas(self._caixas_sel, self.camera, x, y, self.width(), self.height(), np.linalg.inv(self._matriz_modelo()))
        cx, tam = self._caixas_sel, self.renderTarget().pixelSize()
        iw, ih = max(tam.width(), 1), max(tam.height(), 1)
        px, py = min(int(x * iw / max(self.width(), 1)), iw - 1), min(int(y * ih / max(self.height(), 1)), ih - 1)
        self.camera.proporcao = iw / ih  # a mesma proporção física do render
        cand = np.zeros(len(cx), bool)
        if len(cx):  # candidato = caixa cuja projeção toca a janela 5x5 (a ripa a 2 px não tem raio no centro) ou que cruza o plano da câmera
            M = (self.camera.matriz_projecao() @ self.camera.matriz_vista() @ self._matriz_modelo())[[0, 1, 3]].astype(np.float32)
            if getattr(cx, "_cm", None) is None:  # cache junto da CaixasObjetos: colunas contíguas em float32 (a janela ganha folga abaixo)
                cx._cm = [np.ascontiguousarray(a.T, dtype=np.float32) for a in ((cx.caixa_min + cx.caixa_max) / 2, (cx.caixa_max - cx.caixa_min) / 2)]
            c, meia = cx._cm
            A = np.abs(M[:, :3])
            # sem matmul (BLAS com várias threads briga com o rasterizador por software em máquina de 2 CPUs)
            (hx, hy, hw), (ex, ey, ew) = [c[0] * M[r, 0] + c[1] * M[r, 1] + c[2] * M[r, 2] + M[r, 3] for r in range(3)], \
                [meia[0] * A[r, 0] + meia[1] * A[r, 1] + meia[2] * A[r, 2] for r in range(3)]
            w_mn, w_mx = hw - ew, hw + ew  # recorte (x, y, w) do centro e meia-extensão: exato, o mapa é linear
            frente = w_mn > 1e-6
            wm = np.where(frente, w_mn, 1.0)  # só vale onde frente; o resto já é candidato
            f = 2e-4  # folga do float32, em NDC
            jx = (2.0 * (px - 2) / iw - 1.0 - f, 2.0 * (px + 3) / iw - 1.0 + f)
            jy = (1.0 - 2.0 * (py + 3) / ih - f, 1.0 - 2.0 * (py - 2) / ih + f)

            def toca(h, e, j):  # [h-e, h+e] cruza [j0*w, j1*w] para algum w em [w_mn, w_mx] (conservador)
                return (h + e >= j[0] * (wm if j[0] >= 0 else w_mx)) & (h - e <= j[1] * (w_mx if j[1] >= 0 else wm))
            cand = ~frente | (toca(hx, ex, jx) & toca(hy, ey, jy))
        cand = np.flatnonzero(cand)
        if not len(cand):
            return None
        if getattr(cx, "_lc", None) is None:  # por lote, em ordem de triângulo: início, nº de triângulos, posição em cx.ids
            cx._lc = []
            for e in self._lotes:
                ob = e["lote"].objetos
                ob = ob[np.argsort(ob["primeiro_indice"])]
                cx._lc.append((e, (ob["primeiro_indice"] // 3).astype(np.uint32), (ob["n_indices"] // 3).astype(np.uint32),
                               np.searchsorted(cx.ids, ob["id_step"])))
        marca = np.zeros(len(cx) + 1, np.uint32)  # posição -> candidato + 1 (0 = não é candidato)
        marca[cand] = np.arange(1, len(cand) + 1, dtype=np.uint32)
        ids, trabalho = cx.ids[cand], []
        for e, ini, n, pos in cx._lc:
            k = marca[pos]
            sel = np.flatnonzero(k)
            trabalho.append((e, np.stack([ini[sel], n[sel], k[sel], np.zeros(len(sel), np.uint32)], 1)))
        self._id_trabalho = (len(ids), trabalho, (px, py))
        try:
            img = self.grabFramebuffer()
        finally:
            self._id_trabalho = None
            self.update()  # o alvo ficou com o passe de ID: redesenha a cena
        if img.isNull() or self._pip_id is None:  # leitura vazia ou o passe falhou no quadro: caixas
            return _pick_caixas(cx, self.camera, x, y, self.width(), self.height(), np.linalg.inv(self._matriz_modelo()))
        x0, y0 = max(px - 2, 0), max(py - 2, 0)
        j = img.copy(x0, y0, min(px + 3, img.width()) - x0, min(py + 3, img.height()) - y0)
        j = j.convertToFormat(QImage.Format.Format_RGB888)
        a = np.frombuffer(j.constBits(), np.uint8, count=j.height() * j.bytesPerLine()).reshape(j.height(), -1)
        a = a[:, :j.width() * 3].reshape(j.height(), j.width(), 3).astype(np.int64)
        v = (a[..., 0] << 16) | (a[..., 1] << 8) | a[..., 2]
        yy, xx = np.mgrid[0:j.height(), 0:j.width()]
        dist = np.where((v >= 1) & (v <= len(ids)), (yy - (py - y0)) ** 2 + (xx - (px - x0)) ** 2, np.iinfo(np.int64).max)
        k = int(np.argmin(dist))  # centro = distância 0 vence; senão o pixel de peça mais perto
        if dist.flat[k] == np.iinfo(np.int64).max:
            return None
        return int(ids[v.flat[k] - 1]), cx.guids[cand[v.flat[k] - 1]].decode("ascii")

    def pick(self, x: float, y: float):
        """Id do objeto sob o ponto (x, y) em pixels lógicos do widget, ou None.

        Só a razão x/largura importa, então vale em telas com escala (HiDPI), desde que x, y e o
        tamanho do widget estejam na mesma unidade (aqui, lógica).
        """
        if not self._cubo:  # modo de lotes: só as caixas por objeto; devolve o id_step
            r = self.pick_objeto(x, y)
            return None if r is None else r[0]
        if self._selecao is None:
            self._selecao = Malha([(1, self._vertices[:, :3], self._indices)])
        inv = np.linalg.inv(self._matriz_modelo())
        return _pick(self._selecao, self.camera, x, y, self.width(), self.height(), inv)

    def _matriz_modelo(self) -> np.ndarray:
        m = QMatrix4x4()
        m.rotate(self._angulo, 0.3, 1.0, 0.2)
        return np.array(m.data(), dtype=np.float64).reshape(4, 4).T  # data() vem coluna a coluna

    def grab_image(self) -> QImage:
        return self.grabFramebuffer()

    # --- mouse: esquerdo orbita; meio ou shift+esquerdo move; roda aproxima ---
    def mousePressEvent(self, ev) -> None:
        self._ultimo = ev.position()
        self._inicio = ev.position()
        self._arrastou = False

    def mouseReleaseEvent(self, ev) -> None:
        self._ultimo = None
        if ev.button() == Qt.LeftButton and not getattr(self, "_arrastou", True):
            p = ev.position()
            self.clicado.emit(self.pick(p.x(), p.y()))

    def mouseMoveEvent(self, ev) -> None:
        if self._ultimo is None:
            return
        pos = ev.position()
        if (pos - self._inicio).manhattanLength() > 4:
            self._arrastou = True
        dx, dy = pos.x() - self._ultimo.x(), pos.y() - self._ultimo.y()
        self._ultimo = pos
        botoes = ev.buttons()
        if botoes & Qt.MiddleButton or (botoes & Qt.LeftButton and ev.modifiers() & Qt.ShiftModifier):
            self.camera.mover(dx, dy, self.height())
        elif botoes & Qt.LeftButton:
            self.camera.orbitar(dx, dy)
        else:
            return
        self.update()

    def wheelEvent(self, ev) -> None:
        self.camera.aproximar(ev.angleDelta().y() / 120.0)
        self.update()

    # --- giro ---
    def _passo(self) -> None:
        self._angulo = (self._angulo + 1.0) % 360.0
        self.update()

    def definir_angulo(self, graus: float) -> None:
        self._angulo = graus

    # --- QRhiWidget ---
    def initialize(self, cb) -> None:
        rhi = self.rhi()
        chave = (rhi, self.sampleCount())
        if self._pipeline is not None and self._rhi_antigo != chave:
            self._liberar_recursos()  # contexto ou alvo novo: solta o que é do C++ e refaz
        if self._pipeline is not None:
            return
        self._rhi_antigo = chave
        self._vbuf = self._ibuf = None
        self._ubuf = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, 64)
        self._ubuf.create()
        self._srb = rhi.newShaderResourceBindings()
        self._srb.setBindings([
            QRhiShaderResourceBinding.uniformBuffer(
                0,
                QRhiShaderResourceBinding.VertexStage,
                self._ubuf,
            )
        ])
        self._srb.create()

        pipe = rhi.newGraphicsPipeline()
        pipe.setShaderStages([
            QRhiShaderStage(QRhiShaderStage.Vertex, self._carregar("cubo.vert.qsb")),
            QRhiShaderStage(QRhiShaderStage.Fragment, self._carregar("cubo.frag.qsb")),
        ])
        camada = QRhiVertexInputLayout()
        camada.setBindings([QRhiVertexInputBinding(FLOATS_POR_VERTICE * 4)])
        camada.setAttributes([
            QRhiVertexInputAttribute(0, 0, QRhiVertexInputAttribute.Float3, 0),
            QRhiVertexInputAttribute(0, 1, QRhiVertexInputAttribute.Float3, 12),
        ])
        pipe.setVertexInputLayout(camada)
        pipe.setShaderResourceBindings(self._srb)
        pipe.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
        pipe.setSampleCount(self.sampleCount())
        pipe.setDepthTest(True)
        pipe.setDepthWrite(True)
        pipe.setCullMode(QRhiGraphicsPipeline.Back)
        pipe.setFrontFace(QRhiGraphicsPipeline.CCW)
        pipe.create()
        self._pipeline = pipe
        self._malha_nova = True
        self._criar_pipeline_malha(rhi)
        self._pronto = True

    def _liberar_recursos(self) -> None:
        """Solta buffers, pipelines e bindings (dono = C++, então deleteLater) e marca tudo para reenvio."""
        for e in self._lotes:  # os lotes voltam a ser enviados, 1 por quadro
            self._soltar(e)
        if any(e["livre"] for e in self._lotes):  # sem os dados não dá para reenviar: some da tela e fica contado
            self.lotes_perdidos += sum(1 for e in self._lotes if e["livre"])
            self._lotes = [e for e in self._lotes if not e["livre"]]
            self._caixas_sel = None
            self._caixa = None  # a cena não é mais a mesma; o sinal avisa quem pode recarregá-la
            avisar = True
        else:
            avisar = False
        for n in ("_vbuf", "_ibuf", "_ubuf", "_srb", "_pipeline", "_ubuf_m", "_srb_m", "_pipeline_m", "_ubuf_d", "_srb_d", "_pip_fill", "_pip_mask", "_pip_ring", "_pip_id", "_ubuf_id", "_sbuf_id", "_srb_id"):
            o = getattr(self, n, None)
            if o is not None:
                o.deleteLater()
            setattr(self, n, None)
        self._rhi_antigo, self._pronto, self._malha_nova, self._cap_id = None, False, True, 0
        if avisar:
            self.contexto_perdido.emit()

    def releaseResources(self) -> None:
        self._liberar_recursos()

    def _criar_pipeline_malha(self, rhi) -> None:
        self._ubuf_m = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, 80)
        self._ubuf_m.create()
        self._srb_m = rhi.newShaderResourceBindings()
        self._srb_m.setBindings([
            QRhiShaderResourceBinding.uniformBuffer(0, QRhiShaderResourceBinding.VertexStage, self._ubuf_m)
        ])
        self._srb_m.create()
        pipe = rhi.newGraphicsPipeline()
        pipe.setShaderStages([
            QRhiShaderStage(QRhiShaderStage.Vertex, self._carregar("malha.vert.qsb")),
            QRhiShaderStage(QRhiShaderStage.Fragment, self._carregar("malha.frag.qsb")),
        ])
        camada = QRhiVertexInputLayout()
        camada.setBindings([QRhiVertexInputBinding(BYTES_VERTICE_MALHA)])
        camada.setAttributes([
            QRhiVertexInputAttribute(0, 0, QRhiVertexInputAttribute.Float3, 0),
            QRhiVertexInputAttribute(0, 1, QRhiVertexInputAttribute.Float3, 12),
            QRhiVertexInputAttribute(0, 2, QRhiVertexInputAttribute.UNormByte4, 24),
        ])
        pipe.setVertexInputLayout(camada)
        pipe.setShaderResourceBindings(self._srb_m)
        pipe.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
        pipe.setSampleCount(self.sampleCount())
        pipe.setDepthTest(True)
        pipe.setDepthWrite(True)  # sem descarte de faces de trás (cullMode padrão = nenhum)
        pipe.create()
        self._pipeline_m = pipe
        self._criar_pipelines_destaque(rhi, camada)

    def _criar_pipelines_destaque(self, rhi, camada) -> None:
        """Preenchimento (testa a profundidade), máscara de estêncil e contorno (sem profundidade, fora da máscara)."""
        self._passo_d = -(-112 // rhi.ubufAlignment()) * rhi.ubufAlignment()  # 1 bloco por desenho (offset dinâmico)
        self._ubuf_d = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, 9 * self._passo_d)
        self._ubuf_d.create()
        self._srb_d = rhi.newShaderResourceBindings()
        self._srb_d.setBindings([QRhiShaderResourceBinding.uniformBufferWithDynamicOffset(
            0, QRhiShaderResourceBinding.VertexStage, self._ubuf_d, 112)])
        self._srb_d.create()
        P = QRhiGraphicsPipeline
        for nome, profundidade, estencil, cor in (("_pip_fill", True, None, True), ("_pip_mask", False, P.Always, False),
                                                  ("_pip_ring", False, P.NotEqual, True)):
            pipe = rhi.newGraphicsPipeline()
            pipe.setShaderStages([
                QRhiShaderStage(QRhiShaderStage.Vertex, self._carregar("destaque.vert.qsb")),
                QRhiShaderStage(QRhiShaderStage.Fragment, self._carregar("destaque.frag.qsb")),
            ])
            pipe.setVertexInputLayout(camada)
            pipe.setShaderResourceBindings(self._srb_d)
            pipe.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
            pipe.setSampleCount(self.sampleCount())
            pipe.setDepthTest(profundidade)
            pipe.setDepthOp(P.LessOrEqual)  # o preenchimento cai sobre os mesmos pixels do desenho normal
            pipe.setDepthWrite(False)
            if estencil is not None:
                op = P.StencilOpState()
                op.compareOp, op.passOp = estencil, (P.Replace if estencil == P.Always else P.Keep)
                pipe.setStencilTest(True)
                pipe.setStencilFront(op), pipe.setStencilBack(op)
                pipe.setStencilReadMask(0xFF), pipe.setStencilWriteMask(0xFF)
                pipe.setFlags(P.UsesStencilRef)
            if not cor:
                sem_cor = P.TargetBlend()
                sem_cor.colorWrite = P.ColorMask(0)
                pipe.setTargetBlends([sem_cor])
            pipe.create()
            setattr(self, nome, pipe)
        self._criar_pipeline_id(rhi, camada)

    def _criar_pipeline_id(self, rhi, camada) -> None:
        """Passe de ID (1 desenho por lote, id do candidato por gl_PrimitiveID). Se a placa não o aceita
        (sem buffer de armazenamento ou gl_PrimitiveID), `_pip_id` fica None e o pick volta às caixas."""
        try:
            self._cap_id = 0
            self._recursos_id(rhi, 1, 1)
            pipe = rhi.newGraphicsPipeline()
            pipe.setShaderStages([QRhiShaderStage(QRhiShaderStage.Vertex, self._carregar("id.vert.qsb")),
                                  QRhiShaderStage(QRhiShaderStage.Fragment, self._carregar("id.frag.qsb"))])
            pipe.setVertexInputLayout(camada)
            pipe.setShaderResourceBindings(self._srb_id)
            pipe.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
            pipe.setSampleCount(self.sampleCount())
            pipe.setDepthTest(True)
            pipe.setDepthWrite(True)
            pipe.setFlags(QRhiGraphicsPipeline.UsesScissor)
            if not pipe.create():
                raise RuntimeError("create() falhou")
            self._pip_id = pipe
        except Exception as exc:
            self._falhou_id(exc)

    def _desenhar_destaque(self, cb, tam) -> None:
        """Só com destaque: preenchimento nas partes visíveis, máscara da silhueta e contorno por cima de tudo."""
        alvo = np.array([g.encode("ascii") for g in self._destaque], dtype="S22")
        sel = [(e, o) for e in self._lotes if e["vbuf"] is not None
               for o in e["lote"].objetos[np.isin(e["lote"].objetos["guid"], alvo)]]
        cb.setViewport(QRhiViewport(0, 0, tam.width(), tam.height()))
        for pipe, ref, blocos in ((self._pip_fill, 0, (0,)), (self._pip_mask, 1, (0,)), (self._pip_ring, 1, range(1, 9))):
            cb.setGraphicsPipeline(pipe)
            for b in blocos:  # contorno = 8 cópias da peça deslocadas; só aparecem fora da máscara
                cb.setShaderResources(self._srb_d, 1, (0, b * self._passo_d))
                cb.setStencilRef(ref)
                for e, o in sel:
                    cb.setVertexInput(0, [(e["vbuf"], 0)], e["ibuf"], 0, QRhiCommandBuffer.IndexUInt32)
                    cb.drawIndexed(int(o["n_indices"]), 1, int(o["primeiro_indice"]), 0, 0)

    def _enviar_um_lote(self, rub) -> bool:
        """Cria os 2 buffers do primeiro lote ainda não enviado. Devolve True se enviou."""
        e = next((x for x in self._lotes if x["vbuf"] is None), None)
        if e is None:
            return False
        rhi, lote = self.rhi(), e["lote"]
        v, i = lote.vertices.tobytes(), lote.indices.tobytes()
        e["vbuf"] = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.VertexBuffer, len(v))
        e["vbuf"].create()
        e["ibuf"] = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.IndexBuffer, len(i))
        e["ibuf"].create()
        rub.uploadStaticBuffer(e["vbuf"], 0, len(v), v)
        rub.uploadStaticBuffer(e["ibuf"], 0, len(i), i)
        self._buffers_criados += 2
        if self._liberar:
            vazio = np.empty(0, dtype=lote.vertices.dtype), np.empty(0, dtype=lote.indices.dtype)
            e["lote"], e["livre"] = replace(lote, vertices=vazio[0], indices=vazio[1]), True
        return True

    def _carregar(self, nome: str) -> QShader:
        sh = QShader.fromSerialized((SHADERS / nome).read_bytes())
        if not sh.isValid():
            raise RuntimeError(f"shader inválido: {nome}")
        return sh

    def _subir_malha(self, rub) -> None:
        rhi = self.rhi()
        for b in (self._vbuf, self._ibuf):
            if b is not None:
                b.deleteLater()
        self._vbuf = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.VertexBuffer, self._vertices.nbytes)
        self._vbuf.create()
        self._ibuf = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.IndexBuffer, self._indices.nbytes)
        self._ibuf.create()
        rub.uploadStaticBuffer(self._vbuf, 0, self._vertices.nbytes, self._vertices.tobytes())
        rub.uploadStaticBuffer(self._ibuf, 0, self._indices.nbytes, self._indices.tobytes())
        self._n_indices = int(self._indices.size)
        self._malha_nova = False

    def render(self, cb) -> None:
        rhi = self.rhi()
        rub = rhi.nextResourceUpdateBatch()
        tam = self.renderTarget().pixelSize()
        self.camera.proporcao = max(tam.width(), 1) / max(tam.height(), 1)
        if not self._cubo:
            self._render_lotes(cb, rub, rhi, tam)
            return
        if self._malha_nova:
            self._subir_malha(rub)
        proj = QMatrix4x4(self.camera.matriz_projecao().flatten().tolist())
        vista = QMatrix4x4(self.camera.matriz_vista().flatten().tolist())
        modelo = QMatrix4x4()
        modelo.rotate(self._angulo, 0.3, 1.0, 0.2)  # igual a _matriz_modelo (usada no pick)
        mvp = rhi.clipSpaceCorrMatrix() * proj * vista * modelo
        dados = np.array(mvp.data(), dtype=np.float32)  # coluna a coluna, como o GLSL espera
        rub.updateDynamicBuffer(self._ubuf, 0, 64, dados.tobytes())

        cb.beginPass(self.renderTarget(), QColor(30, 30, 40), QRhiDepthStencilClearValue(1.0, 0), rub)
        cb.setGraphicsPipeline(self._pipeline)
        cb.setViewport(QRhiViewport(0, 0, tam.width(), tam.height()))
        cb.setShaderResources()
        cb.setVertexInput(0, [(self._vbuf, 0)], self._ibuf, 0, QRhiCommandBuffer.IndexUInt32)
        cb.drawIndexed(self._n_indices)
        cb.endPass()

    def _render_lotes(self, cb, rub, rhi, tam) -> None:
        self._enviar_um_lote(rub)
        if any(e["vbuf"] is None for e in self._lotes):
            self.update()  # ainda há lotes na espera: o próximo vai no quadro seguinte
        cam = self.camera
        if self._caixa is not None:  # perto/longe a cada quadro (V4)
            raio = float(np.linalg.norm(self._caixa[1] - self._caixa[0])) / 2
            centro = (self._caixa[0] + self._caixa[1]) / 2  # B-1: distância ao centro da cena, não ao alvo
            cam.longe = (float(np.linalg.norm(cam.posicao - centro)) + raio) * 1.1
            cam.perto = max(cam.longe / 10000.0, 0.05)
        proj = QMatrix4x4(cam.matriz_projecao().flatten().tolist())
        vista = QMatrix4x4(cam.matriz_vista().flatten().tolist())
        mvp = rhi.clipSpaceCorrMatrix() * proj * vista
        luz = np.append(cam.eixos()[2], 0.0).astype(np.float32)  # direção em que a câmera olha
        rub.updateDynamicBuffer(self._ubuf_m, 0, 64, np.array(mvp.data(), dtype=np.float32).tobytes())
        rub.updateDynamicBuffer(self._ubuf_m, 64, 16, luz.tobytes())
        if self._destaque:  # bloco 0 = preenchimento; 1..8 = contorno nas 8 direções, ESPESSURA px de afastamento
            blocos = np.zeros((9, self._passo_d // 4), dtype=np.float32)
            blocos[:, :16], blocos[:, 16:20] = np.array(mvp.data(), dtype=np.float32), luz
            blocos[0, 20:23] = COR_DESTAQUE
            esp = np.array((2 * ESPESSURA_CONTORNO_PX / max(tam.width(), 1), 2 * ESPESSURA_CONTORNO_PX / max(tam.height(), 1)))
            for k, d in enumerate(((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)), 1):
                blocos[k, 20:24], blocos[k, 24:26] = (*COR_CONTORNO, 1.0), esp * d
            rub.updateDynamicBuffer(self._ubuf_d, 0, blocos.nbytes, blocos.tobytes())
        if self._id_trabalho is not None and self._passe_id(cb, rub, rhi, tam, np.array(mvp.data(), dtype=np.float32)) is not False:
            return
        cb.beginPass(self.renderTarget(), QColor(30, 30, 40), QRhiDepthStencilClearValue(1.0, 0), rub)
        cb.setGraphicsPipeline(self._pipeline_m)
        cb.setViewport(QRhiViewport(0, 0, tam.width(), tam.height()))
        cb.setShaderResources()
        for e in self._lotes:  # uma chamada de desenho por lote
            if e["vbuf"] is not None:
                cb.setVertexInput(0, [(e["vbuf"], 0)], e["ibuf"], 0, QRhiCommandBuffer.IndexUInt32)
                cb.drawIndexed(e["n_idx"])
        if self._destaque:
            self._desenhar_destaque(cb, tam)
        cb.endPass()

    @staticmethod
    def _erro_id(o: str):
        raise RuntimeError(f"create() falhou: {o}")

    def _falhou_id(self, exc) -> None:
        """A placa não aceita o passe de ID: o pick volta às caixas e avisa uma vez só por widget."""
        self._pip_id = None
        if not self._avisou_id:
            self._avisou_id = True
            log.warning("pick por pixel indisponível nesta placa, usando as caixas: %s", exc)

    def _recursos_id(self, rhi, n_faixas: int, n_lotes: int) -> None:
        """Buffers do passe de ID (1 bloco de uniforme por lote, 1 faixa de 16 B por candidato) e seus bindings."""
        for o in (self._ubuf_id, self._sbuf_id, self._srb_id):
            if o is not None:
                o.deleteLater()
        self._cap_id = n_faixas
        self._ubuf_id = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, n_lotes * self._passo_d)
        self._ubuf_id.create() or self._erro_id("buffer de uniforme")
        self._sbuf_id = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.StorageBuffer, n_faixas * 16)  # Dynamic: reescrito a cada clique
        self._sbuf_id.create() or self._erro_id("buffer de armazenamento")
        self._srb_id = rhi.newShaderResourceBindings()
        S = QRhiShaderResourceBinding
        self._srb_id.setBindings([
            S.uniformBufferWithDynamicOffset(0, S.StageFlag.VertexStage | S.StageFlag.FragmentStage, self._ubuf_id, 80),
            S.bufferLoad(1, S.StageFlag.FragmentStage, self._sbuf_id)])
        self._srb_id.create() or self._erro_id("bindings")
        self._n_lotes_id = n_lotes

    def _passe_id(self, cb, rub, rhi, tam, mvp) -> None:
        """Só no pick: cada lote num desenho só; o fragmento acha o candidato do triângulo (busca nas faixas)."""
        trabalho, (px, py) = [(e, f) for e, f in self._id_trabalho[1] if len(f)], self._id_trabalho[2]
        faixas = np.concatenate([f for _, f in trabalho]) if trabalho else np.zeros((1, 4), np.uint32)
        if self._cap_id < len(faixas) or self._n_lotes_id < len(trabalho):
            try:
                self._recursos_id(rhi, max(len(faixas), 2 * self._cap_id), max(len(trabalho), 2 * self._n_lotes_id))
            except Exception as exc:  # o quadro sai normal; pick_objeto vê _pip_id None e usa as caixas
                self._falhou_id(exc)
                return False
        blocos = np.zeros((len(trabalho), self._passo_d // 4), dtype=np.uint32)
        blocos[:, :16] = mvp.view(np.uint32)
        ini = 0
        for b, (_, f) in zip(blocos, trabalho):
            b[16], b[17], ini = ini, ini + len(f), ini + len(f)
        rub.updateDynamicBuffer(self._ubuf_id, 0, blocos.nbytes, blocos.tobytes())
        rub.updateDynamicBuffer(self._sbuf_id, 0, faixas.nbytes, faixas.tobytes())
        cb.beginPass(self.renderTarget(), QColor(0, 0, 0), QRhiDepthStencilClearValue(1.0, 0), rub)
        cb.setGraphicsPipeline(self._pip_id)
        cb.setViewport(QRhiViewport(0, 0, tam.width(), tam.height()))
        x0, y0 = max(px - 3, 0), max(py - 3, 0)  # só a janela 5x5 com 1 px de folga gera fragmentos (origem embaixo)
        w_, h_ = min(px + 4, tam.width()) - x0, min(py + 4, tam.height()) - y0
        cb.setScissor(QRhiScissor(x0, tam.height() - y0 - h_, w_, h_))
        for i, (e, _) in enumerate(trabalho):
            cb.setShaderResources(self._srb_id, 1, (0, i * self._passo_d))
            cb.setVertexInput(0, [(e["vbuf"], 0)], e["ibuf"], 0, QRhiCommandBuffer.IndexUInt32)
            cb.drawIndexed(e["n_idx"])
        cb.endPass()
