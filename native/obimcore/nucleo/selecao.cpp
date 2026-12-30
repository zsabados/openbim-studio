// SPDX-License-Identifier: AGPL-3.0-or-later
// Seleção por triângulo. Ver selecao.h.
#include "selecao.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <unordered_map>

namespace obim {
namespace {
constexpr double PI = 3.14159265358979323846, MEIO_FOV = 22.5 * PI / 180, EPS_BARI = 1e-7;  // EPS_BARI: sem frestas entre triângulos vizinhos (arredondamento)
struct Cand { double t; const Dados* d; uint32_t pi, ni; const std::string* guid; };

struct BaseCamera {
  double o[3], para[3], dir[3], cima[3];
};

BaseCamera base_camera(const Camera& c) {
  const double az = c.azimute * PI / 180, el = c.elevacao * PI / 180;
  BaseCamera b{};
  b.para[0] = std::cos(el) * std::cos(az);
  b.para[1] = std::cos(el) * std::sin(az);
  b.para[2] = std::sin(el);
  b.dir[0] = -std::sin(az); b.dir[1] = std::cos(az); b.dir[2] = 0;
  b.cima[0] = -std::sin(el) * std::cos(az); b.cima[1] = -std::sin(el) * std::sin(az); b.cima[2] = std::cos(el);
  for (int k = 0; k < 3; ++k) b.o[k] = c.alvo[k] + c.distancia * b.para[k];
  return b;
}

// Recorta o intervalo [tmin, tmax] do raio à interseção dos semiespaços n·p + d >= 0; false se vazio.
bool recortar_raio(Raio& r, const float* planos, int nplanos) {
  for (int i = 0; i < nplanos; ++i) {
    const float* p = planos + i * 4;
    const double den = double(p[0]) * r.d[0] + double(p[1]) * r.d[1] + double(p[2]) * r.d[2];
    const double num = double(p[0]) * r.o[0] + double(p[1]) * r.o[1] + double(p[2]) * r.o[2] + double(p[3]);
    if (std::abs(den) <= 1e-12) {
      if (num < 0) return false;
      continue;
    }
    const double t = -num / den;
    if (den > 0) {
      if (t > r.tmin) r.tmin = t;
    } else {
      if (t < r.tmax) r.tmax = t;
    }
    if (r.tmin > r.tmax) return false;
  }
  return true;
}

// Entrada do raio na caixa (método das lajes); false se não cruza. A caixa é engordada um pouco: objeto plano tem espessura zero.
bool caixa_raio(const Raio& r, const double* inv, const float* mn, const float* mx, double& ent) {
  double diag = 0;
  for (int a = 0; a < 3; ++a) diag += double(mx[a] - mn[a]) * (mx[a] - mn[a]);
  const double folga = 1e-5 * std::sqrt(diag) + 1e-6;
  double t0 = r.tmin, t1 = r.tmax;
  for (int a = 0; a < 3; ++a) {
    double ta = (mn[a] - folga - r.o[a]) * inv[a], tb = (mx[a] + folga - r.o[a]) * inv[a];
    if (ta > tb) std::swap(ta, tb);
    if (ta > t0) t0 = ta;
    if (tb < t1) t1 = tb;
    if (t0 > t1) return false;
  }
  ent = t0; return true;
}

// Möller–Trumbore, dupla face. Devolve a distância (> 0) ou -1.
inline double triangulo(const Raio& r, const float* a, const float* b, const float* c) {
  double e1[3], e2[3], tv[3];
  for (int k = 0; k < 3; ++k) { tv[k] = r.o[k] - a[k]; e1[k] = double(b[k]) - a[k]; e2[k] = double(c[k]) - a[k]; }
  const double p[3] = {r.d[1] * e2[2] - r.d[2] * e2[1], r.d[2] * e2[0] - r.d[0] * e2[2], r.d[0] * e2[1] - r.d[1] * e2[0]};
  const double det = e1[0] * p[0] + e1[1] * p[1] + e1[2] * p[2];
  const double n1 = e1[0] * e1[0] + e1[1] * e1[1] + e1[2] * e1[2], n2 = e2[0] * e2[0] + e2[1] * e2[1] + e2[2] * e2[2];
  if (det * det <= 1e-24 * n1 * n2) return -1;  // raio paralelo ao plano (ou triângulo degenerado)
  const double inv = 1.0 / det, u = (tv[0] * p[0] + tv[1] * p[1] + tv[2] * p[2]) * inv;
  if (u < -EPS_BARI || u > 1 + EPS_BARI) return -1;
  const double q[3] = {tv[1] * e1[2] - tv[2] * e1[1], tv[2] * e1[0] - tv[0] * e1[2], tv[0] * e1[1] - tv[1] * e1[0]};
  const double v = (r.d[0] * q[0] + r.d[1] * q[1] + r.d[2] * q[2]) * inv;
  if (v < -EPS_BARI || u + v > 1 + EPS_BARI) return -1;
  const double t = (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]) * inv;
  return (t > 0 && t >= r.tmin && t <= r.tmax) ? t : -1;
}

struct Acerto { const std::string* guid = nullptr; double t = 1e300; };

Acerto buscar_acerto(const std::vector<std::shared_ptr<Dados>>& lotes, Raio r,
                     const std::set<std::string>* ocultos, const float* planos, int nplanos) {
  if (planos && nplanos > 0 && !recortar_raio(r, planos, nplanos)) return {};
  static const std::string SEM_OBJETO;
  double inv[3];
  for (int a = 0; a < 3; ++a) inv[a] = r.d[a] != 0 ? 1.0 / r.d[a] : 1e300;
  std::vector<Cand> cands;  // 1) caixas por objeto
  for (auto& d : lotes) {
    if (d->i.empty()) continue;
    double ent;
    if (d->objs.empty()) {  // lote sem tabela de objetos: uma peça só, sem GlobalId (oclui, mas não é selecionável)
      const float mn[3] = {float(d->cmin[0]), float(d->cmin[1]), float(d->cmin[2])}, mx[3] = {float(d->cmax[0]), float(d->cmax[1]), float(d->cmax[2])};
      if (caixa_raio(r, inv, mn, mx, ent)) cands.push_back({ent, d.get(), 0, uint32_t(d->i.size()), &SEM_OBJETO});
      continue;
    }
    for (auto& o : d->objs)
      if (o.ni && o.nv && (!ocultos || !ocultos->count(o.guid)) && caixa_raio(r, inv, o.cmin, o.cmax, ent))
        cands.push_back({ent, d.get(), o.pi, o.ni, &o.guid});
  }
  std::sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) { return a.t < b.t; });
  Acerto melhor;  // 2) triângulos só dos candidatos, do mais perto para o mais longe
  for (const Cand& c : cands) {
    if (c.t > melhor.t) break;  // este e todos os seguintes entram na caixa depois do melhor acerto
    const unsigned char* base = c.d->v.data(); const uint32_t* ind = c.d->i.data() + c.pi;
    for (uint32_t k = 0; k + 2 < c.ni; k += 3) {
      const auto* A = reinterpret_cast<const float*>(base + size_t(ind[k]) * BYTES_VERTICE);
      const auto* B = reinterpret_cast<const float*>(base + size_t(ind[k + 1]) * BYTES_VERTICE);
      const auto* C = reinterpret_cast<const float*>(base + size_t(ind[k + 2]) * BYTES_VERTICE);
      const double t = triangulo(r, A, B, C);
      if (t > 0 && t < melhor.t) { melhor.t = t; melhor.guid = c.guid; }
    }
  }
  return melhor;
}
}  // namespace

