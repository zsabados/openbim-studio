// SPDX-License-Identifier: AGPL-3.0-or-later
// Núcleo geométrico puro da tampa do corte (sem Python e sem Qt).
#pragma once
#include <array>
#include <cstdint>
#include <vector>
#include "cena.h"

namespace obim {
struct VerticeTampa { float pos[3]; float normal[3]; uint8_t cor[4]; };
static_assert(sizeof(VerticeTampa) == BYTES_VERTICE, "VerticeTampa deve ter 28 bytes");
struct ResultadoTampa { std::vector<VerticeTampa> vertices; std::vector<uint32_t> indices; uint32_t cascas_descartadas = 0; };

/// Calcula a malha da tampa para um objeto cortado pelos `planos` normalizados (1 <= N <= 6).
/// Nesta etapa (C1a), aceita apenas N == 1; N > 1 lança std::invalid_argument("caixa de corte: C1b").
ResultadoTampa secao_malha(const VerticeTampa* vertices, size_t n_vertices,
                           const uint32_t* indices, size_t n_indices,
                           const std::vector<std::array<double, 4>>& planos);
}  // namespace obim
