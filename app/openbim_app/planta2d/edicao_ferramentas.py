# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barras de opcoes e ferramentas 2D de edicao (F2-S09-UI): MM, CC, RR, MI, AL, TR."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QWidget

from openbim_app import edicao as ED, esquadrias as ES, estrutura as ET, opcoes_v4, paredes as PA, pisos as PI, unidades
from openbim_app.planta2d import leve, selecao2d, snaps2d
from openbim_app.planta2d.vista import lados_peca
from openbim_app.planta2d.ferramentas import FerramentaPontos2D, PecasDaCamada, desl_xy
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.viewport.parede_controle import DesenhoMover
from openbim_app.viewport.parede_desenho import DesenhoParede

_LETRAS = {Qt.Key_E: "E", Qt.Key_M: "M", Qt.Key_I: "I", Qt.Key_P: "P", Qt.Key_C: "C", Qt.Key_L: "L"}
_MODS_TEXTO = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
_TEXTO_ANG = frozenset("0123456789,.+-")
_ERROS_EDICAO = (ED.EdicaoInvalida, ED.MoverInvalido, PA.ParedeInvalida, ES.EsquadriaInvalida, ET.EstruturaInvalida, PI.PisoInvalido)


class BarraOpcoesMover(QWidget):
    """Opcoes da ferramenta Mover: Restringir (ortogonal) e Desconectar."""

    mudou = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesMover")
        self._ck_restringir = QCheckBox(self.tr("Restringir"))
        self._ck_desconectar = QCheckBox(self.tr("Desconectar"))
        lay = QHBoxLayout(self)
        lay.addWidget(self._ck_restringir)
        lay.addWidget(self._ck_desconectar)
        self._pilula = opcoes_v4.estilo_barra_opcoes(
            self, "mm", self.tr("Mover"),
            dica=self.tr("Clique no ponto de origem ou digite a distância · Esc cancela"),
        )
        self._ck_restringir.toggled.connect(lambda _v: self.mudou.emit())
        self._ck_desconectar.toggled.connect(lambda _v: self.mudou.emit())

    def restringir(self) -> bool:
        return self._ck_restringir.isChecked()

    def definir_restringir(self, ligado: bool) -> None:
        self._ck_restringir.setChecked(bool(ligado))

    def desconectar(self) -> bool:
        return self._ck_desconectar.isChecked()

    def definir_desconectar(self, ligado: bool) -> None:
        self._ck_desconectar.setChecked(bool(ligado))


class BarraOpcoesEspelhar(QWidget):
    """Opcoes da ferramenta Espelhar: Copiar."""

    mudou = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesEspelhar")
        self._ck_copiar = QCheckBox(self.tr("Copiar"))
        lay = QHBoxLayout(self)
        lay.addWidget(self._ck_copiar)
        self._pilula = opcoes_v4.estilo_barra_opcoes(
            self, "mi", self.tr("Espelhar"),
            dica=self.tr("Clique em dois pontos para definir o eixo · Esc cancela"),
        )
        self._ck_copiar.toggled.connect(lambda _v: self.mudou.emit())

    def copiar(self) -> bool:
        return self._ck_copiar.isChecked()

    def definir_copiar(self, ligado: bool) -> None:
        self._ck_copiar.setChecked(bool(ligado))


def _emitir_aviso(lig, texto="", ms=0) -> None:
    if (v := getattr(lig, "_v", None)) is not None:
        v.aviso_estado.emit(texto, ms)


def _executar_edicao(lig, on_aplicado, fn, tr):
    try:
        res = fn()
    except ModeloOcupado:
        _emitir_aviso(lig, tr("Modelo ocupado, tente novamente"), 4000)
        return False
    except _ERROS_EDICAO as exc:
        _emitir_aviso(lig, str(exc), 4000)
        return False
    if res is not None and on_aplicado is not None:
        resumo = res.resumo if hasattr(res, "resumo") else res
        if resumo is not None:
            on_aplicado(resumo)
    return True


def alvos_previa(f, guids) -> dict:
    """{guid: eixo | None} do que anda junto: portas/janelas da parede; sozinhas, so correm no eixo dela."""
    out = dict.fromkeys(guids)
    for g in guids:
        e = f.by_guid(g)
        for rel in getattr(e, "HasOpenings", None) or ():
            for enche in rel.RelatedOpeningElement.HasFillings:
                out[enche.RelatedBuildingElement.GlobalId] = None
    for g in guids:
        if f.by_guid(g).is_a() in ("IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase"):
            d = ES._analisar(f, g)[1]
            if d is not None and d[3].GlobalId not in guids:
                out[g] = tuple(float(v) for v in ES._eixo_mundo_parede(d[4]))
    return out


def _ler_alvos(sessao, guids) -> dict:
    try:
        with sessao.ler(espera=0.2) as f:
            return alvos_previa(f, guids)
    except (ModeloOcupado, RuntimeError):
        return dict.fromkeys(guids)


def linhas_pecas(camada, guids) -> list:
    presentes = camada.guids()
    return [lado for g in guids if g in presentes for lado in lados_peca(camada.peca(g))]


def _previa_transformada(camada, alvos, fn) -> list:
    """[("previa", linhas)] com cada ponto passado por fn(x, y, eixo)."""
    presentes = camada.guids()
    linhas = [(*fn(x0, y0, eixo), *fn(x1, y1, eixo))
              for g, eixo in alvos.items() if g in presentes
              for x0, y0, x1, y1 in lados_peca(camada.peca(g))]
    return [("previa", linhas)] if linhas else []