Raio raio_do_pixel(const Camera& c, int larg, int alt, double x, double y, double perto) {
  const BaseCamera b = base_camera(c);
  const double tv = std::tan(MEIO_FOV), th = tv * double(larg) / alt;
  const double nx = (2 * x / larg - 1) * th, ny = (1 - 2 * y / alt) * tv;
  Raio r; double n = 0;
  for (int k = 0; k < 3; ++k) { r.o[k] = b.o[k]; r.d[k] = -b.para[k] + nx * b.dir[k] + ny * b.cima[k]; n += r.d[k] * r.d[k]; }
  n = std::sqrt(n);
  for (double& v : r.d) v /= n;
  const double cosang = -(r.d[0] * b.para[0] + r.d[1] * b.para[1] + r.d[2] * b.para[2]);  // d . frente (frente = -para): o plano perto é perpendicular ao eixo
  r.tmin = perto > 0 && cosang > 1e-9 ? perto / cosang : 0;
  return r;
}

std::optional<std::string> selecionar(const std::vector<std::shared_ptr<Dados>>& lotes, const Raio& r,
                                      const std::set<std::string>* ocultos, const float* planos, int nplanos) {
  const Acerto h = buscar_acerto(lotes, r, ocultos, planos, nplanos);
  if (!h.guid || h.guid->empty()) return std::nullopt;
  return *h.guid;
}

