# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C6 (Opus; só o Opus edita): árvore e 3D acompanham os níveis, inclusive Ctrl+Z e Ctrl+Y (spec §3.4, §5).
3D real (carregador e adaptador de verdade, reserva qrhi em offscreen). O painel de níveis ainda não existe: o passo é
`niveis.aplicar(pr.sessao, pr.historico, plano)` seguido de `w._aplicar_resumo()` (o que o painel fará); Ctrl+Z e Ctrl+Y pelas ações.
Contrato fixado (MainWindow):
  w.niveis_mudaram: Signal() emitido 1 vez por _aplicar_resumo em que a lista (GlobalId, nome, cota) mudou (painel, desfazer,
    refazer); nunca em renomear/apagar peça. É o gancho dos eixos (C7b liga). Hoje falta: AttributeError em todos os casos.
  Lista mudou: árvore remontada pela sessão (PainelModelo.carregar_sessao), com o que estava aberto continuando aberto.
  Cota de nível existente mudou e o 3D tem peças: 1 recarga pelo adaptador (viewport_3d._adaptador.abrir) com cópia gravada da
    sessão fora da pasta do projeto, apagada depois da carga (ou do cancelamento), sem tocar a pasta de cache (OBIM_CACHE_DIR).
    Câmera, corte (caixa) e posição das peças conferidos NO MUNDO (caixa local + deslocamento do lote): o desl muda aqui.
    Depois: seleção, ocultos do usuário, apagados zerados (a cópia não os tem), abertura não em curso, Ctrl+Z ligado.
Escolhas do Opus (mais seguras; listadas em CONFLITOS ao líder):
  - inserir nível não muda cota de ninguém: árvore sim, recarga do 3D não;
  - perda de contexto depois da recarga mostra o modelo DA SESSÃO (não o .ifc do disco, ainda velho, nem a cópia apagada);
  - peça apagada antes da recarga e devolvida por Ctrl+Z volta à árvore e ao 3D (a cópia não a tinha).
