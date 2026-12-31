# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo O2-2: cache binário 3D em disco (*.obim3d), sem LOD."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import time
import types
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from openbim_app.desenho import cache as mod_cache
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi import cache_malhas as cm
from openbim_app.viewport.viewport_qrhi import carregador as cr
from openbim_app.viewport.viewport_qrhi import foto_arquivo
from openbim_app.viewport.viewport_qrhi.adaptador import AdaptadorCarga
from openbim_app.viewport.viewport_qrhi.carregador import (
    MOTIVO_SEM_GEOMETRIA,
    CarregadorMalhas,
    ResumoCarga,
)


def _modelo_paredes(caminho: Path, n: int = 4, *, com_vazia: bool = False) -> Path:
    api = ifcopenshell.api.run
    f = api("project.create_file", version="IFC4")
    api("root.create_entity", f, ifc_class="IfcProject", name="O2-2")
    api("unit.assign_unit", f)
    ctx = api("context.add_context", f, context_type="Model")
    corpo = api(
        "context.add_context",
        f,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=ctx,
    )
    for i in range(n):
        p = api("root.create_entity", f, ifc_class="IfcWall", name=f"P{i}")
        rep = api(
            "geometry.add_wall_representation",
            f,
            context=corpo,
            length=2.5 + 0.1 * i,
            height=2.8,
            thickness=0.15,
        )
        api("geometry.assign_representation", f, product=p, representation=rep)
        m = np.eye(4)
        m[:3, 3] = (i * 3.5, 0.0, 0.0)
        api("geometry.edit_object_placement", f, product=p, matrix=m)
    if com_vazia:
        vazia = api("root.create_entity", f, ifc_class="IfcBuildingElementProxy", name="Vazia")
        vazia.Representation = f.create_entity(
            "IfcProductDefinitionShape",
            Representations=[
                f.create_entity(
                    "IfcShapeRepresentation",
                    ContextOfItems=corpo,
                    RepresentationIdentifier="Body",
                    RepresentationType="SweptSolid",
                    Items=[],
                )
            ],
        )
    f.write(str(caminho))
    return caminho


def _carregar(caminho: Path, **kw) -> tuple[list[LoteMalha], ResumoCarga, CarregadorMalhas]:
    car = CarregadorMalhas(str(caminho), **kw)
    car.iniciar()
    lotes: list[LoteMalha] = []
    fim = time.perf_counter() + 120.0
    while time.perf_counter() < fim:
        item = car.obter(timeout=0.05)
        if isinstance(item, ResumoCarga):
            assert car.aguardar(timeout=10.0)
            return lotes, item, car
        if item is not None:
            lotes.append(item)
    car.cancelar()
    raise AssertionError("CarregadorMalhas não terminou no prazo")


@pytest.fixture
def cache_dir(tmp_path, monkeypatch) -> Path:
    pasta = tmp_path / "cache-raiz"
    monkeypatch.setenv("OBIM_CACHE_DIR", str(pasta))
    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)
    for var in (
        "OBIM_TESTE_PECA_LENTA",
        "OBIM_TESTE_MATAR_FILHO",
        "OBIM_TESTE_FALHAR_CAIXA",
        "OBIM_TESTE_MATAR_NO_FIM",
        "OBIM_TESTE_CRESCER_MB",
        "OBIM_TESTE_REINICIO_BLOCO",
    ):
        monkeypatch.delenv(var, raising=False)
    return pasta / "malhas3d"


# ---------- Caso 1: Hit bit-a-bit + flags owndata/writeable ----------
def test_caso1_hit_bit_a_bit_e_flags_numpy(tmp_path, cache_dir, monkeypatch):
    arq = _modelo_paredes(tmp_path / "casa.ifc", n=6, com_vazia=True)
    l1, r1, car1 = _carregar(arq, max_bytes_lote=1500)
    assert r1.estado == "concluido" and r1.erro is None
    assert r1.cache_hit is False and r1.filhos >= 1
    assert len(l1) >= 2
    assert len(list(cache_dir.glob("*.obim3d"))) == 1
    assert list(cache_dir.glob(".*.tmp")) == []

    monkeypatch.setattr(
        CarregadorMalhas,
        "_executar",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("hit não pode criar filho")),
    )
    l2, r2, car2 = _carregar(arq, max_bytes_lote=1500)
    assert r2.estado == "concluido" and r2.erro is None
    assert r2.cache_hit is True and r2.filhos == 0
    assert (r2.produtos_total, r2.produtos_com_malha, r2.triangulos, r2.vertices, r2.lotes) == (
        r1.produtos_total, r1.produtos_com_malha, r1.triangulos, r1.vertices, r1.lotes
    )
    assert r2.sem_malha == r1.sem_malha
    assert car2.produtos() == car1.produtos()
    assert len(l2) == len(l1)
    for a, b in zip(l1, l2):
        assert a.indice_lote == b.indice_lote
        assert a.produtos_feitos == b.produtos_feitos
        assert a.produtos_total == b.produtos_total
        assert a.deslocamento.tobytes() == b.deslocamento.tobytes()
        assert a.vertices.tobytes() == b.vertices.tobytes()
        assert a.indices.tobytes() == b.indices.tobytes()
        assert a.objetos.tobytes() == b.objetos.tobytes()
        for arr in (b.vertices, b.indices, b.objetos, b.deslocamento):
            assert arr.flags["C_CONTIGUOUS"]
            assert arr.flags["OWNDATA"]
            assert not arr.flags["WRITEABLE"]


