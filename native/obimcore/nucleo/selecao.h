// SPDX-License-Identifier: AGPL-3.0-or-later
// Seleção por triângulo. Raio do pixel a partir da câmera JÁ APLICADA e do tamanho real do backbuffer; caixas por objeto
// primeiro, triângulos (Möller–Trumbore) só dos candidatos, sobre a cópia compacta da cena. Puro: sem Qt, sem Python, sem mutex (quem chama segura os
// `shared_ptr<Dados>`, imutáveis depois de publicados). Mesma convenção de projeção do viewport.cpp: perspectiva de 45 graus VERTICAL, Z para cima.
#pragma once
#include "camera.h"
#include "cena.h"
#include <array>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>
namespace obim {
struct Raio { double o[3], d[3]; double tmin = 0, tmax = 1e300; };  // origem, direção (unitária) e intervalo válido [tmin, tmax]
// (x, y) em pixels FÍSICOS do backbuffer, origem no canto superior esquerdo, y para baixo; larg e alt > 0. `perto`: plano de recorte do desenho (0 = sem recorte);
// o raio só vale a partir dele (distância medida ao longo do raio = perto / cos do ângulo com o eixo da câmera).
Raio raio_do_pixel(const Camera& c, int larg, int alt, double x, double y, double perto = 0);
// GlobalId do objeto cujo triângulo o raio acerta primeiro; nullopt se nenhum (ou se o mais perto é geometria sem objeto).
// `planos`: sequência de nplanos*4 floats (nx, ny, nz, d); mantém nx*x + ny*y + nz*z + d >= 0.
std::optional<std::string> selecionar(const std::vector<std::shared_ptr<Dados>>& lotes, const Raio& r,
                                      const std::set<std::string>* ocultos = nullptr,
                                      const float* planos = nullptr, int nplanos = 0);
// Posição (x, y, z) do acerto mais perto (mesmas regras de ocultar e cortar); nullopt se nenhum triângulo foi atingido.
std::optional<std::array<double, 3>> ponto_em(const std::vector<std::shared_ptr<Dados>>& lotes, const Raio& r,
                                              const std::set<std::string>* ocultos = nullptr,
                                              const float* planos = nullptr, int nplanos = 0);

struct ResultadoAcerto { std::string guid; std::array<double, 3> ponto; };
struct MalhaObjeto { std::vector<double> pontos; std::vector<uint32_t> triangulos; };

// Acertos em lote de `n` pixels lógicos (2 doubles cada); pixel fora da janela dá nullopt.
std::vector<std::optional<ResultadoAcerto>> acertos(
    const std::vector<std::shared_ptr<Dados>>& lotes, const Camera& c, int larg, int alt, double perto, double dpr,
    const double* pixels, size_t n, const std::set<std::string>* ocultos = nullptr,
    const float* planos = nullptr, int nplanos = 0);

// Visibilidade de `n` pontos locais (3 doubles cada): região mantida pelo corte, à frente de `perto` e sem oclusão até L - tol.
std::vector<bool> visiveis(
    const std::vector<std::shared_ptr<Dados>>& lotes, const Camera& c, double perto,
    const double* pontos, size_t n, const std::set<std::string>* ocultos = nullptr,
    const float* planos = nullptr, int nplanos = 0);

// Junta todas as entradas do GUID nos lotes (índices reajustados, coordenadas locais); nullopt se passar de `max_triangulos`.
std::optional<MalhaObjeto> geometria_objeto(
    const std::vector<std::shared_ptr<Dados>>& lotes, const std::string& guid, int64_t max_triangulos);

// Projeta `n` pontos 3D locais (3 doubles cada) em pixels lógicos (2 doubles cada); atrás/no plano da câmera dá NaN.
std::vector<double> projetar_pontos(
    const Camera& c, int larg, int alt, double dpr, const double* pontos, size_t n);
}  // namespace obim
