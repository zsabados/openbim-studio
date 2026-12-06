// SPDX-License-Identifier: AGPL-3.0-or-later
// Dados fixos do motor: relógio do C++ e shaders QSB (bytes embutidos pelo CMake). C++ puro; o resto do motor está em motor.h.
#include "motor.h"
namespace obim {
double agora_ms() { return std::chrono::duration<double, std::milli>(Rel::now().time_since_epoch()).count(); }
const unsigned char QSB_VERT[] = {
#include "malha_vert.inc"
};
const unsigned char QSB_FRAG[] = {
#include "malha_frag.inc"
};
const unsigned char QSB_DVERT[] = {
#include "destaque_vert.inc"
};
const unsigned char QSB_DFRAG[] = {
#include "destaque_frag.inc"
};
const unsigned char QSB_TFRAG[] = {
#include "transp_frag.inc"
};
const unsigned char QSB_CVERT[] = {
#include "corte_vert.inc"
};
const unsigned char QSB_CFRAG[] = {
#include "corte_frag.inc"
};
const unsigned char QSB_CTFRAG[] = {
#include "corte_transp_frag.inc"
};
const unsigned char QSB_CDVERT[] = {
#include "corte_dest_vert.inc"
};
const unsigned char QSB_LVERT[] = {
#include "linha_vert.inc"
};
const unsigned char QSB_LFRAG[] = {
#include "linha_frag.inc"
};
const size_t QSB_VERT_N = sizeof QSB_VERT, QSB_FRAG_N = sizeof QSB_FRAG, QSB_DVERT_N = sizeof QSB_DVERT, QSB_DFRAG_N = sizeof QSB_DFRAG, QSB_TFRAG_N = sizeof QSB_TFRAG, QSB_CVERT_N = sizeof QSB_CVERT, QSB_CFRAG_N = sizeof QSB_CFRAG, QSB_CTFRAG_N = sizeof QSB_CTFRAG, QSB_CDVERT_N = sizeof QSB_CDVERT, QSB_LVERT_N = sizeof QSB_LVERT, QSB_LFRAG_N = sizeof QSB_LFRAG;
}  // namespace obim