# ---------- Caso 2: Invalidação e reordenação de excluir ----------
def test_caso2_invalidacao_e_reordenacao_excluir(tmp_path, cache_dir, monkeypatch):
    arq = _modelo_paredes(tmp_path / "inv.ifc", n=3)
    _, r0, _ = _carregar(arq)
    assert r0.cache_hit is False and r0.filhos >= 1

    # Reordenação de excluir -> HIT
    padrao_excluir = CarregadorMalhas(str(arq)).excluir
    _, r_ord, _ = _carregar(arq, excluir=tuple(reversed(padrao_excluir)))
    assert r_ord.cache_hit is True and r_ord.filhos == 0

    # Alteração de excluir -> MISS
    _, r_exc, _ = _carregar(arq, excluir=padrao_excluir + ("IfcSlab",))
    assert r_exc.cache_hit is False and r_exc.filhos >= 1

    # Alteração de biblioteca -> MISS (usa outra biblioteca válida do iterador)
    _, r_bib, _ = _carregar(arq, biblioteca="opencascade")
    assert r_bib.cache_hit is False and r_bib.filhos >= 1

    # Alteração de max_bytes_lote -> MISS
    _, r_lote, _ = _carregar(arq, max_bytes_lote=1024)
    assert r_lote.cache_hit is False and r_lote.filhos >= 1

    # Alteração de ifcopenshell.__version__ -> MISS
    monkeypatch.setattr(ifcopenshell, "__version__", "0.9.99-teste")
    _, r_ver, _ = _carregar(arq)
    assert r_ver.cache_hit is False and r_ver.filhos >= 1
    monkeypatch.undo()
    monkeypatch.setenv("OBIM_CACHE_DIR", str(cache_dir.parent))
    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)

    # Alteração de mtime mantendo conteúdo e tamanho -> MISS
    st = arq.stat()
    os.utime(arq, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
    _, r_mtime, _ = _carregar(arq)
    assert r_mtime.cache_hit is False and r_mtime.filhos >= 1

    # Alteração de 1 byte mantendo EXATO mesmo tamanho e mtime -> MISS
    bruto = bytearray(arq.read_bytes())
    idx = bruto.find(b"P0")
    assert idx != -1
    bruto[idx + 1] = ord("X")
    st2 = arq.stat()
    arq.write_bytes(bytes(bruto))
    os.utime(arq, ns=(st2.st_atime_ns, st2.st_mtime_ns))
    _, r_1b, _ = _carregar(arq)
    assert r_1b.cache_hit is False and r_1b.filhos >= 1


# ---------- Caso 3: 8 corrupções/truncamentos -> fallback transparente ----------
def _reempacotar_com_hashes(meta_obj: dict, payload_bytes: bytes) -> bytes:
    meta_bytes = json.dumps(meta_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    meta_offset = 12 + len(payload_bytes)
    hm = hashlib.blake2b(meta_bytes, digest_size=16).digest()
    hp = hashlib.blake2b(payload_bytes, digest_size=16).digest()
    return (
        struct.pack("<8sI", b"OBIM3D01", 1)
        + payload_bytes
        + meta_bytes
        + struct.pack("<QI16s16s4s", meta_offset, len(meta_bytes), hm, hp, b"END1")
    )


@pytest.mark.parametrize(
    "modo",
    [
        "truncado_menor_60",
        "prefixo_invalido",
        "versao_invalida",
        "trailer_fim_invalido",
        "meta_len_invalido",
        "json_corrompido",
        "chave_trocada",
        "payload_corrompido",
        "indice_fora_limites",
        "objeto_fora_limites",
    ],
)
def test_caso3_corrupcoes_fazem_fallback_limpo(tmp_path, cache_dir, modo):
    arq = _modelo_paredes(tmp_path / f"corr_{modo}.ifc", n=3)
    l_ref, r_ref, _ = _carregar(arq)
    assert r_ref.cache_hit is False
    obim = next(cache_dir.glob("*.obim3d"))
    orig = bytearray(obim.read_bytes())

    meta_offset, meta_len, _hm, _hp, _fim = struct.unpack("<QI16s16s4s", orig[-48:])
    payload = bytes(orig[12:meta_offset])
    meta = json.loads(orig[meta_offset : meta_offset + meta_len].decode("utf-8"))

    if modo == "truncado_menor_60":
        obim.write_bytes(bytes(orig[:30]))
    elif modo == "prefixo_invalido":
        orig[:8] = b"BADMAGIC"
        obim.write_bytes(bytes(orig))
    elif modo == "versao_invalida":
        struct.pack_into("<I", orig, 8, 99)
        obim.write_bytes(bytes(orig))
    elif modo == "trailer_fim_invalido":
        orig[-4:] = b"ENDX"
        obim.write_bytes(bytes(orig))
    elif modo == "meta_len_invalido":
        struct.pack_into("<I", orig, len(orig) - 40, meta_len + 10)
        obim.write_bytes(bytes(orig))
    elif modo == "json_corrompido":
        orig[meta_offset + 2] ^= 0xFF
        obim.write_bytes(bytes(orig))
    elif modo == "chave_trocada":
        meta["chave"] = "0" * 64
        obim.write_bytes(_reempacotar_com_hashes(meta, payload))
    elif modo == "payload_corrompido":
        orig[12] ^= 0xFF
        obim.write_bytes(bytes(orig))
    elif modo == "indice_fora_limites":
        # Altera o primeiro índice u32 após os vértices do lote 0 para n_verts + 999, com hashes recalculados
        nv0 = meta["lotes"][0]["n_verts"]
        idx_off = nv0 * DTYPE_VERTICE.itemsize
        pb = bytearray(payload)
        struct.pack_into("<I", pb, idx_off, nv0 + 999)
        obim.write_bytes(_reempacotar_com_hashes(meta, bytes(pb)))
    elif modo == "objeto_fora_limites":
        nv0 = meta["lotes"][0]["n_verts"]
        ni0 = meta["lotes"][0]["n_idx"]
        obj_off = nv0 * DTYPE_VERTICE.itemsize + ni0 * 4
        pb = bytearray(payload)
        # primeiro_vertice (offset 26 em DTYPE_OBJETO: i4 + S22 + u4 + u4 = 4+22+4+4 = 34)
        struct.pack_into("<I", pb, obj_off + 34, nv0 + 50)
        obim.write_bytes(_reempacotar_com_hashes(meta, bytes(pb)))

    l_fb, r_fb, _ = _carregar(arq)
    assert r_fb.estado == "concluido" and r_fb.erro is None
    assert r_fb.cache_hit is False and r_fb.filhos >= 1
    assert r_fb.triangulos == r_ref.triangulos
    assert r_fb.produtos_com_malha == r_ref.produtos_com_malha
    ids_fb = [int(i) for lt in l_fb for i in lt.objetos["id_step"]]
    assert len(ids_fb) == len(set(ids_fb)) == r_ref.produtos_com_malha


def test_caso3b_cancelar_durante_validacao_payload(tmp_path, cache_dir):
    arq = _modelo_paredes(tmp_path / "canc_hash.ifc", n=2)
    _carregar(arq)
    obim = next(cache_dir.glob("*.obim3d"))
    chave = obim.stem
    chamadas = 0

    def cancelar():
        nonlocal chamadas
        chamadas += 1
        if chamadas >= 1:
            raise cr._Cancelado()

    with pytest.raises(cr._Cancelado):
        cm.ler_cache_streaming(cache_dir, chave, ao_metadados=lambda *_a: None, ao_lote=lambda *_a: None, cancelar=cancelar)


@pytest.mark.parametrize("campo", ["indice", "objeto"])
def test_caso3c_corrupcao_semantica_no_lote1_com_hash_valido_faz_fallback_antes_lote0(tmp_path, cache_dir, campo):
    arq = _modelo_paredes(tmp_path / f"lote1_{campo}.ifc", n=6)
    l_ref, r_ref, _ = _carregar(arq, max_bytes_lote=1500)
    assert r_ref.cache_hit is False and len(l_ref) >= 2
    obim = next(cache_dir.glob("*.obim3d"))
    orig = bytearray(obim.read_bytes())

    meta_offset, meta_len, _hm, _hp, _fim = struct.unpack("<QI16s16s4s", orig[-48:])
    pb = bytearray(orig[12:meta_offset])
    meta = json.loads(orig[meta_offset : meta_offset + meta_len].decode("utf-8"))

    lt0, lt1 = meta["lotes"][0], meta["lotes"][1]
    off_lote1 = lt0["n_verts"] * DTYPE_VERTICE.itemsize + lt0["n_idx"] * 4 + lt0["n_objs"] * DTYPE_OBJETO.itemsize
    if campo == "indice":
        idx_off = off_lote1 + lt1["n_verts"] * DTYPE_VERTICE.itemsize
        struct.pack_into("<I", pb, idx_off, lt1["n_verts"] + 999)
    else:
        obj_off = off_lote1 + lt1["n_verts"] * DTYPE_VERTICE.itemsize + lt1["n_idx"] * 4
        struct.pack_into("<I", pb, obj_off + 34, lt1["n_verts"] + 50)
    obim.write_bytes(_reempacotar_com_hashes(meta, bytes(pb)))

    chamados = []
    assert cm.ler_cache_streaming(
        cache_dir,
        obim.stem,
        ao_metadados=lambda *_a: chamados.append("meta"),
        ao_lote=lambda *_a: chamados.append("lote"),
    ) is False
    assert chamados == []

    l_fb, r_fb, _ = _carregar(arq, max_bytes_lote=1500)
    assert r_fb.estado == "concluido" and r_fb.erro is None
    assert r_fb.cache_hit is False and r_fb.filhos >= 1
    assert r_fb.triangulos == r_ref.triangulos
    assert r_fb.produtos_com_malha == r_ref.produtos_com_malha
    ids_fb = [int(i) for lt in l_fb for i in lt.objetos["id_step"]]
    assert len(ids_fb) == len(set(ids_fb)) == r_ref.produtos_com_malha


# ---------- Caso 4: Cancelamento / erro / simp / motivo transitório / IFC alterado -> 0 .obim3d e 0 .tmp ----------
def test_caso4_nao_salva_em_cancelamento_erro_simp_transitorio_ou_ifc_alterado(tmp_path, cache_dir, monkeypatch):
    # 4a. Erro (arquivo inválido)
    ruim = tmp_path / "ruim.ifc"
    ruim.write_text("nao ifc", encoding="utf-8")
    _, r_err, _ = _carregar(ruim)
    assert r_err.estado == "erro"
    assert list(cache_dir.glob("*")) == [] if cache_dir.exists() else True

    # 4b. Cancelamento no meio da carga
    arq_canc = _modelo_paredes(tmp_path / "canc.ifc", n=20)
    car = CarregadorMalhas(str(arq_canc), max_bytes_lote=600, tamanho_bloco=2)
    car.iniciar()
    primeiro = None
    fim = time.perf_counter() + 60.0
    while primeiro is None and time.perf_counter() < fim:
        primeiro = car.obter(timeout=0.05)
    assert isinstance(primeiro, LoteMalha)
    car.cancelar()
    assert car.aguardar(timeout=10.0)
    assert list(cache_dir.glob("*.obim3d")) == []
    assert list(cache_dir.glob(".*.tmp")) == []

    # 4c. simp não vazio -> não grava
    arq_simp = _modelo_paredes(tmp_path / "simp.ifc", n=2)
    f_ifc = ifcopenshell.open(str(arq_simp))
    prods = sorted(f_ifc.by_type("IfcWall"), key=lambda p: p.id())
    p0, p1 = prods[0], prods[1]

    def exec_simp(self_car, est, alvo, params, ao_receber, limite):
        if "isolado" not in params:
            ao_receber("fase", "abrindo")
            for i in params["ids"]:
                ao_receber("caixa", (i, np.array([0.0, 0.0, 0.0]), np.array([1.0, 1.0, 1.0])))
            ao_receber("fim", None)
            return None
        ao_receber("fase", "abrindo")
        ao_receber("fase", "listando")
        if params["ids"] is None:
            ao_receber(
                "inicio",
                {
                    "total": 2,
                    "produtos": [
                        (p0.id(), p0.GlobalId, "IfcWall", p0.Name, None),
                        (p1.id(), p1.GlobalId, "IfcWall", p1.Name, None),
                    ],
                },
            )
            ao_receber("fase", "convertendo")
            return {"motivo": "limite", "seg": 25.0}
        ao_receber("fase", "convertendo")
        if params.get("por_peca"):
            ao_receber("atual", p0.id())
            return {"motivo": "limite", "seg": 25.0}
        return {"motivo": "limite", "seg": 25.0}

    monkeypatch.setattr(CarregadorMalhas, "_executar", exec_simp)
    _, r_simp, _ = _carregar(arq_simp, max_pecas_condenadas=0)
    assert r_simp.estado == "concluido" and len(r_simp.simplificadas) >= 1
    assert list(cache_dir.glob("*.obim3d")) == []
    assert list(cache_dir.glob(".*.tmp")) == []

    # 4d. Motivo transitório em sem_malha -> não grava
    arq_tr = _modelo_paredes(tmp_path / "transitorio.ifc", n=2)
    f_tr = ifcopenshell.open(str(arq_tr))
    p_tr = sorted(f_tr.by_type("IfcWall"), key=lambda p: p.id())

    def exec_transitorio(self_car, est, alvo, params, ao_receber, limite):
        ao_receber("fase", "abrindo")
        ao_receber("fase", "listando")
        ao_receber(
            "inicio",
            {
                "total": 2,
                "produtos": [(p.id(), p.GlobalId, "IfcWall", p.Name, None) for p in p_tr],
            },
        )
        ao_receber("fase", "convertendo")
        ao_receber("sem_malha", [(p_tr[0].id(), p_tr[0].GlobalId, "IfcWall", "initialize() falhou: erro temporário")])
        ao_receber("sem_malha", [(p_tr[1].id(), p_tr[1].GlobalId, "IfcWall", MOTIVO_SEM_GEOMETRIA)])
        ao_receber("fim", {"tempos": {}, "mensagens": [], "pico_memoria_mb": 0.0, "pos_emitir_mb": None})
        return None

    monkeypatch.setattr(CarregadorMalhas, "_executar", exec_transitorio)
    _, r_tr, _ = _carregar(arq_tr)
    assert r_tr.estado == "concluido" and len(r_tr.sem_malha) == 2
    assert list(cache_dir.glob("*.obim3d")) == []
    assert list(cache_dir.glob(".*.tmp")) == []
    monkeypatch.undo()
    monkeypatch.setenv("OBIM_CACHE_DIR", str(cache_dir.parent))
    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)

    # 4e. IFC alterado durante a carga -> não grava
    arq_alt = _modelo_paredes(tmp_path / "alterado.ifc", n=2)
    real_mudou = foto_arquivo.mudou
    monkeypatch.setattr(
        cr.foto_arquivo,
        "mudou",
        lambda caminho, foto, com_soma=False: "o arquivo mudou durante a carga" if com_soma else real_mudou(caminho, foto, com_soma),
    )
    _, r_alt, _ = _carregar(arq_alt)
    assert r_alt.estado == "concluido"
    assert list(cache_dir.glob("*.obim3d")) == []
    assert list(cache_dir.glob(".*.tmp")) == []
    monkeypatch.undo()
    monkeypatch.setenv("OBIM_CACHE_DIR", str(cache_dir.parent))
    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)

    # 4f. Cancelamento com o arquivo já escrito / pré-os.replace -> não promove nem deixa .tmp
    arq_pos = _modelo_paredes(tmp_path / "pos_fsync.ifc", n=2)
    car_pos = CarregadorMalhas(str(arq_pos))
    real_finalizar = cm.EscritorCacheMalhas.finalizar
    real_replace = cm.os.replace
    replaces = []

    def finalizar_cancela(self, **k):
        arq = self._arq

        class Arq:
            def __getattr__(self, nome):
                return getattr(arq, nome)

            def close(self):
                arq.close()
                car_pos.cancelar()

        self._arq = Arq()
        return real_finalizar(self, **k)

    monkeypatch.setattr(cm.EscritorCacheMalhas, "finalizar", finalizar_cancela)
    monkeypatch.setattr(cm.os, "replace", lambda src, dst: replaces.append((src, dst)) or real_replace(src, dst))
    car_pos.iniciar()
    resumo_pos = None
    fim_pos = time.perf_counter() + 30.0
    while resumo_pos is None and time.perf_counter() < fim_pos:
        item = car_pos.obter(timeout=0.05)
        if isinstance(item, ResumoCarga):
            resumo_pos = item
    assert car_pos.aguardar(timeout=10.0)
    assert resumo_pos is not None and resumo_pos.estado in ("concluido", "cancelado")
    assert replaces == []
    assert list(cache_dir.glob("*.obim3d")) == []
    assert list(cache_dir.glob(".*.tmp")) == []


