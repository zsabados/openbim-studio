# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aceite F1-S08-C7 parte C: 14 cenarios criticos obrigatorios (spec secao 8 item 3)."""
from __future__ import annotations

import errno, hashlib, json, os, re, shutil, threading, time, zipfile
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from openbim_app import (
    autosave as A, diario as D, divergencia as DIV, estado_projeto as ep,
    gravacao_atomica as GA, gravacao_par as GP, obim_zip, pastas_projeto,
)
from openbim_app.lateral import Lateral
from openbim_app.main_window import MainWindow

GUID_DOLAR = "2RapKV12H4oxeT$5We4qlM"
GUID_SUMIR = "0GBGGdY41A1eOq891RNJpG"
RE_PERGUNTA = re.compile(r"^Recuperar o trabalho de \d{2}:\d{2}\?$")


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _aguardar(cond, timeout: float = 10.0) -> bool:
    app, fim = _app(), time.monotonic() + timeout
    while time.monotonic() < fim:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(cond())


@contextmanager
def _aberto(casa: Path, *, perguntar=lambda _m: False, **kw):
    pr = A.abrir_projeto(casa, perguntar=perguntar, **kw)
    try:
        yield pr
    finally:
        if pr.autosave is not None:
            pr.autosave.parar()
        if pr.diario is not None:
            pr.diario.fechar()
        if pr.trava is not None:
            pr.trava.soltar()
        pr.historico.encerrar()


def _anotar_nota(pr: A.Projeto, ident: str, val: int) -> None:
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        t.lado.criar("notas", ident, {"v": val})


def _criar_ifc(pasta: Path, nome: str = "Casa.ifc", *, gid_proj: str | None = None,
               paredes: list[tuple[str, str]] | None = None) -> tuple[Path, str]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    gid = ifcopenshell.guid.new() if gid_proj is None else gid_proj
    proj = ifc.create_entity("IfcProject", GlobalId=gid, Name=Path(nome).stem)
    if paredes:
        site = ifc.create_entity("IfcSite", GlobalId=ifcopenshell.guid.new(), Name="S")
        bldg = ifc.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid.new(), Name="B")
        st = ifc.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="T")
        for p, f in ((proj, site), (site, bldg), (bldg, st)):
            ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=p, RelatedObjects=[f])
        walls = [ifc.create_entity("IfcWall", GlobalId=g, Name=n) for g, n in paredes]
        ifc.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                          RelatingStructure=st, RelatedElements=walls)
    dest = pasta / nome
    ifc.write(str(dest))
    return dest, gid


@contextmanager
def _responder_caixas(escolher):
    vistos: list[dict] = []
    def _varrer():
        for w in list(QApplication.topLevelWidgets()):
            if isinstance(w, QMessageBox) and w.isVisible() and not w.property("_c7_resp"):
                btns = list(w.buttons())
                vistos.append({"texto": w.text(), "botoes": [b.text() for b in btns]})
                alvo = escolher(w, btns)
                if alvo is not None:
                    w.setProperty("_c7_resp", True)
                    alvo.click()
    t = QTimer()
    t.setInterval(15)
    t.timeout.connect(_varrer)
    t.start()
    try:
        yield vistos
    finally:
        t.stop()


def _botao(btns, *trechos: str):
    for tr in trechos:
        for b in btns:
            if tr.casefold() in b.text().replace("&", "").casefold():
                return b
    return None


@contextmanager
def _janela(tmp_path: Path, monkeypatch):
    _app()
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    w = MainWindow()
    w.preferencias.modo_mouse = "A"
    monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda _c: None)
    try:
        yield w
    finally:
        with _responder_caixas(lambda _w, bs: _botao(bs, "descartar", "discard", "nao", "não", "ok")):
            w.close()
            _app().processEvents()


