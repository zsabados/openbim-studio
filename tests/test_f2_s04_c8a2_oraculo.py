# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C8a parte 2 (sonnet): topo preso, ultimo nivel, invertida, travada e robustez do PainelParede. Contrato no docstring de
test_f2_s04_c8a_oraculo. Robustez (spec §5.1 nao quer o painel derrubando a selecao): `mostrar` NUNCA levanta; ModeloOcupado, nivel sem
posicao local (NivelInvalido) e ParedeInvalida viram "esconde, seta None, False" (so em parede editavel o nivel e lido: parede nao
editavel ou outra peca nao depende dos niveis); `editou` nao sai de passo que falhou. Nao abrir `sessao.ler` dentro de outro `ler`
(ReentradaProibida): `parede_opcoes.ler_tipos` abre o seu, chamar fora."""
import pytest

from openbim_app import paredes
from openbim_app.estado_projeto import codificar_guid_id
from openbim_app.sessao_modelo import ModeloOcupado
from test_f2_s04_c8a_oraculo import P, _nivel, _parede, m, qapp  # noqa: F401  (fixtures)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)


def test_topo_preso_e_volta_a_fixa(qapp, m):
    p = P(m, _parede(m))
    p.w.rad_nivel.click()
    assert p.geo().altura == pytest.approx(3.0) and p.w.rad_nivel.isChecked() and not p.w.edt_altura.isEnabled()
    assert p.w.edt_altura.text() == "300,0" and "Cobertura" in p.w.rad_nivel.text() and len(p.res) == 1
    p.w.rad_fixa.click()
    assert p.w.rad_fixa.isChecked() and p.w.edt_altura.isEnabled() and p.geo().altura == pytest.approx(3.0) and len(p.res) == 2
    p.altura("250")
    assert p.geo().altura == pytest.approx(2.5)  # solta de verdade: aceita altura


def test_ultimo_nivel_sem_topo_preso(qapp, m):
    p = P(m, _parede(m, "Cobertura"))
    assert not p.w.rad_nivel.isEnabled() and "Não há nível acima." in p.w.lbl_aviso.text() and p.w.rad_fixa.isEnabled()
    n = m.h.rotulo_desfazer
    p.w.rad_nivel.click()  # desligado: o clique nao chega, mas se chegasse nada pode gravar
    assert m.h.rotulo_desfazer == n and not p.res


def test_invertida_avisa_e_mantem_altura(qapp, m):
    g = _parede(m)
    paredes.mudar(m.s, m.h, g, topo_preso=True)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="t") as t:
        r = t.lado.obter("paredes", codificar_guid_id(g))
        t.lado.alterar("paredes", codificar_guid_id(g), {**r, "invertida": True})
    p = P(m, g)
    assert "O topo ficou abaixo da base; altura mantida." in p.w.lbl_aviso.text() and p.w.rad_nivel.isChecked()


@pytest.mark.parametrize("motivo", ["abertura", "partes", "grade", "sem_nivel", "corpo", "perfil", "inclinada", "orientacao", "camadas", "material", "eixo", "linha"])
def test_travada_desliga_tudo_com_motivo(qapp, m, monkeypatch, motivo):
    g = _parede(m)
    p = P(m, g)
    monkeypatch.setattr(paredes, "reconhecer_editavel", lambda f, guid: paredes.Reconhecimento("travada", motivo))
    assert p.mostrar() and not p.w.isHidden() and p.seta[-1] is None  # visivel (mover e apagar valem), sem seta
    assert not any(c.isEnabled() for c in p.controles()) and p.w.edt_altura.text() == ""
    assert p.w.lbl_motivo.text().strip() and ("porta ou janela" in p.w.lbl_motivo.text()) == (motivo == "abertura")
    n = m.h.rotulo_desfazer
    p.altura("300")
    p.w.rad_nivel.click()
    assert not p.res and m.h.rotulo_desfazer == n
    monkeypatch.undo()
    p.mostrar()
    assert p.w.lbl_motivo.text() == "" and p.w.cmb_linha.isEnabled() and p.seta[-1] is not None


def test_mostrar_nao_levanta(qapp, m, monkeypatch):
    g = _parede(m)
    p = P(m, g)
    monkeypatch.setattr(m.s, "ler", lambda *a, **k: (_ for _ in ()).throw(ModeloOcupado("ocupado")))
    assert p.mostrar() is False and p.w.isHidden() and p.seta[-1] is None
    monkeypatch.undo()
    assert p.mostrar() and not p.w.isHidden()
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="t"):  # niveis sem posicao: a laje/nivel nao quebra, a parede some do painel
        for n in esc.arquivo.by_type("IfcBuildingStorey"):
            n.ObjectPlacement = None
    for guid in (_nivel(m, "Térreo"), g):
        p.g = guid
        p.mostrar()  # nao levanta
        assert p.w.isHidden() or not p.w.cmb_linha.isEnabled()
