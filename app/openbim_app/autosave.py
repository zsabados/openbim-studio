# SPDX-License-Identifier: AGPL-3.0-or-later
"""Autosave local periódico e após recuperação (ADR-002 §4.5, §4.7 e §4.8)."""
import datetime
import hashlib
import json
import logging
import os
import shutil
import threading
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ifcopenshell

from . import divergencia as _divergencia
from . import gravacao_atomica as _gravacao_atomica
from . import gravacao_par as _gravacao_par
from . import novo_projeto as _novo_projeto
from . import obim_zip as _obim_zip
from .diario import Diario, _aplicar_lado, chave_local, codificar_ifc, lado_id_de, ler_diario, pasta_projeto, recuperar
from .gravacao_par import gravar_par, resolver_gravacao_pendente
from .lateral import Lateral
from .sessao_modelo import ModeloOcupado, ReentradaProibida, SessaoModelo
from .transacao import Historico
from .trava import TravaProjeto

INTERVALO_AUTOSAVE_S = 300
_log = logging.getLogger(__name__)


class IfcAlteradoNaSessao(Exception):
    """IFC no disco foi alterado durante a sessão antes de gravar o .obim."""

    def __init__(self, caminho, sha256: str, tamanho: int, mtime_ns: int):
        self.caminho = Path(caminho)
        self.sha256 = sha256
        self.tamanho = tamanho
        self.mtime_ns = mtime_ns
        super().__init__(f"O modelo {self.caminho.name} foi alterado fora do programa durante a sessão.")


def _revisao_pset(arquivo) -> int:
    for ps in arquivo.by_type("IfcPropertySet"):
        if ps.Name != "OBIM_Project":
            continue
        for prop in ps.HasProperties or ():
            if prop.Name == "Revision":
                val = getattr(prop.NominalValue, "wrappedValue", None)
                if isinstance(val, int) and not isinstance(val, bool):
                    return val
    return 0


class IfcSujo(RuntimeError):
    """O IFC na memória tem edições não gravadas: gravar só o .obim zeraria o diário e as perderia."""

    def __init__(self):
        super().__init__("O modelo IFC tem alterações que ainda não foram salvas no arquivo IFC.")


class LateralAlheio(ValueError):
    """Gravação do par com lateral de outro projeto pendente de escolha."""

    def __init__(self, obim=""):
        nome = Path(obim).name if obim else ""
        if nome:
            msg = f"O arquivo {nome} é de outro projeto. Escolha guardar o arquivo antigo ou criar um novo."
        else:
            msg = "Este arquivo de documentação é de outro projeto. Escolha guardar o arquivo antigo ou criar um novo."
        super().__init__(msg)


def _sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _ler_obim(caminho):
    objs = {}
    try:
        with zipfile.ZipFile(caminho) as z:
            for n in z.namelist():
                if n == "manifest.json":
                    continue
                partes = n.split("/")
                if len(partes) == 2 and partes[1].endswith(".json"):
                    objs.setdefault(partes[0], {})[partes[1][:-5]] = json.loads(z.read(n).decode("utf-8"))
    except Exception:
        pass
    return objs


def _obim_manifesto(caminho):
    try:
        with zipfile.ZipFile(caminho) as z:
            if "manifest.json" in z.namelist():
                return json.loads(z.read("manifest.json").decode("utf-8"))
    except Exception:
        pass
    return None


def _pasta_base_padrao() -> Path:
    from . import caminhos
    return caminhos.pasta_recuperacao()


def _proximo_autosave_descartado(pasta_proj: Path) -> Path:
    cand = pasta_proj / "autosave-descartado"
    n = 1
    while cand.exists():
        cand = pasta_proj / f"autosave-descartado-{n}"
        n += 1
    return cand


def _mover_para_descarte(pasta_auto: Path, pasta_proj: Path) -> Path | None:
    if not pasta_auto.exists():
        return None
    destino = _proximo_autosave_descartado(pasta_proj)
    os.replace(str(pasta_auto), str(destino))
    return destino


def _casa_lateral(base_obim_sha, lat):
    lat_sha = hashlib.sha256(lat.canonico()).hexdigest() if lat is not None else None
    if base_obim_sha is not None:
        return lat is not None and lat_sha == base_obim_sha
    return lat is None or lat.canonico() == b"{}"


@dataclass
class Projeto:
    caminho: Path
    lado_id: str
    arquivo: Any
    lateral: Lateral
    sessao: SessaoModelo
    historico: Historico
    diario: Diario | None
    autosave: Any
    recuperado: bool
    avisos: list[str]
    pendencia: str
    divergencia: object = None
    lateral_alheio: Any = None
    trava: Any = None
    somente_leitura: bool = False
    extras: dict[str, bytes] | None = None
    abriu_sem_obim: bool = False
    ifc_meta: dict[str, Any] | None = None
    modificado_local: bool = False

    @property
    def ifc_de_fora(self) -> bool:
        """IFC sem o carimbo OBIM_Project (nunca gravado por nós)."""
        return bool(self.arquivo.by_type("IfcProject")) and _gravacao_par._pset(self.arquivo)[1] is None

    def escolher_lateral(self, opcao: str) -> None:
        if self.lateral_alheio is None:
            raise ValueError("Sem lateral alheio pendente de escolha")
        if opcao == "cancelar":
            return
        if opcao == "criar_novo_lateral":
            alheio = self.lateral_alheio
            sha = _sha256(alheio)[:8]
            destino = alheio.with_name(f"{alheio.name}.alheio-{sha}")
            os.replace(alheio, destino)
            self.lateral_alheio = None
            return
        raise ValueError(f"Opção inválida para lateral alheio: {opcao!r}")