def test_01_ctrl_s_concorrente_com_autosave(tmp_path):
    casa, _ = _criar_ifc(tmp_path / "obra")
    ifc_bytes = casa.read_bytes()
    erros: list[BaseException] = []
    with _aberto(casa, pasta_base=tmp_path / "rec") as pr:
        def _loop_auto():
            try:
                for _ in range(12):
                    pr.autosave.salvar_somente_obim()
                    time.sleep(0.005)
            except BaseException as e:
                erros.append(e)
        th = threading.Thread(target=_loop_auto)
        th.start()
        for i in range(12):
            _anotar_nota(pr, f"n{i}", i)
            pr.autosave.gravar_normal_somente_obim()
        th.join(timeout=15)
        assert not th.is_alive() and erros == [] and casa.read_bytes() == ifc_bytes
        assert len(obim_zip.ler(casa.with_suffix(".obim")).lateral.ids("notas")) == 12


def test_02_ifc_alterado_em_sessao_e_recuperacao_com_ifc_alterado(tmp_path):
    casa, _ = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    with _aberto(casa, pasta_base=base) as pr:
        _anotar_nota(pr, "n1", 1)
        pr.autosave.gravar_normal_somente_obim()
        _anotar_nota(pr, "n2", 2)
        arq = ifcopenshell.open(str(casa))
        arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="ParedeExterna")
        arq.write(str(casa))
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal_somente_obim()

    escolhas: list[str] = []
    with _aberto(casa, perguntar=lambda _m: True, pasta_base=base,
                 escolher_divergencia=lambda res: (escolhas.append(res.caso), "usar_obim")[1]) as pr2:
        assert escolhas == ["D2"] and pr2.recuperado is True
        assert pr2.lateral.obter("notas", "n1") == {"v": 1} and pr2.lateral.obter("notas", "n2") == {"v": 2}


def test_03_primeiro_ctrl_s_queda_sim_fecha_sem_salvar_e_nao_sem_rmtree(tmp_path, monkeypatch):
    casa, _ = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    with _aberto(casa, pasta_base=base) as pr:
        _anotar_nota(pr, "s1", 1)
        pr.autosave.gravar_normal_somente_obim()
        _anotar_nota(pr, "s2", 2)
        pr.autosave.salvar_somente_obim()

    obim_bytes = casa.with_suffix(".obim").read_bytes()
    p1: list[str] = []
    with _aberto(casa, perguntar=lambda m: (p1.append(m), True)[1], pasta_base=base) as pr_sim:
        assert len(p1) == 1 and RE_PERGUNTA.match(p1[0]) and pr_sim.recuperado is True
        assert pr_sim.lateral.obter("notas", "s2") == {"v": 2} and casa.with_suffix(".obim").read_bytes() == obim_bytes

    monkeypatch.setattr(shutil, "rmtree", lambda *a, **kw: pytest.fail("shutil.rmtree proibido no Nao"))
    p2: list[str] = []
    with _aberto(casa, perguntar=lambda m: (p2.append(m), False)[1], pasta_base=base) as pr_nao:
        assert len(p2) == 1 and RE_PERGUNTA.match(p2[0]) and pr_nao.recuperado is False
        assert pr_nao.lateral.obter("notas", "s2") is None
        chave = D.chave_local(casa, pr_nao.ifc_meta["ifc_project_globalid"])
        assert (D.pasta_projeto(chave, pasta_base=base) / "autosave-descartado").exists()