# ---------- Caso 5: limpar_lru com utime, entrada > teto e .tmp antigo ----------
def test_caso5_limpar_lru_utime_teto_e_tmp_antigo(tmp_path, cache_dir):
    cache_dir.mkdir(parents=True, exist_ok=True)
    antigo = cache_dir / f"{'a' * 64}.obim3d"
    meio = cache_dir / f"{'b' * 64}.obim3d"
    novo = cache_dir / f"{'c' * 64}.obim3d"
    protegido = cache_dir / f"{'d' * 64}.obim3d"
    for p in (antigo, meio, novo, protegido):
        p.write_bytes(b"X" * 100)

    agora = time.time()
    os.utime(antigo, (agora - 300, agora - 300))
    os.utime(meio, (agora - 200, agora - 200))
    os.utime(novo, (agora - 100, agora - 100))
    os.utime(protegido, (agora - 400, agora - 400))  # mais antigo, mas protegido!

    # Reaquece `meio` com utime (simula hit) -> passa a ser mais recente que `novo` e `antigo`
    os.utime(meio, None)

    tmp_velho = cache_dir / f".{'e' * 64}.123.tmp"
    tmp_novo = cache_dir / f".{'f' * 64}.456.tmp"
    tmp_velho.write_bytes(b"tmp")
    tmp_novo.write_bytes(b"tmp")
    os.utime(tmp_velho, (agora - 4000, agora - 4000))
    os.utime(tmp_novo, (agora - 10, agora - 10))

    removidos = cm.limpar_lru(cache_dir, teto_bytes=250, proteger=protegido)
    assert removidos == 2
    assert not antigo.exists()
    assert not novo.exists()
    assert meio.exists()
    assert protegido.exists()
    assert not tmp_velho.exists()
    assert tmp_novo.exists()

    # Entrada maior que teto_bytes -> apaga .tmp, não grava e não expurga entradas saudáveis
    esc = cm.EscritorCacheMalhas(cache_dir, "1" * 64)
    v = np.zeros(3, dtype=DTYPE_VERTICE)
    ix = np.array([0, 1, 2], dtype="<u4")
    ob = np.zeros(1, dtype=DTYPE_OBJETO)
    esc.gravar_lote(LoteMalha(0, v, ix, ob, np.zeros(3), 1, 1))
    dest = esc.finalizar(
        deslocamento=np.zeros(3),
        produtos_total=1,
        produtos={1: ("G" + "0" * 21, "IfcWall", "W1", None)},
        sem_malha=[],
        triangulos=1,
        vertices=3,
        produtos_com_malha=1,
        teto_bytes=50,
    )
    assert dest is None
    assert not (cache_dir / f"{'1' * 64}.obim3d").exists()
    assert not esc.caminho_tmp.exists()
    assert meio.exists() and protegido.exists()


