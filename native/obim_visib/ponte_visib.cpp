// SPDX-License-Identifier: AGPL-3.0-or-later
// Ponte Python/C++ minima (esqueleto N1) do modulo `_obimvisib`.
#ifdef __FAST_MATH__
#error "obimvisib proibe -ffast-math (__FAST_MATH__)"
#endif
#if defined(_MSC_VER) && defined(_M_FP_FAST)
#error "obimvisib proibe /fp:fast (_M_FP_FAST)"
#endif
#if defined(_MSC_VER) && !defined(_M_FP_PRECISE)
#error "obimvisib exige /fp:precise (_M_FP_PRECISE)"
#endif

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/optional.h>

#include "faixas.h"
#include "pares.h"
#include "preludio.h"
#include "preparo.h"
#include "raster.h"
#include "recorte.h"

#include <cstddef>
#include <cstdint>
#include <vector>

#ifndef OBIM_VISIB_FLAGS_FP
#  define OBIM_VISIB_FLAGS_FP ""
#endif

namespace nb = nanobind;

namespace {

const char* versao() { return "1"; }

const char* flags_fp() { return OBIM_VISIB_FLAGS_FP; }

double somar(double a, double b) { return a + b; }

using Arr1R = nb::ndarray<nb::ro, nb::ndim<1>, nb::device::cpu>;
using Arr1D = nb::ndarray<const double, nb::ndim<1>, nb::device::cpu>;
using Arr2D = nb::ndarray<const double, nb::ndim<2>, nb::device::cpu>;
using Arr1I = nb::ndarray<const int64_t, nb::ndim<1>, nb::device::cpu>;
using Arr2I = nb::ndarray<const int64_t, nb::ndim<2>, nb::device::cpu>;

template <typename T>
obim::visib::View1D<T> v1(const nb::ndarray<const T, nb::ndim<1>, nb::device::cpu>& arr) {
    return {arr.data(), static_cast<int64_t>(arr.shape(0)), arr.stride(0)};
}

template <typename T>
obim::visib::View2D<T> v2(const nb::ndarray<const T, nb::ndim<2>, nb::device::cpu>& arr) {
    return {
        arr.data(),
        static_cast<int64_t>(arr.shape(0)),
        static_cast<int64_t>(arr.shape(1)),
        arr.stride(0),
        arr.stride(1),
    };
}

template <typename T>
nb::object vetor_numpy(std::vector<T>&& v) {
    auto* dono = new std::vector<T>(std::move(v));
    nb::capsule limpa(dono, [](void* p) noexcept { delete static_cast<std::vector<T>*>(p); });
    size_t forma[1] = {dono->size()};
    return nb::cast(nb::ndarray<nb::numpy, T, nb::ndim<1>>(dono->data(), 1, forma, limpa));
}

template <typename T>
nb::object matriz_numpy_2d(std::vector<T>&& v, size_t nrows, size_t ncols) {
    auto* dono = new std::vector<T>(std::move(v));
    nb::capsule limpa(dono, [](void* p) noexcept { delete static_cast<std::vector<T>*>(p); });
    size_t forma[2] = {nrows, ncols};
    return nb::cast(nb::ndarray<nb::numpy, T, nb::ndim<2>>(dono->data(), 2, forma, limpa));
}

template <typename T>
nb::object matriz_numpy_n3(std::vector<T>&& v, size_t nrows) {
    return matriz_numpy_2d(std::move(v), nrows, 3);
}

obim::visib::MalhaClipViews empacotar_malha(
    const Arr2D& a, const Arr2D& b, const Arr2D& d, const Arr1I& ea, const Arr1I& eb, const Arr2I& tv,
    const Arr2D& A, const Arr1D& gx, const Arr1D& gy, const Arr2D& nx_, const Arr2D& ny_, const Arr2D& cc_,
    const Arr1D& tx0, const Arr1D& tx1, const Arr1D& ty0, const Arr1D& ty1, const Arr1D& tzmax,
    const Arr1D& ex0, const Arr1D& ex1, const Arr1D& ey0, const Arr1D& ey1, const Arr1D& ezmin
) {
    return {v2(a), v2(b), v2(d), v1(ea), v1(eb), v2(tv), v2(A), v1(gx), v1(gy), v2(nx_), v2(ny_), v2(cc_),
            v1(tx0), v1(tx1), v1(ty0), v1(ty1), v1(tzmax), v1(ex0), v1(ex1), v1(ey0), v1(ey1), v1(ezmin)};
}

template <typename EInt>
nb::tuple empacotar_intervalos(obim::visib::Intervalos<EInt>&& res) {
    return nb::make_tuple(
        vetor_numpy(std::move(res.he)),
        vetor_numpy(std::move(res.hlo)),
        vetor_numpy(std::move(res.hhi))
    );
}

nb::tuple py_unir_intervalos(Arr1R he_arr, Arr1D hlo_arr, Arr1D hhi_arr) {
    const auto dt = he_arr.dtype();
    const obim::visib::View1D<double> vlo = v1(hlo_arr);
    const obim::visib::View1D<double> vhi = v1(hhi_arr);
    const int64_t n = static_cast<int64_t>(he_arr.shape(0));
    const int64_t s0 = he_arr.stride(0);

    if (dt == nb::dtype<int64_t>()) {
        obim::visib::Intervalos<int64_t> res;
        {
            nb::gil_scoped_release solto;
            obim::visib::View1D<int64_t> vhe{static_cast<const int64_t*>(he_arr.data()), n, s0};
            res = obim::visib::unir_intervalos(vhe, vlo, vhi);
        }
        return empacotar_intervalos(std::move(res));
    }
    if (dt == nb::dtype<int32_t>()) {
        obim::visib::Intervalos<int32_t> res;
        {
            nb::gil_scoped_release solto;
            obim::visib::View1D<int32_t> vhe{static_cast<const int32_t*>(he_arr.data()), n, s0};
            res = obim::visib::unir_intervalos(vhe, vlo, vhi);
        }
        return empacotar_intervalos(std::move(res));
    }
    throw nb::type_error("He deve ter dtype int32 ou int64");
}

nb::tuple py_filtrar_e_recortar(
    Arr1I pe, Arr1I pt,
    Arr2D a, Arr2D b, Arr2D d,
    Arr1I ea, Arr1I eb, Arr2I tv,
    Arr2D A, Arr1D gx, Arr1D gy,
    Arr2D nx_, Arr2D ny_, Arr2D cc_,
    Arr1D tx0, Arr1D tx1, Arr1D ty0, Arr1D ty1, Arr1D tzmax,
    Arr1D ex0, Arr1D ex1, Arr1D ey0, Arr1D ey1, Arr1D ezmin,
    int64_t nt_all, double tol_z, double d_eps
) {
    obim::visib::Intervalos<int64_t> res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::filtrar_e_recortar(
            v1(pe), v1(pt),
            v2(a), v2(b), v2(d),
            v1(ea), v1(eb), v2(tv),
            v2(A), v1(gx), v1(gy),
            v2(nx_), v2(ny_), v2(cc_),
            v1(tx0), v1(tx1), v1(ty0), v1(ty1), v1(tzmax),
            v1(ex0), v1(ex1), v1(ey0), v1(ey1), v1(ezmin),
            nt_all, tol_z, d_eps
        );
    }
    return empacotar_intervalos(std::move(res));
}