def test_04_copia_gerenciador_e_salvar_como_isolados(tmp_path):
    casa_a, gid = _criar_ifc(tmp_path / "pasta_a")
    base = tmp_path / "rec"
    with _aberto(casa_a, pasta_base=base) as pr_a:
        _anotar_nota(pr_a, "a", 1)
        pr_a.autosave.gravar_normal_somente_obim()
        pasta_b = tmp_path / "pasta_b"
        pasta_b.mkdir()
        casa_b = pasta_b / "Casa.ifc"
        shutil.copy2(casa_a, casa_b)
        shutil.copy2(casa_a.with_suffix(".obim"), casa_b.with_suffix(".obim"))
        with _aberto(casa_b, pasta_base=base) as pr_b:
            assert pr_a.trava.caminho != pr_b.trava.caminho and D.chave_local(casa_a, gid) != D.chave_local(casa_b, gid)

        side_a = obim_zip.ler(casa_a.with_suffix(".obim")).manifesto["SideId"]
        casa_c = tmp_path / "pasta_c" / "CasaNova.ifc"
        trava_nova, _, side_c, _ = pr_a.autosave.salvar_como(casa_c)
        pr_a.trava.soltar()
        pr_a.trava = trava_nova
        assert side_c != side_a and casa_c.exists() and casa_c.with_suffix(".obim").exists()
        with _aberto(casa_a, pasta_base=base) as pr_a2:
            assert pr_a2.trava.caminho != pr_a.trava.caminho


def test_05_duas_janelas_trava_somente_leitura_e_modelo_ocupado_ui(tmp_path, monkeypatch):
    casa, _ = _criar_ifc(tmp_path / "obra", paredes=[(GUID_DOLAR, "P1")])
    with _janela(tmp_path, monkeypatch) as w1:
        w1.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: w1.projeto is not None) and w1.projeto.somente_leitura is False
        with _janela(tmp_path, monkeypatch) as w2:
            with _responder_caixas(lambda _b, bs: _botao(bs, "somente leitura", "leitura")) as caixas:
                w2.abrir_projeto_ui(str(casa))
                assert _aguardar(lambda: w2.projeto is not None)
            assert len(caixas) >= 1 and w2.projeto.somente_leitura is True
            w2.salvar_projeto()
            assert not casa.with_suffix(".obim").exists()

        avisos: list[str] = []
        w1.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
        segurou, soltar = threading.Event(), threading.Event()
        def _travar():
            with w1.projeto.sessao.escrever():
                segurou.set()
                soltar.wait(5.0)
        th = threading.Thread(target=_travar)
        th.start()
        assert segurou.wait(2.0)
        try:
            w1.painel_modelo.sessao_pastas.criar("Bloqueada")
            _app().processEvents()
        finally:
            soltar.set()
            th.join(timeout=5.0)
        assert any("ocupado" in m.casefold() for m in avisos), f"sem aviso ModeloOcupado: {avisos}"


def test_06_arquivo_em_uso_somente_leitura_e_disco_cheio(tmp_path, monkeypatch):
    casa, _ = _criar_ifc(tmp_path / "obra")
    with _aberto(casa, pasta_base=tmp_path / "rec") as pr:
        _anotar_nota(pr, "ok", 1)
        pr.autosave.gravar_normal_somente_obim()
        obim_orig = casa.with_suffix(".obim").read_bytes()

        orig_replace = os.replace
        monkeypatch.setattr(GA, "ESPERA_TROCA", 0.001)
        monkeypatch.setattr(os, "replace", lambda s, d: (_ for _ in ()).throw(PermissionError("em uso")) if Path(d).name == "Casa.obim" else orig_replace(s, d))
        with pytest.raises(GA.FalhaGravacao) as e_uso:
            pr.autosave.gravar_normal_somente_obim()
        assert e_uso.value.motivo == "arquivo_em_uso" and casa.with_suffix(".obim").read_bytes() == obim_orig
        monkeypatch.undo()

        monkeypatch.setattr(GP, "_escrever_obim", lambda *a, **kw: (_ for _ in ()).throw(PermissionError("ro")))
        with pytest.raises(GA.FalhaGravacao) as e_ro:
            pr.autosave.gravar_normal_somente_obim()
        assert e_ro.value.motivo == "sem_permissao" and casa.with_suffix(".obim").read_bytes() == obim_orig

        monkeypatch.setattr(GP, "_escrever_obim", lambda *a, **kw: (_ for _ in ()).throw(OSError(errno.ENOSPC, "full")))
        with pytest.raises(GA.FalhaGravacao) as e_full:
            pr.autosave.gravar_normal_somente_obim()
        assert e_full.value.motivo == "disco_cheio" and casa.with_suffix(".obim").read_bytes() == obim_orig
        assert not casa.with_name("Casa.obim.tmp").exists()