class Autosave:
    def __init__(
        self,
        sessao,
        historico,
        lateral,
        diario,
        lado_id,
        ifc_origem,
        intervalo_s=INTERVALO_AUTOSAVE_S,
        lateral_alheio=None,
        *,
        pasta_base=None,
        ifc_meta=None,
        chave_pasta=None,
        somente_obim: bool = False,
        revisao: int | None = None,
        origem_ifc_stat: tuple[int, int] | None = None,
        recuperado: bool = False,
    ):
        self._sessao = sessao
        self._historico = historico
        self._lateral = lateral
        self._diario = diario
        self._lado_id = lado_id
        self._ifc_origem = Path(ifc_origem)
        self._intervalo_s = intervalo_s
        self._lateral_alheio = lateral_alheio
        self._pasta_base = Path(pasta_base) if pasta_base is not None else None
        self._ifc_meta = dict(ifc_meta) if ifc_meta is not None else None
        self._chave_pasta = chave_pasta
        self._somente_obim = bool(somente_obim)
        self._revisao = revisao
        if origem_ifc_stat is not None:
            self._origem_ifc_size, self._origem_ifc_mtime_ns = origem_ifc_stat
        else:
            try:
                st = os.stat(self._ifc_origem)
                self._origem_ifc_size = st.st_size
                self._origem_ifc_mtime_ns = st.st_mtime_ns
            except OSError:
                self._origem_ifc_size = None
                self._origem_ifc_mtime_ns = None

        self._sujo_lock = threading.Lock()
        self._max_anotado_seq = 0
        self._seq_salvo = 0
        self._modificado = bool(recuperado)
        self._marca_ifc_gravada = historico.marca_ifc
        self._ifc_recuperado = False

        self._salvar_lock = threading.RLock()
        self._thread = None
        self._thread_lock = threading.Lock()
        self._parar_ev = None
        self._erro_thread = None

    def _chave_efetiva(self) -> str:
        if self._chave_pasta is not None:
            return self._chave_pasta
        gid = self._ifc_meta.get("ifc_project_globalid") if self._ifc_meta is not None else None
        if not gid:
            with self._sessao.ler() as arq:
                projs = arq.by_type("IfcProject")
                gid = projs[0].GlobalId if projs else None
        if not gid:
            raise ValueError("IfcProject sem GlobalId para calcular chave_local")
        self._chave_pasta = chave_local(self._ifc_origem, gid)
        return self._chave_pasta

    def _pasta_projeto(self) -> Path:
        return pasta_projeto(self._chave_efetiva(), pasta_base=self._pasta_base)

    def _obter_revisao(self) -> int:
        if self._revisao is not None:
            return self._revisao
        with self._sessao.ler() as arq:
            self._revisao = _revisao_pset(arq)
        return self._revisao

    def _obter_ifc_meta(self) -> dict:
        if self._ifc_meta is not None:
            return self._ifc_meta
        with self._sessao.ler() as arq:
            projs = arq.by_type("IfcProject")
            gid = projs[0].GlobalId if projs else None
        if not gid:
            raise ValueError("IfcProject sem GlobalId para compor ifc_meta")
        base = self._diario._base
        if not base or not base.get("ifc_sha256"):
            raise ValueError("Diário sem base válida para compor ifc_meta")
        self._ifc_meta = {
            "ifc_name": self._ifc_origem.name,
            "ifc_sha256": base["ifc_sha256"],
            "ifc_size": base["ifc_tamanho"],
            "ifc_project_globalid": gid,
        }
        return self._ifc_meta

    def _obter_lateral_alheio(self):
        if callable(self._lateral_alheio):
            return self._lateral_alheio()
        return self._lateral_alheio

    @property
    def modificado(self) -> bool:
        """Indica se ha alteracoes nao salvas no disco do projeto."""
        with self._sujo_lock:
            return self._modificado

    @property
    def ifc_sujo(self) -> bool:
        """O IFC na memória pode diferir do disco. Sem `ler()` aqui: é chamado de dentro dele."""
        h = self._historico
        return self._ifc_recuperado or h.quebrado or h.marca_ifc is not self._marca_ifc_gravada

    def anotar(self, tipo, ifc, lado):
        self._diario.anotar(tipo, ifc, lado)
        with self._sujo_lock:
            self._max_anotado_seq = self._diario.ultimo_seq
            self._modificado = True

    def salvar(self) -> bool:
        with self._thread_lock:
            fora_da_thread = threading.current_thread() is not self._thread
            err = self._erro_thread if fora_da_thread else None
            if fora_da_thread:
                self._erro_thread = None
        if err is not None:
            raise err
        with self._salvar_lock:
            with self._sujo_lock:
                if self._max_anotado_seq <= self._seq_salvo:
                    return False
            pasta_auto = self._pasta_projeto() / "autosave"
            destino_auto = pasta_auto / self._ifc_origem.name
            pasta_auto.mkdir(parents=True, exist_ok=True)

            seq_salvo = [0]
            sha_lat = [None]

            def obter_seq():
                sha_lat[0] = hashlib.sha256(self._lateral.canonico()).hexdigest()
                return self._diario.ultimo_seq

            def ao_concluir(seq_final):
                self._diario.zerar(seq_final, ifc_caminho=destino_auto, obim_sha256=sha_lat[0])
                seq_salvo[0] = seq_final

            def zerar_para_atual(seq_pendente):
                # so pendencia deste diario (seq <= ultimo_seq); orfa de sessao morta nao zera o diario novo (T09b test_06)
                if seq_pendente > self._diario.ultimo_seq:
                    return
                lat_auto = Lateral(_ler_obim(destino_auto.with_suffix(".obim")))
                self._diario.zerar(
                    seq_pendente,
                    ifc_caminho=destino_auto,
                    obim_sha256=hashlib.sha256(lat_auto.canonico()).hexdigest(),
                )

            # a base do diário tem que apontar o autosave atual antes do .bak girar (T09c4)
            resolver_gravacao_pendente(pasta_auto, destino_auto, ao_concluir=zerar_para_atual)

            origem_sha = _sha256(self._ifc_origem)
            gravar_par(
                sessao=self._sessao,
                historico=self._historico,
                lateral=self._lateral,
                destino=destino_auto,
                pasta_projeto=pasta_auto,
                lado_id=self._lado_id,
                seq=obter_seq,
                carimbo=False,
                ao_concluir=ao_concluir,
                autosave=True,
                origem_ifc_sha256=origem_sha,
            )
            with self._sujo_lock:
                self._seq_salvo = max(self._seq_salvo, seq_salvo[0])
            return True

    def gravar_normal(self):
        with self._salvar_lock:
            alheio = self._obter_lateral_alheio()
            if alheio is not None:
                raise LateralAlheio(alheio)
            self._conferir_ifc_no_disco()
            self._obter_ifc_meta()  # fora do ler() do gravar_par: o ao_concluir precisa dele pronto
            seq_salvo = [0]
            sha_lat = [None]
            marca = [None]

            def obter_seq():
                sha_lat[0] = hashlib.sha256(self._lateral.canonico()).hexdigest()
                marca[0] = self._historico.marca_ifc
                s = self._diario.ultimo_seq
                seq_salvo[0] = s
                return s

            def ao_concluir(seq_final):
                # o Casa.ifc do disco já é o nosso, mesmo se o zerar falhar: sem isso a guarda o acusaria
                self.aceitar_ifc_atual()
                self._revisao = None
                sha = sha_lat[0]
                if sha is None:
                    # obter_seq nao rodou (pendencia anterior resolvida antes); usa o Casa.obim ja gravado
                    sha = hashlib.sha256(Lateral(_ler_obim(self._ifc_origem.with_suffix(".obim"))).canonico()).hexdigest()
                self._diario.zerar(seq_final, ifc_caminho=self._ifc_origem, obim_sha256=sha)

            g_ifc, g_obim = gravar_par(
                sessao=self._sessao,
                historico=self._historico,
                lateral=self._lateral,
                destino=self._ifc_origem,
                pasta_projeto=self._pasta_projeto(),
                lado_id=self._lado_id,
                seq=obter_seq,
                carimbo=True,
                ao_concluir=ao_concluir,
                autosave=False,
            )
            self._marca_ifc_gravada, self._ifc_recuperado = marca[0], False
            self.apos_gravacao_normal(seq_salvo[0])
            return g_ifc, g_obim

    def salvar_somente_obim(self) -> bool:
        with self._thread_lock:
            fora_da_thread = threading.current_thread() is not self._thread
            err = self._erro_thread if fora_da_thread else None
            if fora_da_thread:
                self._erro_thread = None
        if err is not None:
            raise err
        with self._salvar_lock:
            with self._sujo_lock:
                if self._max_anotado_seq <= self._seq_salvo:
                    return False
            pasta_auto = self._pasta_projeto() / "autosave"
            destino_auto = pasta_auto / self._ifc_origem.name
            pasta_auto.mkdir(parents=True, exist_ok=True)
            meta = self._obter_ifc_meta()
            rev = self._obter_revisao()
            with self._sessao.ler():
                if self.ifc_sujo:  # dentro do ler(): nenhuma edição entra entre a conferência e o seq
                    return False
                sha_lat = hashlib.sha256(self._lateral.canonico()).hexdigest()
                seq_val = self._diario.ultimo_seq

                def ao_concluir(seq_final):
                    self._diario.zerar(
                        seq_final,
                        ifc_caminho=self._ifc_origem,
                        obim_sha256=sha_lat,
                        ifc_meta=meta,
                    )
                    with self._sujo_lock:
                        self._seq_salvo = max(self._seq_salvo, seq_final)

                _gravacao_par.gravar_somente_obim(
                    destino_auto,
                    self._lateral,
                    self._lado_id,
                    ifc_meta=meta,
                    revisao=rev,
                    autosave=True,
                    origem_ifc_sha256=meta["ifc_sha256"],
                    ao_concluir=ao_concluir,
                    seq=seq_val,
                )
            return True

    def aceitar_ifc_atual(self) -> None:
        """Recalcula sha256, tamanho e mtime_ns do IFC atual para permitir gravar o .obim."""
        with self._salvar_lock:
            st = os.stat(self._ifc_origem)
            sha = _sha256(self._ifc_origem)
            meta = dict(self._obter_ifc_meta())
            meta["ifc_name"] = self._ifc_origem.name
            meta["ifc_sha256"] = sha
            meta["ifc_size"] = st.st_size
            self._ifc_meta = meta
            self._origem_ifc_size = st.st_size
            self._origem_ifc_mtime_ns = st.st_mtime_ns

    def _conferir_ifc_no_disco(self) -> None:
        if self._origem_ifc_size is None or not self._ifc_origem.exists():
            return
        st = os.stat(self._ifc_origem)
        if (st.st_size, st.st_mtime_ns) == (self._origem_ifc_size, self._origem_ifc_mtime_ns):
            return
        sha_atual = _sha256(self._ifc_origem)
        if sha_atual != self._obter_ifc_meta()["ifc_sha256"]:
            raise IfcAlteradoNaSessao(self._ifc_origem, sha_atual, st.st_size, st.st_mtime_ns)
        self._origem_ifc_size, self._origem_ifc_mtime_ns = st.st_size, st.st_mtime_ns

    def gravar_normal_somente_obim(self):
        with self._salvar_lock:
            alheio = self._obter_lateral_alheio()
            if alheio is not None:
                raise LateralAlheio(alheio)
            meta = self._obter_ifc_meta()
            rev = self._obter_revisao()
            self._conferir_ifc_no_disco()
            with self._sessao.ler():
                if self.ifc_sujo:
                    raise IfcSujo()
                sha_lat = hashlib.sha256(self._lateral.canonico()).hexdigest()
                seq_val = self._diario.ultimo_seq

                def ao_concluir(seq_final):
                    self._diario.zerar(
                        seq_final,
                        ifc_caminho=self._ifc_origem,
                        obim_sha256=sha_lat,
                        ifc_meta=meta,
                    )

                gravado = _gravacao_par.gravar_somente_obim(
                    self._ifc_origem,
                    self._lateral,
                    self._lado_id,
                    ifc_meta=meta,
                    revisao=rev,
                    autosave=False,
                    ao_concluir=ao_concluir,
                    seq=seq_val,
                )
            self.apos_gravacao_normal(seq_val)
            return gravado

    def confirmar_confere_disco(self) -> None:
        """Rebaseia o diário para o .obim atual do disco e limpa o autosave sob _salvar_lock."""
        with self._salvar_lock:
            meta = self._obter_ifc_meta()
            with self._sessao.ler():
                if self.ifc_sujo:
                    raise IfcSujo()
                sha_lat = hashlib.sha256(self._lateral.canonico()).hexdigest()
                seq_val = self._diario.ultimo_seq if self._diario is not None else 0
                if self._diario is not None:
                    self._diario.zerar(
                        seq_val,
                        ifc_caminho=self._ifc_origem,
                        obim_sha256=sha_lat,
                        ifc_meta=meta,
                    )
            self.apos_gravacao_normal(seq_val)

    def ifc_alterado_no_disco(self) -> bool:
        """Indica se o arquivo IFC de origem mudou no disco desde a abertura ou último aceite."""
        with self._salvar_lock:
            if self._origem_ifc_size is None or not self._ifc_origem.exists():
                return False
            st = os.stat(self._ifc_origem)
            if (st.st_size, st.st_mtime_ns) == (self._origem_ifc_size, self._origem_ifc_mtime_ns):
                return False
            meta = self._obter_ifc_meta()
            sha_atual = _sha256(self._ifc_origem)
            if sha_atual != meta["ifc_sha256"]:
                return True
            self._origem_ifc_size = st.st_size
            self._origem_ifc_mtime_ns = st.st_mtime_ns
            return False

    def _nome_projeto(self, nome=None):  # fora do Ctrl+Z e do diario; sem `nome` so le
        with self._sessao.escrever() as esc:
            proj = esc.arquivo.by_type("IfcProject")[0]
            antes = proj.Name
            if nome is not None:
                with self._historico.fora_do_historico(esc):
                    proj.Name = nome
            return antes

    def _restaurar_nome(self, nome):  # grava direto (aceita None), fora do Ctrl+Z e do diario
        with self._sessao.escrever() as esc, self._historico.fora_do_historico(esc):
            esc.arquivo.by_type("IfcProject")[0].Name = nome

    def salvar_como(self, destino_ifc, preparar_lateral=None, *, usar_ifc_atual=False, primeiro_salvar=False):
        """Executa o fluxo completo de Salvar como: trava nova, IFC e .obim no destino e troca de diário.
        IFC limpo: cópia de bytes. IFC sujo: grava o modelo da memória (carimbo e lado novo); a origem não é tocada."""
        destino_ifc = Path(destino_ifc)
        if primeiro_salvar and (_novo_projeto.destino_ocupado(destino_ifc) or _novo_projeto.e_sem_nome(destino_ifc)):
            raise _novo_projeto.ProjetoJaExiste(f"ja existe um projeto em {destino_ifc}")
        with self._salvar_lock:
            meta_origem = self._obter_ifc_meta()
            gid = meta_origem.get("ifc_project_globalid")
            if not gid:
                raise ValueError("Projeto sem identificador para calcular a pasta de trabalho.")
            chave_nova = chave_local(destino_ifc, gid)
            pasta_nova = pasta_projeto(chave_nova, pasta_base=self._pasta_base)
            trava_nova = TravaProjeto.adquirir(pasta_nova, ifc_caminho=destino_ifc)
            diario_novo = None
            carimbo_antes = nome_antes = None
            trocou = False
            try:
                if preparar_lateral is not None:
                    preparar_lateral()
                if primeiro_salvar:  # o nome provisorio sai; grava em modo par mesmo com o IFC limpo
                    nome_antes, trocou = self._nome_projeto(destino_ifc.stem), True
                origem_ifc = self._ifc_origem
                obim_origem = origem_ifc.with_suffix(".obim")
                extras_orig = {}
                if obim_origem.exists():
                    try:
                        extras_orig = dict(_obim_zip.ler(obim_origem).extras)
                    except Exception:
                        extras_orig = {}

                novo_side_id = str(uuid.uuid4())
                destino_ifc.parent.mkdir(parents=True, exist_ok=True)

                sujo = self.ifc_sujo or primeiro_salvar
                if sujo:
                    carimbo_antes = _gravacao_par._ler_carimbo(self._sessao)
                    marca, sha_mem = [None], [None]

                    def _obter_seq():  # dentro do ler() do gravar_par
                        marca[0] = self._historico.marca_ifc
                        sha_mem[0] = hashlib.sha256(self._lateral.canonico()).hexdigest()
                        return 0  # diário do destino é novo

                    g_ifc, _ = gravar_par(
                        self._sessao, self._historico, self._lateral, destino_ifc, pasta_nova, novo_side_id,
                        _obter_seq, extras=extras_orig, forcar_lado_id=True,
                    )
                    sha_lat = sha_mem[0]
                    meta_novo = {**meta_origem, "ifc_name": destino_ifc.name,
                                 "ifc_sha256": g_ifc.sha256, "ifc_size": g_ifc.tamanho}
                else:
                    if usar_ifc_atual:
                        st_orig = os.stat(origem_ifc)
                        sha_esperado = _sha256(origem_ifc)
                        tam_esperado = st_orig.st_size
                        meta_base = {**meta_origem, "ifc_sha256": sha_esperado, "ifc_size": tam_esperado}
                    else:
                        st_orig = None
                        sha_esperado = meta_origem["ifc_sha256"]
                        tam_esperado = meta_origem["ifc_size"]
                        meta_base = meta_origem

                    def _copiar_ifc(tmp_path):
                        with open(origem_ifc, "rb") as f_in, open(tmp_path, "wb") as f_out:
                            shutil.copyfileobj(f_in, f_out, length=1 << 20)

                    def _conferir_copia(tmp_path):
                        _gravacao_atomica.conferir_ifc(tmp_path)
                        sha_tmp = _sha256(tmp_path)
                        tam_tmp = os.stat(tmp_path).st_size
                        if sha_tmp != sha_esperado or tam_tmp != tam_esperado:
                            raise ValueError(f"A cópia de {destino_ifc.name} não confere com o arquivo original.")
                        if st_orig is not None:
                            st_agora = os.stat(origem_ifc)
                            if (st_agora.st_size, st_agora.st_mtime_ns) != (st_orig.st_size, st_orig.st_mtime_ns):
                                if _sha256(origem_ifc) != sha_esperado:
                                    raise ValueError(
                                        f"O arquivo {origem_ifc.name} foi alterado novamente durante a cópia."
                                    )

                    _gravacao_atomica.gravar_atomico(destino_ifc, _copiar_ifc, conferir=_conferir_copia)

                    meta_novo = {**meta_base, "ifc_name": destino_ifc.name}
                    rev = self._obter_revisao()
                    with self._sessao.ler():
                        sha_lat = hashlib.sha256(self._lateral.canonico()).hexdigest()
                        _gravacao_par.gravar_somente_obim(
                            destino_ifc,
                            self._lateral,
                            novo_side_id,
                            ifc_meta=meta_novo,
                            revisao=rev,
                            autosave=False,
                            extras=extras_orig,
                            forcar_lado_id=True,
                        )

                diario_novo = Diario.abrir(
                    chave_nova,
                    destino_ifc,
                    obim_sha256=sha_lat,
                    pasta_base=self._pasta_base,
                    ifc_sha256=meta_novo["ifc_sha256"],
                    ifc_tamanho=meta_novo["ifc_size"],
                )
                st = os.stat(destino_ifc)
                pasta_antiga = self._pasta_projeto()
                diario_antigo = self._diario

                self._ifc_origem = destino_ifc
                self._chave_pasta = chave_nova
                self._diario = diario_novo
                self._lado_id = novo_side_id
                self._ifc_meta = meta_novo
                self._lateral_alheio = None
                self._origem_ifc_size = st.st_size
                self._origem_ifc_mtime_ns = st.st_mtime_ns
                if sujo:
                    self._marca_ifc_gravada, self._ifc_recuperado = marca[0], False
                    self._revisao = None  # o carimbo subiu a Revision
                with self._sujo_lock:
                    self._seq_salvo = diario_novo.ultimo_seq
                    self._max_anotado_seq = diario_novo.ultimo_seq
                    self._modificado = False
            except BaseException:
                if diario_novo is not None:
                    try:
                        diario_novo.fechar()
                    except Exception:
                        pass
                if trocou:
                    try:
                        self._restaurar_nome(nome_antes)
                    except Exception:
                        pass
                if carimbo_antes is not None:
                    try:  # a memória volta a bater com a origem, que não foi gravada
                        _gravacao_par._reverter_carimbo(self._sessao, self._historico, *carimbo_antes)
                    except Exception:
                        pass
                trava_nova.soltar()
                raise

            if diario_antigo is not None:
                try:
                    diario_antigo.zerar(diario_antigo.ultimo_seq)
                except Exception as exc:
                    _log.warning("Erro ao zerar diário antigo após Salvar como: %s", exc)
                try:
                    diario_antigo.fechar()
                except Exception as exc:
                    _log.warning("Erro ao fechar diário antigo após Salvar como: %s", exc)
            pasta_auto_antiga = pasta_antiga / "autosave"
            if pasta_auto_antiga.exists():
                for item in list(pasta_auto_antiga.iterdir()):
                    try:
                        if item.is_dir() and not item.is_symlink():
                            shutil.rmtree(item)
                        else:
                            item.unlink()
                    except Exception as exc:
                        _log.warning("Erro ao limpar autosave antigo (%s): %s", item, exc)
            return trava_nova, diario_novo, novo_side_id, extras_orig

    def apos_gravacao_normal(self, seq=None):
        with self._salvar_lock:
            with self._sujo_lock:
                if seq is not None:
                    self._seq_salvo = max(self._seq_salvo, seq)
                else:
                    self._seq_salvo = max(self._seq_salvo, self._diario.ultimo_seq, self._max_anotado_seq)
                seq_atual = max(getattr(self._diario, "ultimo_seq", 0), self._max_anotado_seq)
                self._modificado = seq_atual > self._seq_salvo
            pasta_auto = self._pasta_projeto() / "autosave"
            if pasta_auto.exists():
                for item in list(pasta_auto.iterdir()):
                    if item.is_dir() and not item.is_symlink():
                        shutil.rmtree(item)
                    else:
                        item.unlink()

    def iniciar(self):
        with self._thread_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            ev = threading.Event()
            self._parar_ev = ev
            self._thread = threading.Thread(target=self._loop, args=(ev,), daemon=True)
            self._thread.start()

    def _loop(self, parar_ev):
        while not parar_ev.wait(self._intervalo_s):
            if parar_ev.is_set():
                break
            try:
                if self._somente_obim:
                    self.salvar_somente_obim()
                else:
                    self.salvar()
            except BaseException as e:
                with self._thread_lock:
                    if self._erro_thread is None:
                        self._erro_thread = e

    def parar(self):
        try:
            with self._sessao.ler(espera=0):
                pass
        except ReentradaProibida:
            raise RuntimeError("parar() não pode ser chamado dentro da sessão")
        except ModeloOcupado:
            pass

        with self._thread_lock:
            t = self._thread
            ev = self._parar_ev
            if ev is not None:
                ev.set()
        if t is not None:
            t.join()
            with self._thread_lock:
                if self._thread is t:
                    self._thread = None
                    self._parar_ev = None
        with self._thread_lock:
            err = self._erro_thread
            self._erro_thread = None
        if err is not None:
            raise err