nb::tuple py_subseg_cels(
    Arr2D a, Arr2D d, Arr1I nsub,
    double mn_x, double mn_y, double cg, int64_t Wc, int64_t Hc
) {
    obim::visib::SubsegCelsOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::subseg_cels(v2(a), v2(d), v1(nsub), mn_x, mn_y, cg, Wc, Hc);
    }
    const size_t nrows = static_cast<size_t>(res.total);
    return nb::make_tuple(
        vetor_numpy(std::move(res.s_l)), vetor_numpy(std::move(res.t0_s)), vetor_numpy(std::move(res.t1_s)),
        matriz_numpy_n3(std::move(res.sa_flat), nrows), matriz_numpy_n3(std::move(res.sb_flat), nrows),
        vetor_numpy(std::move(res.sx0)), vetor_numpy(std::move(res.sx1)),
        vetor_numpy(std::move(res.sy0)), vetor_numpy(std::move(res.sy1))
    );
}

nb::tuple py_expandir_celulas(Arr1I ix0, Arr1I ix1, Arr1I iy0, Arr1I iy1, int64_t nx) {
    obim::visib::ExpandirCelsOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::expandir_celulas(v1(ix0), v1(ix1), v1(iy0), v1(iy1), nx);
    }
    return nb::make_tuple(vetor_numpy(std::move(res.obj)), vetor_numpy(std::move(res.cel)));
}

