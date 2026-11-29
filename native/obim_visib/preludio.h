// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include "recorte.h"

#include <cstdint>
#include <vector>

namespace obim::visib {

struct AgruparArestasOut {
    std::vector<int64_t> ea;
    std::vector<int64_t> eb;
    std::vector<int64_t> f1;
    std::vector<int64_t> f2;
    int64_t n_m1 = 0;
};

std::vector<int64_t> dedup_triangulos(View2D<int64_t> Tw);

AgruparArestasOut agrupar_arestas(View2D<int64_t> Tw_ok, int64_t nP);

}  // namespace obim::visib