def _meta_ifc(ifc_path: Path, arq_disco, ifc_sha_disco: str, ifc_size: int | None = None) -> tuple[dict, str]:
    projs = arq_disco.by_type("IfcProject")
    globalid = projs[0].GlobalId if projs else None
    chave = chave_local(ifc_path, globalid)
    meta = {
        "ifc_name": ifc_path.name,
        "ifc_sha256": ifc_sha_disco,
        "ifc_size": os.stat(ifc_path).st_size if ifc_size is None else ifc_size,
        "ifc_project_globalid": globalid,
    }
    return meta, chave


def _resolver_lateral_disco(
    ifc_path, obim_path, arq_disco, ifc_sha_disco, escolher_divergencia, *, tolerar_ifc_invalido=False
):
    avisos = []
    lateral_alheio = None
    classificacao = None
    erro_div = None
    abriu_sem_obim = False
    if obim_path.exists():
        try:
            classificacao = _divergencia.classificar(
                ifc_path, obim=obim_path, arquivo_ifc=arq_disco, ifc_sha256=ifc_sha_disco
            )
            if classificacao.caso == "D5":
                lateral_alheio = obim_path
        except _divergencia.LateralIncompativel as e:
            if not tolerar_ifc_invalido:
                raise
            try:
                leitura = _obim_zip.ler(obim_path)
            except Exception:
                raise e
            if not leitura.somente_leitura:
                raise
            avisos.append(str(e))
            return leitura.lateral, None, None, None, avisos, False
        except _divergencia.IfcInvalido as e:
            if not tolerar_ifc_invalido:
                raise
            avisos.append(str(e))
            return Lateral(), None, None, None, avisos, False
        except ValueError as e:
            erro_div = e
    if lateral_alheio is not None:
        lateral_disco = Lateral()
    elif classificacao is not None and classificacao.caso == "D2" and escolher_divergencia is not None:
        escolha = escolher_divergencia(classificacao)
        if escolha == "usar_obim":
            lateral_disco = Lateral(_ler_obim(obim_path))
        elif escolha == "abrir_sem_obim":
            lateral_disco = Lateral()
            abriu_sem_obim = True
        else:
            raise ValueError(f"Opção inválida para divergência: {escolha!r}")
    else:
        lateral_disco = Lateral(_ler_obim(obim_path)) if obim_path.exists() else Lateral()
    return lateral_disco, lateral_alheio, classificacao, erro_div, avisos, abriu_sem_obim


