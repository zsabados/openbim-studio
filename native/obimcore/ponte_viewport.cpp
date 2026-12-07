// SPDX-License-Identifier: AGPL-3.0-or-later
// Ponte nanobind da viewport. Só ADAPTA tipos: o motor, a cena e a seleção são C++ puro
// (nucleo/). Posse: o Python é o dono; os arrays do numpy são EMPRESTADOS (`Emprestado` os prende até o retorno) e o C++ nunca guarda o endereço.
// O bloqueio do interpretador é solto em torno das chamadas ao núcleo (que nunca toca em objeto Python); erros do núcleo: std::invalid_argument = ValueError.
#include <nanobind/nanobind.h>
#include <nanobind/eval.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>
#include "nucleo/motor.h"
#include "nucleo/tampa.h"
#include <cstring>
namespace nb = nanobind;
using namespace obim;

namespace {
// Confere dtype exato, 1 dimensão e memória contígua; devolve ponteiro e quantidade de elementos. Só TypeError/ValueError.
Vista vetor(nb::handle a, nb::handle ref, const char* nome) {
  if (!nb::hasattr(a, "dtype") || !nb::hasattr(a, "flags") || !nb::hasattr(a, "ctypes"))
    throw nb::type_error((std::string(nome) + ": esperado um array do numpy").c_str());
  if (!a.attr("dtype").equal(ref)) throw nb::type_error((std::string(nome) + ": dtype diferente do formato do carregador").c_str());
  if (nb::cast<int>(a.attr("ndim")) != 1) throw nb::value_error((std::string(nome) + ": esperado vetor de 1 dimensão").c_str());
  if (!nb::cast<bool>(a.attr("flags").attr("c_contiguous"))) throw nb::value_error((std::string(nome) + ": memória não contígua").c_str());
  return {reinterpret_cast<const unsigned char*>(nb::cast<uintptr_t>(a.attr("ctypes").attr("data"))), nb::cast<size_t>(a.attr("size"))};
}

template <class T> nb::object numpy_de(std::vector<T>&& v, size_t cols) {  // cols == 0: vetor de 1 dimensão; senão (n, cols); o numpy fica dono
  auto* dono = new std::vector<T>(std::move(v));
  nb::capsule limpa(dono, [](void* p) noexcept { delete static_cast<std::vector<T>*>(p); });
  size_t forma[2] = {cols ? dono->size() / cols : dono->size(), cols};
  return nb::cast(nb::ndarray<nb::numpy, T>(dono->data(), cols ? 2 : 1, forma, limpa));
}

struct Emprestado { nb::object va, ia, oo; LoteBruto b; };  // referências próprias: os arrays não morrem durante a chamada (nem sem o bloqueio)

Emprestado emprestar_lote(nb::handle lote) {  // LoteMalha (Python) -> LoteBruto (C++ puro); a validação de dtype/contiguidade é toda daqui
  for (const char* c : {"vertices", "indices"})
    if (!nb::hasattr(lote, c)) throw nb::type_error("lote sem vertices/indices (esperado LoteMalha)");
  struct Tipos { nb::object vert, ind, obj; };  // montados UMA vez (achado 10); vazam de propósito (nunca destruídos depois do Python)
  static const Tipos* t = [] {
    nb::object dt = nb::module_::import_("numpy").attr("dtype");
    return new Tipos{dt(nb::eval("[('pos','<f4',(3,)),('normal','<f4',(3,)),('cor','u1',(4,))]")), dt("<u4"),
                     dt(nb::eval("[('id_step','<i4'),('guid','S22'),('primeiro_indice','<u4'),('n_indices','<u4'),('primeiro_vertice','<u4'),('n_vertices','<u4'),('caixa_min','<f4',(3,)),('caixa_max','<f4',(3,))]"))};
  }();
  Emprestado e;
  e.va = lote.attr("vertices"); e.ia = lote.attr("indices");
  e.b.v = vetor(e.va, t->vert, "vertices");
  e.b.i = vetor(e.ia, t->ind, "indices");
  e.oo = nb::hasattr(lote, "objetos") ? nb::object(lote.attr("objetos")) : nb::object();
  if (e.oo.is_valid() && !e.oo.is_none()) e.b.o = vetor(e.oo, t->obj, "objetos");
  if (nb::hasattr(lote, "deslocamento")) {  // deslocamento do lote (achado 4); sem o atributo: zeros
    nb::object de = lote.attr("deslocamento");
    if (!de.is_none()) {
      std::vector<double> x;
      try { x = nb::cast<std::vector<double>>(nb::module_::import_("numpy").attr("asarray")(de, "float64").attr("ravel")().attr("tolist")()); }
      catch (const nb::python_error&) { throw nb::type_error("deslocamento: esperados 3 números"); }
      if (x.size() != 3) throw nb::value_error("deslocamento: esperados 3 números");
      std::copy(x.begin(), x.end(), e.b.desl);
    }
  }
  return e;
}

std::optional<double> numero(nb::handle o) { return o.is_none() ? std::nullopt : std::optional<double>(nb::cast<double>(o)); }

// Valida matriz float64 contígua (N, cols) com N <= max_n e todos os elementos finitos; mantém o array vivo via `dono`.
const double* matriz_f64(nb::handle obj, nb::object& dono, size_t cols, size_t max_n, size_t& n_out, const char* quem) {
  nb::object np = nb::module_::import_("numpy");
  try {
    dono = np.attr("ascontiguousarray")(obj, "float64");
  } catch (const nb::python_error&) {
    throw std::invalid_argument(std::string(quem) + ": esperado array numérico");
  }
  if (nb::cast<int>(dono.attr("ndim")) != 2)
    throw std::invalid_argument(std::string(quem) + ": forma deve ser (N, " + std::to_string(cols) + ")");
  auto sh = nb::cast<std::vector<size_t>>(dono.attr("shape"));
  if (sh[1] != cols)
    throw std::invalid_argument(std::string(quem) + ": forma deve ser (N, " + std::to_string(cols) + ")");
  if (sh[0] > max_n)
    throw std::invalid_argument(std::string(quem) + ": máximo de " + std::to_string(max_n) + " itens");
  n_out = sh[0];
  if (n_out == 0) return nullptr;
  const double* p = reinterpret_cast<const double*>(nb::cast<uintptr_t>(dono.attr("ctypes").attr("data")));
  for (size_t i = 0; i < n_out * cols; ++i)
    if (!std::isfinite(p[i])) throw std::invalid_argument(std::string(quem) + ": coordenada com NaN ou infinito");
  return p;
}
}  // namespace