std::optional<std::array<double, 3>> ponto_em(const std::vector<std::shared_ptr<Dados>>& lotes, const Raio& r,
                                              const std::set<std::string>* ocultos, const float* planos, int nplanos) {
  const Acerto h = buscar_acerto(lotes, r, ocultos, planos, nplanos);
  if (!h.guid) return std::nullopt;
  return std::array<double, 3>{r.o[0] + h.t * r.d[0], r.o[1] + h.t * r.d[1], r.o[2] + h.t * r.d[2]};
}

std::vector<std::optional<ResultadoAcerto>> acertos(
    const std::vector<std::shared_ptr<Dados>>& lotes, const Camera& c, int larg, int alt, double perto, double dpr,
    const double* pixels, size_t n, const std::set<std::string>* ocultos, const float* planos, int nplanos) {
  std::vector<std::optional<ResultadoAcerto>> res(n);
  for (size_t i = 0; i < n; ++i) {
    const double x = pixels[i * 2], y = pixels[i * 2 + 1];
    const double px = x * dpr, py = y * dpr;
    if (x < 0 || y < 0 || px >= larg || py >= alt) continue;
    const Raio r = raio_do_pixel(c, larg, alt, px, py, perto);
    const Acerto h = buscar_acerto(lotes, r, ocultos, planos, nplanos);
    if (!h.guid) continue;
    res[i] = ResultadoAcerto{*h.guid, {r.o[0] + h.t * r.d[0], r.o[1] + h.t * r.d[1], r.o[2] + h.t * r.d[2]}};
  }
  return res;
}

std::vector<bool> visiveis(
    const std::vector<std::shared_ptr<Dados>>& lotes, const Camera& c, double perto,
    const double* pontos, size_t n, const std::set<std::string>* ocultos, const float* planos, int nplanos) {
  const BaseCamera b = base_camera(c);
  std::vector<bool> res(n, false);
  for (size_t i = 0; i < n; ++i) {
    const double* pt = pontos + i * 3;
    const double v[3] = {pt[0] - b.o[0], pt[1] - b.o[1], pt[2] - b.o[2]};
    const double L = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
    if (L < 1e-9) continue;
    const double prof = -(v[0] * b.para[0] + v[1] * b.para[1] + v[2] * b.para[2]);
    if (prof <= 0 || prof < perto) continue;
    bool cortado = false;
    const double tol_corte = 1e-4 + 1e-6 * L;
    for (int j = 0; j < nplanos; ++j) {
      const float* p = planos + j * 4;
      const double val = double(p[0]) * pt[0] + double(p[1]) * pt[1] + double(p[2]) * pt[2] + double(p[3]);
      if (val < -tol_corte) { cortado = true; break; }
    }
    if (cortado) continue;
    Raio r;
    const double invL = 1.0 / L;
    for (int k = 0; k < 3; ++k) { r.o[k] = b.o[k]; r.d[k] = v[k] * invL; }
    const double cosang = prof * invL;
    const double tol = 1e-3 + 1e-4 * L;
    r.tmin = (perto > 0 && cosang > 1e-9) ? perto / cosang : 0;
    r.tmax = L - tol;
    if (r.tmin <= r.tmax) {
      const Acerto h = buscar_acerto(lotes, r, ocultos, planos, nplanos);
      if (h.guid && h.t < L - tol) continue;
    }
    res[i] = true;
  }
  return res;
}