def _abrir_sem_diario(
    ifc_path, obim_path, arq_disco, ifc_sha_disco, lado_id, divergencia,
    *, somente_leitura=False, escolher_divergencia=None, avisos_extra=(),
) -> Projeto:
    avisos = list(avisos_extra)
    ifc_invalido_msg = None
    if somente_leitura:
        try:
            _divergencia._validar_arquivo_ifc(arq_disco, ifc_path)
        except _divergencia.IfcInvalido as e:
            ifc_invalido_msg = str(e)
            avisos.append(ifc_invalido_msg)
    if ifc_invalido_msg is not None:
        lateral_disco, lateral_alheio, classificacao, erro_div, abriu_sem_obim = Lateral(), None, None, None, False
    else:
        lateral_disco, lateral_alheio, classificacao, erro_div, av_lat, abriu_sem_obim = _resolver_lateral_disco(
            ifc_path, obim_path, arq_disco, ifc_sha_disco, escolher_divergencia,
            tolerar_ifc_invalido=somente_leitura,
        )
        avisos.extend(av_lat)
    sessao = SessaoModelo(arq_disco)
    pr_ref: list[Projeto] = []
    historico = Historico(
        sessao,
        lateral_disco,
        codificar=codificar_ifc,
        anotar=None if somente_leitura else (lambda *_a: pr_ref and setattr(pr_ref[0], "modificado_local", True)),
    )
    resultado_div = None
    if divergencia and ifc_invalido_msg is None:
        if erro_div is not None:
            historico.encerrar()
            raise erro_div
        try:
            resultado_div = classificacao if classificacao is not None else _divergencia.classificar(
                ifc_path, obim=obim_path, arquivo_ifc=arq_disco, ifc_sha256=ifc_sha_disco
            )
        except _divergencia.LateralIncompativel:
            if not somente_leitura:
                historico.encerrar()
                raise
            resultado_div = None
        if resultado_div is not None and resultado_div.aviso and not abriu_sem_obim:
            avisos.append(resultado_div.aviso)
    ifc_meta_local = None
    extras_local = None
    if not somente_leitura and ifc_invalido_msg is None:
        ifc_meta_local, _ = _meta_ifc(ifc_path, arq_disco, ifc_sha_disco)
        if obim_path.exists() and not abriu_sem_obim and lateral_alheio is None:
            try:
                extras_local = dict(_obim_zip.ler(obim_path).extras)
            except Exception:
                extras_local = None
    pr = Projeto(
        caminho=ifc_path,
        lado_id=lado_id,
        arquivo=arq_disco,
        lateral=lateral_disco,
        sessao=sessao,
        historico=historico,
        diario=None,
        autosave=None,
        recuperado=False,
        avisos=avisos,
        pendencia="somente_leitura" if somente_leitura else "sem_pasta_local",
        divergencia=resultado_div,
        lateral_alheio=lateral_alheio,
        trava=None,
        somente_leitura=somente_leitura,
        extras=extras_local,
        abriu_sem_obim=abriu_sem_obim,
        ifc_meta=ifc_meta_local,
    )
    pr_ref.append(pr)
    return pr


