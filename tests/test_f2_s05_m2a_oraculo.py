# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S05 M2a: C2 (pegada, regiao_piso, regiao_por_paredes) e C5a (vínculo .obim, seguir_paredes, D3, D5)."""
import ifcopenshell.guid
import ifcopenshell.util.placement as U
import pytest
import s05_conteudo_aux as R
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401

LAJE = ("Concreto", 0.10, "estrutura")
PISO = [LAJE, ("Argamassa", 0.03, "acabamento"), ("Ceramica", 0.01, "acabamento")]


def _pi():
    import openbim_app.pisos as P
    return P


def _pa():
    import openbim_app.paredes as PA
    return PA


def _niveis(f):
    return sorted(f.by_type("IfcBuildingStorey"), key=lambda s: U.get_local_placement(s.ObjectPlacement)[2, 3])


def _casa_2_comodos(novo, esq="IFC4", un="MILLIMETRE", esp=0.15, linha="eixo"):
    """6x3 m (eixos) dividido por parede interna em x=3."""
    PA = _pa()
    f = casa(esq, un)
    x = novo(f, 1000.0 if un == "MILLIMETRE" else 1.0)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", esp, "Alvenaria")
    segs = [
        ((0.0, 0.0), (6.0, 0.0)),  # sul
        ((6.0, 0.0), (6.0, 3.0)),  # leste
        ((6.0, 3.0), (0.0, 3.0)),  # norte
        ((0.0, 3.0), (0.0, 0.0)),  # oeste
        ((3.0, 0.0), (3.0, 3.0)),  # meio
    ]
    ws = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, esp, linha, tp)) for a, b in segs]
    return x, n0, tp, ws


def _caixa(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def test_c2_face_interna_e_eixo_e_paredes_ligadas(novo):
    P = _pi()
    x, n0, tp, ws = _casa_2_comodos(novo)
    reg_f, lig_f = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    assert _caixa(reg_f.contorno) == pytest.approx((0.075, 0.075, 2.925, 2.925), abs=1e-6)
    assert set(lig_f) == {ws[0], ws[2], ws[3], ws[4]}  # exclui leste (outro comodo)
    reg_e, lig_e = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "eixo")
    assert _caixa(reg_e.contorno) == pytest.approx((0.0, 0.0, 3.0, 3.0), abs=1e-6)
    assert set(lig_e) == {ws[0], ws[2], ws[3], ws[4]}  # exclui leste mesmo no modo eixo


def test_c2_linha_face_e_eixo_real_e_comodo_aberto(novo):
    P, PA = _pi(), _pa()
    # Parede desenhada pela face esquerda: eixo real != linha de localizacao
    x, n0, tp, ws = _casa_2_comodos(novo, linha="esquerda")
    reg_e, _ = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "eixo")
    cx = _caixa(reg_e.contorno)
    assert cx[2] - cx[0] == pytest.approx(3.15, abs=1e-6)
    assert cx[3] - cx[1] == pytest.approx(3.15, abs=1e-6)
    # Ponto dentro da parede -> aberto
    p_sul = PA.pegada(x.f, ws[0])[0]
    meio_sul = (sum(q[0] for q in p_sul) / 4, sum(q[1] for q in p_sul) / 4)
    with pytest.raises(P.PisoInvalido, match="aberto"):
        P.regiao_por_paredes(x.f, n0, meio_sul, "face_interna")
    # Parede aberta -> aberto
    f2 = casa("IFC4", "MILLIMETRE")
    x2 = novo(f2, 1000.0)
    n2 = _niveis(f2)[0].GlobalId
    tp2 = PA.criar_tipo(x2.s, x2.h, "Alv", 0.15, "Alvenaria")
    PA.criar(x2.s, x2.h, PA.Geo(n2, (0, 0), (3, 0), 0, 2.8, 0.15, "eixo", tp2))
    PA.criar(x2.s, x2.h, PA.Geo(n2, (0, 0), (0, 0.5), 0, 2.8, 0.15, "eixo", tp2))
    with pytest.raises(P.PisoInvalido, match="aberto"):
        P.regiao_por_paredes(x2.f, n2, (1.0, 1.0), "face_interna")


