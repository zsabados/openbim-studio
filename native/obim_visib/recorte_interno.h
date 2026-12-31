// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include "recorte.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace obim::visib {

// Semantica de np.maximum: preserva bits do NaN de entrada; em empate (+0/-0) devolve b.
inline double max_f(double a, double b) noexcept {
    if (std::isnan(a)) return a;
    if (std::isnan(b)) return b;
    return (a > b) ? a : b;
}

// Semantica de np.minimum: preserva bits do NaN de entrada; em empate (+0/-0) devolve b.
inline double min_f(double a, double b) noexcept {
    if (std::isnan(a)) return a;
    if (std::isnan(b)) return b;
    return (a < b) ? a : b;
}

inline void aplicar_corte(
    double s, double r, double& lo, double& hi, double fail_val, bool eq_fail
) noexcept {
    if (s > 1e-12) {
        lo = max_f(lo, r / s);
    } else if (s < -1e-12) {
        hi = min_f(hi, r / s);
    } else if (eq_fail ? (r >= 0.0) : (r > 0.0)) {
        hi = fail_val;
    }
}

struct ParLoHi {
    double lo;
    double hi;
};

struct MalhaClipViews {
    View2D<double> a, b, d;
    View1D<int64_t> ea, eb;
    View2D<int64_t> tv;
    View2D<double> A;
    View1D<double> gx, gy;
    View2D<double> nx_, ny_, cc_;
    View1D<double> tx0, tx1, ty0, ty1, tzmax;
    View1D<double> ex0, ex1, ey0, ey1, ezmin;
};

struct ArestaCache {
    int64_t e;
    double p0x, p0y, a_z, bx, by, bz, dx, dy, dz, len2d;
    double ex0, ex1, ey0, ey1, ezmin;
    int64_t eav, ebv;
};

inline bool passa_aabb_z(const ArestaCache& ac, int64_t t, const MalhaClipViews& mv, double tol_z) noexcept {
    return mv.tzmax(t) > ac.ezmin + tol_z
        && mv.tx1(t) >= ac.ex0 && mv.tx0(t) <= ac.ex1
        && mv.ty1(t) >= ac.ey0 && mv.ty0(t) <= ac.ey1;
}

void validar_malha_views(const MalhaClipViews& mv);
ArestaCache carregar_aresta(int64_t e, const MalhaClipViews& mv) noexcept;
void recortar_aresta_tri(
    const ArestaCache& ac, int64_t t, const MalhaClipViews& mv,
    double tol_z, double d_eps, double eps, std::vector<ParLoHi>& buf_grupo
);
void emitir_grupo_aresta(int64_t e, std::vector<ParLoHi>& buf, Intervalos<int64_t>& out);

// Clampa coordenada para [0, dim - 1] sem UB em +inf/NaN (diverge de int64(inf) -> 0 no Python).
inline int64_t cel_clamp(double v, double mn, double g, int64_t dim) noexcept {
    const double f = std::floor((v - mn) / g);
    if (std::isnan(f) || f <= 0.0) return 0;
    const double hi = static_cast<double>(dim - 1);
    return (f >= hi) ? (dim - 1) : static_cast<int64_t>(f);
}

inline Intervalos<int64_t> finalizar_intervalos(Intervalos<int64_t>&& raw) {
    if (raw.he.size() <= 1) {
        if (raw.he.size() == 1) raw.hhi[0] = max_f(raw.hlo[0], raw.hhi[0]);
        return std::move(raw);
    }
    const int64_t n = static_cast<int64_t>(raw.he.size());
    return unir_intervalos(View1D<int64_t>{raw.he.data(), n, 1}, View1D<double>{raw.hlo.data(), n, 1}, View1D<double>{raw.hhi.data(), n, 1});
}

inline void emitir_tris_aresta(
    const ArestaCache& ac, std::vector<int64_t>& tris_e, const MalhaClipViews& mv,
    double tol_z, double d_eps, double eps, std::vector<ParLoHi>& buf_grupo, Intervalos<int64_t>& out
) {
    if (tris_e.empty()) return;
    std::sort(tris_e.begin(), tris_e.end());
    tris_e.erase(std::unique(tris_e.begin(), tris_e.end()), tris_e.end());
    buf_grupo.clear();
    for (int64_t t : tris_e) recortar_aresta_tri(ac, t, mv, tol_z, d_eps, eps, buf_grupo);
    emitir_grupo_aresta(ac.e, buf_grupo, out);
}

}  // namespace obim::visib
