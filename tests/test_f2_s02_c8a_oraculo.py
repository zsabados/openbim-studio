# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C8a: unidade e casas decimais por projeto, formato e motor, sem Qt (oraculo, Opus).

Contrato (nomes exatos):
1. Bloco `preferencias_projeto/atual` versao 2, chaves exatas `versao`, `unidade_comprimento`, `unidade_area`,
   `unidade_volume`, `casas`, `atalhos`; `casas` = dict de chaves exatas `comprimento`, `area`, `volume`, cada uma
   int 0..6 ou None (bool recusado). Unidades: comprimento mm, cm, dm, m, km (como a v1; a tela oferece mm, cm, m);
   area "m²", "cm²", "mm²"; volume "m³", "cm³", "mm³" (o simbolo guardado e o mostrado); qualquer uma pode ser None.
   None = padrao: comprimento segue o IFC (como hoje), area e volume seguem o comprimento (simbolo + "²"/"³"),
   casas seguem a unidade (m 2, cm 1, mm 0; outra unidade: ate 4 casas sem zeros a direita).
   `ler_estado_do_lateral`, `gravar_estado_no_lateral` e `validar_preferencias_projeto` aceitam v1 e v2 e devolvem
   cada uma como veio (os oraculos F1-S08-C1b1b e C1b2b fixam a v1 igual); v2 fora do formato e qualquer outra
   versao (3) = `EstadoProjetoInvalido`. `capturar_preferencias_projeto(unidade, atalhos)` continua v1.
2. `estado_projeto.ler_unidades(lateral) -> {"unidade_comprimento", "unidade_area", "unidade_volume", "casas"}`
   (v1 migra: area, volume e casas None; sem bloco: tudo None; `casas` sempre dict das 3 grandezas).
   `estado_projeto.definir_unidades(historico, esc, lateral, unidades)`: mesmo dict; grava o bloco v2 (cria se nao ha,
   atalhos preservados) num passo `historico.transacao(esc, desfazivel=False)`: fora do Ctrl+Z, passa pelo `anotar`
   do Historico (e o que liga `Autosave.modificado`). Invalido: `EstadoProjetoInvalido`, nada muda, nada anotado.
   `transacao.COLECOES_VISTA` nao muda (oraculo F2-S01-C2); `preferencias_projeto` passa a ser aceita no passo fora do
   desfazer e recusada (ValueError) no passo desfazivel, senao um Ctrl+Z sobrescreveria a escolha.
3. `unidades.numero(valor, simbolo, casas=None)` e `unidades.formatar(valor_si, simbolo, casas=None)`: arredonda meio
   para longe do zero sobre o decimal escrito (0,015 m com 2 casas = 0,02), virgula, sem "-0", sem milhar.
   `formatar` aceita os simbolos de area e volume (valor em m², m³) e "in"; simbolo desconhecido = ValueError (nunca
   KeyError). `unidades.escolhas(preferencias, arquivo)` -> {"comprimento"|"area"|"volume": (simbolo, si_por_unidade,
   casas)} com os padroes do item 1 resolvidos (casas None so em unidade sem padrao, ex. ft).
   `propriedades_modelo.ficha_propriedades(modelo, guid, unidade=None)` aceita tambem esse dict: comprimento, area e
   volume cada um com sua unidade e suas casas (a tupla de `unidade_mostrada` do C7 continua valendo).