std::optional<MalhaObjeto> geometria_objeto(
    std::vector<RefObjeto> refs, const std::string& guid, int64_t max_triangulos) {
  if (refs.empty()) throw std::invalid_argument("geometria: GUID desconhecido: " + guid);
  if (refs.size() > 1) {
    std::sort(refs.begin(), refs.end(), [](const RefObjeto& a, const RefObjeto& b) {
      return a.first->seq != b.first->seq ? a.first->seq < b.first->seq : a.second < b.second;
    });
  }
  uint64_t total_tris = 0, total_verts = 0;
  for (const auto& [d, idx_obj] : refs) {
    const auto& o = d->objs[idx_obj];
    total_tris += uint64_t(o.ni) / 3;
    total_verts += uint64_t(o.nv);
  }
  if (max_triangulos < 0 || total_tris > uint64_t(max_triangulos)) return std::nullopt;
  MalhaObjeto m;
  m.pontos.reserve(total_verts * 3);
  m.triangulos.reserve(total_tris * 3);
  for (const auto& [d, idx_obj] : refs) {
    const auto& o = d->objs[idx_obj];
    const uint32_t base_v = uint32_t(m.pontos.size() / 3);
    for (uint32_t j = 0; j < o.nv; ++j) {
      float pos[3];
      std::memcpy(pos, d->v.data() + size_t(o.pv + j) * BYTES_VERTICE, 12);
      m.pontos.push_back(double(pos[0])); m.pontos.push_back(double(pos[1])); m.pontos.push_back(double(pos[2]));
    }
    std::unordered_map<uint32_t, uint32_t> extras;
    for (uint32_t k = 0; k < o.ni; ++k) {
      const uint32_t idx = d->i[o.pi + k];
      if (idx >= o.pv && idx < o.pv + o.nv) {
        m.triangulos.push_back(base_v + (idx - o.pv));
      } else {
        auto [it, novo] = extras.emplace(idx, 0);
        if (novo) {
          it->second = uint32_t(m.pontos.size() / 3);
          float pos[3];
          std::memcpy(pos, d->v.data() + size_t(idx) * BYTES_VERTICE, 12);
          m.pontos.push_back(double(pos[0])); m.pontos.push_back(double(pos[1])); m.pontos.push_back(double(pos[2]));
        }
        m.triangulos.push_back(it->second);
      }
    }
  }
  return m;
}

std::vector<double> projetar_pontos(
    const Camera& c, int larg, int alt, double dpr, const double* pontos, size_t n) {
  const BaseCamera b = base_camera(c);
  const double tv = std::tan(MEIO_FOV), th = tv * double(larg) / alt;
  const double nan = std::numeric_limits<double>::quiet_NaN();
  std::vector<double> res(n * 2, nan);
  for (size_t i = 0; i < n; ++i) {
    const double* pt = pontos + i * 3;
    const double v[3] = {pt[0] - b.o[0], pt[1] - b.o[1], pt[2] - b.o[2]};
    const double z_cam = -(v[0] * b.para[0] + v[1] * b.para[1] + v[2] * b.para[2]);
    if (!(z_cam > 0)) continue;
    const double x_cam = v[0] * b.dir[0] + v[1] * b.dir[1] + v[2] * b.dir[2];
    const double y_cam = v[0] * b.cima[0] + v[1] * b.cima[1] + v[2] * b.cima[2];
    const double nx = x_cam / z_cam, ny = y_cam / z_cam;
    const double px = (nx / th + 1.0) * 0.5 * larg;
    const double py = (1.0 - ny / tv) * 0.5 * alt;
    res[i * 2] = px / dpr;
    res[i * 2 + 1] = py / dpr;
  }
  return res;
}
}  // namespace obim
