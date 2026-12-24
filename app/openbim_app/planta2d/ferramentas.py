# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ferramenta de pontos 2D da planta (F2-V2D-A-C9, spec §7.1 e §7.3): snaps, letras E/M/I/P, Shift, texto e Esc em camadas.
Reutilizavel por parede, mover, medir, pilar, viga e piso: recebe o `desenho` (DesenhoParede/DesenhoMover) e um `despachar()`
sem argumento, que roda depois de cada clique, duplo clique e Enter. Nao conhece parede nem a janela.
C11: `FerramentaMedir2D` mede na planta com o `viewport.medicao.Medicao` do 3D (z ignorado, §7.5) e escreve no rodape."""
from __future__ import annotations

import math
from collections.abc import Mapping

from PySide6.QtCore import QObject, Qt

from openbim_app import unidades
from openbim_app.planta2d import leve, snaps2d
from openbim_app.viewport import medicao
from openbim_app.viewport.parede_desenho import DesenhoParede

_TEXTO = frozenset("0123456789,.")
_LETRAS = {Qt.Key_E: "E", Qt.Key_M: "M", Qt.Key_I: "I", Qt.Key_P: "P", Qt.Key_C: "C", Qt.Key_L: "L"}
_MODS_TEXTO = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
_EPS = 1e-9
_EM_CURSO = (medicao.UM_PONTO, medicao.CAMINHO)  # estados da medicao com um trecho aberto no cursor


def desl_xy(lig) -> tuple[float, float]:
    """Deslocamento da cena: a planta usa coordenadas locais; o modelo, mundo = local + isto."""
    params = getattr(lig, "_params", None)
    d = params[3] if params is not None else getattr(lig, "_desl_3d", lambda: (0.0, 0.0))()
    return float(d[0]), float(d[1])


def formatar_cartao(desenho, p0, p1, tr) -> tuple[str, bool]:
    """Texto e estado de erro do cartao distancia · angulo° para ferramentas com entrada polar."""
    if getattr(desenho, "texto_invalido", False):
        return (desenho.texto_digitado or desenho.texto_angulo, True)
    dist = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    ang = math.degrees(math.atan2(p1[1] - p0[1], p1[0] - p0[0])) % 360.0
    simb = getattr(desenho, "simbolo", "m")
    d_txt = (f"{desenho.texto_digitado} {simb}".strip()
             if getattr(desenho, "texto_digitado", "") else unidades.formatar(dist, simb))
    a_txt = getattr(desenho, "texto_angulo", "") or format(round(ang, 1), "g")
    return (tr("{d} · {a}°").format(d=d_txt, a=a_txt), False)


def e_texto_invalido(desenho, tecla, texto) -> bool:
    """Letra que vira texto do comprimento: nao e letra de snap, ou o texto ja esta invalido (ex.: "abc")."""
    return len(texto) == 1 and texto.isalpha() and (tecla not in _LETRAS or desenho.texto_invalido)


class PecasDaCamada(Mapping):
    """Vista viva da camada leve (guid -> Peca): o snap le o estado atual sem copiar as pecas a cada pixel."""

    def __init__(self, camada):
        self._camada = camada

    def segmentos(self, ocultos=()):
        return self._camada.segmentos(ocultos)

    def centros(self, ocultos=()):
        return self._camada.centros(ocultos)

    def __getitem__(self, guid):
        p = self._camada.peca(guid)
        if p is None:
            raise KeyError(guid)
        return p

    def __iter__(self):
        return iter(self._camada.guids())

    def __len__(self):
        return len(self._camada.guids())


class FerramentaPontos2D(QObject):
    def __init__(self, ligacao, desenho, despachar, molde=None, parent=None):
        super().__init__(parent)
        self._lig = ligacao
        self.desenho = desenho
        self._despachar = despachar
        self._molde = molde  # callable -> Geo do molde (contorno do fantasma), ou None
        self.camadas = lambda m: None  # parede: camadas do tipo, para a linha do núcleo
        ativos = getattr(ligacao.widget, "snaps_ativos", lambda: None)()
        self.snaps = snaps2d.SnapsPlanta(PecasDaCamada(ligacao.camada), ativos=ativos)
        self._ativa = True
        self._mundo = None
        self._snap = None
        self._bloqueado = False

    def _notificar_snap(self) -> None:
        fn = getattr(self._lig.widget, "notificar_snap", None)
        if fn is not None:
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
        return self._mundo

    def cartao_info(self):
        if (f := self.desenho.fantasma()) is None:
            return ("", False)
        return formatar_cartao(self.desenho, f[0], f[1], self.tr)

    def indicador(self):
        if self._snap is not None:
            return (self._snap.tipo, tuple(float(v) for v in self._snap.ponto[:2]))
        return ("bloqueado", self._mundo) if self._bloqueado and self._mundo is not None else None

    def guias(self):
        if not self._ativa or self._mundo is None:
            return ()
        ini = self.desenho._inicio
        return snaps2d.guias_alinhamento(
            self.snaps.pecas, self._mundo, self._lig.widget.metros_por_px(),
            inicio=None if ini is None else (float(ini[0]), float(ini[1])),
            ocultos=self.snaps.ocultos, snap=self._snap,
        )

    def rotulos(self):
        """Numero escrito no desenho em metros locais: [(texto, (x, y))] (C11b); nenhum por padrao."""
        return ()

    def comandos(self):
        """Linhas do fantasma em metros locais, para a vista desenhar: [(tipo, [(x0, y0, x1, y1), ...])]."""
        if (f := self.desenho.fantasma()) is None:
            return []
        a, b = (float(f[0][0]), float(f[0][1])), (float(f[1][0]), float(f[1][1]))
        return [("fantasma", [*self._contorno(a, b), (*a, *b), *self._seta(a, b)])]

    def _contorno(self, a, b):
        m = self._molde() if self._molde is not None else None
        if m is None or math.hypot(b[0] - a[0], b[1] - a[1]) < _EPS:
            return []
        return [tuple(float(v) for v in lado) for lado in leve.retangulo_parede(a, b, m.espessura, m.linha, self.camadas(m))]

    @staticmethod
    def _seta(a, b):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < _EPS:
            return []
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = (-u[1], u[0])
        c, k = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), min(0.3, L / 4)
        ponta = (c[0] - u[0] * k, c[1] - u[1] * k)
        return [(*c, ponta[0] + n[0] * k / 2, ponta[1] + n[1] * k / 2),
                (*c, ponta[0] - n[0] * k / 2, ponta[1] - n[1] * k / 2)]

    # --- entrada de mouse (a vista repassa em metros locais) ---
    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        self._snap = r.snap
        self.desenho.ortogonal(bool(shift))
        self.desenho.mover(self._plano(r.ponto if r.ponto is not None else self._mundo))
        self._notificar_snap()
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        if r.bloqueado:
            self._snap = None
            self._avisar()
            self._notificar_snap()
            self._lig.widget.update()
            return
        self._snap = r.snap
        self.desenho.ortogonal(bool(shift))
        self.desenho.mover(self._plano(r.ponto))
        self.desenho.clicar(self._plano(r.ponto))
        self.snaps.clique(r)
        self._despachar()
        self._notificar_snap()
        self._lig.widget.update()

    def mouse_duplo(self, x, y, shift=False) -> None:
        if self._ativa:
            self.encerrar_cadeia()
            self.dica()

    def encerrar_cadeia(self) -> None:
        self.desenho._inicio = None
        self.desenho.limpar_textos()
        self._snap = None
        self._lig.widget.update()

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            self._esc()
            return True
        if self.desenho._inicio is not None and not mods & _MODS_TEXTO and e_texto_invalido(self.desenho, tecla, texto):
            self._digitar(texto)
            return True
        if tecla in _LETRAS and not mods & _MODS_TEXTO:
            self.tecla_snap(_LETRAS[tecla])
            self._lig.widget.update()
            return True
        if tecla in (Qt.Key_Return, Qt.Key_Enter):
            if not getattr(self.desenho, "texto_invalido", False):  # texto invalido: Enter nao fecha nem estoura
                self.desenho.enter()
                self._despachar()
            self._lig.widget.update()
            return True
        if tecla in (Qt.Key_Tab, Qt.Key_Backtab):
            self.desenho.tab()
            self._lig.widget.update()
            return True
        if self.desenho._inicio is None or mods & _MODS_TEXTO:
            return False
        permitido = _TEXTO | {"-"} if self.desenho.campo == "angulo" else _TEXTO | {"+", "-"}
        if tecla == Qt.Key_Backspace or (texto and all(c in permitido for c in texto)):
            self._digitar("\b" if tecla == Qt.Key_Backspace else texto)
            return True
        return False

    def _digitar(self, texto) -> None:
        antes = self.desenho.texto_invalido
        self.desenho.digitar(texto)
        self._avisar_texto(antes)
        self._lig.widget.update()

    def _avisar_texto(self, antes) -> None:
        """Barra de estado: avisa o texto invalido e devolve a dica quando ele some."""
        if self.desenho.texto_invalido:
            self._aviso(self.tr("Texto inválido (Esc apaga)"))
        elif antes:
            self.dica()

    def _esc(self) -> None:
        if self.snaps.letra:
            self.snaps.limpar_letra()
        elif self.desenho.esc() == "sair":
            self.parar()
            return
        self._snap, self._bloqueado = None, False
        if not getattr(self.desenho, "texto_invalido", False):
            self.dica()  # o ponto pode ter sido solto
        self._notificar_snap()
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

    # --- ponto e avisos ---
    def _plano(self, p):
        return (float(p[0]), float(p[1]), float(self.desenho.cota))

    def _resolver(self, x, y, shift):
        self._mundo = (float(x), float(y))
        ini = self.desenho._inicio
        self.snaps.ocultos = set(self._lig.widget.escondidos())
        r = self.snaps.resolver(self._mundo, self._lig.widget.metros_por_px(),
                                inicio=None if ini is None else (float(ini[0]), float(ini[1])), shift=bool(shift))
        self._bloqueado = bool(r.bloqueado)
        return r

    def _aviso(self, texto="", ms=0) -> None:
        v = getattr(self._lig, "_v", None)
        if v is not None:
            v.aviso_estado.emit(texto, ms)

    def _avisar(self) -> None:
        self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)

    def dica(self) -> None:
        self._aviso(self.tr("Clique o fim") if self.desenho._inicio is not None else self.tr("Clique o início"))


class DesenhoMedir:
    """Estado puro da medicao na planta (C11, spec §7.5): a mesma `viewport.medicao.Medicao` do 3D, z ignorado."""

    def __init__(self, simbolo: str = "m", metros_por_unidade: float = 1.0, casas: int | None = None, modo="dois_pontos"):
        self.med = medicao.Medicao(modo)
        self.simbolo, self.mpu, self.casas = simbolo, float(metros_por_unidade), casas
        self.cota = 0.0  # distancia em planta: os dois pontos ficam em z = 0
        self._ent = DesenhoParede(0.0, simbolo, encadear=False)
        self._inicio = None
        self._cursor = None

    @property
    def campo(self):
        return self._ent.campo

    @property
    def texto_digitado(self):
        return self._ent.texto_digitado

    @property
    def texto_angulo(self):
        return self._ent.texto_angulo

    @property
    def texto_invalido(self):
        return self._ent.texto_invalido

    def mover(self, p) -> None:
        if all(map(math.isfinite, p[:2])):
            self._cursor = (float(p[0]), float(p[1]), 0.0)
            self._ent.mover(self._cursor)

    def clicar(self, p) -> None:
        if not all(map(math.isfinite, p[:2])):
            return
        self.mover(p)
        if self.med.clicar(self._cursor):
            self._inicio = self.med.pontos[-1] if self.med.estado in _EM_CURSO else None
            self._ent._inicio = self._inicio
            self._ent.limpar_textos()

    def ortogonal(self, ligado: bool) -> None:
        self._ent.ortogonal(ligado)

    def tab(self) -> None:
        self._ent.tab()

    def enter(self) -> None:
        if self._inicio is None:
            return
        if not (self._ent.texto_digitado or self._ent.texto_angulo):
            self.concluir()  # soma: Enter vazio fecha o caminho
            return
        self._ent._inicio = self._inicio
        self._ent.enter()
        if self._ent.paredes_pedidas:
            _, fim = self._ent.paredes_pedidas.pop()
            self.clicar(fim)

    def concluir(self) -> bool:
        """Modo soma: fecha o caminho (2+ pontos) sem apagar."""
        if not self.med.enter():
            return False
        self._inicio = self._ent._inicio = None
        self._ent.limpar_textos()
        return True

    def digitar(self, texto: str) -> None:
        self._ent.digitar(texto)

    def limpar_textos(self) -> None:
        self._ent.limpar_textos()

    def esc(self) -> str:
        if self._ent.texto_digitado or self._ent.texto_angulo:
            self._ent.limpar_textos()
            return "texto"
        if self.med.esc():  # ja estava ocioso: o Esc sai da ferramenta
            return "sair"
        self._inicio = self._ent._inicio = None
        return "ponto"

    def fantasma(self):
        """Trecho em curso (inicio, cursor, distancia) para o cartao do cursor."""
        if self._inicio is None or self._cursor is None:
            return None
        fim = self._ent._fim() or self._cursor
        return (self._inicio, fim, math.dist(self._inicio[:2], fim[:2]))

    def rotulo(self):
        """Numero da distancia ao lado do meio do trecho (C11b): acompanha o cursor ate o 2o ponto, depois fica."""
        if self.med.estado in (medicao.CONCLUIDA, medicao.CAMINHO_CONCLUIDO):
            a, b = self.med.pontos[-2:]
        elif self._inicio is not None and self._cursor is not None:
            a, b = self._inicio, self._cursor
        else:
            return None
        dist = math.dist(a[:2], b[:2])
        if self.med.modo == "soma":  # so o total: o trecho ja sai no cartao do cursor e no rodape
            previa = self._cursor if self.med.estado == medicao.CAMINHO else None
            res = medicao.resultado(self.med.pontos, previa, "soma")
            dist = 0.0 if res is None else res.total
        return (medicao.formatar_comprimento(dist, self.simbolo, self.mpu, self.casas),
                ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))

    def texto_rodape(self) -> str:
        previa = self._cursor if self.med.estado in _EM_CURSO else None
        if self.med.estado == medicao.CAMINHO and previa == self.med.pontos[-1]:
            previa = None  # cursor parado no ultimo clique: sem trecho zero na soma
        res = medicao.resultado(self.med.pontos, previa, self.med.modo)
        return medicao.texto_barra(res, self.simbolo, self.mpu, self.casas)


class SnapsMedir2D(snaps2d.SnapsPlanta):
    """Snaps da medicao: a perpendicular sai no pe da face sob o cursor mais perto do ponto inicial (C11)."""

    def resolver(self, cursor, metros_por_px, *, inicio=None, shift=False):
        if inicio is None:
            return super().resolver(cursor, metros_por_px, inicio=inicio, shift=shift)
        ativos = (snaps2d.LETRAS[self.letra],) if self.letra else self.ativos
        cands = snaps2d.candidatos(self.pecas, cursor, metros_por_px, inicio, self.ocultos, ativos=ativos, letra=self.letra)
        if self.letra and not cands:
            return snaps2d.Resultado(None, None, True)
        snap = cands[0] if cands else None
        if snap is not None and snap.tipo == "perpendicular":  # o pe mais perto do ponto inicial, nao do cursor
            snap = min(cands, key=lambda s: math.hypot(s.ponto[0] - inicio[0], s.ponto[1] - inicio[1]))
        snap = self.rastrear(snap, cursor, metros_por_px, inicio)
        x, y = snap.ponto if snap else (float(cursor[0]), float(cursor[1]))
        if shift:
            if abs(float(cursor[0]) - inicio[0]) >= abs(float(cursor[1]) - inicio[1]):
                y = float(inicio[1])
            else:
                x = float(inicio[0])
        return snaps2d.Resultado((x, y), snap, False)


class FerramentaMedir2D(FerramentaPontos2D):
    """Medir na planta (C11): snaps 2D e letras do C9; resultado no rodape pela `medida_mudou` do 3D (§7.5)."""

    def __init__(self, ligacao, simbolo="m", metros_por_unidade=1.0, casas=None, parent=None, *, modo="dois_pontos"):
        super().__init__(ligacao, DesenhoMedir(simbolo, metros_por_unidade, casas, modo), self._publicar, None, parent)
        ativos = getattr(ligacao.widget, "snaps_ativos", lambda: None)()
        self.snaps = SnapsMedir2D(PecasDaCamada(ligacao.camada), ativos=ativos)
        self._ultimo = ""
        self._fase = (medicao.OCIOSO, 0)

    def comandos(self):
        """Linhas do trecho medido e da previa ate o cursor, sem contorno nem seta de parede."""
        pts = self.desenho.med.pontos
        linhas = [(*a[:2], *b[:2]) for a, b in zip(pts, pts[1:])]
        if (f := self.desenho.fantasma()) is not None:
            linhas.append((*f[0][:2], *f[1][:2]))
        return [("fantasma", linhas)] if linhas else []

    def rotulos(self):
        """Numero da distancia ao lado do meio do trecho medido (C11b)."""
        r = self.desenho.rotulo()
        if r is None:
            return ()
        if self.desenho.med.modo == "soma":
            r = (self.tr("Total {t}").format(t=r[0]), r[1])
        return (r,)

    def mouse_mover(self, x, y, shift=False) -> None:
        super().mouse_mover(x, y, shift)
        self._publicar()

    def encerrar_cadeia(self) -> None:
        if self.desenho.med.estado == medicao.CAMINHO:  # soma: duplo clique conclui; com 1 ponto, segue
            if self.desenho.concluir():
                self._snap = None
                self._publicar()
                self._lig.widget.update()
            return
        if self.desenho.med.estado != medicao.UM_PONTO:
            return  # medida pronta (ou ociosa): o duplo clique nao apaga, como no 3D (REV-C11 §2)
        self.desenho.med.esc()
        self.desenho._inicio = None
        self._snap = None
        self._publicar()
        self._lig.widget.update()

    def parar(self) -> None:
        super().parar()
        self.desenho.med.esc()
        self._publicar()

    def _esc(self) -> None:
        super()._esc()
        self._publicar()

    def dica(self) -> None:
        self._fase = None  # forca a instrucao de volta
        self._publicar()

    def _publicar(self) -> None:
        texto = self.desenho.texto_rodape()
        v = getattr(self._lig, "_v", None)
        if v is None:
            return
        med = self.desenho.med
        if (fase := (med.estado, len(med.pontos))) != self._fase:  # a instrucao acompanha os pontos (REV-C11 §5)
            self._fase = fase
            if not med.pontos or med.estado == medicao.CAMINHO_CONCLUIDO:
                dica = self.tr("Clique o primeiro ponto")
            elif med.estado == medicao.CAMINHO:
                dica = self.tr("Clique o próximo ponto (Enter conclui)")
            else:
                dica = self.tr("Clique o segundo ponto")
            v.aviso_estado.emit(dica, 0)
        if texto != self._ultimo:
            self._ultimo = texto
            v.medida_mudou.emit(texto)
