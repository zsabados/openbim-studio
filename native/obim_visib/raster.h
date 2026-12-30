// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include "recorte.h"

#include <cstdint>
#include <optional>
#include <vector>

namespace obim::visib {

struct MapaZOut {
    std::vector<double> zf;
    int64_t Wc = 0;
    int64_t Hc = 0;
};

struct VarrerCelsOut {
    std::vector<int64_t> cov;
    std::vector<int64_t> loc_a;
    std::vector<int64_t> iy_a;
    std::vector<int64_t> ix0_a;
    std::vector<int64_t> ix1_a;
};

struct RecortarSemiOut {
    std::vector<double> V_out;
    std::vector<int64_t> T_out;
    int64_t nV = 0;
    int64_t nT = 0;
};

MapaZOut mapa_z_conservador(
    View2D<double> A, View1D<double> gx, View1D<double> gy,
    View2D<double> nx_, View2D<double> ny_, View2D<double> cc_,
    View1D<double> tx0, View1D<double> tx1, View1D<double> ty0, View1D<double> ty1,
    double mn_x, double mn_y, double mx_x, double mx_y, double res_c
);

VarrerCelsOut varrer_cels_triangulos(
    View1D<int64_t> cand,
    View2D<double> nx_, View2D<double> ny_, View2D<double> cc_,
    View1D<double> tx0, View1D<double> tx1, View1D<double> ty0, View1D<double> ty1,
    double mn_x, double mn_y, double cg, int64_t Wc, int64_t Hc
);

std::vector<int64_t> cull_tris(
    View1D<int64_t> kept,
    View2D<double> ea_, View2D<double> eb_,
    View1D<double> kx0, View1D<double> kx1, View1D<double> ky0, View1D<double> ky1,
    double mn_x, double mn_y, double dx_dom, double dy_dom, int64_t n
);

RecortarSemiOut recortar_semi_espaco(
    View2D<double> V, View2D<int64_t> T, View1D<double> s,
    std::optional<double> plane_w, double eps
);

}  // namespace obim::visib