# ---------- Caso 6: OBIM_CACHE_3D=0 e ganchos OBIM_TESTE_* ----------
def test_caso6_desligado_por_env(tmp_path, cache_dir, monkeypatch):
    arq = _modelo_paredes(tmp_path / "env.ifc", n=2)
    _, r1, _ = _carregar(arq)
    assert r1.cache_hit is False and len(list(cache_dir.glob("*.obim3d"))) == 1

    monkeypatch.setenv("OBIM_CACHE_3D", "0")
    assert cm.cache_ativo() is False
    _, r2, _ = _carregar(arq)
    assert r2.cache_hit is False and r2.filhos >= 1

    # IFC frio com OBIM_CACHE_3D=0 não grava cache nem .tmp
    arq_frio_0 = _modelo_paredes(tmp_path / "frio_0.ifc", n=2)
    antes = set(cache_dir.glob("*"))
    _, r_f0, _ = _carregar(arq_frio_0)
    assert r_f0.estado == "concluido" and r_f0.cache_hit is False and r_f0.filhos >= 1
    assert set(cache_dir.glob("*")) == antes

    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)
    assert cm.cache_ativo() is True
    for var in (
        "OBIM_TESTE_PECA_LENTA",
        "OBIM_TESTE_MATAR_FILHO",
        "OBIM_TESTE_FALHAR_CAIXA",
        "OBIM_TESTE_MATAR_NO_FIM",
        "OBIM_TESTE_CRESCER_MB",
        "OBIM_TESTE_REINICIO_BLOCO",
    ):
        monkeypatch.setenv(var, "1")
        assert cm.cache_ativo() is False
        monkeypatch.delenv(var, raising=False)

    # IFC frio com OBIM_TESTE_* ativo não grava cache nem .tmp
    arq_frio_t = _modelo_paredes(tmp_path / "frio_teste.ifc", n=2)
    monkeypatch.setenv("OBIM_TESTE_REINICIO_BLOCO", "999")
    _, r_ft, _ = _carregar(arq_frio_t)
    assert r_ft.estado == "concluido" and r_ft.cache_hit is False and r_ft.filhos >= 1
    assert set(cache_dir.glob("*")) == antes