void registrar_viewport(nb::module_& m) {
  m.def("agora", &agora_ms, "relógio do C++ (ms, steady_clock), o mesmo de Cena.relogio()");
  nb::class_<Viewport>(m, "Cena")
      .def(nb::init<bool>(), nb::arg("gl"))
      .def("viewport_ptr", &Viewport::viewport_ptr).def("iniciar", &Viewport::iniciar).def("viva", &Viewport::viva)
      .def("parar", [](Viewport& v) { nb::gil_scoped_release lib; v.parar(); })
      .def("adicionar_lote", [](Viewport& v, nb::object lote) { Emprestado e = emprestar_lote(lote); nb::gil_scoped_release lib; return v.adicionar_lote(e.b); }, nb::arg("lote"))
      .def("limpar", &Viewport::limpar).def("relogio", &Viewport::relogio)
      .def("objetos", [](Viewport& v, int64_t seq) {  // tabela de objetos do lote `seq`
        std::shared_ptr<Dados> d = v.lote(seq);
        std::vector<int32_t> id; std::vector<uint32_t> pi, ni, pv, nv; std::vector<float> cx; std::vector<std::string> guid;
        for (auto& o : d->objs) {
          id.push_back(o.id_step); pi.push_back(o.pi); ni.push_back(o.ni); pv.push_back(o.pv); nv.push_back(o.nv); guid.push_back(o.guid);
          cx.insert(cx.end(), o.cmin, o.cmin + 3); cx.insert(cx.end(), o.cmax, o.cmax + 3);
        }
        nb::dict r;
        r["guid"] = guid; r["id_step"] = numpy_de(std::move(id), 0); r["primeiro_indice"] = numpy_de(std::move(pi), 0);
        r["n_indices"] = numpy_de(std::move(ni), 0); r["primeiro_vertice"] = numpy_de(std::move(pv), 0);
        r["n_vertices"] = numpy_de(std::move(nv), 0); r["caixa"] = numpy_de(std::move(cx), 6);
        r["deslocamento"] = numpy_de(std::vector<double>(d->desl, d->desl + 3), 0);  // do lote
        return r;
      }, nb::arg("sequencia"))
      .def("dados_lote", [](Viewport& v, int64_t seq) {  // só para teste: cópias SOMENTE LEITURA (frombuffer de bytes) dos vértices e índices do lote
        std::shared_ptr<Dados> d = v.lote(seq);  // ValueError se desconhecido ou limpo
        nb::object np = nb::module_::import_("numpy");
        nb::bytes vb(reinterpret_cast<const char*>(d->v.data()), d->v.size());
        nb::bytes ib(reinterpret_cast<const char*>(d->i.data()), d->i.size() * sizeof(uint32_t));
        nb::list campos;  // mesmo formato do DTYPE_VERTICE, sem um terceiro nb::eval (tests/test_formato_malha.py confere os textos)
        campos.append(nb::make_tuple("pos", "<f4", nb::make_tuple(3))); campos.append(nb::make_tuple("normal", "<f4", nb::make_tuple(3)));
        campos.append(nb::make_tuple("cor", "u1", nb::make_tuple(4)));
        nb::object dv = np.attr("dtype")(campos);
        return nb::make_tuple(np.attr("frombuffer")(vb, dv), np.attr("frombuffer")(ib, "<u4"));
      }, nb::arg("sequencia"))
      .def("capturar", [](Viewport& v) {
        std::tuple<int, int, std::string> r; { nb::gil_scoped_release lib; r = v.capturar(); }
        return nb::make_tuple(std::get<0>(r), std::get<1>(r), nb::bytes(std::get<2>(r).data(), std::get<2>(r).size()));
      })
      .def("camera", [](Viewport& v) {
        Camera c = v.camera(); nb::dict d;
        d["alvo"] = nb::make_tuple(c.alvo[0], c.alvo[1], c.alvo[2]); d["distancia"] = c.distancia; d["azimute"] = c.azimute; d["elevacao"] = c.elevacao;
        return d;
      })
      .def("definir_camera", [](Viewport& v, nb::object alvo, nb::object distancia, nb::object azimute, nb::object elevacao) {
        std::optional<std::array<double, 3>> a;
        if (!alvo.is_none()) { auto t = nb::cast<std::vector<double>>(alvo); if (t.size() != 3) throw nb::value_error("alvo = 3 números"); a = {t[0], t[1], t[2]}; }
        const auto d = numero(distancia), az = numero(azimute), el = numero(elevacao);
        v.definir_camera(a, d, az, el);
      }, nb::arg("alvo") = nb::none(), nb::arg("distancia") = nb::none(), nb::arg("azimute") = nb::none(), nb::arg("elevacao") = nb::none())
      .def("orbitar", &Viewport::orbitar, nb::arg("dx"), nb::arg("dy")).def("mover", &Viewport::mover, nb::arg("dx"), nb::arg("dy"))
      .def("aproximar", &Viewport::aproximar, nb::arg("fator")).def("enquadrar", &Viewport::enquadrar)
      .def("animar_orbita", &Viewport::animar_orbita, nb::arg("graus_por_s")).def("parar_animacao", &Viewport::parar_animacao)
      .def("atualizar", [](Viewport& v, nb::object lote_novo, nb::object guids) {
        std::set<std::string> rem;  // tudo é validado ANTES de mudar a cena
        if (!nb::isinstance<nb::list>(guids) && !nb::isinstance<nb::tuple>(guids)) throw nb::type_error("guids_remover: esperada uma lista de textos");
        for (nb::handle g : guids) { if (!nb::isinstance<nb::str>(g)) throw nb::type_error("guids_remover: esperados textos"); rem.insert(nb::cast<std::string>(g)); }
        std::optional<Emprestado> e; if (!lote_novo.is_none()) e = emprestar_lote(lote_novo);
        int64_t seq; { nb::gil_scoped_release lib; seq = v.atualizar(e ? &e->b : nullptr, std::move(rem)); }
        return seq;
      }, nb::arg("lote_novo").none(), nb::arg("guids_remover"))
      .def("selecionar", [](Viewport& v, double x, double y) -> nb::object {
        std::optional<std::string> r; { nb::gil_scoped_release lib; r = v.selecionar(x, y); }
        return r ? nb::object(nb::str(r->c_str())) : nb::none();
      }, nb::arg("x"), nb::arg("y"))
      .def("raio", [](Viewport& v, double x, double y) {
        nb::gil_scoped_release lib; return v.raio(x, y);
      }, nb::arg("x"), nb::arg("y"))
      .def("ponto_em", [](Viewport& v, double x, double y) -> nb::object {
        std::optional<std::array<double, 3>> r; { nb::gil_scoped_release lib; r = v.ponto_em(x, y); }
        return r ? nb::object(nb::make_tuple((*r)[0], (*r)[1], (*r)[2])) : nb::none();
      }, nb::arg("x"), nb::arg("y"))
      .def("acertos", [](Viewport& v, nb::object pixels) {
        nb::object dono; size_t n = 0;
        const double* p = matriz_f64(pixels, dono, 2, 64, n, "acertos");
        std::vector<std::optional<ResultadoAcerto>> res;
        { nb::gil_scoped_release lib; res = v.acertos(p, n); }
        nb::list out;
        for (const auto& r : res) {
          if (!r) out.append(nb::none());
          else out.append(nb::make_tuple(nb::str(r->guid.c_str()), nb::make_tuple(r->ponto[0], r->ponto[1], r->ponto[2])));
        }
        return out;
      }, nb::arg("pixels"))
      .def("visiveis", [](Viewport& v, nb::object pontos) {
        nb::object dono; size_t n = 0;
        const double* p = matriz_f64(pontos, dono, 3, 256, n, "visiveis");
        nb::gil_scoped_release lib;
        return v.visiveis(p, n);
      }, nb::arg("pontos"))
      .def("geometria", [](Viewport& v, const std::string& guid, int64_t max_triangulos) -> nb::object {
        std::optional<MalhaObjeto> m;
        { nb::gil_scoped_release lib; m = v.geometria(guid, max_triangulos); }
        if (!m) return nb::none();
        return nb::make_tuple(numpy_de(std::move(m->pontos), 3), numpy_de(std::move(m->triangulos), 3));
      }, nb::arg("guid"), nb::arg("max_triangulos"))
      .def("projetar", [](Viewport& v, nb::object pontos) {
        nb::object dono; size_t n = 0;
        const double* p = matriz_f64(pontos, dono, 3, 4096, n, "projetar");
        std::vector<double> res;
        { nb::gil_scoped_release lib; res = v.projetar(p, n); }
        return numpy_de(std::move(res), 2);
      }, nb::arg("pontos"))
      .def("definir_selecao", [](Viewport& v, nb::object guids) {  // troca o conjunto destacado; [] limpa; GUID fora da cena = ValueError e nada muda
        if (!nb::isinstance<nb::list>(guids) && !nb::isinstance<nb::tuple>(guids)) throw nb::type_error("guids: esperada uma lista de textos");
        std::vector<std::string> g;
        for (nb::handle h : guids) { if (!nb::isinstance<nb::str>(h)) throw nb::type_error("guids: esperados textos"); g.push_back(nb::cast<std::string>(h)); }
        nb::gil_scoped_release lib; v.definir_selecao(g);
      }, nb::arg("guids"))
      .def("definir_ocultos", [](Viewport& v, nb::object guids) {  // troca o conjunto oculto; [] mostra tudo; GUID fora da cena = ValueError e nada muda
        if (!nb::isinstance<nb::list>(guids) && !nb::isinstance<nb::tuple>(guids)) throw nb::type_error("guids: esperada uma lista de textos");
        std::vector<std::string> g;
        for (nb::handle h : guids) { if (!nb::isinstance<nb::str>(h)) throw nb::type_error("guids: esperados textos"); g.push_back(nb::cast<std::string>(h)); }
        nb::gil_scoped_release lib; v.definir_ocultos(g);
      }, nb::arg("guids"))
      .def("definir_transparencias", [](Viewport& v, nb::object itens) {
        if (!nb::isinstance<nb::dict>(itens)) throw nb::value_error("itens: esperado um dict");
        std::map<std::string, double> mapa;
        for (auto [k, val] : nb::cast<nb::dict>(itens)) {
          if (!nb::isinstance<nb::str>(k)) throw nb::value_error("guid: esperado texto");
          if (nb::isinstance<nb::bool_>(val) || (!nb::isinstance<nb::float_>(val) && !nb::isinstance<nb::int_>(val)))
            throw nb::value_error("alfa: esperado número em (0, 1]");
          mapa[nb::cast<std::string>(k)] = nb::cast<double>(val);
        }
        nb::gil_scoped_release lib; v.definir_transparencias(mapa);
      }, nb::arg("itens"))
      .def("definir_estilo_destaque", [](Viewport& v, std::vector<double> cor_destaque, std::vector<double> cor_contorno, int espessura_px) {
        nb::gil_scoped_release lib; v.definir_estilo(cor_destaque, cor_contorno, espessura_px);
      }, nb::arg("cor_destaque"), nb::arg("cor_contorno"), nb::arg("espessura_px"))
      .def("definir_corte", [](Viewport& v, nb::object planos) {  // troca até 6 planos (nx, ny, nz, d); [] desliga; valida tudo antes
        if (nb::isinstance<nb::str>(planos) || nb::isinstance<nb::bytes>(planos))
          throw std::invalid_argument("planos: esperada uma sequência de planos");
        std::vector<std::array<double, 4>> ps;
        try {
          for (nb::handle item : planos) {
            if (nb::isinstance<nb::str>(item) || nb::isinstance<nb::bytes>(item))
              throw std::invalid_argument("plano: esperados 4 números");
            std::array<double, 4> p{};
            size_t k = 0;
            for (nb::handle x : item) {
              if (k >= 4 || nb::isinstance<nb::bool_>(x)) throw std::invalid_argument("plano: esperados 4 números");
              p[k++] = nb::cast<double>(x);
            }
            if (k != 4) throw std::invalid_argument("plano: esperados 4 números");
            ps.push_back(p);
          }
        } catch (const std::invalid_argument&) {
          throw;
        } catch (const std::exception&) {
          throw std::invalid_argument("planos: formato inválido (esperados até 6 planos de 4 números)");
        }
        nb::gil_scoped_release lib;
        v.definir_corte(ps);
      }, nb::arg("planos"))
      .def("corte", &Viewport::corte)
      .def("definir_tampa_corte", [](Viewport& v, nb::object ativa) {
        if (!nb::isinstance<nb::bool_>(ativa)) throw nb::type_error("ativa: esperado bool");
        const bool a = nb::cast<bool>(ativa);
        nb::gil_scoped_release lib;
        v.definir_tampa_corte(a);
      }, nb::arg("ativa"))
      .def("tampa_corte", &Viewport::tampa_corte)
      .def("definir_linhas", [](Viewport& v, nb::object segmentos, nb::object cores) {
        nb::object np = nb::module_::import_("numpy");
        nb::object sa, ca;
        try {
          sa = np.attr("ascontiguousarray")(segmentos, "float32");
          ca = np.attr("ascontiguousarray")(cores, "float32");
        } catch (const nb::python_error&) {
          throw std::invalid_argument("definir_linhas: segmentos (N, 2, 3) e cores (N, 3) inválidos");
        }
        if (nb::cast<int>(sa.attr("ndim")) != 3) throw std::invalid_argument("definir_linhas: segmentos deve ter forma (N, 2, 3)");
        auto ss = nb::cast<std::vector<size_t>>(sa.attr("shape"));
        if (ss[1] != 2 || ss[2] != 3) throw std::invalid_argument("definir_linhas: segmentos deve ter forma (N, 2, 3)");
        if (nb::cast<int>(ca.attr("ndim")) != 2) throw std::invalid_argument("definir_linhas: cores deve ter forma (N, 3)");
        auto cs = nb::cast<std::vector<size_t>>(ca.attr("shape"));
        if (cs[1] != 3) throw std::invalid_argument("definir_linhas: cores deve ter forma (N, 3)");
        if (ss[0] != cs[0]) throw std::invalid_argument("definir_linhas: N divergente entre segmentos e cores");
        const size_t n = ss[0];
        const float* sp = n ? reinterpret_cast<const float*>(nb::cast<uintptr_t>(sa.attr("ctypes").attr("data"))) : nullptr;
        const float* cp = n ? reinterpret_cast<const float*>(nb::cast<uintptr_t>(ca.attr("ctypes").attr("data"))) : nullptr;
        nb::gil_scoped_release lib;
        v.definir_linhas(sp, cp, n);
      }, nb::arg("segmentos"), nb::arg("cores"))
      .def("definir_escala_teste", &Viewport::definir_escala_teste, nb::arg("r"))
      .def("estatisticas", [](Viewport& v) {
        const Estatisticas s = v.estatisticas(); nb::dict r;
        r["bytes_copia"] = s.bytes_copia; r["lotes"] = s.lotes; r["triangulos"] = s.triangulos; r["vertices"] = s.vertices; r["fatias_enviadas"] = s.fatias_enviadas;
        r["triangulos_na_placa"] = s.triangulos_na_placa; r["contextos"] = s.contextos;
        r["quadros_destaque"] = s.quadros_destaque; r["quadros_com_corte"] = s.quadros_com_corte; r["superficies_soltas"] = s.superficies_soltas; r["solturas_atrasadas"] = s.solturas_atrasadas; r["paradas_atrasadas"] = s.paradas_atrasadas; r["nao_partidos"] = s.nao_partidos; r["pecas_maiores_que_c"] = s.pecas_maiores_que_c; r["geracao"] = s.geracao;
        r["triangulos_tampa"] = s.triangulos_tampa; r["cascas_tampa_descartadas"] = s.cascas_tampa_descartadas; r["ultimo_tempo_tampa_ms"] = s.ultimo_tempo_tampa_ms; r["tampa_versao"] = s.tampa_versao; r["versao_corte"] = s.versao_corte;
        return r;
      })
      .def("travar_desenho_teste", &Viewport::travar_desenho_teste, nb::arg("ms"))
      .def("perder_contexto", &Viewport::perder_contexto).def("info", &Viewport::info)
      .def("desenho_por_software", &Viewport::desenho_por_software).def("aviso", &Viewport::aviso);

  m.def("secao_malha", [](nb::handle vertices, nb::handle indices, nb::handle planos) {
    struct TiposTampa { nb::object np, vert, ind; };
    static const TiposTampa* t = [] {
      nb::object np = nb::module_::import_("numpy");
      nb::object dt = np.attr("dtype");
      return new TiposTampa{np, dt(nb::eval("[('pos','<f4',(3,)),('normal','<f4',(3,)),('cor','u1',(4,))]")), dt("<u4")};
    }();
    Vista vv = vetor(vertices, t->vert, "vertices");
    Vista vi = vetor(indices, t->ind, "indices");
    nb::object dono_pl;
    size_t n_pl = 0;
    const double* ppl = matriz_f64(planos, dono_pl, 4, 6, n_pl, "planos");
    std::vector<std::array<double, 4>> ps(n_pl);
    for (size_t i = 0; i < n_pl; ++i)
      ps[i] = {ppl[i * 4], ppl[i * 4 + 1], ppl[i * 4 + 2], ppl[i * 4 + 3]};
    ResultadoTampa res;
    {
      nb::gil_scoped_release lib;
      res = secao_malha(reinterpret_cast<const VerticeTampa*>(vv.p), vv.n,
                        reinterpret_cast<const uint32_t*>(vi.p), vi.n, ps);
    }
    nb::object vt = t->np.attr("empty")(res.vertices.size(), nb::arg("dtype") = t->vert);
    if (!res.vertices.empty()) {
      void* dst = reinterpret_cast<void*>(nb::cast<uintptr_t>(vt.attr("ctypes").attr("data")));
      std::memcpy(dst, res.vertices.data(), res.vertices.size() * sizeof(VerticeTampa));
    }
    return nb::make_tuple(vt, numpy_de<uint32_t>(std::move(res.indices), 0), res.cascas_descartadas);
  }, nb::arg("vertices"), nb::arg("indices"), nb::arg("planos"));
}
