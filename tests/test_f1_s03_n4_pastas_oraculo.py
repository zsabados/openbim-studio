# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S03-N4: pastas livres do usuario no navegador, guardadas no `.obim` (lateral), nunca no IFC. Nao editar na
implementacao (so a guarda). Lateral e gravacao do par: ADR-002 §4.3 e §4.8, ADR-003 §4 a §7.

API exigida em `app/openbim_app/pastas_projeto.py` (sem Qt, sem ifcopenshell; nomes fixados aqui):
- `COLECAO = "pastas"`; `NOME_MAX = 120`. Um objeto do lateral por pasta: `pastas/<id>.json` =
  `{"nome": str, "ordem": int, "ifc_guids": [GlobalId, ...]}` (chave `ifc_guids` do ADR-002 §4.3; campo a mais e preservado).
- `Pasta(id, nome, ordem, ifc_guids)`: dataclass congelada; `ifc_guids` e tupla na ordem do usuario.
- Erros: `PastaInvalida(ValueError)`; `NomeRepetido(PastaInvalida)`; `PastaInexistente(PastaInvalida)`.
- `carregar_pastas(lateral_ou_lado) -> list[Pasta]` ordenada por (ordem, id); sem a colecao = []; objeto fora do formato =
  PastaInvalida com o id na mensagem (nunca some em silencio). `gravar_pastas(lado, pastas)` = UNICA porta de escrita:
  valida a lista inteira e so entao cria/altera/apaga em `t.lado` o que difere. Todas as operacoes abaixo passam por ela.
- `criar_pasta(lado, nome) -> id` (id no regex do lateral; ordem = maior + 1); `renomear_pasta(lado, id, nome)`;
  `apagar_pasta(lado, id)`; `adicionar_itens(lado, id, guids)` (ADICIONA referencia, ignora repetido, item pode estar em
  varias pastas); `remover_itens(lado, id, guids)` (ignora ausente); `reordenar_pastas(lado, ids)` (permutacao exata).
  `lado` = `t.lado` do `Historico.transacao`. Tudo-ou-nada: erro antes de qualquer operacao no `lado`.
- Nome: `strip()`; vazio, > NOME_MAX, nao texto ou com caractere de controle = PastaInvalida; unico por comparacao sem
  acento e sem maiuscula (NFKD sem marcas + casefold); renomear para variante do proprio nome e permitido.