def _vetor_previa(desenho):
    """Deslocamento que o clique (ou o Enter, se ha valor digitado) aplicaria agora, ou None."""
    if (f := desenho.fantasma()) is None:
        return None
    fim = f[1]
    if (desenho.texto_digitado or desenho.texto_angulo) and (fim := desenho._ponto_enter(fim)) is None:
        return None
    vx, vy = float(fim[0] - f[0][0]), float(fim[1] - f[0][1])
    return (vx, vy) if math.hypot(vx, vy) >= 1e-6 else None


def _previa_deslocada(camada, alvos, desenho) -> list:
    if (v := _vetor_previa(desenho)) is None:
        return []
    vx, vy = v

    def fn(x, y, eixo):
        if eixo is None:
            return (x + vx, y + vy)
        ds = vx * eixo[0] + vy * eixo[1]
        return (x + ds * eixo[0], y + ds * eixo[1])

    return _previa_transformada(camada, alvos, fn)


class FerramentaMover2D(FerramentaPontos2D):
    """Mover 2D reusando FerramentaPontos2D + DesenhoMover, ligado ao Restringir de BarraOpcoesMover."""

    def __init__(self, ligacao, desenho, despachar, barra=None, parent=None, *, guids=(), sessao=None):
        super().__init__(ligacao, desenho, despachar, None, parent)
        self._barra = barra
        self._alvos = _ler_alvos(sessao, tuple(guids)) if sessao is not None else dict.fromkeys(guids)
        if barra is not None:
            barra.mudou.connect(self._ao_mudar_barra)
            desenho.ortogonal(barra.restringir())

    def previa(self):
        if not getattr(self._lig.widget, "corte", False):
            return _previa_deslocada(self._lig.camada, self._alvos, self.desenho)
        v = _vetor_previa(self.desenho)
        return [] if v is None else [("previa", self._lig.fantasma(tuple(self._alvos), *v))]

    def cartao_info(self):
        d = self.desenho
        if not getattr(self._lig.widget, "corte", False) or d.texto_digitado or d.texto_angulo or (f := d.fantasma()) is None:
            return super().cartao_info()
        return (self._lig.cartao(f[1][0] - f[0][0], f[1][1] - f[0][1]), False)

    def _resolver(self, x, y, shift):
        r = super()._resolver(x, y, shift)
        ini, w = self.desenho._inicio, self._lig.widget
        if not getattr(w, "corte", False) or shift or ini is None or r.snap is not None or r.bloqueado:
            return r
        dx, dy = w.reto(r.ponto[0] - ini[0], r.ponto[1] - ini[1])
        return r._replace(ponto=(float(ini[0]) + dx, float(ini[1]) + dy))

    def dica(self) -> None:
        self._aviso(self.tr("Clique o destino (Shift ortogonal, digite a distância)") if self.desenho._inicio is not None
                    else self.tr("Clique o ponto base do movimento"))

    def _restringir(self) -> bool:
        return bool(self._barra is not None and self._barra.restringir())

    def _ao_mudar_barra(self) -> None:
        if self._ativa:
            self.desenho.ortogonal(self._restringir())
            self._lig.widget.update()

    def mouse_mover(self, x, y, shift=False) -> None:
        super().mouse_mover(x, y, bool(shift) or self._restringir())

    def mouse_clicar(self, x, y, shift=False) -> None:
        super().mouse_clicar(x, y, bool(shift) or self._restringir())

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if tecla in (Qt.Key_Return, Qt.Key_Enter):
            self.desenho.ortogonal(self._restringir())
        return super().tecla(tecla, texto, mods)


class FerramentaCopiar2D(FerramentaPontos2D):
    """Copiar (CC): 2 cliques (base -> destino) ou distancia + Tab + angulo + Enter -> edicao.copiar."""

    def __init__(self, ligacao, sessao, historico, guids, simbolo="m", on_aplicado=None, parent=None):
        self._sessao = sessao
        self._historico = historico
        self._guids = tuple(guids)
        self._on_aplicado = on_aplicado
        super().__init__(ligacao, DesenhoMover(0.0, simbolo), self._despachar_copiar, None, parent)
        self._alvos = _ler_alvos(sessao, self._guids)

    def previa(self):
        return _previa_deslocada(self._lig.camada, self._alvos, self.desenho)

    def dica(self) -> None:
        msg = (self.tr("Clique o destino da cópia (digite distância, Tab ângulo, Enter)")
               if self.desenho._inicio is not None else self.tr("Clique o ponto base da cópia"))
        self._aviso(msg)

    def _despachar_copiar(self) -> None:
        pend = list(self.desenho.vetores_pedidos)
        self.desenho.paredes_pedidas.clear()
        if not pend:
            self.dica()
            return
        ok = _executar_edicao(
            self._lig, self._on_aplicado,
            lambda: ED.copiar(self._sessao, self._historico, self._guids, pend[0]), self.tr,
        )
        if ok:
            self.parar()
        else:
            self.encerrar_cadeia()


