# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ferramenta 2D de Porta (PO) e Janela (JA) na planta (F2-S07-UI, D1/D2/D4)."""
from __future__ import annotations

import math

from PySide6.QtCore import QObject, Qt

from openbim_app import esquadrias as ES, paredes as PA, unidades
from openbim_app.planta2d import esquadria_opcoes as EO, leve
from openbim_app.planta2d.ferramentas import desl_xy
from openbim_app.sessao_modelo import ModeloOcupado

_TEXTO = frozenset("0123456789,.")
_MODS_TEXTO = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier


class FerramentaEsquadria2D(QObject):
    """Porta (2 cliques: posicao na parede + quadrante) e Janela (1 clique na parede), com cota da boneca."""

    def __init__(self, ligacao, sessao, historico, barra, on_criado=None, parent=None):
        super().__init__(parent)
        self._lig = ligacao
        self._sessao = sessao
        self._historico = historico
        self._barra = barra
        self._on_criado = on_criado
        self._ativa = True
        self._mundo = None
        self._hover = None  # (parede_dict, pos_m, valido)
        self._fixo = None  # (parede_dict, pos_m) no passo 2 da porta
        self._ab_esq = True
        self._inverter = False  # "Inverter lado": vale sobre o lado apontado pelo mouse
        self._dob_ini = True
        self._texto = ""
        self._texto_invalido = False
        self._cache_chave = None
        self._cache_paredes = []
        if hasattr(barra, "inverter_lado"):
            barra.inverter_lado.connect(self._inverter_lado)

    def _inverter_lado(self) -> None:
        if not self._ativa:
            return
        self._inverter = not self._inverter
        self._ab_esq = not self._ab_esq
        self._lig.widget.update()

    def ativa(self) -> bool:
        return self._ativa

    def espera_ponto(self) -> bool:
        return False  # snap e em paredes, nao E/M/I/P

    def ponto_cursor(self):
        return self._mundo

    def indicador(self):
        return None

    def cartao_info(self):
        if self._texto_invalido:
            return (self._texto, True)
        if self._texto:
            simbolo = getattr(self._barra, "_simbolo", "m")
            return (f"Boneca: {self._texto} {simbolo}", False)
        if self._hover is not None and not self._hover[2] and self._fixo is None:
            return (self.tr("Posição inválida"), True)
        return ("", False)

    def _desl(self):
        params = getattr(self._lig, "_params", None)
        return tuple(float(v) for v in params[3]) if params is not None else (0.0, 0.0, 0.0)

    def _paredes_cacheadas(self):
        nivel = self._lig.camada.nivel
        if nivel is None:
            return []
        esc = tuple(sorted(self._lig.widget.escondidos()))
        desl = desl_xy(self._lig)
        chave = (nivel, getattr(self._historico, "revisao", 0), esc, desl)
        if chave == self._cache_chave:
            return self._cache_paredes
        ocultos = set(esc)
        lista = []
        with self._sessao.ler(espera=0.2) as f:
            for w in (*f.by_type("IfcWall"), *f.by_type("IfcWallStandardCase")):
                if w.GlobalId in ocultos:
                    continue
                mot, base = PA._base_parede(f, w)
                if mot is not None:
                    continue
                k, _, cont, _, ex, Mw, _, x0, y0, _, y1, t = base
                if cont[0].GlobalId != nivel:
                    continue
                comp = (base[9] - x0) / k
                esp = t / k
                alt = float(ex.Depth) / k
                ux, uy = ES._eixo_mundo_parede(base)
                orig = (Mw @ (x0, (y0 + y1) / 2.0, 0.0, 1.0))[:2] / k
                vaos = []
                for rel in getattr(w, "HasOpenings", ()) or ():
                    op = rel.RelatedOpeningElement
                    if op is not None:
                        iv = ES._intervalo_vao_na_parede(f, w, base, op)
                        if iv is not None:
                            vaos.append((iv[0], iv[1]))
                lista.append({
                    "guid": w.GlobalId, "comp": comp, "esp": esp, "alt": alt,
                    "ox": float(orig[0]) - desl[0], "oy": float(orig[1]) - desl[1],
                    "ux": ux, "uy": uy, "nx": -uy, "ny": ux, "vaos": tuple(vaos),
                })
        self._cache_chave = chave
        self._cache_paredes = lista
        return lista

    @staticmethod
    def _valido(w, pos_m, larg, alt, peit):
        if peit is None or peit < -1e-6 or peit + alt > w["alt"] + 1e-6:
            return False
        s0, s1 = pos_m - larg / 2.0, pos_m + larg / 2.0
        if s0 < ES.MARGEM_MIN - 1e-6 or s1 > w["comp"] - ES.MARGEM_MIN + 1e-6:
            return False
        return not any(s0 < a1 + ES.GAP_VAOS - 1e-6 and a0 < s1 + ES.GAP_VAOS - 1e-6 for a0, a1 in w["vaos"])

    @staticmethod
    def _boneca_info(w, pos_m, larg):
        b_esq = pos_m - larg / 2.0
        b_dir = w["comp"] - (pos_m + larg / 2.0)
        if b_esq <= b_dir:
            s_borda = pos_m - larg / 2.0
            return b_esq, (w["ox"], w["oy"]), (w["ox"] + s_borda * w["ux"], w["oy"] + s_borda * w["uy"]), True
        s_borda = pos_m + larg / 2.0
        return (
            b_dir,
            (w["ox"] + w["comp"] * w["ux"], w["oy"] + w["comp"] * w["uy"]),
            (w["ox"] + s_borda * w["ux"], w["oy"] + s_borda * w["uy"]),
            False,
        )

    def _ativo(self):
        if self._fixo is not None:
            return self._fixo[0], self._fixo[1], True
        if self._hover is not None:
            return self._hover
        return None

    def comandos(self):
        at = self._ativo()
        if at is None:
            return []
        w, pos_m, _ok = at
        larg, _ = self._barra.dimensoes()
        cat = self._barra.categoria()
        cx, cy = w["ox"] + pos_m * w["ux"], w["oy"] + pos_m * w["uy"]
        segs, ar = leve.simbolo_esquadria_segs(cat, cx, cy, w["ux"], w["uy"], larg, w["esp"], self._ab_esq, self._dob_ini)
        linhas = [tuple(float(v) for v in s) for s in segs] + [tuple(float(v) for v in s) for s in ar]
        _b, p0, p1, _ini = self._boneca_info(w, pos_m, larg)
        d_off = w["esp"] / 2.0 + 0.25
        qx0, qy0 = p0[0] + w["nx"] * d_off, p0[1] + w["ny"] * d_off
        qx1, qy1 = p1[0] + w["nx"] * d_off, p1[1] + w["ny"] * d_off
        linhas.append((qx0, qy0, qx1, qy1))
        linhas.append((p0[0], p0[1], qx0 + w["nx"] * 0.05, qy0 + w["ny"] * 0.05))
        linhas.append((p1[0], p1[1], qx1 + w["nx"] * 0.05, qy1 + w["ny"] * 0.05))
        return [("fantasma", linhas)]

    def rotulos(self):
        at = self._ativo()
        if at is None:
            return ()
        w, pos_m, _ok = at
        larg, _ = self._barra.dimensoes()
        b_m, p0, p1, _ini = self._boneca_info(w, pos_m, larg)
        d_off = w["esp"] / 2.0 + 0.25
        mx = (p0[0] + p1[0]) / 2.0 + w["nx"] * d_off
        my = (p0[1] + p1[1]) / 2.0 + w["ny"] * d_off
        simbolo = getattr(self._barra, "_simbolo", "m")
        return ((unidades.formatar(b_m / unidades.metros_por(simbolo), simbolo), (mx, my)),)

    def _achar_parede(self, x, y):
        larg, alt = self._barra.dimensoes()
        peit = self._barra.peitoril()
        folga = max(0.25, 15.0 * self._lig.widget.metros_por_px())
        melhor = None
        for w in self._paredes_cacheadas():
            dx, dy = x - w["ox"], y - w["oy"]
            s = dx * w["ux"] + dy * w["uy"]
            dn = abs(dx * w["nx"] + dy * w["ny"])
            if dn > w["esp"] / 2.0 + folga or s < -0.25 or s > w["comp"] + 0.25:
                continue
            lim = larg / 2.0 + ES.MARGEM_MIN
            pos_m = w["comp"] / 2.0 if w["comp"] < 2.0 * lim else max(lim, min(w["comp"] - lim, s))
            ok = self._valido(w, pos_m, larg, alt, peit)
            cand = (dn, w, pos_m, ok)
            if melhor is None or cand[0] < melhor[0]:
                melhor = cand
        return (melhor[1], melhor[2], melhor[3]) if melhor is not None else None

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        self._mundo = (float(x), float(y))
        if self._fixo is not None:
            w, pos_m = self._fixo
            cx, cy = w["ox"] + pos_m * w["ux"], w["oy"] + pos_m * w["uy"]
            du = (x - cx) * w["ux"] + (y - cy) * w["uy"]
            dn = (x - cx) * w["nx"] + (y - cy) * w["ny"]
            self._ab_esq = (dn >= 0.0) != self._inverter
            self._dob_ini = du < 0.0
        else:
            self._hover = self._achar_parede(x, y)
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        self.mouse_mover(x, y, shift)
        if self._barra.categoria() == "janela":
            if self._hover is not None and self._hover[2]:
                self._criar(self._hover[0], self._hover[1], True, True)
            else:
                self._aviso(self.tr("Clique sobre uma parede válida."), 3000)
            return
        if self._fixo is None:
            if self._hover is not None and self._hover[2]:
                self._fixo = (self._hover[0], self._hover[1])
                self._texto = ""
                self._texto_invalido = False
                self.dica()
                self._lig.widget.update()
            else:
                self._aviso(self.tr("Clique sobre uma parede válida."), 3000)
            return
        w, pos_m = self._fixo
        self._fixo = None
        self._criar(w, pos_m, self._ab_esq, self._dob_ini)

    def mouse_duplo(self, x, y, shift=False) -> None:
        pass

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            if self._texto:
                self._texto, self._texto_invalido = "", False
            elif self._fixo is not None:
                self._fixo = None
                self.dica()
            else:
                self.parar()
                return True
            self._lig.widget.update()
            return True
        if tecla in (Qt.Key_Return, Qt.Key_Enter):
            if self._texto:
                return self._confirmar_boneca()
            if self._fixo is not None:
                w, pos_m = self._fixo
                self._fixo = None
                self._criar(w, pos_m, self._ab_esq, self._dob_ini)
                return True
            return False
        if mods & _MODS_TEXTO or self._ativo() is None:
            return False
        permitido = _TEXTO | {"+", "-"}
        if tecla == Qt.Key_Backspace or (texto and all(c in permitido for c in texto)):
            self._texto = self._texto[:-1] if tecla == Qt.Key_Backspace else (self._texto + texto)
            self._validar_texto()
            self._lig.widget.update()
            return True
        return False

    def _validar_texto(self):
        if not self._texto:
            self._texto_invalido = False
            return
        simbolo = getattr(self._barra, "_simbolo", "m")
        try:
            v = unidades.ler_comprimento(self._texto, simbolo) * unidades.metros_por(simbolo)
            self._texto_invalido = not (math.isfinite(v) and v >= 0.0)
        except ValueError:
            self._texto_invalido = True

    def _confirmar_boneca(self) -> bool:
        at = self._ativo()
        simbolo = getattr(self._barra, "_simbolo", "m")
        try:
            val_m = unidades.ler_comprimento(self._texto, simbolo) * unidades.metros_por(simbolo)
        except ValueError:
            val_m = -1.0
        if at is None or not math.isfinite(val_m) or val_m < 0.0:
            self._texto_invalido = True
            self._aviso(self.tr("Boneca inválida."), 3000)
            self._lig.widget.update()
            return True
        w, pos_m, _ok = at
        larg, alt = self._barra.dimensoes()
        peit = self._barra.peitoril()
        _b, _p0, _p1, lado_ini = self._boneca_info(w, pos_m, larg)
        new_pos = val_m + larg / 2.0 if lado_ini else w["comp"] - val_m - larg / 2.0
        if not self._valido(w, new_pos, larg, alt, peit):
            self._texto_invalido = True
            self._aviso(self.tr("Boneca fora dos limites da parede."), 3000)
            self._lig.widget.update()
            return True
        self._texto, self._texto_invalido = "", False
        if self._barra.categoria() == "janela":
            self._criar(w, new_pos, True, True)
        else:
            self._fixo = (w, new_pos)
            self._hover = (w, new_pos, True)
            self.dica()
            self._lig.widget.update()
        return True

    def _criar(self, w, pos_m, ab_esq, dob_ini):
        cat = self._barra.categoria()
        larg, alt = self._barra.dimensoes()
        peit = self._barra.peitoril()
        if peit is None:
            self._aviso(self.tr("Peitoril inválido."), 3000)
            return None
        tp = self._barra.tipo()
        fab = self._barra.fabrica() if tp is None else None
        geo = ES.GeoEsquadria(cat, w["guid"], pos_m, larg, alt, peit, ab_esq, dob_ini, tp)
        try:
            guid = ES.criar(self._sessao, self._historico, geo, fabrica=fab)
        except (ES.EsquadriaInvalida, ModeloOcupado) as exc:
            self._aviso(str(exc), 3500)
            self.dica()
            self._lig.widget.update()
            return None
        try:
            self._barra.recarregar(cat, EO.ler_tipos(self._sessao, cat), getattr(self._barra, "_simbolo", "m"))
        except Exception:
            pass
        self._atualizar_camada(guid)
        if self._on_criado is not None:
            self._on_criado(guid, w["guid"])
        self.dica()
        self._lig.widget.update()
        return guid

    def _atualizar_camada(self, guid):
        cam = self._lig.camada
        if not hasattr(cam, "aplicar"):
            return
        with self._sessao.ler(espera=0.2) as f:
            from openbim_app.planta2d.ligacao import esquadria_da_entidade
            info = esquadria_da_entidade(f, f.by_guid(guid), self._desl())
        if info is None:
            return
        prep = leve.preparar_esquadria(cam.nivel, *info, cam.z_c)
        cam.aplicar({guid: prep})

    def _aviso(self, texto="", ms=0) -> None:
        v = getattr(self._lig, "_v", None)
        if v is not None:
            v.aviso_estado.emit(texto, ms)

    def dica(self) -> None:
        if self._barra.categoria() == "janela":
            self._aviso(self.tr("Clique na parede para inserir janela (digite a boneca + Enter)."))
        elif self._fixo is not None:
            self._aviso(self.tr("Clique no lado e dobradiça da porta (Esc volta)."))
        else:
            self._aviso(self.tr("Clique na parede para posicionar a porta (digite a boneca + Enter)."))

    def parar(self) -> None:
        if not self._ativa:
            return
        self._ativa, self._fixo, self._hover = False, None, None
        self._texto, self._texto_invalido = "", False
        self._lig.definir_ferramenta(None)
        self._aviso()
        if (v := getattr(self._lig, "_v", None)) is not None:
            v.ferramenta_mudou.emit("selecionar")
        self._lig.widget.update()