def abrir_projeto(
    ifc_caminho,
    perguntar,
    divergencia=False,
    *,
    obim_caminho=None,
    pasta_base=None,
    arquivo_ifc=None,
    ifc_sha256=None,
    origem_ifc_stat=None,
    escolher_divergencia=None,
    somente_leitura=False,
) -> Projeto:
    ifc_path = Path(ifc_caminho).resolve()
    obim_path = Path(obim_caminho).resolve() if obim_caminho is not None else ifc_path.with_suffix(".obim")
    arq_disco = arquivo_ifc if arquivo_ifc is not None else ifcopenshell.open(str(ifc_path))
    if origem_ifc_stat is None:
        st_ifc = os.stat(ifc_path)
        origem_ifc_stat = (st_ifc.st_size, st_ifc.st_mtime_ns)
    ifc_sha_disco = ifc_sha256 if ifc_sha256 is not None else _sha256(ifc_path)
    lado_id = lado_id_de(arq_disco, ifc_sha_disco)

    if somente_leitura:
        return _abrir_sem_diario(
            ifc_path, obim_path, arq_disco, ifc_sha_disco, lado_id, divergencia,
            somente_leitura=True, escolher_divergencia=escolher_divergencia,
        )

    _divergencia._validar_arquivo_ifc(arq_disco, ifc_path)
    ifc_meta, chave = _meta_ifc(ifc_path, arq_disco, ifc_sha_disco, ifc_size=origem_ifc_stat[0])
    erro_caminho = None
    if pasta_base is not None:
        base_resolvida = Path(pasta_base)
    else:
        try:
            base_resolvida = _pasta_base_padrao()
        except Exception as e:
            from .caminhos import ErroCaminho
            if not isinstance(e, ErroCaminho):
                raise
            erro_caminho = str(e)
            base_resolvida = None

    if erro_caminho is not None:
        return _abrir_sem_diario(
            ifc_path, obim_path, arq_disco, ifc_sha_disco, lado_id, divergencia,
            somente_leitura=False, escolher_divergencia=escolher_divergencia,
            avisos_extra=[f"Pasta de recuperação indisponível ({erro_caminho}); seguindo sem autosave local."],
        )

    pasta_proj = pasta_projeto(chave, pasta_base=base_resolvida)
    trava = TravaProjeto.adquirir(pasta_proj, ifc_caminho=ifc_path)
    try:
        pr = _abrir_projeto_interno(
            ifc_path, perguntar, divergencia,
            obim_path=obim_path, pasta_base=base_resolvida, chave=chave, ifc_meta=ifc_meta,
            pasta_proj=pasta_proj, arq_disco=arq_disco, ifc_sha_disco=ifc_sha_disco,
            lado_id=lado_id, escolher_divergencia=escolher_divergencia,
            origem_ifc_stat=origem_ifc_stat,
        )
        pr.trava = trava
        return pr
    except BaseException:
        trava.soltar()
        raise