class FerramentaPontosDesenho2D(FerramentaPontos2D):
    """MM e CC de desenho 2D: base e destino (ou distancia + Tab + angulo), despacha um vetor (x, y) e sai."""

    def __init__(self, ligacao, copiar, despachar, simbolo="m", parent=None):
        super().__init__(ligacao, DesenhoMover(0.0, simbolo), self._enviar, None, parent)
        self._copiar, self._acao = copiar, despachar
        self.snaps.pecas = ligacao.widget.pecas_snap()

    def previa(self):
        if (v := _vetor_previa(self.desenho)) is None:
            return []
        w = self._lig.widget
        por = w._indice_des().por
        return [("previa", [lado for g in w.desenhos_selecionados() for lado in por[g] + (*v, *v)])]

    def dica(self) -> None:
        if self.desenho._inicio is None:
            self._aviso(self.tr("Clique o ponto base da cópia") if self._copiar else self.tr("Clique o ponto base do movimento"))
        else:
            self._aviso(self.tr("Clique o destino (Shift ortogonal, digite a distância)"))

    def _enviar(self) -> None:
        pend = list(self.desenho.vetores_pedidos)
        self.desenho.paredes_pedidas.clear()
        if not pend:
            self.dica()
            return
        self.parar()  # antes de gravar: parar limpa a barra de estado, onde sai o aviso de erro
        self._acao(pend[0][:2])


class _BaseFerramentaEdicao2D(QObject):
    """Base enxuta para ferramentas 2D de edicao com snaps, guias, aviso e Esc."""

    def __init__(self, ligacao, sessao, historico, on_aplicado=None, parent=None):
        super().__init__(parent)
        self._lig = ligacao
        self._sessao = sessao
        self._historico = historico
        self._on_aplicado = on_aplicado
        ativos = getattr(ligacao.widget, "snaps_ativos", lambda: None)()
        self.snaps = snaps2d.SnapsPlanta(PecasDaCamada(ligacao.camada), ativos=ativos)
        self._ativa = True
        self._mundo = None
        self._cursor = None
        self._snap = None
        self._bloqueado = False

    def _desl(self) -> tuple[float, float]:
        return desl_xy(self._lig)

    def _notificar_snap(self) -> None:
        fn = getattr(self._lig.widget, "notificar_snap", None)
        if fn is None:
            return
        if self._snap is not None:
            fn(self._snap.tipo, bool(self.snaps.letra))
        elif self.snaps.letra:
            fn(snaps2d.LETRAS[self.snaps.letra], True)
        else:
            fn(None, False)

    def ativa(self) -> bool:
        return self._ativa

    def espera_ponto(self) -> bool:
        return self._ativa

    def tecla_snap(self, letra) -> bool:
        if not self._ativa:
            return False
        ok = self.snaps.definir_letra(letra)
        self._notificar_snap()
        return ok

    def ponto_cursor(self):
        return self._cursor or self._mundo

    def cartao_info(self):
        return ("", False)

    def indicador(self):
        if self._snap is not None:
            return (self._snap.tipo, tuple(float(v) for v in self._snap.ponto[:2]))
        return ("bloqueado", self._mundo) if self._bloqueado and self._mundo is not None else None

    def guias(self):
        if not self._ativa or self._mundo is None:
            return ()
        return self.snaps.guias_alinhamento(
            self._mundo, self._lig.widget.metros_por_px(), inicio=self._inicio_guia(), snap=self._snap,
        )

    def _inicio_guia(self):
        return None

    def _resolver(self, x, y, shift, inicio=None):
        self._mundo = (float(x), float(y))
        self.snaps.ocultos = set(self._lig.widget.escondidos())
        r = self.snaps.resolver(self._mundo, self._lig.widget.metros_por_px(), inicio=inicio, shift=bool(shift))
        self._bloqueado = bool(r.bloqueado)
        return r

    def _aviso(self, texto="", ms=0) -> None:
        _emitir_aviso(self._lig, texto, ms)

    def _ponto_livre_ou_snap(self, r):
        return (float(r.ponto[0]), float(r.ponto[1])) if r.ponto is not None else self._mundo

    def mouse_duplo(self, x, y, shift=False) -> None:
        pass

    def encerrar_cadeia(self) -> None:
        self._snap = None
        self._lig.widget.update()

    def parar(self) -> None:
        if not self._ativa:
            return
        self._ativa, self._snap, self._bloqueado = False, None, False
        self.snaps.limpar_letra()
        self._notificar_snap()
        self._lig.definir_ferramenta(None)
        self._aviso()
        if (v := getattr(self._lig, "_v", None)) is not None:
            v.ferramenta_mudou.emit("selecionar")
        self._lig.widget.update()


