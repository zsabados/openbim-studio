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

struct ArestaHashSet {
    struct Slot {
        int64_t lo = -1;
        int64_t hi = -1;
    };
    std::vector<Slot> slots;
    size_t mask = 0;

    explicit ArestaHashSet(size_t n_elems) {
        size_t cap = 8;
        const size_t min_cap = (n_elems > 0) ? (n_elems * 2ULL) : 8ULL;
        while (cap < min_cap) cap <<= 1;
        slots.assign(cap, Slot{});
        mask = cap - 1ULL;
    }

    static inline uint64_t hash_par(int64_t lo, int64_t hi) noexcept {
        uint64_t h = static_cast<uint64_t>(lo) * 0x9e3779b97f4a7c15ULL;
        h ^= static_cast<uint64_t>(hi) * 0xbf58476d1ce4e5b9ULL;
        h ^= h >> 33;
        h *= 0xff51afd7ed558ccdULL;
        h ^= h >> 33;
        return h;
    }

    void inserir(int64_t a, int64_t b) noexcept {
        const int64_t lo = (a < b) ? a : b;
        const int64_t hi = (a < b) ? b : a;
        size_t pos = static_cast<size_t>(hash_par(lo, hi)) & mask;
        while (slots[pos].lo >= 0) {
            if (slots[pos].lo == lo && slots[pos].hi == hi) return;
            pos = (pos + 1ULL) & mask;
        }
        slots[pos] = {lo, hi};
    }

    bool contem(int64_t a, int64_t b) const noexcept {
        const int64_t lo = (a < b) ? a : b;
        const int64_t hi = (a < b) ? b : a;
        size_t pos = static_cast<size_t>(hash_par(lo, hi)) & mask;
        while (slots[pos].lo >= 0) {
            if (slots[pos].lo == lo && slots[pos].hi == hi) return true;
            pos = (pos + 1ULL) & mask;
        }
        return false;
    }
};

struct CruzAresta {
    int64_t lo;
    int64_t hi;
    int64_t occ_idx;
};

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