nb::tuple py_filtrar_arestas_mapa_z(
    Arr2D a, Arr2D d, Arr2D z_full,
    double mn_x, double mn_y, double g, double tol_z
) {
    const auto va = v2(a), vd = v2(d), vz = v2(z_full);
    obim::visib::FiltrarArestasZOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::filtrar_arestas_mapa_z(va, vd, vz, mn_x, mn_y, g, tol_z);
    }
    return nb::make_tuple(
        vetor_numpy(std::move(res.ek_idx)),
        vetor_numpy(std::move(res.hid.he)),
        vetor_numpy(std::move(res.hid.hlo)),
        vetor_numpy(std::move(res.hid.hhi))
    );
}

nb::tuple py_processar_celulas_e_recortar(
    Arr1I t_s, Arr1I iy_s, Arr1I ix0_s, Arr1I ix1_s, Arr1I ek_idx, Arr1D zf_flat, bool filtrar_zf,
    double mn_x, double mn_y, double cg, int64_t Wc, int64_t Hc,
    Arr2D a, Arr2D b, Arr2D d, Arr1I ea, Arr1I eb, Arr2I tv, Arr2D A, Arr1D gx, Arr1D gy,
    Arr2D nx_, Arr2D ny_, Arr2D cc_, Arr1D tx0, Arr1D tx1, Arr1D ty0, Arr1D ty1, Arr1D tzmax,
    Arr1D ex0, Arr1D ex1, Arr1D ey0, Arr1D ey1, Arr1D ezmin,
    double tol_z, double d_eps, bool usar_subgrade, int64_t lim_t_bloco, int64_t lim_e_bloco, int64_t lim_denso_pares
) {
    const auto vt = v1(t_s), viy = v1(iy_s), vix0 = v1(ix0_s), vix1 = v1(ix1_s), vek = v1(ek_idx);
    const auto vzf = v1(zf_flat);
    const auto mv = empacotar_malha(a, b, d, ea, eb, tv, A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, ex0, ex1, ey0, ey1, ezmin);
    obim::visib::Intervalos<int64_t> res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::processar_celulas_e_recortar(
            vt, viy, vix0, vix1, vek, vzf, filtrar_zf, mn_x, mn_y, cg, Wc, Hc, mv,
            tol_z, d_eps, usar_subgrade, lim_t_bloco, lim_e_bloco, lim_denso_pares);
    }
    return empacotar_intervalos(std::move(res));
}

nb::tuple py_subgrade_celulas_densas(
    Arr1I eobj_d, Arr1I ecel_d, Arr1I cont, Arr1I ini_cel, Arr1I tri_por_cel,
    int64_t bx0, int64_t by0, int64_t Wl, double mn_x, double mn_y, double cg,
    Arr2D a, Arr2D b, Arr2D d, Arr1I ea, Arr1I eb, Arr2I tv, Arr2D A, Arr1D gx, Arr1D gy,
    Arr2D nx_, Arr2D ny_, Arr2D cc_, Arr1D tx0, Arr1D tx1, Arr1D ty0, Arr1D ty1, Arr1D tzmax,
    Arr1D ex0, Arr1D ex1, Arr1D ey0, Arr1D ey1, Arr1D ezmin, double tol_z, double d_eps
) {
    const auto veobj = v1(eobj_d), vecel = v1(ecel_d), vcont = v1(cont), vini = v1(ini_cel), vtri = v1(tri_por_cel);
    const auto mv = empacotar_malha(a, b, d, ea, eb, tv, A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, ex0, ex1, ey0, ey1, ezmin);
    obim::visib::Intervalos<int64_t> res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::subgrade_celulas_densas(
            veobj, vecel, vcont, vini, vtri, bx0, by0, Wl, mn_x, mn_y, cg, mv, tol_z, d_eps);
    }
    return empacotar_intervalos(std::move(res));
}

