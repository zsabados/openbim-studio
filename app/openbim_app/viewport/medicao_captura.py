# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cache de geometria, calculo de captura e linhas 3D da medicao."""
from __future__ import annotations

import math

import numpy as np

from openbim_app.viewport import captura, captura_geometria, medicao

CENA_PEDIDOS = ("acertos", "visiveis", "geometria", "projetar")
_RAIOS_AMOSTRA_PX = (5.0, 10.0)
_MARCADOR_POR_TIPO = {
    "vertice": "quadrado",
    "intersecao": "x",
    "meio": "triangulo",
    "centro": "circulo",
    "aresta": "losango",
    "face": "cruz",
}


def cena_suportada(cena) -> bool:
    """Retorna True se a cena oferece a interface necessaria para captura 3D."""
    return cena is not None and all(hasattr(cena, nome) for nome in CENA_PEDIDOS)


def linhas_vazias() -> tuple[np.ndarray, np.ndarray]:
    """Retorna par de arrays vazios (segmentos e cores)."""
    return np.empty((0, 2, 3), dtype=float), np.empty((0, 3), dtype=float)


def _pixels_amostra(x: float, y: float) -> np.ndarray:
    """Gera 17 pixels de amostragem: cursor, 8 a 5 px e 8 a 10 px."""
    pts = [(x, y)]
    for raio in _RAIOS_AMOSTRA_PX:
        for k in range(8):
            ang = k * (math.pi / 4.0)
            pts.append((x + raio * math.cos(ang), y + raio * math.sin(ang)))
    return np.asarray(pts, dtype=float)


def _pilha_igual(a: list[captura.Captura], b: list[captura.Captura]) -> bool:
    if len(a) != len(b):
        return False
    for ca, cb in zip(a, b):
        if ca.tipo != cb.tipo or math.sqrt(sum((x - y) ** 2 for x, y in zip(ca.ponto, cb.ponto))) > 1e-9:
            return False
    return True


def _tamanho_marcador_m(
    cena, ponto: tuple[float, float, float], pos_px: tuple[float, float]
) -> tuple[float, tuple[float, float, float]]:
    o1, d1 = cena.raio(pos_px[0], pos_px[1])
    o2, d2 = cena.raio(pos_px[0] + 10.0, pos_px[1])
    o1_a, d1_a = np.asarray(o1, float), np.asarray(d1, float)
    o2_a, d2_a = np.asarray(o2, float), np.asarray(d2, float)
    if (n1 := float(np.linalg.norm(d1_a))) > 1e-12:
        d1_a = d1_a / n1
    if (n2 := float(np.linalg.norm(d2_a))) > 1e-12:
        d2_a = d2_a / n2
    dist = max(float(np.dot(np.asarray(ponto, float) - o1_a, d1_a)), 0.1)
    tam = float(np.linalg.norm((o2_a + dist * d2_a) - (o1_a + dist * d1_a)))
    if not math.isfinite(tam) or tam <= 1e-6:
        tam = 0.05
    return tam, (float(d1_a[0]), float(d1_a[1]), float(d1_a[2]))


