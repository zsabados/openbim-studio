// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include "recorte.h"

#include <cstdint>
#include <vector>

namespace obim::visib {

struct PrepararTriangulosOut {
    std::vector<double> A;
    std::vector<double> gx;
    std::vector<double> gy;
    std::vector<double> nx_;
    std::vector<double> ny_;
    std::vector<double> cc_;
    std::vector<double> xmin;
    std::vector<double> xmax;
    std::vector<double> ymin;
    std::vector<double> ymax;
    std::vector<double> zmax;
    std::vector<int64_t> tv;
    std::vector<double> area_meia;
    int64_t k = 0;
};

PrepararTriangulosOut preparar_triangulos(View2D<double> P, View2D<int64_t> Tw);

}  // namespace obim::visib