- GlobalId = texto de 22 caracteres em [0-9A-Za-z_$]; outro = PastaInvalida.
- `sem_modelo(pastas, guids_ifc) -> {id: [guids ausentes, na ordem da pasta]}` (so pastas com ausente); nunca apaga.
Disco: pelo `gravacao_par.gravar_par` e `obim_zip.ler` ja existentes (nada novo na gravacao).
Mutantes (implementacao descartavel, provados): M1 valida item a item gravando no meio -> test_tudo_ou_nada;
M2 ordena por id -> test_ordem; M3 aceita GlobalId repetido -> test_repetido_e_varias_pastas; M4 arrastar MOVE (tira das
outras) -> test_repetido_e_varias_pastas; M5 nome unico so por igualdade exata -> test_tudo_ou_nada; M6 sem_modelo vazio
-> test_sem_modelo; M7 alterar recria o objeto (perde campo a mais) -> test_desconhecido_preservado.
Desempenho: 200 pastas x 50 itens, transacao + obim_zip.escrever + ler + carregar < 1 s (fora a escrita do IFC de 300
paredes, que nao e deste modulo). GUARDA: sem ifcopenshell, pula (falha com OBIM_S05_OBRIGATORIO=1). Sem o modulo = FALHA."""
import ast
import hashlib
import time
import zipfile

import pytest
import s05_conteudo_aux as R
import s05_t07_aux as X
from s05_conteudo_aux import _limpa, base_ifc, exigir  # noqa: F401  (fixtures)
from s05_t07_aux import LADO, SEQ

SUMIDO = "3" + "z" * 21  # GlobalId valido que nao existe no modelo
ID_RE = r"[A-Za-z0-9_-]{1,64}"


def pp():
    # guarda: pula so enquanto o modulo nao existe (PR do oraculo); com o modulo presente tudo roda e falha de verdade
    return pytest.importorskip("openbim_app.pastas_projeto")


class Pj:
    """IFC aberto (o `destino` se existe, senao a base), lateral do `.obim` ao lado (ou `objetos`), Historico."""
    def __init__(s, tmp, base, objetos=None):
        import ifcopenshell
        from openbim_app import obim_zip
        from openbim_app.lateral import Lateral
        from openbim_app.sessao_modelo import SessaoModelo
        from openbim_app.transacao import Historico
        s.destino, s.pasta = tmp / "obra" / "Casa.ifc", tmp / "local" / LADO
        s.obim = s.destino.with_suffix(".obim")
        s.destino.parent.mkdir(parents=True, exist_ok=True), s.pasta.mkdir(parents=True, exist_ok=True)
        s.f = ifcopenshell.open(str(s.destino if s.destino.exists() else base))
        s.lat = obim_zip.ler(s.obim).lateral if s.obim.exists() else Lateral(objetos)
        s.s = SessaoModelo(s.f)
        s.h = Historico(s.s, s.lat)
        s.g = [w.GlobalId for w in s.f.by_type("IfcWall")][:8]

    def tx(s, fn):
        with s.s.escrever() as esc, s.h.transacao(esc) as t:
            r = fn(t.lado, t)
        return t, r

    def mover(s, desfazer):
        with s.s.escrever() as esc:
            (s.h.desfazer if desfazer else s.h.refazer)(esc)

    def gravar(s, **kw):
        import openbim_app.gravacao_par as GP
        return GP.gravar_par(**{**dict(sessao=s.s, historico=s.h, lateral=s.lat, destino=s.destino, pasta_projeto=s.pasta,
                                       lado_id=LADO, seq=SEQ), **kw})

    def disco(s):
        from openbim_app import obim_zip
        return pp().carregar_pastas(obim_zip.ler(s.obim).lateral)

    def entradas(s):  # bytes descomprimidos de tudo menos o manifesto (o ZIP e o `date` mudam a cada gravacao)
        with zipfile.ZipFile(s.obim) as z:
            return {n: z.read(n) for n in z.namelist() if n != "manifest.json"}


@pytest.fixture
def novo(tmp_path, base_ifc, monkeypatch):  # noqa: F811
    exigir()
    monkeypatch.delenv("OBIM_S05_FALHA_EM", raising=False)
    abertos = []

    def abrir(objetos=None):
        abertos.append(Pj(tmp_path, base_ifc, objetos))
        return abertos[-1]
    yield abrir
    for p in abertos:
        p.h.encerrar()


def test_api_sem_qt_nem_ifcopenshell():
    m = pp()
    assert m.COLECAO == "pastas" and m.NOME_MAX == 120
    assert issubclass(m.PastaInvalida, ValueError) and issubclass(m.NomeRepetido, m.PastaInvalida)
    assert issubclass(m.PastaInexistente, m.PastaInvalida)
    for nome in ("carregar_pastas", "gravar_pastas", "criar_pasta", "renomear_pasta", "apagar_pasta", "adicionar_itens",
                 "remover_itens", "reordenar_pastas", "sem_modelo"):
        assert callable(getattr(m, nome)), nome
    arv = ast.parse(open(m.__file__, encoding="utf-8").read())
    mods = {a.name for n in ast.walk(arv) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module or "" for n in ast.walk(arv) if isinstance(n, ast.ImportFrom)}
    assert not [x for x in mods if x.split(".")[0] in ("PySide6", "ifcopenshell", "obimcore")], mods


def test_ida_e_volta_bytes_estaveis(novo):
    import re
    p = novo()

    def fazer(lado, t):
        a, b = pp().criar_pasta(lado, "Favoritos"), pp().criar_pasta(lado, " Cozinha ")
        pp().adicionar_itens(lado, a, p.g[:3])
        pp().adicionar_itens(lado, b, [p.g[2]])
        return a, b
    _, (a, b) = p.tx(fazer)
    assert re.fullmatch(ID_RE, a) and re.fullmatch(ID_RE, b) and a != b
    assert p.lat.obter("pastas", a) == {"nome": "Favoritos", "ordem": 0, "ifc_guids": p.g[:3]}
    assert p.lat.obter("pastas", b) == {"nome": "Cozinha", "ordem": 1, "ifc_guids": [p.g[2]]}
    memoria = pp().carregar_pastas(p.lat)
    assert [(x.id, x.nome, x.ordem, x.ifc_guids) for x in memoria] == [(a, "Favoritos", 0, tuple(p.g[:3])), (b, "Cozinha", 1, (p.g[2],))]
    p.gravar()
    e1 = p.entradas()
    assert p.disco() == memoria and f"pastas/{a}.json" in e1
    q = novo()  # reabre do disco e regrava sem mudar nada
    assert pp().carregar_pastas(q.lat) == memoria
    q.gravar()
    assert q.entradas() == e1, "regravar sem mudanca mudou os bytes canonicos do lateral"


def test_ordem(novo):
    p = novo()
    nomes = [f"P{k}" for k in range(8)]
    _, ids = p.tx(lambda lado, t: [pp().criar_pasta(lado, n) for n in nomes])
    p.tx(lambda lado, t: (pp().reordenar_pastas(lado, ids[::-1]), pp().adicionar_itens(lado, ids[0], [p.g[5], p.g[1], p.g[3]])))
    p.gravar()
    d = p.disco()
    assert [x.nome for x in d] == nomes[::-1] and [x.ordem for x in d] == list(range(8))
    assert d[-1].ifc_guids == (p.g[5], p.g[1], p.g[3])


def test_desfazer_refazer(novo):
    p = novo()
    fotos = [(pp().carregar_pastas(p.lat), p.lat.canonico())]
    _, a = p.tx(lambda lado, t: (lambda i: (pp().adicionar_itens(lado, i, p.g[:2]), i)[1])(pp().criar_pasta(lado, "A")))
    fotos.append((pp().carregar_pastas(p.lat), p.lat.canonico()))
    p.tx(lambda lado, t: pp().renomear_pasta(lado, a, "B"))
    fotos.append((pp().carregar_pastas(p.lat), p.lat.canonico()))
    p.tx(lambda lado, t: pp().apagar_pasta(lado, a))
    fotos.append((pp().carregar_pastas(p.lat), p.lat.canonico()))
    assert fotos[0] == fotos[3] == ([], p.lat.canonico())
    for k in (2, 1, 0):
        p.mover(True)
        assert (pp().carregar_pastas(p.lat), p.lat.canonico()) == fotos[k], f"desfazer ate {k}"
    for k in (1, 2, 3):
        p.mover(False)
        assert (pp().carregar_pastas(p.lat), p.lat.canonico()) == fotos[k], f"refazer ate {k}"


CASOS = [  # (operacao, erro): todos dentro de UMA transacao, sem nenhuma operacao no lado
    (lambda m, lado, a, b, g: m.criar_pasta(lado, ""), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.criar_pasta(lado, "   "), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.criar_pasta(lado, "x" * 121), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.criar_pasta(lado, "a\nb"), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.criar_pasta(lado, 5), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.criar_pasta(lado, "FAVORITOS"), "NomeRepetido"),
    (lambda m, lado, a, b, g: m.criar_pasta(lado, " favoritos"), "NomeRepetido"),
    (lambda m, lado, a, b, g: m.criar_pasta(lado, "Acao"), "NomeRepetido"),
    (lambda m, lado, a, b, g: m.renomear_pasta(lado, a, "AÇÃO"), "NomeRepetido"),
    (lambda m, lado, a, b, g: m.renomear_pasta(lado, a, ""), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.adicionar_itens(lado, a, [g[4], "curto"]), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.adicionar_itens(lado, a, [g[4], None]), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.adicionar_itens(lado, a, [g[4], g[5] + "!"]), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.adicionar_itens(lado, "nao_existe", [g[4]]), "PastaInexistente"),
    (lambda m, lado, a, b, g: m.remover_itens(lado, a, [g[0], 7]), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.apagar_pasta(lado, "nao_existe"), "PastaInexistente"),
    (lambda m, lado, a, b, g: m.reordenar_pastas(lado, [a]), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.reordenar_pastas(lado, [a, a]), "PastaInvalida"),
    (lambda m, lado, a, b, g: m.reordenar_pastas(lado, [a, b, "outro"]), "PastaInvalida"),
]


@pytest.mark.parametrize("n", range(len(CASOS)))
def test_tudo_ou_nada(novo, n):
    p = novo()
    _, (a, b) = p.tx(lambda lado, t: (lambda a, b: (pp().adicionar_itens(lado, a, p.g[:2]), (a, b))[1])(
        pp().criar_pasta(lado, "Favoritos"), pp().criar_pasta(lado, "Ação")))
    antes = p.lat.canonico()
    op, erro = CASOS[n]
    with p.s.escrever() as esc, p.h.transacao(esc) as t:
        with pytest.raises(getattr(pp(), erro)):
            op(pp(), t.lado, a, b, p.g)
        assert t.lado.ops == [], "mexeu no lateral antes de recusar"
    assert p.lat.canonico() == antes


def test_validos_no_limite(novo):
    p = novo()
    _, a = p.tx(lambda lado, t: pp().criar_pasta(lado, "Favoritos"))
    p.tx(lambda lado, t: pp().renomear_pasta(lado, a, "FAVORITOS"))  # variante do proprio nome
    _, b = p.tx(lambda lado, t: pp().criar_pasta(lado, "y" * 120))
    _, c = p.tx(lambda lado, t: pp().criar_pasta(lado, "Favoritos 2"))
    assert [x.nome for x in pp().carregar_pastas(p.lat)] == ["FAVORITOS", "y" * 120, "Favoritos 2"]
    assert len({a, b, c}) == 3


def test_repetido_e_varias_pastas(novo):
    p = novo()
    g = p.g
    _, (a, b) = p.tx(lambda lado, t: (pp().criar_pasta(lado, "A"), pp().criar_pasta(lado, "B")))
    p.tx(lambda lado, t: pp().adicionar_itens(lado, a, [g[0], g[1], g[0]]))
    p.tx(lambda lado, t: pp().adicionar_itens(lado, a, [g[1]]))
    p.tx(lambda lado, t: pp().adicionar_itens(lado, b, [g[0]]))
    por = {x.id: x.ifc_guids for x in pp().carregar_pastas(p.lat)}
    assert por == {a: (g[0], g[1]), b: (g[0],)}, "repetido entrou ou arrastar tirou o item da outra pasta"
    p.tx(lambda lado, t: pp().remover_itens(lado, a, [g[0], g[7]]))
    p.gravar()
    assert {x.id: x.ifc_guids for x in p.disco()} == {a: (g[1],), b: (g[0],)}


def test_sem_modelo(novo):
    import ifcopenshell.api
    p = novo()
    g = p.g
    _, a = p.tx(lambda lado, t: (lambda i: (pp().adicionar_itens(lado, i, [g[0], SUMIDO, g[1]]), i)[1])(pp().criar_pasta(lado, "A")))
    t, _ = p.tx(lambda lado, t: ifcopenshell.api.run("root.remove_product", t.ifc, product=t.ifc.by_guid(g[1])))
    assert g[1] in t.resumo.apagados
    p.gravar()
    q = novo()
    pastas = pp().carregar_pastas(q.lat)
    assert pastas[0].ifc_guids == (g[0], SUMIDO, g[1]), "item sem modelo sumiu da pasta"
    guids_ifc = {e.GlobalId for e in q.f.by_type("IfcRoot")}
    assert pp().sem_modelo(pastas, guids_ifc) == {a: [SUMIDO, g[1]]}
    assert pp().sem_modelo(pastas, guids_ifc | {SUMIDO, g[1]}) == {}


def test_ifc_nao_muda(novo):
    p = novo()
    p.gravar(carimbo=False)
    sha_a, foto_a = hashlib.sha256(p.destino.read_bytes()).hexdigest(), R.foto(p.f, sem_pset_obim=True)
    t, a = p.tx(lambda lado, t: (lambda i: (pp().adicionar_itens(lado, i, p.g[:4]), i)[1])(pp().criar_pasta(lado, "A")))
    assert not any(t.resumo[:3]), f"pastas mexeram no modelo: {t.resumo[:3]}"
    assert t.resumo.lado_criados == (("pastas", a),)
    obim_a = p.obim.read_bytes()
    p.gravar(carimbo=False)
    assert hashlib.sha256(p.destino.read_bytes()).hexdigest() == sha_a and p.obim.read_bytes() != obim_a
    t, _ = p.tx(lambda lado, t: pp().apagar_pasta(lado, a))
    assert not any(t.resumo[:3]), "apagar pasta mexeu no modelo"
    p.gravar()  # gravacao normal: so o carimbo OBIM_Project muda no IFC
    assert R.diferencas(R.foto(p.f, sem_pset_obim=True), foto_a) == []
    assert len(p.f.by_type("IfcWall")) == 300


@pytest.mark.parametrize("ponto", [("conferir", "Casa.obim.tmp"), ("trocar", "Casa.obim")])
def test_falha_na_gravacao_nao_deixa_meia_pasta(novo, monkeypatch, ponto):
    import openbim_app.gravacao_atomica as GA
    p = novo()
    p.tx(lambda lado, t: pp().criar_pasta(lado, "Velha"))
    p.gravar()
    antes, antigo = p.disco(), (p.destino.read_bytes(), p.obim.read_bytes())
    p.tx(lambda lado, t: [pp().adicionar_itens(lado, pp().criar_pasta(lado, f"N{k}"), p.g[:5]) for k in range(20)])
    memoria = pp().carregar_pastas(p.lat)
    real, vez = GA._etapa, []

    def etapa(nome, caminho):  # falha UMA vez (o resolvedor que roda na hora depois do diario consegue terminar)
        if (nome, getattr(caminho, "name", str(caminho))) == ponto and not vez:
            vez.append(1)
            raise OSError(5, f"falha simulada em {nome}", str(caminho))
        return real(nome, caminho)
    monkeypatch.setattr(GA, "_etapa", etapa)
    try:
        p.gravar()
    except Exception:  # noqa: BLE001  (antes do diario sobe; depois o resolvedor decide)
        pass
    monkeypatch.setattr(GA, "_etapa", real)
    assert vez, "o ponto de falha nao foi alcancado"
    assert X.sobras(p.destino, p.pasta) == [], "sobrou temporario ou gravacao.json"
    assert p.disco() in (antes, memoria), "par com meia gravacao das pastas"
    if ponto[0] == "conferir":
        assert (p.destino.read_bytes(), p.obim.read_bytes()) == antigo
    assert pp().carregar_pastas(p.lat) == memoria, "a falha mexeu nas pastas da memoria"
    p.gravar()
    assert p.disco() == memoria


def test_obim_sem_pastas_e_versao_futura(novo, base_ifc):  # noqa: F811
    from openbim_app import obim_zip
    p = novo()
    X.escrever_par_falso(p.destino, base_ifc, {"notas": {"n1": {"texto": "x"}}}, revisao=1)
    assert pp().carregar_pastas(obim_zip.ler(p.obim).lateral) == []
    pasta = {"nome": "Do futuro", "ordem": 0, "ifc_guids": [p.g[0]]}
    X.escrever_par_falso(p.destino, base_ifc, {"pastas": {"f1": pasta}}, revisao=1, manifesto={"format_version": "9.0.0"})
    lido = obim_zip.ler(p.obim)
    assert lido.somente_leitura and [x.nome for x in pp().carregar_pastas(lido.lateral)] == ["Do futuro"]
    q, antes = novo(), p.obim.read_bytes()
    with pytest.raises(ValueError):
        q.gravar()
    assert p.obim.read_bytes() == antes


def test_desconhecido_preservado(novo, base_ifc):  # noqa: F811
    p0 = novo()
    velha = {"nome": "Velha", "ordem": 0, "ifc_guids": [], "cor": "#f00"}
    X.escrever_par_falso(p0.destino, base_ifc, {"zz_futuro": {"x1": {"a": [1, 2]}}, "pastas": {"p1": velha}}, revisao=1)
    with zipfile.ZipFile(p0.obim, "a") as z:
        z.writestr("anexos/leia.txt", b"nao mexer")
    p = novo()
    p.tx(lambda lado, t: (pp().renomear_pasta(lado, "p1", "Nova"), pp().criar_pasta(lado, "Outra")))
    assert p.lat.obter("pastas", "p1") == {**velha, "nome": "Nova"}, "campo a mais da pasta perdido"
    p.gravar()
    e = p.entradas()
    assert e["zz_futuro/x1.json"] == b'{"a":[1,2]}' and e["anexos/leia.txt"] == b"nao mexer"
    assert [x.nome for x in p.disco()] == ["Nova", "Outra"]


@pytest.mark.parametrize("obj", [{"nome": "", "ordem": 0, "ifc_guids": []}, {"nome": "A", "ordem": 0},
                                 {"nome": "A", "ordem": "0", "ifc_guids": []}, {"nome": "A", "ordem": 0, "ifc_guids": ["x"]}])
def test_carregar_recusa_pasta_estragada(obj):
    from openbim_app.lateral import Lateral
    with pytest.raises(pp().PastaInvalida, match="p_ruim"):
        pp().carregar_pastas(Lateral({"pastas": {"p_ruim": obj}}))


def test_desempenho_200_por_50(novo, tmp_path):
    from openbim_app import obim_zip
    m, p = pp(), novo()
    lista = [m.Pasta(id=f"p{k:03d}", nome=f"Pasta {k}", ordem=k, ifc_guids=tuple(f"{k:03d}{j:019d}" for j in range(50)))
             for k in range(200)]
    t0 = time.perf_counter()
    p.tx(lambda lado, t: m.gravar_pastas(lado, lista))
    obim_zip.escrever(tmp_path / "d.obim", p.lat, {"format": "obim-lateral", "format_version": "0.2.0"})
    volta = m.carregar_pastas(obim_zip.ler(tmp_path / "d.obim").lateral)
    dt = time.perf_counter() - t0
    assert volta == lista
    assert dt < 1.0, f"200 pastas x 50 itens ida e volta em {dt:.3f} s (meta < 1 s)"