# ---------- Caso 7: pasta_malhas3d e imports limpos (sem Qt, sem ifcopenshell) ----------
def test_caso7_pasta_malhas3d_e_import_puro(tmp_path, monkeypatch):
    monkeypatch.delenv("OBIM_CACHE_3D", raising=False)
    raiz_ifc = tmp_path / "projeto"
    raiz_ifc.mkdir()
    monkeypatch.setenv("OBIM_CACHE_DIR", str(tmp_path / "meu-cache"))
    p_env = mod_cache.pasta_malhas3d()
    assert p_env == tmp_path / "meu-cache" / "malhas3d"
    assert not p_env.exists()
    assert raiz_ifc not in p_env.parents

    monkeypatch.delenv("OBIM_CACHE_DIR", raising=False)
    p_padrao = mod_cache.pasta_malhas3d()
    assert p_padrao == mod_cache.pasta_padrao().parent / "malhas3d"
    assert p_padrao.name == "malhas3d"
    assert raiz_ifc not in p_padrao.parents

    app_dir = Path(__file__).resolve().parent.parent / "app"
    codigo = f"""
import json, sys
sys.path.insert(0, {str(app_dir)!r})
import openbim_app.viewport.viewport_qrhi.cache_malhas as cm
print(json.dumps({{
    "qt": "PySide6" in sys.modules,
    "ifc": "ifcopenshell" in sys.modules,
    "versao": cm.VERSAO_FORMATO,
}}))
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON") and k != "OBIM_CACHE_3D"}
    res = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True, text=True, env=env, check=True)
    info = json.loads(res.stdout.strip().splitlines()[-1])
    assert info == {"qt": False, "ifc": False, "versao": 1}

    # Hit em processo isolado sem manter_arquivo não importa ifcopenshell nem altera sys.path
    arq = _modelo_paredes(tmp_path / "iso_hit.ifc", n=2)
    cache_raiz = tmp_path / "cache-iso"
    monkeypatch.setenv("OBIM_CACHE_DIR", str(cache_raiz))
    _, r_frio, _ = _carregar(arq)
    assert r_frio.cache_hit is False
    codigo_hit = f"""
