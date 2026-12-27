// SPDX-License-Identifier: AGPL-3.0-or-later
#ifdef __FAST_MATH__
#error "obimvisib proibe -ffast-math (__FAST_MATH__)"
#endif
#if defined(_MSC_VER) && defined(_M_FP_FAST)
#error "obimvisib proibe /fp:fast (_M_FP_FAST)"
#endif
#if defined(_MSC_VER) && !defined(_M_FP_PRECISE)
#error "obimvisib exige /fp:precise (_M_FP_PRECISE)"
#endif

#include "faixas.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <vector>

namespace obim::visib {
namespace {

constexpr double kPi = 3.14159265358979323846;
constexpr double kPiDiv36 = kPi / 36.0;
constexpr int64_t kMaxNyB = 10'000'000;
constexpr int64_t kMaxECntSum = 4'000'000;

inline double mediana_exata(std::vector<double>& v) {
    const size_t m = v.size();
    for (double x : v) {
        if (std::isnan(x)) return x;
    }
    const size_t mid = m / 2;
    std::nth_element(v.begin(), v.begin() + static_cast<std::ptrdiff_t>(mid), v.end());
    const double hi_m = v[mid];
    if (m % 2 == 1) return hi_m;
    const double lo_m = *std::max_element(v.begin(), v.begin() + static_cast<std::ptrdiff_t>(mid));
    return (lo_m + hi_m) / 2.0;
}

}  // namespace

FaixasOut passagem_faixas_orientadas(
    View2D<double> P,
    View1D<int64_t> rem_t,
    View1D<int64_t> ek_idx,
    const MalhaClipViews& mv,
    double g,
    double tol_z,
    double d_eps
) {
    validar_malha_views(mv);
    if (P.n1 != 3) {
        throw std::invalid_argument("P deve ter 3 colunas");
    }
    if (!std::isfinite(g) || g <= 0.0 || !std::isfinite(tol_z) || !std::isfinite(d_eps)) {
        throw std::invalid_argument("parametros escalares invalidos");
    }

    const int64_t nP = P.n0;
    const int64_t nt_all = mv.A.n0;
    const int64_t ne_all = mv.a.n0;

    std::vector<int64_t> cur_rem(static_cast<size_t>(rem_t.n));
    for (int64_t i = 0; i < rem_t.n; ++i) {
        const int64_t t = rem_t(i);
        if (t < 0 || t >= nt_all) {
            throw std::out_of_range("indice de triangulo fora dos limites em rem_t");
        }
        for (int k = 0; k < 3; ++k) {
            const int64_t vi = mv.tv(t, k);
            if (vi < 0 || vi >= nP) {
                throw std::out_of_range("indice de vertice fora dos limites em tv");
            }
        }
        cur_rem[static_cast<size_t>(i)] = t;
    }

    const int64_t nek = ek_idx.n;
    for (int64_t ie = 0; ie < nek; ++ie) {
        const int64_t e = ek_idx(ie);
        if (e < 0 || e >= ne_all) {
            throw std::out_of_range("indice de aresta fora dos limites em ek_idx");
        }
    }

    Intervalos<int64_t> raw;
    const double eps = std::abs(d_eps);

    std::vector<double> ang;
    std::vector<int> bins;
    std::vector<double> ang_top;
    std::vector<double> tx0r, tx1r, ty0r, ty1r, dyr;
    std::vector<uint8_t> cand_m, sel_m;
    std::vector<double> dyr_cand;
    std::vector<double> ex0r(static_cast<size_t>(nek)), ex1r(static_cast<size_t>(nek));
    std::vector<double> ey0r(static_cast<size_t>(nek)), ey1r(static_cast<size_t>(nek));
    std::vector<int64_t> e_iy0(static_cast<size_t>(nek)), e_iy1(static_cast<size_t>(nek));
    std::vector<int64_t> cur_t, next_rem;
    std::vector<double> sel_tx0r, sel_tx1r;
    std::vector<int64_t> t_iy0, t_iy1;
    std::vector<int64_t> cont_b, ini_b, pos_b, tri_loc_b;
    std::vector<double> b_tzmax;
    std::vector<int64_t> tris_e;
    std::vector<ParLoHi> buf_grupo;
    buf_grupo.reserve(64);

    for (int iter = 0; iter < 3; ++iter) {
        const size_t n_rem = cur_rem.size();
        if (n_rem < 200 || nek == 0) {
            break;
        }

        ang.resize(n_rem);
        bins.resize(n_rem);
        int64_t cnt[36] = {};

        for (size_t i = 0; i < n_rem; ++i) {
            const int64_t t = cur_rem[i];
            const int64_t v0 = mv.tv(t, 0);
            const int64_t v1 = mv.tv(t, 1);
            const int64_t v2 = mv.tv(t, 2);
            const double p0x = P(v0, 0), p0y = P(v0, 1);
            const double p1x = P(v1, 0), p1y = P(v1, 1);
            const double p2x = P(v2, 0), p2y = P(v2, 1);

            const double e0x = p1x - p0x, e0y = p1y - p0y;
            const double e1x = p2x - p1x, e1y = p2y - p1y;
            const double e2x = p0x - p2x, e2y = p0y - p2y;

            const double d0 = e0x * e0x + e0y * e0y;
            const double d1 = e1x * e1x + e1y * e1y;
            const double d2 = e2x * e2x + e2y * e2y;

            double vx = e0x, vy = e0y, best = d0;
            if (d1 > best) {
                best = d1;
                vx = e1x;
                vy = e1y;
            }
            if (d2 > best) {
                vx = e2x;
                vy = e2y;
            }
            if (vy < 0.0 || (vy == 0.0 && vx < 0.0)) {
                vx = -vx;
                vy = -vy;
            }
            const double a_i = std::atan2(vy, vx);
            const int b = static_cast<int>(cel_clamp(a_i, 0.0, kPiDiv36, 36));
            ang[i] = a_i;
            bins[i] = b;
            cnt[b] += 1;
        }

        int b_top = 0;
        for (int b = 1; b < 36; ++b) {
            if (cnt[b] > cnt[b_top]) {
                b_top = b;
            }
        }
        const int64_t lim_cnt = std::max<int64_t>(100, static_cast<int64_t>(n_rem / 8));
        if (cnt[b_top] < lim_cnt) {
            break;
        }

        ang_top.clear();
        ang_top.reserve(static_cast<size_t>(cnt[b_top]));
        for (size_t i = 0; i < n_rem; ++i) {
            if (bins[i] == b_top) {
                ang_top.push_back(ang[i]);
            }
        }
        const double th = mediana_exata(ang_top);
        const double cs = std::cos(th);
        const double sn = std::sin(th);

        tx0r.resize(n_rem);
        tx1r.resize(n_rem);
        ty0r.resize(n_rem);
        ty1r.resize(n_rem);
        dyr.resize(n_rem);
        cand_m.resize(n_rem);
        dyr_cand.clear();

        for (size_t i = 0; i < n_rem; ++i) {
            const int64_t t = cur_rem[i];
            const int64_t v0 = mv.tv(t, 0);
            const int64_t v1 = mv.tv(t, 1);
            const int64_t v2 = mv.tv(t, 2);
            const double p0x = P(v0, 0), p0y = P(v0, 1);
            const double p1x = P(v1, 0), p1y = P(v1, 1);
            const double p2x = P(v2, 0), p2y = P(v2, 1);

            const double xr0 = cs * p0x + sn * p0y;
            const double xr1 = cs * p1x + sn * p1y;
            const double xr2 = cs * p2x + sn * p2y;
            const double yr0 = (-sn) * p0x + cs * p0y;
            const double yr1 = (-sn) * p1x + cs * p1y;
            const double yr2 = (-sn) * p2x + cs * p2y;

            const double x0 = min_f(min_f(xr0, xr1), xr2);
            const double x1 = max_f(max_f(xr0, xr1), xr2);
            const double y0 = min_f(min_f(yr0, yr1), yr2);
            const double y1 = max_f(max_f(yr0, yr1), yr2);
            const double dx = x1 - x0;
            const double dy = y1 - y0;

            tx0r[i] = x0;
            tx1r[i] = x1;
            ty0r[i] = y0;
            ty1r[i] = y1;
            dyr[i] = dy;
            const bool eh_cand = (dx > 20.0 * g) && (dy <= 0.1 * dx);
            cand_m[i] = eh_cand ? 1 : 0;
            if (eh_cand) {
                dyr_cand.push_back(dy);
            }
        }
        if (dyr_cand.size() < 100) {
            break;
        }

        double mn_ty = std::numeric_limits<double>::infinity();
        double mx_ty = -std::numeric_limits<double>::infinity();
        for (size_t i = 0; i < n_rem; ++i) {
            if (cand_m[i]) {
                mn_ty = min_f(mn_ty, ty0r[i]);
                mx_ty = max_f(mx_ty, ty1r[i]);
            }
        }

        double mn_ey = std::numeric_limits<double>::infinity();
        double mx_ey = -std::numeric_limits<double>::infinity();
        for (int64_t ie = 0; ie < nek; ++ie) {
            const int64_t e = ek_idx(ie);
            const double ax = mv.a(e, 0), ay = mv.a(e, 1);
            const double bx = mv.b(e, 0), by_pt = mv.b(e, 1);
            const double axr = cs * ax + sn * ay;
            const double ayr = (-sn) * ax + cs * ay;
            const double bxr = cs * bx + sn * by_pt;
            const double byr = (-sn) * bx + cs * by_pt;
            const size_t uie = static_cast<size_t>(ie);
            ex0r[uie] = min_f(axr, bxr);
            ex1r[uie] = max_f(axr, bxr);
            ey0r[uie] = min_f(ayr, byr);
            ey1r[uie] = max_f(ayr, byr);
            mn_ey = min_f(mn_ey, ey0r[uie]);
            mx_ey = max_f(mx_ey, ey1r[uie]);
        }

        const double mn_yr = min_f(mn_ty, mn_ey);
        const double mx_yr = max_f(mx_ty, mx_ey);
        const double med_dyr = mediana_exata(dyr_cand);
        const double by = max_f(max_f(g, med_dyr * 2.0), (mx_yr - mn_yr) / 4000.0);

        sel_m.resize(n_rem);
        size_t n_sel = 0;
        const double lim_dyr = 8.0 * by;
        for (size_t i = 0; i < n_rem; ++i) {
            const bool sel = cand_m[i] && (dyr[i] <= lim_dyr);
            sel_m[i] = sel ? 1 : 0;
            if (sel) {
                ++n_sel;
            }
        }
        if (n_sel < 100) {
            break;
        }

        const double ny_bd = std::ceil((mx_yr - mn_yr) / by) + 2.0;
        if (!std::isfinite(ny_bd) || ny_bd < 1.0 || ny_bd > static_cast<double>(kMaxNyB)) {
            throw std::invalid_argument("numero de faixas excede o limite");
        }
        const int64_t ny_b = static_cast<int64_t>(ny_bd);

        int64_t e_cnt_sum = 0;
        for (int64_t ie = 0; ie < nek; ++ie) {
            const size_t uie = static_cast<size_t>(ie);
            const int64_t iy0 = cel_clamp(ey0r[uie], mn_yr, by, ny_b);
            const int64_t iy1 = cel_clamp(ey1r[uie], mn_yr, by, ny_b);
            e_iy0[uie] = iy0;
            e_iy1[uie] = iy1;
            e_cnt_sum += (iy1 - iy0 + 1);
            if (e_cnt_sum > kMaxECntSum) {
                break;
            }
        }
        if (e_cnt_sum > kMaxECntSum) {
            break;
        }

        cur_t.clear();
        cur_t.reserve(n_sel);
        next_rem.clear();
        next_rem.reserve(n_rem - n_sel);
        sel_tx0r.clear();
        sel_tx0r.reserve(n_sel);
        sel_tx1r.clear();
        sel_tx1r.reserve(n_sel);
        t_iy0.clear();
        t_iy0.reserve(n_sel);
        t_iy1.clear();
        t_iy1.reserve(n_sel);

        cont_b.assign(static_cast<size_t>(ny_b), 0);
        b_tzmax.assign(static_cast<size_t>(ny_b), -std::numeric_limits<double>::infinity());

        int64_t total_tb = 0;
        bool cur_sorted = true;
        int64_t prev_t = -1;
        for (size_t i = 0; i < n_rem; ++i) {
            const int64_t t = cur_rem[i];
            if (!sel_m[i]) {
                next_rem.push_back(t);
                continue;
            }
            if (t <= prev_t) {
                cur_sorted = false;
            }
            prev_t = t;
            cur_t.push_back(t);
            sel_tx0r.push_back(tx0r[i]);
            sel_tx1r.push_back(tx1r[i]);
            const int64_t iy0 = cel_clamp(ty0r[i] - eps, mn_yr, by, ny_b);
            const int64_t iy1 = cel_clamp(ty1r[i] + eps, mn_yr, by, ny_b);
            t_iy0.push_back(iy0);
            t_iy1.push_back(iy1);
            const double tz = mv.tzmax(t);
            for (int64_t b = iy0; b <= iy1; ++b) {
                const size_t ub = static_cast<size_t>(b);
                cont_b[ub] += 1;
                b_tzmax[ub] = max_f(b_tzmax[ub], tz);
            }
            total_tb += (iy1 - iy0 + 1);
        }

        ini_b.resize(static_cast<size_t>(ny_b + 1));
        ini_b[0] = 0;
        for (int64_t b = 0; b < ny_b; ++b) {
            ini_b[static_cast<size_t>(b + 1)] = ini_b[static_cast<size_t>(b)] + cont_b[static_cast<size_t>(b)];
        }
        pos_b.assign(ini_b.begin(), ini_b.begin() + ny_b);
        tri_loc_b.resize(static_cast<size_t>(total_tb));
        for (size_t it = 0; it < n_sel; ++it) {
            const int64_t iy0 = t_iy0[it], iy1 = t_iy1[it];
            for (int64_t b = iy0; b <= iy1; ++b) {
                tri_loc_b[static_cast<size_t>(pos_b[static_cast<size_t>(b)]++)] = static_cast<int64_t>(it);
            }
        }

        for (int64_t ie = 0; ie < nek; ++ie) {
            const size_t uie = static_cast<size_t>(ie);
            const int64_t e = ek_idx(ie);
            const ArestaCache ac = carregar_aresta(e, mv);
            const int64_t b0 = e_iy0[uie], b1 = e_iy1[uie];
            const double ex0_e = ex0r[uie], ex1_e = ex1r[uie];
            const double z_lim = ac.ezmin + tol_z;

            tris_e.clear();
            for (int64_t b = b0; b <= b1; ++b) {
                const size_t ub = static_cast<size_t>(b);
                if (!(b_tzmax[ub] > z_lim)) {
                    continue;
                }
                const int64_t p0 = ini_b[ub];
                const int64_t p1 = ini_b[ub + 1];
                for (int64_t p = p0; p < p1; ++p) {
                    const size_t it = static_cast<size_t>(tri_loc_b[static_cast<size_t>(p)]);
                    if (sel_tx1r[it] + eps >= ex0_e && sel_tx0r[it] - eps <= ex1_e) {
                        const int64_t t = cur_t[it];
                        if (passa_aabb_z(ac, t, mv, tol_z)) {
                            tris_e.push_back(t);
                        }
                    }
                }
            }
            if (b0 == b1 && cur_sorted) {
                if (!tris_e.empty()) {
                    buf_grupo.clear();
                    for (int64_t t : tris_e) {
                        recortar_aresta_tri(ac, t, mv, tol_z, d_eps, eps, buf_grupo);
                    }
                    emitir_grupo_aresta(ac.e, buf_grupo, raw);
                }
            } else {
                emitir_tris_aresta(ac, tris_e, mv, tol_z, d_eps, eps, buf_grupo, raw);
            }
        }

        cur_rem.swap(next_rem);
    }

    return {std::move(cur_rem), finalizar_intervalos(std::move(raw))};
}

}  // namespace obim::visib