nb::object py_dedup_triangulos(Arr2I Tw) {
    const auto vtw = v2(Tw);
    std::vector<int64_t> res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::dedup_triangulos(vtw);
    }
    return vetor_numpy(std::move(res));
}

nb::tuple py_agrupar_arestas(Arr2I Tw_ok, int64_t nP) {
    const auto vtw = v2(Tw_ok);
    obim::visib::AgruparArestasOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::agrupar_arestas(vtw, nP);
    }
    return nb::make_tuple(
        vetor_numpy(std::move(res.ea)),
        vetor_numpy(std::move(res.eb)),
        vetor_numpy(std::move(res.f1)),
        vetor_numpy(std::move(res.f2)),
        res.n_m1
    );
}

nb::tuple py_preparar_triangulos(Arr2D P, Arr2I Tw) {
    const auto vp = v2(P);
    const auto vtw = v2(Tw);
    obim::visib::PrepararTriangulosOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::preparar_triangulos(vp, vtw);
    }
    const size_t nrows = static_cast<size_t>(res.k);
    return nb::make_tuple(
        matriz_numpy_n3(std::move(res.A), nrows),
        vetor_numpy(std::move(res.gx)),
        vetor_numpy(std::move(res.gy)),
        matriz_numpy_n3(std::move(res.nx_), nrows),
        matriz_numpy_n3(std::move(res.ny_), nrows),
        matriz_numpy_n3(std::move(res.cc_), nrows),
        vetor_numpy(std::move(res.xmin)),
        vetor_numpy(std::move(res.xmax)),
        vetor_numpy(std::move(res.ymin)),
        vetor_numpy(std::move(res.ymax)),
        vetor_numpy(std::move(res.zmax)),
        matriz_numpy_n3(std::move(res.tv), nrows),
        vetor_numpy(std::move(res.area_meia))
    );
}

nb::object py_mapa_z_conservador(
    Arr2D A, Arr1D gx, Arr1D gy,
    Arr2D nx_, Arr2D ny_, Arr2D cc_,
    Arr1D tx0, Arr1D tx1, Arr1D ty0, Arr1D ty1,
    double mn_x, double mn_y, double mx_x, double mx_y, double res_c
) {
    const auto va = v2(A), vnx = v2(nx_), vny = v2(ny_), vcc = v2(cc_);
    const auto vgx = v1(gx), vgy = v1(gy);
    const auto vtx0 = v1(tx0), vtx1 = v1(tx1), vty0 = v1(ty0), vty1 = v1(ty1);
    obim::visib::MapaZOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::mapa_z_conservador(
            va, vgx, vgy, vnx, vny, vcc, vtx0, vtx1, vty0, vty1, mn_x, mn_y, mx_x, mx_y, res_c);
    }
    return matriz_numpy_2d(std::move(res.zf), static_cast<size_t>(res.Hc), static_cast<size_t>(res.Wc));
}

nb::tuple py_varrer_cels_triangulos(
    Arr1I cand,
    Arr2D nx_, Arr2D ny_, Arr2D cc_,
    Arr1D tx0, Arr1D tx1, Arr1D ty0, Arr1D ty1,
    double mn_x, double mn_y, double cg, int64_t Wc, int64_t Hc
) {
    const auto vcand = v1(cand);
    const auto vnx = v2(nx_), vny = v2(ny_), vcc = v2(cc_);
    const auto vtx0 = v1(tx0), vtx1 = v1(tx1), vty0 = v1(ty0), vty1 = v1(ty1);
    obim::visib::VarrerCelsOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::varrer_cels_triangulos(
            vcand, vnx, vny, vcc, vtx0, vtx1, vty0, vty1, mn_x, mn_y, cg, Wc, Hc);
    }
    return nb::make_tuple(
        vetor_numpy(std::move(res.cov)),
        vetor_numpy(std::move(res.loc_a)),
        vetor_numpy(std::move(res.iy_a)),
        vetor_numpy(std::move(res.ix0_a)),
        vetor_numpy(std::move(res.ix1_a))
    );
}

