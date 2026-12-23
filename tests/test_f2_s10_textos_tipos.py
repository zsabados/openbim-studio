# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10-E (implementador): linha sem efeito, textos combinados com medidas e independência da cópia de tipo."""
import ifcopenshell.util.element as UE
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import esquadrias as ES, paredes as PA, propriedades_edicao as PE, rodapes as RO, tipos_projeto as TP
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _orfaos, _w


@pytest.mark.parametrize("linha,volta", [("eixo", "nucleo_eixo"), ("direita", "nucleo_direita"), ("esquerda", "nucleo_esquerda")])
def test_linha_sem_efeito_nao_cria_desfazer(novo, linha, volta):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    if linha != "eixo":
        PA.mudar(x.s, x.h, a, linha=linha)
    antes = x.foto()
    assert PA.mudar(x.s, x.h, a, linha=volta) is None and x.foto() == antes


def test_texto_junto_com_altura_e_pset_dividido(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    PE.mudar(x.s, x.h, [a], altura=3.0, nome="Muro", observacoes="linha 1\nlinha 2")
    wa, wb = x.f.by_guid(a), x.f.by_guid(b)
    assert (wa.Name, PE.ler(x.f, x.h, [a])["altura"].valor) == ("Muro", pytest.approx(3.0))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="divide"):  # como num arquivo de fora
        [r] = [r for r in wa.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")
               and r.RelatingPropertyDefinition.Name == "OBIM_Observacoes"]
        r.RelatedObjects = [wa, wb]
    PE.mudar(x.s, x.h, [a], observacoes="só a primeira")
    assert [UE.get_psets(w)["OBIM_Observacoes"]["Observacoes"] for w in (wa, wb)] == ["só a primeira", "linha 1\nlinha 2"]
    with pytest.raises(PE.PropriedadeInvalida):
        PE.mudar(x.s, x.h, [a], descricao=3)


def test_texto_em_rodape_e_copia_independente(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    RO.criar(x.s, x.h, [RO.face_da_parede(x.f, a, (2.0, 1.0))], fabrica=RO.TIPOS_FABRICA[1])
    [r] = x.f.by_type("IfcCovering")
    PE.mudar(x.s, x.h, [r.GlobalId], nome="Rodapé da sala")
    assert x.f.by_guid(r.GlobalId).Name == "Rodapé da sala"
    [t] = [t for t in TP.listar(x.f) if t.classe == "rodape"]
    copia = TP.duplicar(x.s, x.h, t.guid)
    original = [y for y in RO.listar_tipos(x.f) if y.guid == t.guid]
    RO.editar_tipo(x.s, x.h, copia, altura=0.12, raio=0.012)
    assert [y for y in RO.listar_tipos(x.f) if y.guid == t.guid] == original


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_copia_de_tipo_multicamada_e_nome_do_conjunto(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    t = PA.ler(x.f, a).tipo
    PA.editar_tipo_camadas(x.s, x.h, t, camadas=(("Reboco", 0.02, "acabamento"), ("Tijolo", 0.13, "estrutura")))
    antes = PA.camadas_do_tipo(x.f, t)
    c = TP.duplicar(x.s, x.h, t)
    nome = lambda g: PA._layerset(x.f.by_guid(g)).LayerSetName  # noqa: E731
    assert nome(c) == x.f.by_guid(c).Name and PA.camadas_do_tipo(x.f, c) == antes
    PA.editar_tipo_camadas(x.s, x.h, c, camadas=(("Gesso", 0.01, "acabamento"), ("Bloco", 0.19, "estrutura")))
    assert PA.camadas_do_tipo(x.f, t) == antes
    TP.renomear(x.s, x.h, c, "Externa")
    assert nome(c) == "Externa"


@pytest.mark.parametrize("esq,cat", [(e, c) for e in ("IFC4", "IFC2X3") for c in ("porta", "janela")])
def test_material_de_tipo_sem_pecas_nao_apaga_o_tipo(novo, esq, cat):  # noqa: F811
    x = _abrir(novo, esq)
    base = ES.criar_tipo(x.s, x.h, cat, "Base", 0.8, 1.2, "Madeira")
    c = TP.duplicar(x.s, x.h, base)

    def mats():
        return {t.guid: t.material for t in ES.listar_tipos(x.f) if t.guid in (base, c)}

    antes = mats()
    for guid, novo_mat in ((c, "Aço"), (c, ""), (base, "PVC")):  # "" tira o material; base é só dela
        ES.editar_tipo(x.s, x.h, guid, material=novo_mat)
    depois = mats()
    assert depois == {base: "PVC", c: None}
    for _ in range(3):
        with x.s.escrever() as esc:
            x.h.desfazer(esc)
    assert mats() == antes
    for _ in range(3):
        with x.s.escrever() as esc:
            x.h.refazer(esc)
    assert mats() == depois and _orfaos(x.f) <= x.orf  # nenhum órfão novo