class FerramentaGirar2D(_BaseFerramentaEdicao2D):
    """Girar (RR): clique centro + 2 cliques de angulo (ou digitar angulo em graus + Enter) -> edicao.girar."""

    def __init__(self, ligacao, sessao, historico, guids, on_aplicado=None, parent=None):
        super().__init__(ligacao, sessao, historico, on_aplicado, parent)
        self._guids = tuple(guids)
        self._alvos = _ler_alvos(sessao, self._guids)
        self._centro = None
        self._ref = None
        self._texto = ""

    def _inicio_guia(self):
        return self._centro

    def _angulo_digitado(self):
        if not self._texto:
            return None
        try:
            a = float(self._texto.replace(",", "."))
        except ValueError:
            return None
        return a if math.isfinite(a) else None

    def _texto_invalido(self) -> bool:
        return bool(self._texto) and self._angulo_digitado() is None

    def cartao_info(self):
        if self._texto_invalido():
            return (self._texto, True)
        if self._texto:
            return (f"{self._texto}°", False)
        if (ang := self._angulo_previa()) is not None:
            return (f"{format(round(math.degrees(ang), 1), 'g')}°", False)
        return ("", False)

    def _angulo_previa(self):
        """Angulo (rad) que o Enter/clique aplicaria agora, ou None."""
        if self._centro is None:
            return None
        if self._texto:
            a = self._angulo_digitado()
            return None if a is None else math.radians(a)
        if self._ref is None or self._cursor is None:
            return None
        cx, cy = self._centro
        a0 = math.atan2(self._ref[1] - cy, self._ref[0] - cx)
        a1 = math.atan2(self._cursor[1] - cy, self._cursor[0] - cx)
        return math.atan2(math.sin(a1 - a0), math.cos(a1 - a0))

    def previa(self):
        if not (ang := self._angulo_previa()) or any(self._alvos.values()):  # porta sozinha: o motor recusa
            return []
        ca, sa = math.cos(ang), math.sin(ang)
        return _previa_transformada(self._lig.camada, self._alvos, lambda x, y, _e: ED._rot2d((x, y), self._centro, ca, sa))

    def comandos(self):
        if self._centro is None or self._cursor is None:
            return []
        linhas = [(*self._centro, *self._cursor)]
        if self._ref is not None:
            linhas.append((*self._centro, *self._ref))
        return [("fantasma", linhas)]

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift, inicio=self._centro)
        self._snap = r.snap
        self._cursor = self._ponto_livre_ou_snap(r)
        self._notificar_snap()
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift, inicio=self._centro)
        if r.bloqueado:
            self._snap = None
            self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)
            self._notificar_snap()
            self._lig.widget.update()
            return
        self._snap = r.snap
        pt = self._ponto_livre_ou_snap(r)
        self.snaps.clique(r)
        self._notificar_snap()
        if self._centro is None:
            self._centro = self._cursor = pt
            self._texto = ""
            self.dica()
            self._lig.widget.update()
            return
        if math.hypot(pt[0] - self._centro[0], pt[1] - self._centro[1]) < 1e-6:
            return
        if self._ref is None:
            self._ref = self._cursor = pt
            self._texto = ""
            self.dica()
            self._lig.widget.update()
            return
        cx, cy = self._centro
        a0 = math.atan2(self._ref[1] - cy, self._ref[0] - cx)
        a1 = math.atan2(pt[1] - cy, pt[0] - cx)
        self._executar_rotacao(math.atan2(math.sin(a1 - a0), math.cos(a1 - a0)))

    def _executar_rotacao(self, angulo_rad: float) -> None:
        dx, dy = self._desl()
        centro_m = (self._centro[0] + dx, self._centro[1] + dy)
        ok = _executar_edicao(
            self._lig, self._on_aplicado,
            lambda: ED.girar(self._sessao, self._historico, self._guids, centro_m, angulo_rad), self.tr,
        )
        if ok:
            self.parar()
        else:
            self.encerrar_cadeia()

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            if self.snaps.letra:
                self.snaps.limpar_letra()
            elif self._texto:
                self._texto = ""
            elif self._ref is not None:
                self._ref = None
            elif self._centro is not None:
                self._centro = None
            else:
                self.parar()
                return True
            self._snap = None
            self._notificar_snap()
            self.dica()
            self._lig.widget.update()
            return True
        if tecla in _LETRAS and not mods & _MODS_TEXTO:
            self.tecla_snap(_LETRAS[tecla])
            self._lig.widget.update()
            return True
        if self._centro is not None and not mods & _MODS_TEXTO:
            if tecla in (Qt.Key_Return, Qt.Key_Enter):
                if (ang := self._angulo_digitado()) is not None:
                    self._executar_rotacao(math.radians(ang))
                return True
            if tecla == Qt.Key_Backspace:
                self._texto = self._texto[:-1]
                self._lig.widget.update()
                return True
            if texto and all(c in _TEXTO_ANG for c in texto):
                self._texto += texto
                self._lig.widget.update()
                return True
        return False

    def encerrar_cadeia(self) -> None:
        self._centro = self._ref = None
        self._texto = ""
        super().encerrar_cadeia()

    def dica(self) -> None:
        if self._centro is None:
            self._aviso(self.tr("Clique o centro de rotação"))
        elif self._ref is None:
            self._aviso(self.tr("Clique o ponto inicial ou digite o ângulo (°) + Enter"))
        else:
            self._aviso(self.tr("Clique o ponto final ou digite o ângulo (°) + Enter"))


