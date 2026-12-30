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

#include "raster.h"
#include "recorte_interno.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <utility>
#include <vector>

namespace obim::visib {
namespace {

constexpr int64_t kMaxTotalCels = 100'000'000;

inline int64_t cel_clamp(double v, double mn, double c, int64_t dim) noexcept {
    const double f = std::floor((v - mn) / c);
    if (std::isnan(f) || f <= 0.0) return 0;
    const double hi = static_cast<double>(dim - 1);
    return (f >= hi) ? (dim - 1) : static_cast<int64_t>(f);
}

inline void varredura_x_tri(
    double nx0, double ny0, double cc0, double f0,
    double nx1, double ny1, double cc1, double f1,
    double nx2, double ny2, double cc2, double f2,
    double Y, double& x_lo, double& x_hi
) noexcept {
    constexpr double kNegInf = -std::numeric_limits<double>::infinity();
    aplicar_corte(nx0, (f0 - ny0 * Y) - cc0, x_lo, x_hi, kNegInf, false);
    aplicar_corte(nx1, (f1 - ny1 * Y) - cc1, x_lo, x_hi, kNegInf, false);
    aplicar_corte(nx2, (f2 - ny2 * Y) - cc2, x_lo, x_hi, kNegInf, false);
}

}  // namespace

MapaZOut mapa_z_conservador(
    View2D<double> A, View1D<double> gx, View1D<double> gy,
    View2D<double> nx_, View2D<double> ny_, View2D<double> cc_,
    View1D<double> tx0, View1D<double> tx1, View1D<double> ty0, View1D<double> ty1,
    double mn_x, double mn_y, double mx_x, double mx_y, double res_c
) {
    const int64_t nt = A.n0;
    if (A.n1 != 3 || gx.n != nt || gy.n != nt ||
        nx_.n0 != nt || nx_.n1 != 3 || ny_.n0 != nt || ny_.n1 != 3 ||
        cc_.n0 != nt || cc_.n1 != 3 ||
        tx0.n != nt || tx1.n != nt || ty0.n != nt || ty1.n != nt) {
        throw std::invalid_argument("dimensoes inconsistentes para mapa_z_conservador");
    }
    if (!std::isfinite(mn_x) || !std::isfinite(mn_y) || !std::isfinite(mx_x) || !std::isfinite(mx_y) ||
        !(std::isfinite(res_c) && res_c > 0.0) || mx_x < mn_x || mx_y < mn_y) {
        throw std::invalid_argument("parametros de grade invalidos para mapa_z_conservador");
    }

    const double wc_d = std::ceil((mx_x - mn_x) / res_c) + 2.0;
    const double hc_d = std::ceil((mx_y - mn_y) / res_c) + 2.0;
    if (!std::isfinite(wc_d) || !std::isfinite(hc_d) ||
        wc_d > static_cast<double>(kMaxTotalCels) || hc_d > static_cast<double>(kMaxTotalCels)) {
        throw std::invalid_argument("dimensao da grade excede o limite");
    }
    const int64_t Wc = static_cast<int64_t>(wc_d);
    const int64_t Hc = static_cast<int64_t>(hc_d);
    if (Wc <= 0 || Hc <= 0 || Wc > kMaxTotalCels / Hc) {
        throw std::invalid_argument("total de celulas da grade excede o limite");
    }

    MapaZOut out;
    out.Wc = Wc;
    out.Hc = Hc;
    out.zf.assign(static_cast<size_t>(Hc) * static_cast<size_t>(Wc), -std::numeric_limits<double>::infinity());

    const double folga = 0.5 * res_c + 1e-12;
    const double meia_res = 0.5 * res_c;

    for (int64_t t = 0; t < nt; ++t) {
        const double t_x0 = tx0(t), t_x1 = tx1(t), t_y0 = ty0(t), t_y1 = ty1(t);
        if (!(t_x1 - t_x0 >= res_c && t_y1 - t_y0 >= res_c)) continue;

        const double cy0 = std::ceil((t_y0 - mn_y) / res_c);
        const double cy1 = std::floor((t_y1 - mn_y) / res_c);
        if (std::isnan(cy0) || std::isnan(cy1)) continue;
        const int64_t iy0 = (cy0 <= 0.0) ? 0 : (cy0 >= static_cast<double>(Hc) ? Hc : static_cast<int64_t>(cy0));
        const int64_t iy1 = (cy1 >= static_cast<double>(Hc)) ? (Hc - 1) : (cy1 <= 0.0 ? -1 : static_cast<int64_t>(cy1) - 1);
        if (iy1 < iy0) continue;

        const double Ax = A(t, 0), Ay = A(t, 1), Az = A(t, 2);
        const double gxt = gx(t), gyt = gy(t);
        const double z_margin = meia_res * (std::fabs(gxt) + std::fabs(gyt));
        const double nx0 = nx_(t, 0), nx1 = nx_(t, 1), nx2 = nx_(t, 2);
        const double ny0 = ny_(t, 0), ny1 = ny_(t, 1), ny2 = ny_(t, 2);
        const double cc0 = cc_(t, 0), cc1 = cc_(t, 1), cc2 = cc_(t, 2);
        const double f0 = folga * (std::fabs(nx0) + std::fabs(ny0));
        const double f1 = folga * (std::fabs(nx1) + std::fabs(ny1));
        const double f2 = folga * (std::fabs(nx2) + std::fabs(ny2));

        for (int64_t iy = iy0; iy <= iy1; ++iy) {
            const double Y = mn_y + (static_cast<double>(iy) + 0.5) * res_c;
            double x_lo = -std::numeric_limits<double>::infinity();
            double x_hi = std::numeric_limits<double>::infinity();
            varredura_x_tri(nx0, ny0, cc0, f0, nx1, ny1, cc1, f1, nx2, ny2, cc2, f2, Y, x_lo, x_hi);
            if (!(std::isfinite(x_lo) && std::isfinite(x_hi) && x_hi >= x_lo)) continue;

            const double fx0 = std::ceil((x_lo - mn_x) / res_c - 0.5);
            const double fx1 = std::floor((x_hi - mn_x) / res_c - 0.5);
            if (std::isnan(fx0) || std::isnan(fx1)) continue;
            const int64_t ix0 = (fx0 <= 0.0) ? 0 : (fx0 >= static_cast<double>(Wc) ? Wc : static_cast<int64_t>(fx0));
            const int64_t ix1 = (fx1 >= static_cast<double>(Wc - 1)) ? (Wc - 1) : (fx1 < 0.0 ? -1 : static_cast<int64_t>(fx1));
            if (ix1 < ix0) continue;

            const double dy_term = gyt * (Y - Ay);
            double* row = out.zf.data() + static_cast<size_t>(iy) * static_cast<size_t>(Wc);
            for (int64_t ix = ix0; ix <= ix1; ++ix) {
                const double X = mn_x + (static_cast<double>(ix) + 0.5) * res_c;
                const double z_c = ((Az + gxt * (X - Ax)) + dy_term) - z_margin;
                row[ix] = max_f(row[ix], z_c);
            }
        }
    }
    return out;
}

std::vector<int64_t> cull_tris(
    View1D<int64_t> kept,
    View2D<double> ea_, View2D<double> eb_,
    View1D<double> kx0, View1D<double> kx1, View1D<double> ky0, View1D<double> ky1,
    double mn_x, double mn_y, double dx_dom, double dy_dom, int64_t n
) {
    const int64_t nk = kept.n;
    const int64_t ne = ea_.n0;
    if (kx0.n != nk || kx1.n != nk || ky0.n != nk || ky1.n != nk ||
        eb_.n0 != ne || ea_.n1 < 2 || eb_.n1 < 2) {
        throw std::invalid_argument("dimensoes inconsistentes para cull_tris");
    }
    if (n <= 0 || !std::isfinite(mn_x) || !std::isfinite(mn_y) ||
        !std::isfinite(dx_dom) || !std::isfinite(dy_dom) || dx_dom < 0.0 || dy_dom < 0.0) {
        throw std::invalid_argument("parametros de grade invalidos para cull_tris");
    }
    if (nk == 0 || ne == 0) {
        return {};
    }

    const double c = std::max(std::max(dx_dom, dy_dom), 1e-9) / static_cast<double>(n);
    const double w_d = std::floor(dx_dom / c) + 3.0;
    const double h_d = std::floor(dy_dom / c) + 3.0;
    if (!std::isfinite(w_d) || !std::isfinite(h_d) ||
        w_d > static_cast<double>(kMaxTotalCels) || h_d > static_cast<double>(kMaxTotalCels)) {
        throw std::invalid_argument("dimensao da grade excede o limite em cull_tris");
    }
    const int64_t W = static_cast<int64_t>(w_d);
    const int64_t H = static_cast<int64_t>(h_d);
    if (W <= 0 || H <= 0 || W > kMaxTotalCels / H) {
        throw std::invalid_argument("total de celulas excede o limite em cull_tris");
    }

    double min_ax = ea_(0, 0), max_ax = ea_(0, 0), min_ay = ea_(0, 1), max_ay = ea_(0, 1);
    double min_bx = eb_(0, 0), max_bx = eb_(0, 0), min_by = eb_(0, 1), max_by = eb_(0, 1);
    for (int64_t j = 1; j < ne; ++j) {
        min_ax = min_f(min_ax, ea_(j, 0));
        max_ax = max_f(max_ax, ea_(j, 0));
        min_ay = min_f(min_ay, ea_(j, 1));
        max_ay = max_f(max_ay, ea_(j, 1));
        min_bx = min_f(min_bx, eb_(j, 0));
        max_bx = max_f(max_bx, eb_(j, 0));
        min_by = min_f(min_by, eb_(j, 1));
        max_by = max_f(max_by, eb_(j, 1));
    }
    const double pad = std::max(3.0 * c, 1e-6);
    const double bx0 = min_f(min_ax, min_bx) - pad;
    const double bx1 = max_f(max_ax, max_bx) + pad;
    const double by0 = min_f(min_ay, min_by) - pad;
    const double by1 = max_f(max_ay, max_by) + pad;

    std::vector<int64_t> sel;
    sel.reserve(static_cast<size_t>(nk));
    for (int64_t i = 0; i < nk; ++i) {
        if (kx1(i) >= bx0 && kx0(i) <= bx1 && ky1(i) >= by0 && ky0(i) <= by1) {
            sel.push_back(i);
        }
    }
    if (sel.empty()) return {};

    struct EdgeBox { int64_t x0, y0, x1, y1; };
    std::vector<EdgeBox> eboxes(static_cast<size_t>(ne));
    int64_t gx0 = W, gx1 = -1, gy0 = H, gy1 = -1;
    for (int64_t j = 0; j < ne; ++j) {
        const double ax = ea_(j, 0), ay = ea_(j, 1), bx = eb_(j, 0), by = eb_(j, 1);
        int64_t ex0 = cel_clamp(min_f(ax, bx), mn_x, c, W) - 1;
        int64_t ey0 = cel_clamp(min_f(ay, by), mn_y, c, H) - 1;
        int64_t ex1 = cel_clamp(max_f(ax, bx), mn_x, c, W) + 1;
        int64_t ey1 = cel_clamp(max_f(ay, by), mn_y, c, H) + 1;
        if (ex0 < 0) ex0 = 0;
        if (ey0 < 0) ey0 = 0;
        if (ex1 >= W) ex1 = W - 1;
        if (ey1 >= H) ey1 = H - 1;
        eboxes[static_cast<size_t>(j)] = {ex0, ey0, ex1, ey1};
        if (ex0 < gx0) gx0 = ex0;
        if (ex1 > gx1) gx1 = ex1;
        if (ey0 < gy0) gy0 = ey0;
        if (ey1 > gy1) gy1 = ey1;
    }

    struct TriCand { int64_t kept_val, qx0, qy0, qx1, qy1; };
    std::vector<TriCand> cands;
    cands.reserve(sel.size());
    for (int64_t i : sel) {
        const int64_t qx0 = cel_clamp(kx0(i), mn_x, c, W);
        const int64_t qy0 = cel_clamp(ky0(i), mn_y, c, H);
        const int64_t qx1 = cel_clamp(kx1(i), mn_x, c, W);
        const int64_t qy1 = cel_clamp(ky1(i), mn_y, c, H);
        if (qx1 >= gx0 && qx0 <= gx1 && qy1 >= gy0 && qy0 <= gy1) {
            cands.push_back({kept(i), qx0, qy0, qx1, qy1});
        }
    }
    if (cands.empty()) return {};

    const int64_t Wl = gx1 - gx0 + 1;
    const int64_t Hl = gy1 - gy0 + 1;
    if (Wl > kMaxTotalCels || Hl > kMaxTotalCels || (Hl + 1) > kMaxTotalCels / (Wl + 1)) {
        throw std::invalid_argument("grade local excede o limite em cull_tris");
    }
    const size_t S = static_cast<size_t>(Wl + 1);
    const size_t H1 = static_cast<size_t>(Hl + 1);
    std::vector<int64_t> dif(H1 * S, 0);

    for (const EdgeBox& eb : eboxes) {
        const size_t x0 = static_cast<size_t>(eb.x0 - gx0);
        const size_t x1 = static_cast<size_t>(eb.x1 - gx0);
        const size_t y0 = static_cast<size_t>(eb.y0 - gy0);
        const size_t y1 = static_cast<size_t>(eb.y1 - gy0);
        dif[y0 * S + x0] += 1;
        dif[y0 * S + (x1 + 1)] -= 1;
        dif[(y1 + 1) * S + x0] -= 1;
        dif[(y1 + 1) * S + (x1 + 1)] += 1;
    }

    // Cumsum vertical depois horizontal para formar occ em dif, depois SAT em sat.
    for (size_t y = 1; y < static_cast<size_t>(Hl); ++y) {
        int64_t* prev = dif.data() + (y - 1) * S;
        int64_t* cur = dif.data() + y * S;
        for (size_t x = 0; x < static_cast<size_t>(Wl); ++x) {
            cur[x] += prev[x];
        }
    }
    for (size_t y = 0; y < static_cast<size_t>(Hl); ++y) {
        int64_t* cur = dif.data() + y * S;
        for (size_t x = 1; x < static_cast<size_t>(Wl); ++x) {
            cur[x] += cur[x - 1];
        }
    }

    std::vector<int64_t> sat(H1 * S, 0);
    for (size_t y = 0; y < static_cast<size_t>(Hl); ++y) {
        const int64_t* occ_row = dif.data() + y * S;
        const int64_t* sat_prev = sat.data() + y * S;
        int64_t* sat_cur = sat.data() + (y + 1) * S;
        int64_t run = 0;
        for (size_t x = 0; x < static_cast<size_t>(Wl); ++x) {
            run += (occ_row[x] > 0) ? 1 : 0;
            sat_cur[x + 1] = sat_prev[x + 1] + run;
        }
    }

    std::vector<int64_t> out;
    out.reserve(cands.size());
    for (const TriCand& tc : cands) {
        const size_t cx0 = static_cast<size_t>(std::max(tc.qx0, gx0) - gx0);
        const size_t cx1 = static_cast<size_t>(std::min(tc.qx1, gx1) - gx0);
        const size_t cy0 = static_cast<size_t>(std::max(tc.qy0, gy0) - gy0);
        const size_t cy1 = static_cast<size_t>(std::min(tc.qy1, gy1) - gy0);
        const int64_t tot = sat[(cy1 + 1) * S + (cx1 + 1)] - sat[cy0 * S + (cx1 + 1)]
                          - sat[(cy1 + 1) * S + cx0] + sat[cy0 * S + cx0];
        if (tot > 0) out.push_back(tc.kept_val);
    }
    return out;
}

}  // namespace obim::visib