class MotorCaptura:
    """Gerencia cache por GUID, pilha de capturas, trava de eixo e linhas 3D."""

    def __init__(self) -> None:
        self._cache_geom: dict[str, captura_geometria.GeometriaCaptura | None] = {}
        self._pilha: list[captura.Captura] = []
        self._indice_pilha = 0
        self._eixo_travado: int | None = None
        self.ponto_em_curso: tuple[float, float, float] | None = None
        self.ultima_pos_px: tuple[float, float] | None = None
        self._pos_processada_px: tuple[float, float] | None = None
        self._camera_suja = False

    def limpar_cache(self) -> None:
        """Esvazia o cache de geometria analisada por GUID."""
        self._cache_geom.clear()

    def limpar_trava(self) -> None:
        """Limpa o eixo travado e o ponto em curso."""
        self._eixo_travado = None
        self.ponto_em_curso = None

    def limpar_interacao(self) -> None:
        """Zera a pilha de capturas, posicoes, trava de eixo e ponto em curso."""
        self._pilha = []
        self._indice_pilha = 0
        self.ultima_pos_px = None
        self._pos_processada_px = None
        self._camera_suja = False
        self.limpar_trava()

    def marcar_camera_suja(self) -> bool:
        """Marca camera como suja se ja houver posicao de cursor; retorna True se marcada."""
        if self.ultima_pos_px is None:
            return False
        self._camera_suja = True
        return True

    def invalidar_lote(self, lote) -> None:
        """Remove do cache os GUIDs presentes no lote recebido."""
        for o in getattr(lote, "objetos", ()):
            g = bytes(o["guid"]).rstrip(b"\0").decode("ascii")
            self._cache_geom.pop(g, None)

    def _obter_geometria(self, cena, guid: str) -> captura_geometria.GeometriaCaptura | None:
        if guid in self._cache_geom:
            return self._cache_geom[guid]
        malha = cena.geometria(guid, captura_geometria.MAX_TRIANGULOS_CAPTURA)
        if malha is None:
            self._cache_geom[guid] = None
            return None
        geom = captura_geometria.analisar(*malha)
        res = None if geom.grande_demais else geom
        self._cache_geom[guid] = res
        return res

    def captura_atual(self) -> captura.Captura | None:
        """Retorna a captura selecionada na pilha ou None."""
        return self._pilha[self._indice_pilha % len(self._pilha)] if self._pilha else None

    def avancar_e_atualizar(
        self, cena, p0: tuple[float, float, float] | None, shift: bool
    ) -> bool:
        """Avanca a pilha circular e atualiza o ponto em curso se houver posicao."""
        if not self._pilha:
            return False
        self._indice_pilha = (self._indice_pilha + 1) % len(self._pilha)
        if self.ultima_pos_px is not None:
            self.atualizar_ponto_em_curso(cena, self.ultima_pos_px, p0, shift)
        return True

    def atualizar_ponto_em_curso(
        self, cena, pos_px: tuple[float, float], p0: tuple[float, float, float] | None, shift: bool
    ) -> None:
        """Atualiza ponto em curso considerando captura atual e trava por Shift."""
        cap = self.captura_atual()
        if p0 is None:
            self.limpar_trava()
            return
        if shift:
            if self._eixo_travado is None:
                self._eixo_travado = captura.escolher_eixo(p0, pos_px, cena.projetar)
            self.ponto_em_curso = captura.ponto_travado(p0, self._eixo_travado, cap, cena.raio(*pos_px))
        else:
            self._eixo_travado = None
            self.ponto_em_curso = cap.ponto if cap is not None else None

    def processar_posicao(
        self, cena, pos_px: tuple[float, float], p0: tuple[float, float, float] | None, shift: bool,
        escondidos=frozenset(),
    ) -> None:
        """Recalcula a pilha de capturas para o cursor e atualiza o ponto em curso."""
        acertos = [a for a in cena.acertos(_pixels_amostra(*pos_px)) if a is None or a[0] not in escondidos]
        ponto_face = acertos[0][1] if acertos and acertos[0] is not None else None
        guids = list(dict.fromkeys(item[0] for item in acertos if item is not None))
        geoms = [g for guid in guids if (g := self._obter_geometria(cena, guid)) is not None]
        if geoms or ponto_face is not None:
            pilha_nova = captura.candidatos(geoms, pos_px, cena.raio(*pos_px), ponto_face, cena.projetar, cena.visiveis)
        else:
            pilha_nova = []
        if not _pilha_igual(self._pilha, pilha_nova):
            self._indice_pilha = 0
        elif pilha_nova:
            self._indice_pilha %= len(pilha_nova)
        else:
            self._indice_pilha = 0
        self._pilha = pilha_nova
        self._pos_processada_px = pos_px
        self._camera_suja = False
        self.atualizar_ponto_em_curso(cena, pos_px, p0, shift)

    def ponto_para_clique(
        self, cena, pos_px: tuple[float, float], p0: tuple[float, float, float] | None, shift: bool,
        escondidos=frozenset(),
    ) -> tuple[float, float, float] | None:
        """Garante captura atualizada no pixel do clique e retorna o ponto ativo."""
        self.ultima_pos_px = pos_px
        mudou_pos = (
            self._pos_processada_px is None
            or math.hypot(pos_px[0] - self._pos_processada_px[0], pos_px[1] - self._pos_processada_px[1]) > 1e-6
        )
        if self._camera_suja or mudou_pos:
            self.processar_posicao(cena, pos_px, p0, shift, escondidos)
        else:
            self.atualizar_ponto_em_curso(cena, pos_px, p0, shift)
        if p0 is not None:
            return self.ponto_em_curso
        cap = self.captura_atual()
        return cap.ponto if cap is not None else None

    def linhas(
        self, cena, pontos: list[tuple[float, float, float]], em_curso: bool
    ) -> tuple[np.ndarray, np.ndarray]:
        """Retorna segmentos (N, 2, 3) e cores (N, 3) da medida e do marcador."""
        previa = self.ponto_em_curso if em_curso else None
        seg, cor = medicao.linhas(pontos, previa, self._eixo_travado)
        cap = self.captura_atual()
        if cap is not None and self.ultima_pos_px is not None:
            tam_m, direcao = _tamanho_marcador_m(cena, cap.ponto, self.ultima_pos_px)
            seg_m, cor_m = medicao.marcador(_MARCADOR_POR_TIPO.get(cap.tipo, "quadrado"), cap.ponto, tam_m, direcao)
            if len(seg_m) > 0:
                seg = np.vstack((seg, seg_m)) if len(seg) > 0 else seg_m
                cor = np.vstack((cor, cor_m)) if len(cor) > 0 else cor_m
        return seg[:medicao.MAX_SEGMENTOS], cor[:medicao.MAX_SEGMENTOS]