VarrerCelsOut varrer_cels_triangulos(
    View1D<int64_t> cand,
    View2D<double> nx_, View2D<double> ny_, View2D<double> cc_,
    View1D<double> tx0, View1D<double> tx1, View1D<double> ty0, View1D<double> ty1,
    double mn_x, double mn_y, double cg, int64_t Wc, int64_t Hc
) {
    const int64_t nt = nx_.n0;
    if (nx_.n1 != 3 || ny_.n0 != nt || ny_.n1 != 3 || cc_.n0 != nt || cc_.n1 != 3 ||
        tx0.n != nt || tx1.n != nt || ty0.n != nt || ty1.n != nt) {
        throw std::invalid_argument("dimensoes inconsistentes para varrer_cels_triangulos");
    }
    if (!std::isfinite(mn_x) || !std::isfinite(mn_y) || !(std::isfinite(cg) && cg > 0.0) ||
        Wc <= 0 || Hc <= 0 || Wc > kMaxTotalCels || Hc > kMaxTotalCels || Wc > kMaxTotalCels / Hc) {
        throw std::invalid_argument("parametros de grade invalidos para varrer_cels_triangulos");
    }
    for (int64_t loc = 0; loc < cand.n; ++loc) {
        const int64_t t = cand(loc);
        if (t < 0 || t >= nt) {
            throw std::out_of_range("indice de triangulo fora dos limites em cand");
        }
    }

    VarrerCelsOut out;
    out.cov.assign(static_cast<size_t>(cand.n), 0);
    if (cand.n == 0) return out;

    const double folga = -(1.5 * cg + 1e-12);
    const double pad_x = 1.5 * cg;

    for (int64_t loc = 0; loc < cand.n; ++loc) {
        const int64_t t = cand(loc);
        const double f_y0 = std::floor((ty0(t) - mn_y) / cg);
        const double f_y1 = std::floor((ty1(t) - mn_y) / cg);
        if (std::isnan(f_y0) || std::isnan(f_y1)) continue;
        const int64_t iy0 = (f_y0 <= 1.0) ? 0 : (f_y0 >= static_cast<double>(Hc + 1) ? Hc : static_cast<int64_t>(f_y0) - 1);
        const int64_t iy1 = (f_y1 >= static_cast<double>(Hc - 2)) ? (Hc - 1) : (f_y1 < -1.0 ? -1 : static_cast<int64_t>(f_y1) + 1);
        if (iy1 < iy0) continue;

        const double x_lo_init = tx0(t) - pad_x;
        const double x_hi_init = tx1(t) + pad_x;
        const double nx0 = nx_(t, 0), nx1 = nx_(t, 1), nx2 = nx_(t, 2);
        const double ny0 = ny_(t, 0), ny1 = ny_(t, 1), ny2 = ny_(t, 2);
        const double cc0 = cc_(t, 0), cc1 = cc_(t, 1), cc2 = cc_(t, 2);
        const double f0 = folga * (std::fabs(nx0) + std::fabs(ny0));
        const double f1 = folga * (std::fabs(nx1) + std::fabs(ny1));
        const double f2 = folga * (std::fabs(nx2) + std::fabs(ny2));

        for (int64_t iy = iy0; iy <= iy1; ++iy) {
            const double Y = mn_y + (static_cast<double>(iy) + 0.5) * cg;
            double x_lo = x_lo_init;
            double x_hi = x_hi_init;
            varredura_x_tri(nx0, ny0, cc0, f0, nx1, ny1, cc1, f1, nx2, ny2, cc2, f2, Y, x_lo, x_hi);
            if (!(std::isfinite(x_lo) && std::isfinite(x_hi) && x_hi >= x_lo)) continue;

            const double fx0 = std::ceil((x_lo - mn_x) / cg - 0.5);
            const double fx1 = std::floor((x_hi - mn_x) / cg - 0.5);
            if (std::isnan(fx0) || std::isnan(fx1)) continue;
            const int64_t ix0 = (fx0 <= 0.0) ? 0 : (fx0 >= static_cast<double>(Wc) ? Wc : static_cast<int64_t>(fx0));
            const int64_t ix1 = (fx1 >= static_cast<double>(Wc - 1)) ? (Wc - 1) : (fx1 < 0.0 ? -1 : static_cast<int64_t>(fx1));
            if (ix1 < ix0) continue;

            if (out.loc_a.size() >= static_cast<size_t>(kMaxTotalCels)) {
                throw std::invalid_argument("numero de faixas de celulas excede o limite");
            }
            out.cov[static_cast<size_t>(loc)] += (ix1 - ix0 + 1);
            out.loc_a.push_back(loc);
            out.iy_a.push_back(iy);
            out.ix0_a.push_back(ix0);
            out.ix1_a.push_back(ix1);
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

RecortarSemiOut recortar_semi_espaco(
    View2D<double> V, View2D<int64_t> T, View1D<double> s,
    std::optional<double> plane_w, double eps
) {
    const int64_t nV = V.n0;
    const int64_t nT = T.n0;
    if (V.n1 != 3 || T.n1 != 3 || s.n != nV) {
        throw std::invalid_argument("dimensoes inconsistentes para recortar_semi_espaco");
    }
    if (!std::isfinite(eps) || eps < 0.0) {
        throw std::invalid_argument("eps deve ser finito e nao-negativo");
    }
    if (plane_w.has_value() && !std::isfinite(*plane_w)) {
        throw std::invalid_argument("plane_w deve ser finito");
    }
    for (int64_t t = 0; t < nT; ++t) {
        for (int k = 0; k < 3; ++k) {
            const int64_t idx = T(t, k);
            if (idx < 0 || idx >= nV) {
                throw std::out_of_range("indice de vertice fora dos limites em T");
            }
        }
    }

    RecortarSemiOut out;
    if (nT == 0 || nV == 0) {
        out.nV = nV;
        out.nT = nT;
        out.V_out.resize(static_cast<size_t>(nV) * 3ULL);
        for (int64_t i = 0; i < nV; ++i) {
            out.V_out[static_cast<size_t>(i) * 3ULL + 0] = V(i, 0);
            out.V_out[static_cast<size_t>(i) * 3ULL + 1] = V(i, 1);
            out.V_out[static_cast<size_t>(i) * 3ULL + 2] = V(i, 2);
        }
        out.T_out.resize(static_cast<size_t>(nT) * 3ULL);
        for (int64_t t = 0; t < nT; ++t) {
            out.T_out[static_cast<size_t>(t) * 3ULL + 0] = T(t, 0);
            out.T_out[static_cast<size_t>(t) * 3ULL + 1] = T(t, 1);
            out.T_out[static_cast<size_t>(t) * 3ULL + 2] = T(t, 2);
        }
        return out;
    }

    double s_min = s(0), s_max = s(0);
    bool s_nan = std::isnan(s(0));
    for (int64_t i = 1; i < nV; ++i) {
        const double si = s(i);
        if (std::isnan(si)) { s_nan = true; break; }
        if (si < s_min) s_min = si;
        if (si > s_max) s_max = si;
    }
    if (!s_nan) {
        if (s_min > eps) return out;
        if (s_max <= eps && s_min < -eps) {
            out.nV = nV;
            out.nT = nT;
            out.V_out.resize(static_cast<size_t>(nV) * 3ULL);
            for (int64_t i = 0; i < nV; ++i) {
                out.V_out[static_cast<size_t>(i) * 3ULL + 0] = V(i, 0);
                out.V_out[static_cast<size_t>(i) * 3ULL + 1] = V(i, 1);
                out.V_out[static_cast<size_t>(i) * 3ULL + 2] = V(i, 2);
            }
            out.T_out.resize(static_cast<size_t>(nT) * 3ULL);
            for (int64_t t = 0; t < nT; ++t) {
                out.T_out[static_cast<size_t>(t) * 3ULL + 0] = T(t, 0);
                out.T_out[static_cast<size_t>(t) * 3ULL + 1] = T(t, 1);
                out.T_out[static_cast<size_t>(t) * 3ULL + 2] = T(t, 2);
            }
            return out;
        }
    }

    std::vector<double> s_snap(static_cast<size_t>(nV));
    for (int64_t i = 0; i < nV; ++i) {
        const double si = s(i);
        s_snap[static_cast<size_t>(i)] = (std::fabs(si) <= eps) ? 0.0 : si;
    }

    std::vector<int64_t> tris_keep;
    std::vector<int64_t> idx_zer;
    std::vector<int64_t> idx_pos;
    std::vector<int64_t> idx_cross;
    tris_keep.reserve(static_cast<size_t>(nT) * 3ULL);

    for (int64_t t = 0; t < nT; ++t) {
        const int64_t v0 = T(t, 0), v1 = T(t, 1), v2 = T(t, 2);
        const double s0 = s_snap[static_cast<size_t>(v0)];
        const double s1 = s_snap[static_cast<size_t>(v1)];
        const double s2 = s_snap[static_cast<size_t>(v2)];
        const bool has_neg = (s0 < 0.0) || (s1 < 0.0) || (s2 < 0.0);
        const bool has_pos = (s0 > 0.0) || (s1 > 0.0) || (s2 > 0.0);
        if (!has_pos && has_neg) {
            tris_keep.push_back(v0);
            tris_keep.push_back(v1);
            tris_keep.push_back(v2);
        } else if (!has_pos && !has_neg) {
            idx_zer.push_back(t);
        } else if (has_pos && !has_neg) {
            idx_pos.push_back(t);
        } else {
            idx_cross.push_back(t);
        }
    }

    std::vector<int64_t> tris_zer;
    if (!idx_zer.empty()) {
        if (idx_pos.empty()) {
            tris_zer.reserve(idx_zer.size() * 3ULL);
            for (int64_t t : idx_zer) {
                tris_zer.push_back(T(t, 0));
                tris_zer.push_back(T(t, 1));
                tris_zer.push_back(T(t, 2));
            }
        } else {
            ArestaHashSet pos_set(idx_pos.size() * 3ULL);
            for (int64_t t : idx_pos) {
                const int64_t a = T(t, 0), b = T(t, 1), c = T(t, 2);
                pos_set.inserir(a, b);
                pos_set.inserir(b, c);
                pos_set.inserir(c, a);
            }
            const size_t n_keep_tris = tris_keep.size() / 3ULL;
            ArestaHashSet neg_set(n_keep_tris * 3ULL);
            for (size_t i = 0; i < n_keep_tris; ++i) {
                const int64_t a = tris_keep[i * 3ULL + 0];
                const int64_t b = tris_keep[i * 3ULL + 1];
                const int64_t c = tris_keep[i * 3ULL + 2];
                neg_set.inserir(a, b);
                neg_set.inserir(b, c);
                neg_set.inserir(c, a);
            }
            tris_zer.reserve(idx_zer.size() * 3ULL);
            for (int64_t t : idx_zer) {
                const int64_t a = T(t, 0), b = T(t, 1), c = T(t, 2);
                const bool bad = (pos_set.contem(a, b) && !neg_set.contem(a, b))
                              || (pos_set.contem(b, c) && !neg_set.contem(b, c))
                              || (pos_set.contem(c, a) && !neg_set.contem(c, a));
                if (!bad) {
                    tris_zer.push_back(a);
                    tris_zer.push_back(b);
                    tris_zer.push_back(c);
                }
            }
        }
    }

    std::vector<double> V_cut;
    std::vector<int64_t> tris_r1;
    std::vector<int64_t> tris_r2a;
    std::vector<int64_t> tris_r2b;
    int64_t n_cuts = 0;

    if (!idx_cross.empty()) {
        const size_t nc = idx_cross.size();
        std::vector<CruzAresta> occs;
        occs.reserve(nc * 2ULL);
        for (size_t ci = 0; ci < nc; ++ci) {
            const int64_t t = idx_cross[ci];
            const int64_t tv[3] = {T(t, 0), T(t, 1), T(t, 2)};
            const double sv[3] = {
                s_snap[static_cast<size_t>(tv[0])],
                s_snap[static_cast<size_t>(tv[1])],
                s_snap[static_cast<size_t>(tv[2])],
            };
            for (int j = 0; j < 3; ++j) {
                const int jn = (j + 1) % 3;
                if ((sv[j] * sv[jn]) < 0.0) {
                    const int64_t a = tv[j], b = tv[jn];
                    occs.push_back({(a < b) ? a : b, (a < b) ? b : a, static_cast<int64_t>(ci * 3ULL + static_cast<size_t>(j))});
                }
            }
        }

        std::sort(occs.begin(), occs.end(), [](const CruzAresta& x, const CruzAresta& y) noexcept {
            if (x.lo != y.lo) return x.lo < y.lo;
            return x.hi < y.hi;
        });

        std::vector<int64_t> cut_id(nc * 3ULL, -1);
        V_cut.reserve(occs.size() * 3ULL);
        size_t i = 0;
        while (i < occs.size()) {
            const int64_t lo = occs[i].lo;
            const int64_t hi = occs[i].hi;
            const double s_lo = s(lo);
            const double s_hi = s(hi);
            const double t_cut = (-s_lo) / (s_hi - s_lo);
            V_cut.push_back(V(lo, 0) + t_cut * (V(hi, 0) - V(lo, 0)));
            V_cut.push_back(V(lo, 1) + t_cut * (V(hi, 1) - V(lo, 1)));
            V_cut.push_back(plane_w.has_value() ? *plane_w : (V(lo, 2) + t_cut * (V(hi, 2) - V(lo, 2))));
            while (i < occs.size() && occs[i].lo == lo && occs[i].hi == hi) {
                cut_id[static_cast<size_t>(occs[i].occ_idx)] = n_cuts;
                ++i;
            }
            ++n_cuts;
        }

        for (size_t ci = 0; ci < nc; ++ci) {
            const int64_t t = idx_cross[ci];
            const int64_t tv[3] = {T(t, 0), T(t, 1), T(t, 2)};
            const double sv[3] = {
                s_snap[static_cast<size_t>(tv[0])],
                s_snap[static_cast<size_t>(tv[1])],
                s_snap[static_cast<size_t>(tv[2])],
            };
            const int64_t cv[3] = {cut_id[ci * 3ULL + 0], cut_id[ci * 3ULL + 1], cut_id[ci * 3ULL + 2]};
            const int n_neg = (sv[0] < 0.0 ? 1 : 0) + (sv[1] < 0.0 ? 1 : 0) + (sv[2] < 0.0 ? 1 : 0);
            if (n_neg == 1) {
                int sh = 0;
                for (int k = 0; k < 3; ++k) {
                    if (sv[k] < 0.0) { sh = k; break; }
                }
                const int i0 = sh, i1 = (sh + 1) % 3, i2 = (sh + 2) % 3;
                const int64_t p1 = (sv[i1] == 0.0) ? tv[i1] : (nV + (cv[i0] > 0 ? cv[i0] : 0));
                const int64_t p2 = (sv[i2] == 0.0) ? tv[i2] : (nV + (cv[i2] > 0 ? cv[i2] : 0));
                tris_r1.push_back(tv[i0]);
                tris_r1.push_back(p1);
                tris_r1.push_back(p2);
            } else if (n_neg == 2) {
                int p_pos = 0;
                for (int k = 0; k < 3; ++k) {
                    if (sv[k] > 0.0) { p_pos = k; break; }
                }
                const int sh = (p_pos + 1) % 3;
                const int i0 = sh, i1 = (sh + 1) % 3, i2 = (sh + 2) % 3;
                tris_r2a.push_back(tv[i0]);
                tris_r2a.push_back(tv[i1]);
                tris_r2a.push_back(nV + cv[i1]);
                tris_r2b.push_back(tv[i0]);
                tris_r2b.push_back(nV + cv[i1]);
                tris_r2b.push_back(nV + cv[i2]);
            }
        }
    }

    const size_t total_t_elems = tris_keep.size() + tris_zer.size() + tris_r1.size() + tris_r2a.size() + tris_r2b.size();
    if (total_t_elems == 0) {
        return out;
    }

    out.T_out.reserve(total_t_elems);
    out.T_out.insert(out.T_out.end(), tris_keep.begin(), tris_keep.end());
    out.T_out.insert(out.T_out.end(), tris_zer.begin(), tris_zer.end());
    out.T_out.insert(out.T_out.end(), tris_r1.begin(), tris_r1.end());
    out.T_out.insert(out.T_out.end(), tris_r2a.begin(), tris_r2a.end());
    out.T_out.insert(out.T_out.end(), tris_r2b.begin(), tris_r2b.end());
    out.nT = static_cast<int64_t>(total_t_elems / 3ULL);

    out.nV = nV + n_cuts;
    out.V_out.resize(static_cast<size_t>(nV) * 3ULL + V_cut.size());
    for (int64_t i = 0; i < nV; ++i) {
        out.V_out[static_cast<size_t>(i) * 3ULL + 0] = V(i, 0);
        out.V_out[static_cast<size_t>(i) * 3ULL + 1] = V(i, 1);
        out.V_out[static_cast<size_t>(i) * 3ULL + 2] = V(i, 2);
    }
    if (!V_cut.empty()) {
        std::copy(V_cut.begin(), V_cut.end(), out.V_out.begin() + static_cast<size_t>(nV) * 3ULL);
    }
    return out;
}

}  // namespace obim::visib