class FerramentaEspelhar2D(_BaseFerramentaEdicao2D):
    """Espelhar (MI): 2 cliques definindo eixo (com fantasma) -> edicao.espelhar(..., copiar=barra.copiar())."""

    def __init__(self, ligacao, sessao, historico, guids, barra=None, on_aplicado=None, parent=None):
        super().__init__(ligacao, sessao, historico, on_aplicado, parent)
        self._guids = tuple(guids)
        self._alvos = _ler_alvos(sessao, self._guids)
        self._barra = barra
        self._p1 = None

    def _inicio_guia(self):
        return self._p1

    def comandos(self):
        if self._p1 is None or self._cursor is None:
            return []
        if math.hypot(self._cursor[0] - self._p1[0], self._cursor[1] - self._p1[1]) < 1e-6:
            return []
        return [("fantasma", [(*self._p1, *self._cursor)])]

    def previa(self):
        if not self.comandos() or any(self._alvos.values()):  # porta sozinha: o motor recusa
            return []
        (ax, ay), (bx, by) = self._p1, self._cursor
        n = math.hypot(bx - ax, by - ay)
        tx, ty = (bx - ax) / n, (by - ay) / n

        def fn(x, y, _eixo):
            p = (x - ax) * tx + (y - ay) * ty
            return (2 * (ax + p * tx) - x, 2 * (ay + p * ty) - y)

        return _previa_transformada(self._lig.camada, self._alvos, fn)

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift, inicio=self._p1)
        self._snap = r.snap
        self._cursor = self._ponto_livre_ou_snap(r)
        self._notificar_snap()
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift, inicio=self._p1)
        if r.bloqueado:
            self._snap = None
            self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)
            self._notificar_snap()
            self._lig.widget.update()
            return
        self._snap = r.snap
        pt = self._ponto_livre_ou_snap(r)
        self.snaps.clique(r)
        self._notificar_snap()
        if self._p1 is None:
            self._p1 = self._cursor = pt
            self.dica()
            self._lig.widget.update()
            return
        if math.hypot(pt[0] - self._p1[0], pt[1] - self._p1[1]) < 1e-6:
            self._aviso(self.tr("Eixo de espelhamento nulo."), 3000)
            return
        dx, dy = self._desl()
        p1_m = (self._p1[0] + dx, self._p1[1] + dy)
        p2_m = (pt[0] + dx, pt[1] + dy)
        copiar = bool(self._barra.copiar()) if self._barra is not None else False
        ok = _executar_edicao(
            self._lig, self._on_aplicado,
            lambda: ED.espelhar(self._sessao, self._historico, self._guids, p1_m, p2_m, copiar=copiar), self.tr,
        )
        if ok:
            self.parar()
        else:
            self.encerrar_cadeia()

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            if self.snaps.letra:
                self.snaps.limpar_letra()
            elif self._p1 is not None:
                self._p1 = None
            else:
                self.parar()
                return True
            self._snap = None
            self._notificar_snap()
            self.dica()
            self._lig.widget.update()
            return True
        if tecla in _LETRAS and not mods & _MODS_TEXTO:
            self.tecla_snap(_LETRAS[tecla])
            self._lig.widget.update()
            return True
        return False

    def encerrar_cadeia(self) -> None:
        self._p1 = None
        super().encerrar_cadeia()

    def dica(self) -> None:
        msg = (self.tr("Clique o segundo ponto do eixo de espelhamento")
               if self._p1 is not None else self.tr("Clique o primeiro ponto do eixo de espelhamento"))
        self._aviso(msg)


class FerramentaSelecionar2D(_BaseFerramentaEdicao2D):
    """MM/CC sem selecao: clique/caixa sao os da vista (sem mouse_clicar aqui); Enter entrega a selecao."""

    def __init__(self, ligacao, continuar, parent=None):
        super().__init__(ligacao, None, None, None, parent)
        self._continuar = continuar

    def espera_ponto(self) -> bool:
        return False

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            self.parar()
            return True
        if tecla in (Qt.Key_Return, Qt.Key_Enter):
            if (guids := tuple(self._lig._v.guids_selecionados())) or self._lig.widget.desenhos_selecionados():
                self.parar()
                self._continuar(guids)
            else:
                self.dica()
            return True
        return False

    def dica(self) -> None:
        self._aviso(self.tr("Selecione os elementos (Ctrl soma) e tecle Enter (Esc cancela)"))


def _fundir(lados) -> list:
    """Junta trechos colineares que se tocam: a malha parte a face no meio, e o giro depende da face inteira."""
    out = []
    for x0, y0, x1, y1 in lados:
        a, b = (x0, y0), (x1, y1)
        if math.dist(a, b) <= 1e-4:
            continue
        i = 0
        while i < len(out):
            c, d = out[i]
            L = math.dist(a, b)
            u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
            fora = [abs((p[0] - a[0]) * u[1] - (p[1] - a[1]) * u[0]) for p in (c, d)]
            tc, td = sorted((p[0] - a[0]) * u[0] + (p[1] - a[1]) * u[1] for p in (c, d))
            if max(fora) > 1e-4 or tc > L + 1e-4 or td < -1e-4:
                i += 1
                continue
            pontas = sorted((a, b, c, d), key=lambda p: (p[0] - a[0]) * u[0] + (p[1] - a[1]) * u[1])
            a, b = pontas[0], pontas[-1]
            out.pop(i)
            i = 0
        out.append(tuple(sorted((a, b))))
    return out


def _face_clicada(peca, x: float, y: float, mpp: float, ref=None):
    """Face/eixo sob o cursor; entre as empatadas (3 px), a paralela a `ref`, com desempate fixo."""
    faces = _fundir(lados_peca(peca))
    if peca.eixo is not None:
        x0, y0, x1, y1 = (float(v) for v in np.ravel(peca.eixo))  # eixo da camada e 2x2
        faces.append(((x0, y0), (x1, y1)))
    cands = []
    for (x0, y0), (x1, y1) in faces:
        dx, dy = x1 - x0, y1 - y0
        if (l2 := dx * dx + dy * dy) <= 1e-8:
            continue
        t = min(1.0, max(0.0, ((x - x0) * dx + (y - y0) * dy) / l2))
        torta = False
        if ref is not None:
            rx, ry = ref[1][0] - ref[0][0], ref[1][1] - ref[0][1]
            torta = abs(dx * ry - dy * rx) > PA.TOL_ANG * math.sqrt(l2) * math.hypot(rx, ry)
        d = math.hypot(x0 + t * dx - x, y0 + t * dy - y)
        cands.append((d, torta, (y0 + y1) / 2, (x0 + x1) / 2, ((x0, y0), (x1, y1))))
    if not cands:
        return None
    perto = min(c[0] for c in cands) + 3 * mpp
    return min((c for c in cands if c[0] <= perto), key=lambda c: (c[1], round(c[0], 6), c[2], c[3]))[4]