def _aplicar_escolha_d2(classificacao, escolher_divergencia, lateral_disco, lat_sha_disco):
    if classificacao is not None and classificacao.caso == "D2" and escolher_divergencia is not None:
        escolha = escolher_divergencia(classificacao)
        if escolha == "abrir_sem_obim":
            lat_vazio = Lateral()
            return lat_vazio, hashlib.sha256(lat_vazio.canonico()).hexdigest(), True
        if escolha != "usar_obim":
            raise ValueError(f"Opção inválida para divergência: {escolha!r}")
    return lateral_disco, lat_sha_disco, False


def _abrir_projeto_interno(
    ifc_path,
    perguntar,
    divergencia=False,
    *,
    obim_path=None,
    pasta_base,
    chave,
    ifc_meta,
    pasta_proj,
    arq_disco,
    ifc_sha_disco,
    lado_id,
    escolher_divergencia=None,
    origem_ifc_stat=None,
) -> Projeto:
    obim_path = obim_path if obim_path is not None else ifc_path.with_suffix(".obim")
    avisos = []
    recuperado = False
    ifc_recuperado = False  # só quando recuperar() reaplica de fato (D2 "usar_obim" repõe só o lateral)
    abriu_sem_obim = False

    # 1) Resolver gravação pendente do par do usuário em pasta_projeto(lado_id)
    def ao_concluir_usuario(seq):
        diario_caminho = pasta_proj / "diario" / "diario.obimlog"
        if diario_caminho.exists():
            regs_c, av_c = ler_diario(str(diario_caminho))
            if av_c:
                avisos.extend(av_c)
            if regs_c:
                lat_sha = None
                if obim_path.exists():
                    try:
                        if _divergencia.classificar(ifc_path, obim=obim_path).caso == "D5":
                            lat_sha = hashlib.sha256(Lateral().canonico()).hexdigest()
                        else:
                            lat_sha = hashlib.sha256(Lateral(_ler_obim(obim_path)).canonico()).hexdigest()
                    except _divergencia.LateralIncompativel:
                        raise
                    except ValueError:
                        lat_sha = hashlib.sha256(Lateral(_ler_obim(obim_path)).canonico()).hexdigest()
                d = Diario.continuar(diario_caminho, chave, regs_c[0], regs_c[-1]["seq"])
                try:
                    d.zerar(seq, ifc_caminho=ifc_path, obim_sha256=lat_sha)
                finally:
                    d.fechar()

    pendencia = resolver_gravacao_pendente(pasta_proj, ifc_path, ao_concluir=ao_concluir_usuario)
    if pendencia not in ("sem_pendencia", "concluido", "desfeito"):
        avisos.append(f"gravação pendente do par não pôde ser resolvida ({pendencia})")

    if pendencia in ("concluido", "desfeito"):
        st_ifc = os.stat(ifc_path)
        origem_ifc_stat = (st_ifc.st_size, st_ifc.st_mtime_ns)
        ifc_sha_disco = _sha256(ifc_path)
        arq_disco = ifcopenshell.open(str(ifc_path))
        ifc_meta, chave = _meta_ifc(ifc_path, arq_disco, ifc_sha_disco)

    lateral_alheio = None
    classificacao = None
    erro_div = None
    abriu_sem_obim = False
    if obim_path.exists():
        try:
            classificacao = _divergencia.classificar(
                ifc_path, obim=obim_path, arquivo_ifc=arq_disco, ifc_sha256=ifc_sha_disco
            )
            if classificacao.caso == "D5":
                lateral_alheio = obim_path
        except _divergencia.LateralIncompativel:
            raise
        except ValueError as e:
            erro_div = e

    if lateral_alheio is not None:
        lateral_disco = Lateral()
        lat_sha_disco = hashlib.sha256(lateral_disco.canonico()).hexdigest()
    else:
        lateral_disco = Lateral(_ler_obim(obim_path)) if obim_path.exists() else Lateral()
        lat_sha_disco = hashlib.sha256(lateral_disco.canonico()).hexdigest() if obim_path.exists() else None

    # 2) Pendência e par do autosave em <pasta>/autosave/
    pasta_auto = pasta_proj / "autosave"
    auto_ifc = pasta_auto / ifc_path.name
    auto_obim = auto_ifc.with_suffix(".obim")
    def ao_concluir_autosave(seq):
        man = _obim_manifesto(auto_obim)
        if not man or man.get("origem_ifc_sha256") != ifc_sha_disco:
            return
        diario_caminho = pasta_proj / "diario" / "diario.obimlog"
        if not diario_caminho.exists():
            return
        regs_c, _av = ler_diario(str(diario_caminho))
        if not regs_c or seq > regs_c[-1]["seq"]:
            return
        d = Diario.continuar(diario_caminho, chave, regs_c[0], regs_c[-1]["seq"])
        try:
            lat_sha = hashlib.sha256(Lateral(_ler_obim(auto_obim)).canonico()).hexdigest()
            d.zerar(seq, ifc_caminho=auto_ifc, obim_sha256=lat_sha)
        finally:
            d.fechar()

    if (pasta_auto / "gravacao.json").exists():
        res_auto = resolver_gravacao_pendente(pasta_auto, auto_ifc, ao_concluir=ao_concluir_autosave)
        if res_auto not in ("sem_pendencia", "concluido", "desfeito"):
            avisos.append(f"gravação pendente do autosave não pôde ser resolvida ({res_auto}); autosave descartado")
            _mover_para_descarte(pasta_auto, pasta_proj)

    # 3) O diário
    diario_caminho = pasta_proj / "diario" / "diario.obimlog"
    regs = []
    if diario_caminho.exists():
        regs, av_d = ler_diario(str(diario_caminho))
        if av_d:
            avisos.extend(av_d)

    base_que_casa = None
    candidato_ifc = None
    candidato_lat = None

    if regs:
        base_reg = regs[0]
        base_ifc_sha = base_reg.get("ifc_sha256")
        base_obim_sha = base_reg.get("obim_sha256")

        # Candidato 1: Casa.ifc + Casa.obim
        if base_ifc_sha == ifc_sha_disco and _casa_lateral(base_obim_sha, lateral_disco):
            base_que_casa = "casa"
            candidato_ifc = ifc_path
            candidato_lat = lateral_disco

        # Candidato 1b: Casa.ifc + Casa.obim.bak (queda entre gravar .obim e zerar diario)
        obim_bak = obim_path.with_name(obim_path.name + ".bak")
        if base_que_casa is None and base_obim_sha is not None and obim_bak.exists() and base_ifc_sha == ifc_sha_disco:
            lat_obim_bak = Lateral(_ler_obim(obim_bak))
            if _casa_lateral(base_obim_sha, lat_obim_bak):
                base_que_casa = "casa_bak"
                candidato_ifc = ifc_path
                candidato_lat = lat_obim_bak

        # Candidato 2: autosave (.obim somente ou par legado .ifc + .obim)
        if base_que_casa is None and auto_obim.exists():
            man = _obim_manifesto(auto_obim)
            if man and man.get("origem_ifc_sha256") == ifc_sha_disco:
                lat_auto = Lateral(_ler_obim(auto_obim))
                ifc_cand = auto_ifc if auto_ifc.exists() else ifc_path
                sha_cand = _sha256(auto_ifc) if auto_ifc.exists() else ifc_sha_disco
                if base_ifc_sha == sha_cand and _casa_lateral(base_obim_sha, lat_auto):
                    base_que_casa = "autosave"
                    candidato_ifc = ifc_cand
                    candidato_lat = lat_auto

        # Candidato 3: .bak do autosave
        auto_ifc_bak = auto_ifc.with_name(auto_ifc.name + ".bak")
        auto_obim_bak = auto_obim.with_name(auto_obim.name + ".bak")
        if base_que_casa is None and auto_obim_bak.exists():
            man_bak = _obim_manifesto(auto_obim_bak)
            if man_bak and man_bak.get("origem_ifc_sha256") == ifc_sha_disco:
                lat_bak = Lateral(_ler_obim(auto_obim_bak))
                ifc_cand = auto_ifc_bak if auto_ifc_bak.exists() else ifc_path
                sha_cand = _sha256(auto_ifc_bak) if auto_ifc_bak.exists() else ifc_sha_disco
                if base_ifc_sha == sha_cand and _casa_lateral(base_obim_sha, lat_bak):
                    base_que_casa = "autosave_bak"
                    candidato_ifc = ifc_cand
                    candidato_lat = lat_bak

        # Candidato 4: base vazia (ex.: D2 "abrir_sem_obim") com o mesmo IFC
        if base_que_casa is None and base_ifc_sha == ifc_sha_disco and base_obim_sha is not None:
            lat_vazio = Lateral()
            if _casa_lateral(base_obim_sha, lat_vazio):
                base_que_casa = "sem_obim"
                candidato_ifc = ifc_path
                candidato_lat = lat_vazio

    if regs and base_que_casa is None:
        # Verificar se ha trabalho recuperavel de um IFC anterior trocado na queda (D2 na recuperacao)
        base_reg = regs[0]
        base_ifc_sha = base_reg.get("ifc_sha256")
        base_obim_sha = base_reg.get("obim_sha256")
        lat_trocado = None
        obim_trocado = obim_path
        if base_ifc_sha and base_ifc_sha != ifc_sha_disco:
            for cand_obim in (auto_obim, auto_obim_bak):
                if cand_obim.exists():
                    man_t = _obim_manifesto(cand_obim)
                    if man_t and man_t.get("origem_ifc_sha256") == base_ifc_sha:
                        lat_cand = Lateral(_ler_obim(cand_obim))
                        if _casa_lateral(base_obim_sha, lat_cand):
                            lat_trocado = lat_cand
                            obim_trocado = cand_obim
                            break
            if lat_trocado is None and not auto_obim.exists() and len(regs) > 1 and _casa_lateral(base_obim_sha, lateral_disco):
                lat_trocado = Lateral(_ler_obim(obim_path)) if obim_path.exists() else Lateral()

        if lat_trocado is not None and escolher_divergencia is not None:
            res_rec = _divergencia.Resultado(
                "D2", aviso=_divergencia.D2.format(0), opcoes=_divergencia.D2_OP,
                vinculado=True, ifc=ifc_path, obim=obim_trocado,
            )
            escolha_rec = escolher_divergencia(res_rec)
            if escolha_rec == "usar_obim":
                for reg in regs[1:]:
                    _aplicar_lado(lat_trocado, reg.get("lado") or [], reg.get("tipo") != "desfazer")
                arquivo_final = arq_disco
                lateral_final = lat_trocado
                recuperado = True
                if any(r.get("ifc") for r in regs[1:]):  # o 1o salvar zera o diário: guarda a cópia antes
                    guardado = pasta_proj / f"diario-descartado-{uuid.uuid4().hex[:8]}.obimlog"
                    shutil.copy2(diario_caminho, guardado)
                    avisos.append(f"As alterações do modelo não voltam. Elas ficaram guardadas em {guardado}")
                diario_obj = Diario.continuar(diario_caminho, chave, regs[0], regs[-1]["seq"])
            elif escolha_rec == "abrir_sem_obim":
                abriu_sem_obim = True
                _mover_para_descarte(pasta_auto, pasta_proj)
                d = Diario.abrir(
                    chave, ifc_path, obim_sha256=lat_sha_disco, pasta_base=pasta_base,
                    ifc_sha256=ifc_sha_disco, ifc_tamanho=ifc_meta["ifc_size"],
                )
                avisos.append(f"Recuperação recusada para IFC alterado; arquivos preservados em {pasta_proj}")
                arquivo_final, lateral_final, recuperado, diario_obj = arq_disco, lateral_disco, False, d
            else:
                raise ValueError(f"Opção inválida para divergência: {escolha_rec!r}")
        else:
            if lat_trocado is not None:
                _mover_para_descarte(pasta_auto, pasta_proj)
            avisos.append("base do diário não confere com o modelo atual; diário descartado")
            lateral_disco, lat_sha_disco, abriu_sem_obim = _aplicar_escolha_d2(
                classificacao, escolher_divergencia, lateral_disco, lat_sha_disco
            )
            d = Diario.abrir(
                chave, ifc_path, obim_sha256=lat_sha_disco, pasta_base=pasta_base,
                ifc_sha256=ifc_sha_disco, ifc_tamanho=ifc_meta["ifc_size"],
            )
            arquivo_final = arq_disco
            lateral_final = lateral_disco
            recuperado = False
            diario_obj = d
    elif regs and base_que_casa is not None:
        ha_trabalho = (len(regs) > 1) or (base_que_casa in ("autosave", "autosave_bak"))
        if ha_trabalho:
            hora_dt = datetime.datetime.fromisoformat(regs[-1]["hora"]).astimezone()
            texto_perg = f"Recuperar o trabalho de {hora_dt.strftime('%H:%M')}?"
            if perguntar(texto_perg):
                mesmo_arq = candidato_ifc == ifc_path
                arquivo_final, lateral_final, av_rec = recuperar(
                    candidato_ifc, diario_caminho, lateral=candidato_lat,
                    arquivo_ifc=arq_disco if mesmo_arq else None,
                    ifc_sha256=ifc_sha_disco if mesmo_arq else None,
                )
                if av_rec:
                    avisos.extend(av_rec)
                recuperado = True
                ifc_recuperado = not mesmo_arq or any(r.get("ifc") for r in regs[1:])
                diario_obj = Diario.continuar(diario_caminho, chave, regs[0], regs[-1]["seq"])
            else:
                lateral_disco, lat_sha_disco, abriu_sem_obim = _aplicar_escolha_d2(
                    classificacao, escolher_divergencia, lateral_disco, lat_sha_disco
                )
                _mover_para_descarte(pasta_auto, pasta_proj)
                d = Diario.abrir(
                    chave, ifc_path, obim_sha256=lat_sha_disco, pasta_base=pasta_base,
                    ifc_sha256=ifc_sha_disco, ifc_tamanho=ifc_meta["ifc_size"],
                )
                arquivo_final = arq_disco
                lateral_final = lateral_disco
                recuperado = False
                diario_obj = d
        else:
            lateral_disco, lat_sha_disco, abriu_sem_obim = _aplicar_escolha_d2(
                classificacao, escolher_divergencia, lateral_disco, lat_sha_disco
            )
            diario_obj = Diario.continuar(diario_caminho, chave, regs[0], regs[-1]["seq"])
            arquivo_final = arq_disco
            lateral_final = lateral_disco
            recuperado = False
    else:
        lateral_disco, lat_sha_disco, abriu_sem_obim = _aplicar_escolha_d2(
            classificacao, escolher_divergencia, lateral_disco, lat_sha_disco
        )
        d = Diario.abrir(
            chave, ifc_path, obim_sha256=lat_sha_disco, pasta_base=pasta_base,
            ifc_sha256=ifc_sha_disco, ifc_tamanho=ifc_meta["ifc_size"],
        )
        arquivo_final = arq_disco
        lateral_final = lateral_disco
        recuperado = False
        diario_obj = d

    sessao = SessaoModelo(arquivo_final)
    auto_ref = []
    historico = Historico(
        sessao,
        lateral_final,
        codificar=codificar_ifc,
        anotar=lambda tipo, ifc, lado: auto_ref[0].anotar(tipo, ifc, lado),
    )
    pr = None

    def _obter_alheio():
        return pr.lateral_alheio if pr is not None else lateral_alheio

    autosave = Autosave(
        sessao=sessao,
        historico=historico,
        lateral=lateral_final,
        diario=diario_obj,
        lado_id=lado_id,
        ifc_origem=ifc_path,
        lateral_alheio=_obter_alheio,
        pasta_base=pasta_base,
        ifc_meta=ifc_meta,
        chave_pasta=chave,
        somente_obim=True,
        revisao=_revisao_pset(arquivo_final),
        origem_ifc_stat=origem_ifc_stat,
        recuperado=recuperado,
    )
    auto_ref.append(autosave)

    if recuperado and regs:
        autosave._ifc_recuperado = ifc_recuperado
        with autosave._sujo_lock:
            autosave._seq_salvo = regs[0].get("seq", 0)
            autosave._max_anotado_seq = regs[-1]["seq"]

    resultado_div = None
    if divergencia:
        if erro_div is not None:
            try:
                diario_obj.fechar()
            finally:
                historico.encerrar()
            raise erro_div
        if classificacao is not None:
            resultado_div = classificacao
        else:
            resultado_div = _divergencia.classificar(
                ifc_path, obim=obim_path, arquivo_ifc=arq_disco, ifc_sha256=ifc_sha_disco
            )
        if resultado_div is not None and resultado_div.aviso and not abriu_sem_obim:
            avisos.append(resultado_div.aviso)

    extras_disco = None
    if obim_path.exists() and not abriu_sem_obim and lateral_alheio is None:
        try:
            extras_disco = dict(_obim_zip.ler(obim_path).extras)
        except Exception:
            extras_disco = None

    pr = Projeto(
        caminho=ifc_path,
        lado_id=lado_id,
        arquivo=arquivo_final,
        lateral=lateral_final,
        sessao=sessao,
        historico=historico,
        diario=diario_obj,
        autosave=autosave,
        recuperado=recuperado,
        avisos=avisos,
        pendencia=pendencia,
        divergencia=resultado_div,
        lateral_alheio=lateral_alheio,
        extras=extras_disco,
        abriu_sem_obim=abriu_sem_obim,
        ifc_meta=ifc_meta,
    )
    return pr
