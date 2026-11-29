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

#include "preparo.h"

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <vector>

namespace obim::visib {
namespace {

inline double min_fp(double a, double b) noexcept { return (a < b) ? a : b; }
inline double max_fp(double a, double b) noexcept { return (a > b) ? a : b; }

inline void preencher_aresta(
    double p0x, double p0y, double p1x, double p1y,
    size_t idx,
    std::vector<double>& nx_,
    std::vector<double>& ny_,
    std::vector<double>& cc_
) noexcept {
    const double dx = p1x - p0x;
    const double dy = p1y - p0y;
    const double h = std::hypot(dx, dy);
    const double ln = (h < 1e-12) ? 1.0 : h;
    nx_[idx] = (-dy) / ln;
    ny_[idx] = dx / ln;
    cc_[idx] = (dy * p0x - dx * p0y) / ln;
}

}  // namespace

PrepararTriangulosOut preparar_triangulos(View2D<double> P, View2D<int64_t> Tw) {
    if (P.n1 != 3 || P.n0 < 0) {
        throw std::invalid_argument("P deve ter forma (nP, 3)");
    }
    if (Tw.n1 != 3 || Tw.n0 < 0) {
        throw std::invalid_argument("Tw deve ter forma (m, 3)");
    }

    const int64_t nP = P.n0;
    const int64_t m = Tw.n0;

    for (int64_t i = 0; i < nP; ++i) {
        if (!std::isfinite(P(i, 0)) || !std::isfinite(P(i, 1)) || !std::isfinite(P(i, 2))) {
            throw std::invalid_argument("P contem valor nao finito");
        }
    }

    PrepararTriangulosOut out;
    if (m == 0) {
        return out;
    }

    std::vector<uint8_t> ok(static_cast<size_t>(m), 0);
    int64_t k = 0;

    for (int64_t t = 0; t < m; ++t) {
        const int64_t i0 = Tw(t, 0);
        const int64_t i1 = Tw(t, 1);
        const int64_t i2 = Tw(t, 2);
        if (i0 < 0 || i0 >= nP || i1 < 0 || i1 >= nP || i2 < 0 || i2 >= nP) {
            throw std::out_of_range("indice de vertice fora dos limites [0, len(P))");
        }

        const double ax = P(i0, 0), ay = P(i0, 1), az = P(i0, 2);
        const double bx = P(i1, 0) - ax, by = P(i1, 1) - ay, bz = P(i1, 2) - az;
        const double cx = P(i2, 0) - ax, cy = P(i2, 1) - ay, cz = P(i2, 2) - az;
        const double n0 = by * cz - bz * cy;
        const double n1 = bz * cx - bx * cz;
        const double n2 = bx * cy - by * cx;
        const double D = n2;
        const double ln3 = std::sqrt((n0 * n0 + n1 * n1) + n2 * n2);
        if ((ln3 > 1e-14) && (std::fabs(D) > 1e-8 * ln3)) {
            ok[static_cast<size_t>(t)] = 1;
            ++k;
        }
    }

    if (k == 0) {
        return out;
    }
    if (static_cast<uint64_t>(k) > std::numeric_limits<size_t>::max() / 3ULL) {
        throw std::invalid_argument("numero de triangulos excede o limite");
    }

    const size_t ks = static_cast<size_t>(k);
    const size_t ks3 = ks * 3ULL;
    out.k = k;
    out.A.resize(ks3);
    out.gx.resize(ks);
    out.gy.resize(ks);
    out.nx_.resize(ks3);
    out.ny_.resize(ks3);
    out.cc_.resize(ks3);
    out.xmin.resize(ks);
    out.xmax.resize(ks);
    out.ymin.resize(ks);
    out.ymax.resize(ks);
    out.zmax.resize(ks);
    out.tv.resize(ks3);
    out.area_meia.resize(ks);

    size_t w = 0;
    for (int64_t t = 0; t < m; ++t) {
        if (!ok[static_cast<size_t>(t)]) {
            continue;
        }
        const int64_t i0 = Tw(t, 0);
        const int64_t i1 = Tw(t, 1);
        const int64_t i2 = Tw(t, 2);

        const double ax = P(i0, 0), ay = P(i0, 1), az = P(i0, 2);
        const double bx0 = P(i1, 0), by0 = P(i1, 1), bz0 = P(i1, 2);
        const double cx0 = P(i2, 0), cy0 = P(i2, 1), cz0 = P(i2, 2);
        const double bx = bx0 - ax, by = by0 - ay;
        const double cx = cx0 - ax, cy = cy0 - ay;
        const double D_signed = bx * cy - by * cx;
        const bool neg = (D_signed < 0.0);

        const double b2x = neg ? cx0 : bx0;
        const double b2y = neg ? cy0 : by0;
        const double b2z = neg ? cz0 : bz0;
        const double c2x = neg ? bx0 : cx0;
        const double c2y = neg ? by0 : cy0;
        const double c2z = neg ? bz0 : cz0;
        const double D = std::fabs(D_signed);

        const size_t w3 = w * 3ULL;
        out.A[w3 + 0] = ax;
        out.A[w3 + 1] = ay;
        out.A[w3 + 2] = az;

        out.gx[w] = ((b2z - az) * (c2y - ay) - (c2z - az) * (b2y - ay)) / D;
        out.gy[w] = ((b2x - ax) * (c2z - az) - (c2x - ax) * (b2z - az)) / D;

        preencher_aresta(ax, ay, b2x, b2y, w3 + 0, out.nx_, out.ny_, out.cc_);
        preencher_aresta(b2x, b2y, c2x, c2y, w3 + 1, out.nx_, out.ny_, out.cc_);
        preencher_aresta(c2x, c2y, ax, ay, w3 + 2, out.nx_, out.ny_, out.cc_);

        out.xmin[w] = min_fp(min_fp(ax, b2x), c2x);
        out.xmax[w] = max_fp(max_fp(ax, b2x), c2x);
        out.ymin[w] = min_fp(min_fp(ay, b2y), c2y);
        out.ymax[w] = max_fp(max_fp(ay, b2y), c2y);
        out.zmax[w] = max_fp(max_fp(az, b2z), c2z);

        out.tv[w3 + 0] = i0;
        out.tv[w3 + 1] = i1;
        out.tv[w3 + 2] = i2;

        out.area_meia[w] = 0.5 * D;
        ++w;
    }

    return out;
}

}  // namespace obim::visib