class FerramentaAlinhar2D(_BaseFerramentaEdicao2D):
    """Alinhar (AL): 1o clique referencia (aresta/eixo ou ponto) + 2o clique peca alvo -> edicao.alinhar."""

    def __init__(self, ligacao, sessao, historico, on_aplicado=None, parent=None):
        super().__init__(ligacao, sessao, historico, on_aplicado, parent)
        self._ref = None  # ((x0, y0), (x1, y1)) | (x, y) em coords locais
        self._sob = None  # face sob o cursor, coords locais

    def _sob_cursor(self, x, y):
        """(guid, face) da peca sob o cursor, ou (None, None)."""
        mpp = self._lig.widget.metros_por_px()
        cands = selecao2d.candidatos(  # a referencia (1o clique) aceita a subjacencia; o alvo, que e editado, nao
            self._lig.camada, float(x), float(y), mpp, self._lig.widget.escondidos(), referencias=self._ref is None)
        peca = self._lig.camada.peca(cands[0].guid) if cands else None
        if peca is None:
            return None, None
        ref = self._ref if self._ref is not None and isinstance(self._ref[0], tuple) else None
        return cands[0].guid, _face_clicada(peca, float(x), float(y), mpp, ref)

    def previa(self):
        return [] if self._sob is None else [("previa_fica", [(*self._sob[0], *self._sob[1])])]

    def comandos(self):
        if self._ref is None:
            return []
        if isinstance(self._ref[0], tuple):
            return [("fantasma", [(*self._ref[0], *self._ref[1])])]
        px, py = self._ref
        return [("fantasma", [(px - 0.15, py, px + 0.15, py), (px, py - 0.15, px, py + 0.15)])]

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        self._snap = r.snap
        self._cursor = self._ponto_livre_ou_snap(r)
        self._sob = self._sob_cursor(x, y)[1]
        self._notificar_snap()
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        if r.bloqueado:
            self._snap = None
            self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)
            self._notificar_snap()
            self._lig.widget.update()
            return
        pt = self._ponto_livre_ou_snap(r)
        guid, face = self._sob_cursor(x, y)
        if self._ref is None:
            por_letra = self.snaps.letra in ("E", "M", "I", "C") and r.snap is not None
            self._ref = face if face is not None and not por_letra else pt
            self._sob = None
            self._snap = r.snap
            self.snaps.clique(r)
            self._notificar_snap()
            self.dica()
            self._lig.widget.update()
            return
        if guid is None:
            self._aviso(self.tr("Clique a peça alvo para alinhar."), 3000)
            return
        dx, dy = self._desl()
        em_m = lambda s: None if s is None else tuple((p[0] + dx, p[1] + dy) for p in s)  # noqa: E731
        face_m = em_m(face)
        if isinstance(self._ref[0], tuple):
            ref_m = em_m(self._ref)
        else:
            ref_m = (self._ref[0] + dx, self._ref[1] + dy)
        self._ref = self._sob = None
        self._snap = None
        self._notificar_snap()
        ok = _executar_edicao(
            self._lig, self._on_aplicado,
            lambda: ED.alinhar(self._sessao, self._historico, guid, ref_m, face_alvo=face_m), self.tr,
        )
        if ok:
            self.dica()
        self._lig.widget.update()

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            if self.snaps.letra:
                self.snaps.limpar_letra()
            elif self._ref is not None:
                self._ref = self._sob = None
            else:
                self.parar()
                return True
            self._snap = None
            self._notificar_snap()
            self.dica()
            self._lig.widget.update()
            return True
        if tecla in _LETRAS and not mods & _MODS_TEXTO:
            self.tecla_snap(_LETRAS[tecla])
            self._lig.widget.update()
            return True
        return False

    def encerrar_cadeia(self) -> None:
        self._ref = self._sob = None
        super().encerrar_cadeia()

    def dica(self) -> None:
        msg = (self.tr("Clique a face da peça que vai se mover")
               if self._ref is not None else self.tr("Clique a referência: face, eixo ou ponto"))
        self._aviso(msg)