import json, sys, time
sys.path.insert(0, {str(app_dir)!r})
antes = list(sys.path)
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga
car = CarregadorMalhas({str(arq)!r})
car.iniciar()
r = None
fim = time.perf_counter() + 30.0
while time.perf_counter() < fim:
    x = car.obter(timeout=0.05)
    if isinstance(x, ResumoCarga):
        r = x
        break
car.aguardar(timeout=5.0)
print(json.dumps({{
    "hit": None if r is None else r.cache_hit,
    "filhos": None if r is None else r.filhos,
    "ifc": "ifcopenshell" in sys.modules,
    "qt": "PySide6" in sys.modules,
    "path_igual": sys.path == antes,
}}))
"""
    env_hit = {**env, "OBIM_CACHE_DIR": str(cache_raiz)}
    res_hit = subprocess.run([sys.executable, "-I", "-c", codigo_hit], capture_output=True, text=True, env=env_hit, check=True)
    info_hit = json.loads(res_hit.stdout.strip().splitlines()[-1])
    assert info_hit == {"hit": True, "filhos": 0, "ifc": False, "qt": False, "path_igual": True}


def test_caso4b_sem_malha_permanente_e_zero_lotes_fazem_cache_e_hit(tmp_path, cache_dir, monkeypatch):
    arq = _modelo_paredes(tmp_path / "perm.ifc", n=2)
    f = ifcopenshell.open(str(arq))
    ps = sorted(f.by_type("IfcWall"), key=lambda p: p.id())

    def exec_perm(self_car, est, alvo, params, ao_receber, limite):
        ao_receber("fase", "abrindo")
        ao_receber("fase", "listando")
        ao_receber("inicio", {"total": 2, "produtos": [(p.id(), p.GlobalId, "IfcWall", p.Name, None) for p in ps]})
        ao_receber("fase", "convertendo")
        ao_receber("sem_malha", [
            (ps[0].id(), ps[0].GlobalId, "IfcWall", MOTIVO_SEM_GEOMETRIA),
            (ps[1].id(), ps[1].GlobalId, "IfcWall", "o conversor não devolveu geometria para esta peça"),
        ])
        ao_receber("fim", {"tempos": {}, "mensagens": [], "pico_memoria_mb": 0.0, "pos_emitir_mb": None})
        return None

    monkeypatch.setattr(CarregadorMalhas, "_executar", exec_perm)
    l1, r1, car1 = _carregar(arq)
    assert r1.estado == "concluido" and r1.cache_hit is False and l1 == []
    assert len(list(cache_dir.glob("*.obim3d"))) == 1

    monkeypatch.setattr(
        CarregadorMalhas,
        "_executar",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("hit com 0 lotes não pode criar filho")),
    )
    l2, r2, car2 = _carregar(arq)
    assert r2.estado == "concluido" and r2.cache_hit is True and r2.filhos == 0
    assert l2 == [] and r2.sem_malha == r1.sem_malha and car2.produtos() == car1.produtos()


# ---------- Caso 8: Integração AdaptadorCarga + manter_arquivo=True ----------
class _ViewportFalso:
    def __init__(self):
        self.lotes = []
        self.enquadros = 0
        self.limpezas = 0

    def limpar(self):
        self.lotes.clear()
        self.limpezas += 1

    def adicionar_lote(self, lote):
        self.lotes.append(lote)

    def enquadrar(self):
        self.enquadros += 1


def test_caso8_integracao_adaptador_e_manter_arquivo(tmp_path, cache_dir):
    _ = QApplication.instance() or QApplication([])
    arq = _modelo_paredes(tmp_path / "ad.ifc", n=4, com_vazia=True)

    # Popula cache
    l1, r1, _ = _carregar(arq)
    assert r1.cache_hit is False

    vp = _ViewportFalso()
    ad = AdaptadorCarga(vp)
    eventos: list[tuple[str, object]] = []
    ad.etapa.connect(lambda e: eventos.append(("etapa", e)))
    ad.produtos.connect(lambda p: eventos.append(("produtos", p)))
    ad.primeiro_lote.connect(lambda: eventos.append(("primeiro_lote", None)))
    ad.progresso.connect(lambda a, b: eventos.append(("progresso", (a, b))))
    ad.terminou.connect(lambda r: eventos.append(("terminou", r)))

    ad.abrir(arq, manter_arquivo=True)
    fim = time.perf_counter() + 30.0
    while not any(k == "terminou" for k, _ in eventos) and time.perf_counter() < fim:
        QCoreApplication.processEvents()
        time.sleep(0.005)

    fins = [v for k, v in eventos if k == "terminou"]
    assert len(fins) == 1
    resumo = fins[0]
    assert isinstance(resumo, ResumoCarga)
    assert resumo.estado == "concluido" and resumo.erro is None
    assert resumo.cache_hit is True and resumo.filhos == 0
    assert isinstance(ad.carregador.arquivo, ifcopenshell.file)

    nomes = [k for k, _ in eventos]
    assert "produtos" in nomes and "primeiro_lote" in nomes
    assert nomes.index("produtos") < nomes.index("primeiro_lote")
    prods_emitidos = next(v for k, v in eventos if k == "produtos")
    assert len(prods_emitidos) == 5
    assert sum(len(lt.indices) // 3 for lt in vp.lotes) == sum(len(lt.indices) // 3 for lt in l1)
    assert ad.cancelar() is True


# ---------- Caso 9: Streaming na escrita ----------
def test_caso9_streaming_na_escrita(tmp_path, cache_dir):
    arq = _modelo_paredes(tmp_path / "stream.ifc", n=10)
    car = CarregadorMalhas(str(arq), max_bytes_lote=600, tamanho_bloco=2, fila_max=1)
    car.iniciar()

    lote0 = None
    fim = time.perf_counter() + 60.0
    while lote0 is None and time.perf_counter() < fim:
        item = car.obter(timeout=0.05)
        if item is not None:
            lote0 = item
    assert isinstance(lote0, LoteMalha)

    # Antes de terminar a carga, o arquivo .tmp já existe e tem payload gravado, e nenhum .obim3d final existe
    tmps = list(cache_dir.glob(".*.tmp"))
    assert len(tmps) == 1 and tmps[0].stat().st_size > 12
    assert list(cache_dir.glob("*.obim3d")) == []

    resumo = None
    lotes = [lote0]
    while resumo is None and time.perf_counter() < fim:
        item = car.obter(timeout=0.05)
        if isinstance(item, ResumoCarga):
            resumo = item
        elif item is not None:
            lotes.append(item)
    assert resumo is not None and resumo.estado == "concluido" and len(lotes) >= 3
    assert car.aguardar(timeout=10.0)
    assert list(cache_dir.glob(".*.tmp")) == []
    assert len(list(cache_dir.glob("*.obim3d"))) == 1