def test_07_guid_dolar_fora_modelo_extras_zip_obim_externo_e_globalid_invalido(tmp_path):
    casa, gid = _criar_ifc(tmp_path / "obra", paredes=[(GUID_DOLAR, "P$"), (GUID_SUMIR, "P2")])
    ifc_antigo_bytes, base = casa.read_bytes(), tmp_path / "rec"
    with _aberto(casa, pasta_base=base) as pr:
        est = ep.EstadoProjeto(
            visibilidade={"versao": 1, "ocultos": [GUID_DOLAR, GUID_SUMIR], "categorias_ocultas": [],
                          "isolados": None, "transparentes": {GUID_SUMIR: 0.4}},
            camera=None, corte=None, preferencias=None,
        )
        lat_ref = ep.gravar_estado_no_lateral(Lateral(), est)
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc, desfazivel=False) as t:  # vista em passo proprio (F2-S01 §4.1)
            for ident in lat_ref.ids("visibilidade"):
                t.lado.criar("visibilidade", ident, lat_ref.obter("visibilidade", ident))
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pid = pastas_projeto.criar_pasta(t.lado, "Minhas")
            pastas_projeto.adicionar_itens(t.lado, pid, [GUID_DOLAR, GUID_SUMIR])
        pr.autosave.gravar_normal_somente_obim()

    obim, extra_bytes = casa.with_suffix(".obim"), b"\x00\x01binario-extra-c7"
    with zipfile.ZipFile(obim, "a") as z:
        z.writestr("extras/anexo.bin", extra_bytes)

    _criar_ifc(tmp_path / "obra", gid_proj=gid, paredes=[(GUID_DOLAR, "P$")])
    with _aberto(casa, pasta_base=base, escolher_divergencia=lambda _r: "usar_obim") as pr_d2:
        pr_d2.autosave.gravar_normal_somente_obim()

    casa.write_bytes(ifc_antigo_bytes)
    lido = obim_zip.ler(obim)
    assert lido.extras.get("extras/anexo.bin") == extra_bytes
    vis = ep.ler_estado_do_lateral(lido.lateral).visibilidade
    assert set(vis["ocultos"]) == {GUID_DOLAR, GUID_SUMIR} and vis["transparentes"][GUID_SUMIR] == 0.4

    dados_ext = json.loads(lido.lateral.canonico())
    dados_ext.setdefault("notas", {})["externa"] = {"origem": "fora"}
    GP.gravar_somente_obim(casa, Lateral(dados_ext), lido.manifesto["SideId"], ifc_meta={
        "ifc_name": casa.name, "ifc_sha256": hashlib.sha256(ifc_antigo_bytes).hexdigest(),
        "ifc_size": len(ifc_antigo_bytes), "ifc_project_globalid": gid,
    })
    with _aberto(casa, pasta_base=base) as pr_ext:
        assert pr_ext.lateral.obter("notas", "externa") == {"origem": "fora"}

    vazio, _ = _criar_ifc(tmp_path / "inv1", gid_proj="")
    with pytest.raises(DIV.IfcInvalido):
        A.abrir_projeto(vazio, perguntar=lambda _m: False, pasta_base=base)
    mult = tmp_path / "inv2" / "Mult.ifc"
    mult.parent.mkdir()
    arq_m = ifcopenshell.file(schema="IFC4")
    arq_m.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="P1")
    arq_m.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="P2")
    arq_m.write(str(mult))
    with pytest.raises(DIV.IfcInvalido):
        A.abrir_projeto(mult, perguntar=lambda _m: False, pasta_base=base)