class FerramentaAparar2D(_BaseFerramentaEdicao2D):
    """Aparar/Estender (TR): 1o clique peca 1 (lado a manter) + 2o clique peca 2 -> edicao.aparar_estender."""

    def __init__(self, ligacao, sessao, historico, on_aplicado=None, parent=None):
        super().__init__(ligacao, sessao, historico, on_aplicado, parent)
        self._primeiro = None  # (guid, (x, y)) em coords locais
        self._previa = []
        self._msg = ""  # ultima dica da previa: so reemite quando muda

    def previa(self):
        return self._previa

    def guias(self):
        return ()  # TR nao usa snap; a guia tracejada se confunde com o "vai estender"

    def _calcular_previa(self, x, y):
        """(linhas da previa, dica) para a 2a peca sob o cursor."""
        cands = selecao2d.candidatos(
            self._lig.camada, x, y, self._lig.widget.metros_por_px(), self._lig.widget.escondidos(),
        )
        g1, p1 = self._primeiro
        if not cands or cands[0].guid == g1:
            return [], self.tr("Passe o mouse na segunda peça e clique o lado que fica (Esc volta)")
        dx, dy = self._desl()
        try:
            pecas, inter = ED.previa_aparar(
                self._sessao, g1, (p1[0] + dx, p1[1] + dy), cands[0].guid, (x + dx, y + dy))
        except ModeloOcupado:
            return [], self._msg
        except _ERROS_EDICAO as exc:
            return [], str(exc)
        local = lambda p: (p[0] - dx, p[1] - dy)  # noqa: E731
        fica, estende = [], []
        for _g, antes, depois in pecas:
            a, b, a0, b0 = local(depois.p1), local(depois.p2), local(antes.p1), local(antes.p2)
            if hasattr(depois, "linha"):  # parede: o corpo que fica; viga: o eixo
                fica += [tuple(float(v) for v in lado) for lado in leve.retangulo_parede(
                    a, b, depois.espessura, depois.linha, PA.camadas_previa(self._sessao, depois), depois.invertida)]
            else:
                fica.append((*a, *b))
            ux, uy = b0[0] - a0[0], b0[1] - a0[1]
            comp = math.hypot(ux, uy)
            for novo, velho in ((a, a0), (b, b0)):
                s = ((novo[0] - a0[0]) * ux + (novo[1] - a0[1]) * uy) / comp
                if s < -1e-6 or s > comp + 1e-6:
                    estende.append((*velho, *novo))
        (ix, iy), m = local(inter), 6 * self._lig.widget.metros_por_px()
        fica += [(ix - m, iy - m, ix + m, iy + m), (ix - m, iy + m, ix + m, iy - m)]
        linhas = [("previa_fica", fica)] + ([("previa", estende)] if estende else [])
        return linhas, self.tr("Clique para aparar/estender (Esc volta)")

    def comandos(self):
        if self._primeiro is None or self._previa:  # com previa, so o trecho que fica
            return []
        peca = self._lig.camada.peca(self._primeiro[0])
        if peca is None:
            return []
        linhas = [tuple(float(v) for v in s) for s in peca.segmentos]
        if not linhas and peca.eixo is not None:
            linhas = [tuple(float(v) for v in np.ravel(peca.eixo))]
        return [("fantasma", linhas)] if linhas else []

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        self._mundo = (float(x), float(y))
        self._cursor = self._mundo
        if self._primeiro is not None:
            self._previa, msg = self._calcular_previa(float(x), float(y))
            if msg != self._msg:
                self._msg = msg
                self._aviso(msg)
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        cands = selecao2d.candidatos(
            self._lig.camada, float(x), float(y),
            self._lig.widget.metros_por_px(), self._lig.widget.escondidos(),
        )
        if not cands:
            self._aviso(self.tr("Clique uma parede ou viga."), 3000)
            return
        pt = (float(x), float(y))
        if self._primeiro is None:
            self._primeiro = (cands[0].guid, pt)
            self.dica()
            self._lig.widget.update()
            return
        g1, p1 = self._primeiro
        g2, p2 = cands[0].guid, pt
        self._limpar_previa()
        self._primeiro = None
        dx, dy = self._desl()
        ok = _executar_edicao(
            self._lig, self._on_aplicado,
            lambda: ED.aparar_estender(
                self._sessao, self._historico, g1, (p1[0] + dx, p1[1] + dy), g2, (p2[0] + dx, p2[1] + dy),
            ),
            self.tr,
        )
        if ok:
            self.dica()
        self._lig.widget.update()

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            if self._primeiro is not None:
                self._limpar_previa()
                self._primeiro = None
                self.dica()
                self._lig.widget.update()
            else:
                self.parar()
            return True
        return False

    def _limpar_previa(self) -> None:
        self._previa, self._msg = [], ""

    def encerrar_cadeia(self) -> None:
        self._limpar_previa()
        self._primeiro = None
        super().encerrar_cadeia()

    def dica(self) -> None:
        msg = (self.tr("Passe o mouse na segunda peça e clique o lado que fica (Esc volta)")
               if self._primeiro is not None else self.tr("Clique a primeira parede ou viga no lado que fica"))
        self._aviso(msg)


