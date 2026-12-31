// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include "recorte_interno.h"

#include <cstdint>
#include <vector>

namespace obim::visib {

struct FaixasOut {
    std::vector<int64_t> rem_t;
    Intervalos<int64_t> hid;
};

FaixasOut passagem_faixas_orientadas(
    View2D<double> P,
    View1D<int64_t> rem_t,
    View1D<int64_t> ek_idx,
    const MalhaClipViews& mv,
    double g,
    double tol_z,
    double d_eps
);

}  // namespace obim::visib