nb::object py_cull_tris(
    Arr1I kept, Arr2D ea_, Arr2D eb_,
    Arr1D kx0, Arr1D kx1, Arr1D ky0, Arr1D ky1,
    double mn_x, double mn_y, double dx_dom, double dy_dom, int64_t n
) {
    const auto vkept = v1(kept);
    const auto vea = v2(ea_), veb = v2(eb_);
    const auto vkx0 = v1(kx0), vkx1 = v1(kx1), vky0 = v1(ky0), vky1 = v1(ky1);
    std::vector<int64_t> res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::cull_tris(vkept, vea, veb, vkx0, vkx1, vky0, vky1, mn_x, mn_y, dx_dom, dy_dom, n);
    }
    return vetor_numpy(std::move(res));
}

nb::tuple py_recortar_semi_espaco(
    Arr2D V, Arr2I T, Arr1D s, std::optional<double> plane_w, double eps
) {
    const auto vv = v2(V);
    const auto vt = v2(T);
    const auto vs = v1(s);
    obim::visib::RecortarSemiOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::recortar_semi_espaco(vv, vt, vs, plane_w, eps);
    }
    return nb::make_tuple(
        matriz_numpy_n3(std::move(res.V_out), static_cast<size_t>(res.nV)),
        matriz_numpy_n3(std::move(res.T_out), static_cast<size_t>(res.nT))
    );
}

nb::tuple py_passagem_faixas_orientadas(
    Arr2D P, Arr2I tv, Arr1I rem_t, Arr1I ek_idx,
    Arr2D a, Arr2D b, Arr2D d, Arr1I ea, Arr1I eb,
    Arr2D A, Arr1D gx, Arr1D gy, Arr2D nx_, Arr2D ny_, Arr2D cc_,
    Arr1D tx0, Arr1D tx1, Arr1D ty0, Arr1D ty1, Arr1D tzmax,
    Arr1D ex0, Arr1D ex1, Arr1D ey0, Arr1D ey1, Arr1D ezmin,
    double g, double tol_z, double d_eps
) {
    const auto vp = v2(P);
    const auto vrem = v1(rem_t);
    const auto vek = v1(ek_idx);
    const auto mv = empacotar_malha(a, b, d, ea, eb, tv, A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, ex0, ex1, ey0, ey1, ezmin);
    obim::visib::FaixasOut res;
    {
        nb::gil_scoped_release solto;
        res = obim::visib::passagem_faixas_orientadas(vp, vrem, vek, mv, g, tol_z, d_eps);
    }
    return nb::make_tuple(
        vetor_numpy(std::move(res.rem_t)),
        vetor_numpy(std::move(res.hid.he)),
        vetor_numpy(std::move(res.hid.hlo)),
        vetor_numpy(std::move(res.hid.hhi))
    );
}

}  // namespace