class FerramentaAlca2D(FerramentaPontos2D):
    """Alça da parede selecionada: ponta 0 ou 1 estica/gira; 2 (meio) move na perpendicular.
    Arrastar e soltar, ou clicar na alça e clicar o destino; número + Enter vale como medida; Esc cancela."""

    def __init__(self, ligacao, sessao, historico, guid, ponta, geo, vizinhas, cursor, simbolo="m",
                 on_aplicado=None, parent=None):
        super().__init__(ligacao, DesenhoParede(0.0, simbolo, encadear=False), None, None, parent)
        self._sessao, self._historico, self._on_aplicado = sessao, historico, on_aplicado
        self._guid, self._ponta, self._geo, self._viz = guid, ponta, geo, vizinhas
        dx, dy = desl_xy(ligacao)
        self._a, self._b = (geo.p1[0] - dx, geo.p1[1] - dy), (geo.p2[0] - dx, geo.p2[1] - dy)
        L = math.dist(self._a, self._b)
        self._n = ((self._a[1] - self._b[1]) / L, (self._b[0] - self._a[0]) / L)
        meio = ((self._a[0] + self._b[0]) / 2, (self._a[1] + self._b[1]) / 2)
        self._base = (self._a, self._b, meio)[ponta]
        self.desenho._inicio = (*(self._b if ponta == 0 else self._a if ponta == 1 else meio), 0.0)
        self.desenho.mover((*self._base, 0.0))  # parte da ponta exata, não do pixel clicado
        self._press = self._mundo = cursor
        # o que se mexe não pode servir de snap para si mesmo
        movem = (geo.p1, geo.p2) if ponta == 2 else ((geo.p1, geo.p2)[ponta],)
        self._moveis = {guid} | {g for g, v in vizinhas
                                 if any(math.dist(p, q) <= ED.TOL_CANTO for p in movem for q in (v.p1, v.p2))}

    def _resolver(self, x, y, shift):
        self._mundo = (float(x), float(y))
        self.snaps.ocultos = set(self._lig.widget.escondidos()) | self._moveis
        ini = None if self._ponta == 2 else self.desenho._inicio[:2]
        r = self.snaps.resolver(self._mundo, self._lig.widget.metros_por_px(), inicio=ini, shift=bool(shift))
        self._bloqueado = bool(r.bloqueado)
        return r

    def _mirar(self, x, y, shift):
        r = self._resolver(x, y, shift)
        self._snap = r.snap
        p = (float(r.ponto[0]), float(r.ponto[1])) if r.ponto is not None else self._mundo
        if self._ponta == 2:
            d = (p[0] - self._base[0]) * self._n[0] + (p[1] - self._base[1]) * self._n[1]
            p = (self._base[0] + d * self._n[0], self._base[1] + d * self._n[1])
        else:
            self.desenho.ortogonal(bool(shift))
            if r.snap is None and not shift:  # perto do eixo atual: só estica
                d = (p[0] - self._a[0]) * self._n[0] + (p[1] - self._a[1]) * self._n[1]
                if abs(d) <= 8 * self._lig.widget.metros_por_px():
                    p = (p[0] - d * self._n[0], p[1] - d * self._n[1])
        self.desenho.mover((*p, 0.0))
        return r

    def mouse_mover(self, x, y, shift=False) -> None:
        if self._ativa:
            self._mirar(x, y, shift)
            self._notificar_snap()
            self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if self._ativa and not self._mirar(x, y, shift).bloqueado:
            self._aplicar()

    def mouse_soltar(self, x, y, shift=False) -> None:
        """Soltou longe de onde apertou = arrasto, grava; senão fica armada para o segundo clique ou o número."""
        if math.dist((x, y), self._press) > 3 * self._lig.widget.metros_por_px():
            self.mouse_clicar(x, y, shift)

    def mouse_duplo(self, x, y, shift=False) -> None:
        pass

    def _eixo(self):
        """(a, b) locais que o clique ou o Enter gravaria agora; None com número inválido."""
        d = self.desenho
        fim = d._fim()
        if d.texto_digitado or d.texto_angulo:
            fim = d._ponto_enter(fim)
        if fim is None:
            return None
        fim = (fim[0], fim[1])
        if self._ponta == 2:
            v = (fim[0] - self._base[0], fim[1] - self._base[1])
            return (self._a[0] + v[0], self._a[1] + v[1]), (self._b[0] + v[0], self._b[1] + v[1])
        return (fim, self._b) if self._ponta == 0 else (self._a, fim)

    def _mundo_de(self, e):
        """Eixo local -> mundo; ponta parada volta o valor exato do modelo."""
        dx, dy = desl_xy(self._lig)
        return [w if math.dist(p, q) <= 1e-9 else (p[0] + dx, p[1] + dy)
                for p, q, w in zip(e, (self._a, self._b), (self._geo.p1, self._geo.p2))]

    def previa(self):
        if (e := self._eixo()) is None:
            return []
        dx, dy = desl_xy(self._lig)
        linhas = [tuple(float(c) for c in lado)
                  for _g, n in ED.eixos_alca(self._guid, self._geo, self._viz, *self._mundo_de(e)).values()
                  if math.dist(n.p1, n.p2) > 1e-6
                  for lado in leve.retangulo_parede((n.p1[0] - dx, n.p1[1] - dy), (n.p2[0] - dx, n.p2[1] - dy),
                                                    n.espessura, n.linha, PA.camadas_previa(self._sessao, n),
                                                    n.invertida)]
        return [("previa", linhas)] if linhas else []

    def comandos(self):
        return []

    def cartao_info(self):
        d = self.desenho
        if d.texto_digitado or d.texto_angulo:
            a = f" · {d.texto_angulo}°" if d.texto_angulo else ""
            return (d.texto_digitado + a, d.texto_invalido)
        if (e := self._eixo()) is None:
            return ("", False)
        v = math.dist(d._inicio[:2], d._fim()[:2]) if self._ponta == 2 else math.dist(*e)
        return (unidades.formatar(v, d.simbolo), False)

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla in (Qt.Key_Return, Qt.Key_Enter):
            self._aplicar()
            return True
        if tecla in (Qt.Key_Tab, Qt.Key_Backtab) and self._ponta == 2:
            return True  # o meio não tem ângulo
        return super().tecla(tecla, texto, mods)

    def _esc(self) -> None:
        self.parar()

    def encerrar_cadeia(self) -> None:  # Ctrl+Z com a alça armada
        self.parar()

    def dica(self) -> None:
        self._aviso(self.tr("Arraste ou clique o destino (digite a medida, Enter; Esc cancela)"))

    def _aplicar(self) -> None:
        if (e := self._eixo()) is None:
            return
        p1, p2 = self._mundo_de(e)
        self.parar()  # antes: parar() limpa o rodapé e apagaria o aviso de recusa
        aberto = []

        def gravar():
            with self._sessao.ler(espera=0.2) as f:
                aberto.append(ED.canto_travado(f, self._guid, p1, p2))
            return ED.mover_pontas(self._sessao, self._historico, self._guid, p1, p2)

        if _executar_edicao(self._lig, self._on_aplicado, gravar, self.tr) and aberto[0]:
            _emitir_aviso(self._lig, self.tr("A parede vizinha está travada e não acompanhou: o canto ficou aberto"), 6000)