Casos de threads (recarga sobre recarga, troca de projeto, falha) em test_f2_s03_c6b_oraculo.py.
Fora: critério 6 (tempo com 2.000 peças, o líder mede) e 11 (prints)."""
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QFileDialog, QInputDialog

from openbim_app import arvore_painel
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar

import openbim_app.niveis as N


def montar(p):  # metros; Térreo 0 com A, B e D (2,8 m de altura), Superior 3 vazio; posições relativas ao nível
    import ifcopenshell
    import ifcopenshell.api
    f = ifcopenshell.file(schema="IFC4")
    run = lambda u, **k: ifcopenshell.api.run(u, f, **k)  # noqa: E731
    cria = lambda c, n: run("root.create_entity", ifc_class=c, name=n)  # noqa: E731
    proj = cria("IfcProject", "Projeto")
    run("unit.assign_unit", length={"is_metric": True, "raw": "METERS"})
    corpo = run("context.add_context", context_type="Model", context_identifier="Body", target_view="MODEL_VIEW",
                parent=run("context.add_context", context_type="Model"))
    ed, pos = cria("IfcBuilding", "Edificio"), {}

    def lugar(obj, rel, x, z):
        pos[obj.Name] = f.createIfcLocalPlacement(rel, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((x, 0.0, z))))
        obj.ObjectPlacement = pos[obj.Name]
    run("aggregate.assign_object", products=[sitio := cria("IfcSite", "Terreno")], relating_object=proj)
    run("aggregate.assign_object", products=[ed], relating_object=sitio)
    lugar(ed, None, 0.0, 0.0)
    for n, z in (("Terreo", 0.0), ("Superior", 3.0)):
        run("aggregate.assign_object", products=[nv := cria("IfcBuildingStorey", n)], relating_object=ed)
        lugar(nv, pos["Edificio"], 0.0, z)
        nv.Elevation = z
    for n, x in (("A", 0.0), ("B", 6.0), ("D", 12.0)):
        run("spatial.assign_container", products=[w := cria("IfcWall", n)], relating_structure=f.by_type("IfcBuildingStorey")[0])
        run("geometry.assign_representation", product=w, representation=run(
            "geometry.add_wall_representation", context=corpo, length=4, height=2.8, thickness=0.2))
        lugar(w, pos["Terreo"], x, 0.0)
    f.write(str(p))


class _T:
    def __init__(self, w, casa, tmp):
        self.w, self.vp, self.casa, self.ab, self.mont, self.avisos, self.d = w, w.viewport_3d, casa, [], [], [], [None]
        self.cache = tmp / "cache"
        ad, vp = self.vp._adaptador, self.vp
        abrir, lote = ad.abrir, vp.adicionar_lote
        ad.abrir = lambda c, **k: (self.ab.append((str(c), Path(c).exists())), abrir(c, **k))[1]
        vp.adicionar_lote = lambda x: (self.d.__setitem__(0, np.array(x.deslocamento, float)), lote(x))[1]

    @property
    def g(self):
        with self.w.projeto.sessao.ler() as a:
            return {e.Name: e.GlobalId for e in a.by_type("IfcRoot") if e.Name}

    def mundo(self, n):  # caixa da peça no mundo; None sem desenho
        c = self.vp._caixas.get(self.g[n])
        return None if c is None else (c[0] + self.d[0], c[1] + self.d[0])

    def ocioso(self, n=None):  # espera a n-ésima abertura do 3D terminar e a árvore assentar
        assert _aguardar(lambda: (n is None or len(self.ab) >= n) and not self.vp.carga_em_curso(), 30), (n, self.ab)
        _aguardar(lambda: False, 0.4)

    def copias(self):
        return [c for c, _ in self.ab if Path(c).resolve() != self.casa.resolve() and Path(c).name != "Outra.ifc"]

    def plano(self, *ops):
        pr = self.w.projeto
        assert N.aplicar(pr.sessao, pr.historico, list(ops)) is not None
        self.w._aplicar_resumo()


@pytest.fixture
def t(tmp_path, monkeypatch):
    for k, v in (("OBIM_PASTA_LOCAL", "local"), ("OBIM_CACHE_DIR", "cache")):
        monkeypatch.setenv(k, str(tmp_path / v))
    (tmp_path / "cache").mkdir()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    mont = []
    orig = arvore_painel.PainelModelo.carregar_sessao
    monkeypatch.setattr(arvore_painel.PainelModelo, "carregar_sessao", lambda *a, **k: (mont.append(1), orig(*a, **k))[1])
    casa = tmp_path / "obra" / "Casa.ifc"
    casa.parent.mkdir()
    montar(casa)
    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        w.show_error_dialogs = False
        x = _T(w, casa, tmp_path)
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 20.0)
        x.ocioso(1)
        w.niveis_mudaram.connect(lambda: x.avisos.append(1))
        x.mont = mont
        mont.clear()
        yield x


def _pavs(w):  # níveis da árvore montada, na ordem (a vista filtrada esconde nível vazio: regra de hoje, fora do C6)
    raiz = w.painel_modelo._raiz_original

    def anda(n):
        return [n.nome] if n.tipo == "pavimento" else [x for f in n.filhos for x in anda(f)]
    return anda(raiz) if raiz is not None else []


def _idx(w, *nomes):  # índice pelo caminho de nomes (sem raiz)
    m, pai = w.painel_modelo.modelo_arvore(), None
    from PySide6.QtCore import QModelIndex
    pai = QModelIndex()
    for alvo in nomes:
        pai = next(m.index(r, 0, pai) for r in range(m.rowCount(pai)) if m.index(r, 0, pai).internalPointer().nome == alvo)
    return pai


def test_01_inserir_nivel_arvore_em_ordem_aberta_desfazer_refazer(t):  # critério 1
    w, g, cam = t.w, t.g, ("Projeto", "Terreno", "Edificio", "Terreo", "IfcWall")
    w.painel_modelo.arvore_view.expand(_idx(w, *cam))
    t.plano(N.Inserir(g["Terreo"], True, "Mezanino", 1.5))
    assert _aguardar(lambda: _pavs(w) == ["Terreo", "Mezanino", "Superior"], 10), _pavs(w)
    assert w.painel_modelo.arvore_view.isExpanded(_idx(w, *cam)), "o que estava aberto continua aberto"
    assert t.avisos == [1] and t.mont and len(t.ab) == 1, "inserir não muda cota: sem recarga do 3D"
    w.action_desfazer.trigger()
    assert _aguardar(lambda: _pavs(w) == ["Terreo", "Superior"], 10) and t.avisos == [1, 1]
    w.action_refazer.trigger()
    assert _aguardar(lambda: _pavs(w) == ["Terreo", "Mezanino", "Superior"], 10) and len(t.avisos) == 3 and len(t.ab) == 1


def test_02_renomear_nivel_remonta_peca_nao(t, monkeypatch):  # critério 4 e renomear nível
    w, g = t.w, t.g
    t.plano(N.Renomear(g["Terreo"], "Chao"))
    assert _aguardar(lambda: _pavs(w) == ["Chao", "Superior"], 10) and t.avisos == [1] and t.mont
    t.ocioso()
    t.mont.clear()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Parede Nova", True))
    w.renomear_guid(g["B"])
    w.apagar_guids([g["D"]])
    w.action_desfazer.trigger()
    t.ocioso()
    assert t.mont == [] and t.avisos == [1] and len(t.ab) == 1, "peça renomeada ou apagada: caminho de hoje"


def test_03_subir_terreo_move_3d_e_guarda_camera_corte_selecao_ocultos(t):  # critérios 2, 5, 8 e 9
    w, vp, g = t.w, t.vp, t.g
    w.apagar_guids([g["D"]])
    assert vp.guids_apagados() == (g["D"],)
    vis = w.controle_visibilidade
    vis.vis.ocultar_elementos([g["B"]]), vis.aplicar()
    vp.definir_selecao([g["A"]])
    d0, a0 = t.d[0].copy(), t.mundo("A")
    assert abs(a0[0][2]) < 1e-3, "controle: A nasce no chão"
    cam = vp.estado_camera()
    vp.aplicar_camera(cam.__class__(**{**cam.__dict__, "alvo": tuple(np.array((3.0, 1.0, 1.0)) - d0), "distancia": 7.0}))
    vp.restaurar_corte({"versao": 1, "ativo": True, "modo": "caixa", "plano": None,
                        "caixa": {"min": list(np.array((-1.0, -1.0, -1.0)) - d0), "max": list(np.array((5.0, 5.0, 2.0)) - d0)}})
    cache0 = sorted(t.cache.rglob("*"))
    t.plano(N.MudarCota(g["Terreo"], 1.0, False))
    t.ocioso(2)
    copia, existia = t.ab[1]
    assert existia and t.casa.parent not in Path(copia).resolve().parents, "cópia gravada, fora da pasta do projeto"
    assert _aguardar(lambda: not Path(copia).exists(), 5) and sorted(t.cache.rglob("*")) == cache0
    assert not np.allclose(t.d[0], d0), "controle: o deslocamento da cena mudou nesta recarga"
    a1 = t.mundo("A")
    assert np.allclose(a1[0], a0[0] + (0, 0, 1), atol=1e-3) and np.allclose(a1[1], a0[1] + (0, 0, 1), atol=1e-3)
    c1 = vp.estado_camera()
    assert np.allclose(np.array(c1.alvo) + t.d[0], (3, 1, 1), atol=1e-6) and c1.distancia == 7.0
    assert (c1.azimute, c1.elevacao) == (cam.azimute, cam.elevacao)
    cx = vp.estado_corte_completo()
    assert cx["ativo"] and np.allclose(np.array(cx["caixa"]["min"]) + t.d[0], (-1, -1, -1), atol=1e-5)
    assert np.allclose(np.array(cx["caixa"]["max"]) + t.d[0], (5, 5, 2), atol=1e-5)
    assert vp.guids_selecionados() == (g["A"],) and g["B"] in vp.escondidos() and g["B"] in vp._caixas
    assert vp.guids_apagados() == () and g["D"] not in vp._caixas, "a cópia não tem D: apagados zerados"
    w._atualizar_menu_editar()
    assert not w.abertura_em_curso() and w.action_desfazer.isEnabled() and t.avisos == [1] and len(t.ab) == 2
    w.action_desfazer.trigger()
    t.ocioso(3)
    assert np.allclose(t.mundo("A")[0], a0[0], atol=1e-3) and len(t.ab) == 3 and t.avisos == [1, 1]
    assert np.allclose(np.array(vp.estado_camera().alvo) + t.d[0], (3, 1, 1), atol=1e-6)
    assert not any(Path(c).exists() for c in t.copias())


def test_04_projeto_sem_pecas_nao_recarrega_e_eixos_seguem(tmp_path, monkeypatch):  # critério 3 e C4 segmentos
    from openbim_app import eixos as E
    from openbim_app import novo_projeto as NP
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    casa = tmp_path / "obra" / "Novo.ifc"
    casa.parent.mkdir()
    NP.construir(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), "Casa", "pt-BR").write(str(casa))
    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        x = _T(w, casa, tmp_path)
        _abrir_e_esperar(w, casa)
        x.ocioso(1)
        pr, zs = w.projeto, []
        E.aplicar_grade(pr.sessao, pr.historico, [("A", 0.0), ("B", 4.0)], [("1", 0.0), ("2", 3.0)])

        def eixos():
            with pr.sessao.ler() as a:
                zs.append(sorted({round(s[1][2], 6) for s in E.segmentos(a)}))
        w.niveis_mudaram.connect(eixos)
        with pr.sessao.ler() as a:
            ter = N.ler_niveis(a)[0]
        x.plano(N.MudarCota(ter.guid, ter.cota + 500.0, False))  # mm
        x.ocioso()
        assert zs == [[0.5, 3.0]] and len(x.ab) == 1, "sem peças: só eixos e árvore, nada de recarga"


def test_05_perda_de_contexto_reabre_o_modelo_da_sessao(t):  # critério 7
    t.plano(N.MudarCota(t.g["Terreo"], 1.0, False))
    t.ocioso(2)
    t.vp._alvo.contexto_perdido.emit()
    t.ocioso(3)
    c, existia = t.ab[2]
    assert existia and c != t.ab[1][0], "nunca a cópia já apagada"
    assert abs(t.mundo("A")[0][2] - 1.0) < 1e-3, "reabre o que a sessão tem (o .ifc do disco ainda está velho)"
    assert _aguardar(lambda: not any(Path(c).exists() for c in t.copias()), 5)


def test_09_apagada_antes_da_recarga_volta_com_ctrl_z(t):  # peça que a cópia não tinha
    w, g = t.w, t.g
    w.apagar_guids([g["D"]])
    t.plano(N.MudarCota(g["Terreo"], 1.0, False))
    t.ocioso(2)
    w.action_desfazer.trigger(), w.action_desfazer.trigger()
    t.ocioso(3)
    _aguardar(lambda: False, 0.5)
    assert g["D"] in t.vp._caixas and g["D"] not in t.vp.escondidos() and abs(t.mundo("D")[0][2]) < 1e-3
    assert w.painel_modelo.modelo_arvore().indices_para_guids([g["D"]]), "D volta à árvore"