NB_MODULE(_obimvisib, m) {
    m.def("versao", &versao);
    m.def("flags_fp", &flags_fp);
    m.def("somar", &somar);
    m.def("unir_intervalos", &py_unir_intervalos,
          nb::arg("He").noconvert(), nb::arg("Hlo").noconvert(), nb::arg("Hhi").noconvert());
    m.def("filtrar_e_recortar", &py_filtrar_e_recortar,
          nb::arg("pe").noconvert(), nb::arg("pt").noconvert(),
          nb::arg("a").noconvert(), nb::arg("b").noconvert(), nb::arg("d").noconvert(),
          nb::arg("ea").noconvert(), nb::arg("eb").noconvert(), nb::arg("tv").noconvert(),
          nb::arg("A").noconvert(), nb::arg("gx").noconvert(), nb::arg("gy").noconvert(),
          nb::arg("nx_").noconvert(), nb::arg("ny_").noconvert(), nb::arg("cc_").noconvert(),
          nb::arg("tx0").noconvert(), nb::arg("tx1").noconvert(), nb::arg("ty0").noconvert(),
          nb::arg("ty1").noconvert(), nb::arg("tzmax").noconvert(),
          nb::arg("ex0").noconvert(), nb::arg("ex1").noconvert(), nb::arg("ey0").noconvert(),
          nb::arg("ey1").noconvert(), nb::arg("ezmin").noconvert(),
          nb::arg("nt_all"), nb::arg("tol_z"), nb::arg("d_eps"));
    m.def("subseg_cels", &py_subseg_cels,
          nb::arg("a").noconvert(), nb::arg("d").noconvert(), nb::arg("nsub").noconvert(),
          nb::arg("mn_x"), nb::arg("mn_y"), nb::arg("cg"), nb::arg("Wc"), nb::arg("Hc"));
    m.def("expandir_celulas", &py_expandir_celulas,
          nb::arg("ix0").noconvert(), nb::arg("ix1").noconvert(),
          nb::arg("iy0").noconvert(), nb::arg("iy1").noconvert(), nb::arg("nx"));
    m.def("filtrar_arestas_mapa_z", &py_filtrar_arestas_mapa_z,
          nb::arg("a").noconvert(), nb::arg("d").noconvert(), nb::arg("z_full").noconvert(),
          nb::arg("mn_x"), nb::arg("mn_y"), nb::arg("g"), nb::arg("tol_z"));
    m.def("processar_celulas_e_recortar", &py_processar_celulas_e_recortar,
          nb::arg("t_s").noconvert(), nb::arg("iy_s").noconvert(),
          nb::arg("ix0_s").noconvert(), nb::arg("ix1_s").noconvert(),
          nb::arg("ek_idx").noconvert(), nb::arg("zf_flat").noconvert(), nb::arg("filtrar_zf"),
          nb::arg("mn_x"), nb::arg("mn_y"), nb::arg("cg"), nb::arg("Wc"), nb::arg("Hc"),
          nb::arg("a").noconvert(), nb::arg("b").noconvert(), nb::arg("d").noconvert(),
          nb::arg("ea").noconvert(), nb::arg("eb").noconvert(), nb::arg("tv").noconvert(),
          nb::arg("A").noconvert(), nb::arg("gx").noconvert(), nb::arg("gy").noconvert(),
          nb::arg("nx_").noconvert(), nb::arg("ny_").noconvert(), nb::arg("cc_").noconvert(),
          nb::arg("tx0").noconvert(), nb::arg("tx1").noconvert(), nb::arg("ty0").noconvert(),
          nb::arg("ty1").noconvert(), nb::arg("tzmax").noconvert(),
          nb::arg("ex0").noconvert(), nb::arg("ex1").noconvert(), nb::arg("ey0").noconvert(),
          nb::arg("ey1").noconvert(), nb::arg("ezmin").noconvert(),
          nb::arg("tol_z"), nb::arg("d_eps"), nb::arg("usar_subgrade"),
          nb::arg("lim_t_bloco") = 2000000, nb::arg("lim_e_bloco") = 400000,
          nb::arg("lim_denso_pares") = 20000000);
    m.def("subgrade_celulas_densas", &py_subgrade_celulas_densas,
          nb::arg("eobj_d").noconvert(), nb::arg("ecel_d").noconvert(),
          nb::arg("cont").noconvert(), nb::arg("ini_cel").noconvert(), nb::arg("tri_por_cel").noconvert(),
          nb::arg("bx0"), nb::arg("by0"), nb::arg("Wl"),
          nb::arg("mn_x"), nb::arg("mn_y"), nb::arg("cg"),
          nb::arg("a").noconvert(), nb::arg("b").noconvert(), nb::arg("d").noconvert(),
          nb::arg("ea").noconvert(), nb::arg("eb").noconvert(), nb::arg("tv").noconvert(),
          nb::arg("A").noconvert(), nb::arg("gx").noconvert(), nb::arg("gy").noconvert(),
          nb::arg("nx_").noconvert(), nb::arg("ny_").noconvert(), nb::arg("cc_").noconvert(),
          nb::arg("tx0").noconvert(), nb::arg("tx1").noconvert(), nb::arg("ty0").noconvert(),
          nb::arg("ty1").noconvert(), nb::arg("tzmax").noconvert(),
          nb::arg("ex0").noconvert(), nb::arg("ex1").noconvert(), nb::arg("ey0").noconvert(),
          nb::arg("ey1").noconvert(), nb::arg("ezmin").noconvert(),
          nb::arg("tol_z"), nb::arg("d_eps"));
    m.def("dedup_triangulos", &py_dedup_triangulos, nb::arg("Tw").noconvert());
    m.def("agrupar_arestas", &py_agrupar_arestas, nb::arg("Tw_ok").noconvert(), nb::arg("nP"));
    m.def("preparar_triangulos", &py_preparar_triangulos, nb::arg("P").noconvert(), nb::arg("Tw").noconvert());
    m.def("mapa_z_conservador", &py_mapa_z_conservador,
          nb::arg("A").noconvert(), nb::arg("gx").noconvert(), nb::arg("gy").noconvert(),
          nb::arg("nx_").noconvert(), nb::arg("ny_").noconvert(), nb::arg("cc_").noconvert(),
          nb::arg("tx0").noconvert(), nb::arg("tx1").noconvert(), nb::arg("ty0").noconvert(), nb::arg("ty1").noconvert(),
          nb::arg("mn_x"), nb::arg("mn_y"), nb::arg("mx_x"), nb::arg("mx_y"), nb::arg("res_c"));
    m.def("varrer_cels_triangulos", &py_varrer_cels_triangulos,
          nb::arg("cand").noconvert(),
          nb::arg("nx_").noconvert(), nb::arg("ny_").noconvert(), nb::arg("cc_").noconvert(),
          nb::arg("tx0").noconvert(), nb::arg("tx1").noconvert(), nb::arg("ty0").noconvert(), nb::arg("ty1").noconvert(),
          nb::arg("mn_x"), nb::arg("mn_y"), nb::arg("cg"), nb::arg("Wc"), nb::arg("Hc"));
    m.def("cull_tris", &py_cull_tris,
          nb::arg("kept").noconvert(), nb::arg("ea_").noconvert(), nb::arg("eb_").noconvert(),
          nb::arg("kx0").noconvert(), nb::arg("kx1").noconvert(), nb::arg("ky0").noconvert(), nb::arg("ky1").noconvert(),
          nb::arg("mn_x"), nb::arg("mn_y"), nb::arg("dx_dom"), nb::arg("dy_dom"), nb::arg("n") = 512);
    m.def("recortar_semi_espaco", &py_recortar_semi_espaco,
          nb::arg("V").noconvert(), nb::arg("T").noconvert(), nb::arg("s").noconvert(),
          nb::arg("plane_w") = nb::none(), nb::arg("eps") = 1e-12);
    m.def("passagem_faixas_orientadas", &py_passagem_faixas_orientadas,
          nb::arg("P").noconvert(), nb::arg("tv").noconvert(),
          nb::arg("rem_t").noconvert(), nb::arg("ek_idx").noconvert(),
          nb::arg("a").noconvert(), nb::arg("b").noconvert(), nb::arg("d").noconvert(),
          nb::arg("ea").noconvert(), nb::arg("eb").noconvert(),
          nb::arg("A").noconvert(), nb::arg("gx").noconvert(), nb::arg("gy").noconvert(),
          nb::arg("nx_").noconvert(), nb::arg("ny_").noconvert(), nb::arg("cc_").noconvert(),
          nb::arg("tx0").noconvert(), nb::arg("tx1").noconvert(),
          nb::arg("ty0").noconvert(), nb::arg("ty1").noconvert(), nb::arg("tzmax").noconvert(),
          nb::arg("ex0").noconvert(), nb::arg("ex1").noconvert(),
          nb::arg("ey0").noconvert(), nb::arg("ey1").noconvert(), nb::arg("ezmin").noconvert(),
          nb::arg("g"), nb::arg("tol_z"), nb::arg("d_eps"));
}