4. `novo_projeto.criar_par` grava v2: unidade do modelo, area e volume derivados, casas padrao (brasil: m, 2).
"""
import dataclasses
from pathlib import Path

import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.guid
import pytest

from openbim_app import estado_projeto as ep, novo_projeto as np, obim_zip, transacao as T
from openbim_app.lateral import Lateral
from openbim_app.propriedades_modelo import ficha_propriedades
from openbim_app.sessao_modelo import SessaoModelo

PASTA = Path(np.__file__).parent / "modelos_projeto"
GLOBAIS = {"cortar": "CC", "isolar": "IS"}
V1 = {"versao": 1, "unidade_comprimento": "cm", "atalhos": {"cortar": "QQ"}}
CASAS = {"comprimento": 3, "area": 0, "volume": None}
V2 = {"versao": 2, "unidade_comprimento": "m", "unidade_area": "cm²", "unidade_volume": "m³",
      "casas": CASAS, "atalhos": {"cortar": "QQ"}}
UN = {k: V2[k] for k in ("unidade_comprimento", "unidade_area", "unidade_volume", "casas")}
NADA = {"unidade_comprimento": None, "unidade_area": None, "unidade_volume": None,
        "casas": {"comprimento": None, "area": None, "volume": None}}


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "dados"))
    for var in ("OBIM_PASTA_RECUPERACAO", "OBIM_PASTA_PROJETOS"):
        monkeypatch.delenv(var, raising=False)


def _u():  # import tardio: falta de funcao nova falha o teste, nao a coleta
    from openbim_app import unidades
    return unidades


def _lat(prefs):
    return Lateral({"preferencias_projeto": {"atual": prefs}})


# ------------------------------------------------------------------ 1. formato do bloco
def test_v2_ida_e_volta_no_lateral_e_no_obim(tmp_path):
    lido = ep.ler_estado_do_lateral(_lat(V2))
    assert lido.preferencias == V2
    assert ep.validar_preferencias_projeto(V2, globais=GLOBAIS) == V2
    lat = ep.gravar_estado_no_lateral(Lateral(), lido)
    assert lat.obter("preferencias_projeto", "atual") == V2
    obim = tmp_path / "Casa.obim"
    obim_zip.escrever(obim, lat, {"format": obim_zip.FORMATO, "format_version": obim_zip.VERSAO_FORMATO})
    assert ep.ler_estado_do_lateral(obim_zip.ler(obim).lateral).preferencias == V2


def _troca(**kw):
    return {**V2, **kw}


@pytest.mark.parametrize("ruim", [
    _troca(versao=3), {**V1, "versao": 3}, {**V1, "casas": CASAS}, {k: v for k, v in V2.items() if k != "casas"},
    _troca(extra=1), _troca(casas={**CASAS, "comprimento": -1}), _troca(casas={**CASAS, "area": 7}),
    _troca(casas={**CASAS, "area": 2.0}), _troca(casas={**CASAS, "area": True}), _troca(casas={**CASAS, "area": "2"}),
    _troca(casas={"comprimento": 2, "area": 2}), _troca(casas={**CASAS, "angulo": 2}), _troca(casas=2),
    _troca(unidade_area="m2"), _troca(unidade_area="ft²"), _troca(unidade_volume="m²"), _troca(unidade_area="m³"),
    _troca(unidade_comprimento="in"), _troca(unidade_comprimento="m²"), _troca(versao=True),
], ids=lambda r: repr(r)[:60])
def test_bloco_fora_do_formato_e_recusado(ruim):
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.ler_estado_do_lateral(_lat(ruim))
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.validar_preferencias_projeto(ruim, globais=GLOBAIS)
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.ler_unidades(_lat(ruim))


@pytest.mark.parametrize("casas", [0, 6, None])
def test_casas_nos_limites_valem(casas):
    v = _troca(casas={"comprimento": casas, "area": casas, "volume": casas}, unidade_area=None, unidade_volume=None)
    assert ep.ler_estado_do_lateral(_lat(v)).preferencias == v


@pytest.mark.parametrize("lateral, esperado", [
    (Lateral(), NADA),
    (_lat(V1), {**NADA, "unidade_comprimento": "cm"}),
    (_lat(V2), UN),
])
def test_ler_unidades(lateral, esperado):
    assert ep.ler_unidades(lateral) == esperado


# ------------------------------------------------------------------ 2. definir fora do Ctrl+Z
@pytest.fixture
def cena():
    f = ifcopenshell.file(schema="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    parede = api.run("root.create_entity", f, ifc_class="IfcWall", name="P1")
    sessao, lat, anot = SessaoModelo(f), _lat(V1), []
    hist = T.Historico(sessao, lat, anotar=lambda t, i, l: anot.append((t, list(l))))
    c = type("Cena", (), dict(sessao=sessao, lat=lat, hist=hist, anot=anot, gw=parede.GlobalId))
    try:
        with sessao.escrever() as esc, hist.transacao(esc, rotulo="Renomear") as t:
            t.ifc.by_guid(c.gw).Name = "P2"
        yield c
    finally:
        hist.encerrar()


def _definir(c, unidades):
    with c.sessao.escrever() as esc:
        return ep.definir_unidades(c.hist, esc, c.lat, unidades)


def _pilha(c):
    with c.sessao.ler() as a:
        return c.hist.pode_desfazer, c.hist.pode_refazer, c.hist.rotulo_desfazer, tuple(map(id, a.history))


def test_definir_grava_v2_fora_do_desfazer_e_marca_modificado(cena, tmp_path):
    antes, n = _pilha(cena), len(cena.anot)
    _definir(cena, UN)
    assert cena.lat.obter("preferencias_projeto", "atual") == V2  # v1 regravado como v2, atalhos ficaram
    assert ep.ler_unidades(cena.lat) == UN and _pilha(cena) == antes
    assert len(cena.anot) == n + 1 and cena.anot[-1][0] == "transacao"  # o anotar liga Autosave.modificado
    assert {op[0] for op in cena.anot[-1][1]} == {"preferencias_projeto"}
    with cena.sessao.escrever() as esc:
        assert cena.hist.desfazer(esc) is not None  # Ctrl+Z desfaz a parede, nao a unidade
    assert cena.lat.obter("preferencias_projeto", "atual") == V2
    obim = tmp_path / "Casa.obim"  # regrava no .obim e reabre igual
    obim_zip.escrever(obim, cena.lat, {"format": obim_zip.FORMATO, "format_version": obim_zip.VERSAO_FORMATO})
    assert ep.ler_unidades(obim_zip.ler(obim).lateral) == UN


@pytest.mark.parametrize("ruim", [{**UN, "casas": {**CASAS, "area": 9}}, {**UN, "unidade_area": "m³"},
                                  {**UN, "extra": 1}, {k: v for k, v in UN.items() if k != "casas"}])
def test_definir_invalido_nao_muda_nada(cena, ruim):
    lado, n, antes = cena.lat.canonico(), len(cena.anot), _pilha(cena)
    with pytest.raises(ep.EstadoProjetoInvalido):
        _definir(cena, ruim)
    assert cena.lat.canonico() == lado and len(cena.anot) == n and _pilha(cena) == antes


def test_definir_sem_bloco_cria_com_atalhos_vazios(cena):
    with cena.sessao.escrever() as esc, cena.hist.transacao(esc, desfazivel=False) as t:
        t.lado.apagar("preferencias_projeto", "atual")
    _definir(cena, UN)
    assert cena.lat.obter("preferencias_projeto", "atual") == {**V2, "atalhos": {}}


def test_preferencias_no_passo_desfazivel_e_recusado(cena):
    lado = cena.lat.canonico()
    with pytest.raises(ValueError):
        with cena.sessao.escrever() as esc, cena.hist.transacao(esc) as t:
            t.lado.alterar("preferencias_projeto", "atual", V2)
    assert cena.lat.canonico() == lado and T.COLECOES_VISTA == frozenset({"visibilidade", "corte", "camera"})


# ------------------------------------------------------------------ 3. numero, formatar, escolhas, ficha
@pytest.mark.parametrize("valor, simbolo, casas, esperado", [
    (0.015, "m", 2, "0,02 m"), (0.015, "m", 3, "0,015 m"), (0.015, "mm", 2, "15,00 mm"), (2.675, "m", 2, "2,68 m"),
    (1.005, "m", 2, "1,01 m"), (2.5, "m", 0, "3 m"), (0.4, "m", 0, "0 m"), (-0.015, "m", 2, "-0,02 m"),
    (-0.004, "m", 2, "0,00 m"), (-0.4, "m", 0, "0 m"), (0, "cm", 3, "0,000 cm"), (1.5, "m", 6, "1,500000 m"),
    (1234.5, "m", 1, "1234,5 m"), (12, "m²", None, "12,00 m²"), (12, "cm²", 0, "120000 cm²"),
    (12, "mm²", None, "12000000 mm²"), (1.8, "m³", 1, "1,8 m³"), (0.0018, "cm³", None, "1800,0 cm³"),
    (0.0254, "in", None, "1 in"),
])
def test_formatar_com_casas(valor, simbolo, casas, esperado):
    assert _u().formatar(valor, simbolo, casas) == esperado


def test_formatar_15_mm_convertido_e_numero_com_casas():
    u = _u()
    assert u.formatar(u.converter(15, 0.001, 1.0), "m", 2) == "0,02 m"
    assert (u.numero(0.015, "m", 2), u.numero(0.015, "m", 3), u.numero(15, "mm", 2)) == ("0,02", "0,015", "15,00")


@pytest.mark.parametrize("simbolo", ["xyz", "", "M", "m⁴"])
def test_simbolo_desconhecido_erro_claro(simbolo):
    with pytest.raises(ValueError) as erro:
        _u().formatar(1.0, simbolo)
    assert not isinstance(erro.value, KeyError)


def _arquivo():
    f = ifcopenshell.file(schema="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "MILLIMETERS"})  # area m², volume m³
    return f


def _parede(f, largura=15.0):
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name="W")
    props = [f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.create_entity(c, v)) for n, c, v in
             (("Width", "IfcPositiveLengthMeasure", largura), ("PsetArea", "IfcAreaMeasure", 12.0),
              ("PsetVolume", "IfcVolumeMeasure", 1.8))]
    qts = [f.create_entity(f"IfcQuantity{t}", Name=t, **{f"{t}Value": v})
           for t, v in (("Length", 4000.0), ("Area", 12.0), ("Volume", 1.8))]
    for d in (f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name="Medidas", HasProperties=props),
              f.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(), Name="Qto", Quantities=qts)):
        f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w],
                        RelatingPropertyDefinition=d)
    return w.GlobalId


def _linhas(ficha):
    return {l.nome: (l.valor, l.unidade) for g in ficha.grupos for l in g.linhas}


@pytest.mark.parametrize("prefs, esperado", [
    (None, {"comprimento": ("mm", 0.001, 0), "area": ("mm²", 1e-6, 0), "volume": ("mm³", 1e-9, 0)}),
    (V1, {"comprimento": ("cm", 0.01, 1), "area": ("cm²", 1e-4, 1), "volume": ("cm³", 1e-6, 1)}),
    (V2, {"comprimento": ("m", 1.0, 3), "area": ("cm²", 1e-4, 0), "volume": ("m³", 1.0, 2)}),
])
def test_escolhas_resolve_padroes(prefs, esperado):
    obtido = _u().escolhas(prefs, _arquivo())
    assert set(obtido) == set(esperado)
    for k, (s, fator, casas) in esperado.items():
        assert (obtido[k][0], obtido[k][1], obtido[k][2]) == (s, pytest.approx(fator), casas)


def _v2(comp="m", u_area=None, u_volume=None, **casas):
    return {**V2, "unidade_comprimento": comp, "unidade_area": u_area, "unidade_volume": u_volume,
            "casas": {"comprimento": None, "area": None, "volume": None, **casas}}


@pytest.mark.parametrize("prefs, esperado", [
    (_v2(comprimento=2), {"Width": ("0,02", "m"), "Length": ("4,00", "m"), "Area": ("12,00", "m²")}),
    (_v2(comprimento=3), {"Width": ("0,015", "m"), "Length": ("4,000", "m"), "Area": ("12,00", "m²")}),
    (_v2("mm", comprimento=2), {"Width": ("15,00", "mm"), "Length": ("4000,00", "mm"), "Area": ("12000000", "mm²")}),
    (V2, {"Width": ("0,015", "m"), "Length": ("4,000", "m"), "PsetArea": ("120000", "cm²"), "Area": ("120000", "cm²"),
          "PsetVolume": ("1,80", "m³"), "Volume": ("1,80", "m³")}),
    (_v2("cm", "m²", "cm³", comprimento=0, area=3, volume=0),
     {"Width": ("2", "cm"), "Area": ("12,000", "m²"), "Volume": ("1800000", "cm³")}),
])
def test_ficha_cada_grandeza_com_sua_unidade_e_casas(prefs, esperado):
    f = _arquivo()
    guid = _parede(f)
    antes = f.to_string()
    linhas = _linhas(ficha_propriedades(f, guid, unidade=_u().escolhas(prefs, f)))
    assert {n: linhas[n] for n in esperado} == esperado
    assert f.to_string() == antes


@pytest.mark.parametrize("casas, cotas", [(0, ["-3", "0", "+3"]), (3, ["-2,500", "0,000", "+3,000"])])
def test_cota_do_pavimento_com_casas(casas, cotas):
    modelo = dataclasses.replace(np.ler_modelo(PASTA / "brasil.json"), storeys=(
        {"name": "Subsolo", "elevation": -2.5}, {"name": "Térreo", "elevation": 0.0}, {"name": "Topo", "elevation": 3.0}))
    f = np.construir(modelo, "Casa", "pt_BR")
    escolha = _u().escolhas(_v2(comprimento=casas), f)
    pavs = sorted(f.by_type("IfcBuildingStorey"), key=lambda p: p.Elevation)
    obtidas = [_linhas(ficha_propriedades(f, p.GlobalId, unidade=escolha)).get("Cota") for p in pavs]
    assert obtidas == [(c, "m") for c in cotas]


# ------------------------------------------------------------------ 4. projeto novo
@pytest.mark.parametrize("display, casas", [(None, 2), ("cm", 1)])
def test_projeto_novo_grava_v2_padrao(tmp_path, display, casas):
    modelo = np.ler_modelo(PASTA / "brasil.json")
    modelo = dataclasses.replace(modelo, display_unit=display) if display else modelo
    un = display or "m"
    (destino := tmp_path / "obra" / "Casa.ifc").parent.mkdir()
    np.criar_par(modelo, destino, "pt_BR")
    lat = obim_zip.ler(destino.with_suffix(".obim")).lateral
    assert lat.obter("preferencias_projeto", "atual") == {
        "versao": 2, "unidade_comprimento": un, "unidade_area": un + "²", "unidade_volume": un + "³",
        "casas": {"comprimento": casas, "area": casas, "volume": casas}, "atalhos": {}}
    assert ep.ler_estado_do_lateral(lat).preferencias["unidade_comprimento"] == un