def test_c2_pegada_com_abertura_e_nivel_de_baixo(novo):
    P, PA = _pi(), _pa()
    x, n0, tp, ws = _casa_2_comodos(novo)
    from openbim_app import vistas_ifc as V
    with x.s.escrever(espera=0.2) as esc:
        with x.h.transacao(esc, rotulo="abertura"):
            w0 = x.f.by_guid(ws[0])
            op = x.f.createIfcOpeningElement(GlobalId=ifcopenshell.guid.new(), Name="Op", **V._kw(x.f))
            x.f.createIfcRelVoidsElement(ifcopenshell.guid.new(), RelatingBuildingElement=w0, RelatedOpeningElement=op, **V._kw(x.f))
    assert PA.reconhecer_editavel(x.f, ws[0]).estado == "travada"
    assert PA.pegada(x.f, ws[0]) is not None
    assert PA.pegada(x.f, "nao-existe") is None
    # Nivel superior sem paredes usa o imediatamente abaixo
    n1 = _niveis(x.f)[1].GlobalId
    reg_sup, lig_sup = P.regiao_por_paredes(x.f, n1, (1.5, 1.5), "face_interna")
    assert _caixa(reg_sup.contorno) == pytest.approx((0.075, 0.075, 2.925, 2.925), abs=1e-6)
    assert set(lig_sup) == {ws[0], ws[2], ws[3], ws[4]}


def test_c5a_vinculo_d3_d5_idempotencia_furos_e_registro_ruim(novo):
    P, PA = _pi(), _pa()
    x, n0, tp_w, ws = _casa_2_comodos(novo)
    t_laje = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    t_cer = P.criar_tipo(x.s, x.h, "Piso ceramico", PISO)
    reg1, lig1 = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    # D3: criar sem vinculo a partir do comodo
    g_solto = P.criar(x.s, x.h, P.GeoPiso(n0, (reg1,), 0.0, t_laje, False), vinculo=None)
    assert P.ler_vinculo(x.h, g_solto) is None
    # D5: 2 pisos sobrepostos no mesmo comodo (laje -0.04 BASESLAB + acabamento 0.00 FLOOR)
    vin = P.Vinculo("face_interna", lig1, ())
    foto0 = x.foto()
    g_laje = P.criar(x.s, x.h, P.GeoPiso(n0, (reg1,), -0.04, t_laje, True), vinculo=vin)
    g_cer = P.criar(x.s, x.h, P.GeoPiso(n0, (reg1,), 0.0, t_cer, False), vinculo=vin)
    assert P.ler_vinculo(x.h, g_laje).borda == "face_interna"
    assert not P.solto(x.h, g_laje) and not P.solto(x.h, g_cer)
    # Undo / Redo volta IFC e .obim
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.desfazer(esc)
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.refazer(esc)
        assert x.h.refazer(esc)
    # Furo dentro fica; mover parede leste do comodo (ws[4]) 0.5m -> ambos crescem 0.5m
    furo_ok = ((1.0, 1.0), (1.6, 1.0), (1.6, 1.6), (1.0, 1.6))
    P.mudar(x.s, x.h, g_laje, furos=((furo_ok,),))
    assert P.ler_vinculo(x.h, g_laje) is not None
    PA.mover(x.s, x.h, [ws[4]], (0.5, 0.0, 0.0))
    assert _caixa(P.ler(x.f, g_laje).regioes[0].contorno)[2] == pytest.approx(3.425, abs=1e-6)
    assert _caixa(P.ler(x.f, g_cer).regioes[0].contorno)[2] == pytest.approx(3.425, abs=1e-6)
    assert P.ler(x.f, g_laje).deslocamento == pytest.approx(-0.04, abs=1e-6) and P.ler(x.f, g_laje).solo is True
    assert P.ler(x.f, g_cer).deslocamento == pytest.approx(0.0, abs=1e-6) and P.ler(x.f, g_cer).solo is False
    assert len(P.ler(x.f, g_laje).regioes[0].furos) == 1
    # Idempotencia: segunda chamada nao regrava nada
    foto_id = x.foto()
    with x.s.escrever(espera=0.2) as esc:
        with x.h.transacao(esc, rotulo="noop") as t:
            assert P.seguir_paredes(x.f, t.lado, [ws[4]]) == []
    assert R.diferencas(x.foto(), foto_id) == []
    # Registro ruim nao levanta excecao
    with x.s.escrever(espera=0.2) as esc:
        with x.h.transacao(esc, rotulo="lixo") as t:
            t.lado.criar("pisos", "id-lixo-invalido", {"versao": 99})
            assert P.ler_vinculo(x.h, "nao-uuid") is None
            assert P.seguir_paredes(x.f, t.lado, None) == []
    # mudar(regioes=...) apaga vinculo no mesmo passo
    P.mudar(x.s, x.h, g_cer, regioes=(P.Regiao(((0.1, 0.1), (2.0, 0.1), (2.0, 2.0), (0.1, 2.0)), ()),))
    assert P.ler_vinculo(x.h, g_cer) is None
    valido(x.f)
