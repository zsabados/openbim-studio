// SPDX-License-Identifier: AGPL-3.0-or-later
#include "tampa.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <stdexcept>
#include <tuple>

namespace obim {
namespace {

struct V3 { double x, y, z;
  V3 operator+(const V3& o) const { return {x + o.x, y + o.y, z + o.z}; }
  V3 operator-(const V3& o) const { return {x - o.x, y - o.y, z - o.z}; }
  V3 operator*(double s) const { return {x * s, y * s, z * s}; } };
struct V2 { double x, y;
  V2 operator+(const V2& o) const { return {x + o.x, y + o.y}; }
  V2 operator-(const V2& o) const { return {x - o.x, y - o.y}; }
  V2 operator*(double s) const { return {x * s, y * s}; } };

double dot(const V3& a, const V3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
V3 cross(const V3& a, const V3& b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
double cross2(const V2& a, const V2& b) { return a.x * b.y - a.y * b.x; }
double dist2(const V2& a, const V2& b) { double dx = a.x - b.x, dy = a.y - b.y; return dx * dx + dy * dy; }

struct DSU {
  std::vector<uint32_t> pai;
  explicit DSU(size_t n) : pai(n) { std::iota(pai.begin(), pai.end(), 0u); }
  uint32_t find(uint32_t x) { while (pai[x] != x) x = pai[x] = pai[pai[x]]; return x; }
  void unir(uint32_t a, uint32_t b) { a = find(a); b = find(b); if (a != b) pai[b] = a; }
};

struct Seg2D { V2 p[2]; uint32_t no[2] = {0, 0}; uint8_t cor[3] = {0, 0, 0}; };

bool ponto_em_tri(const V2& p, const V2& a, const V2& b, const V2& c) {
  return cross2(b - a, p - a) >= -1e-12 && cross2(c - b, p - b) >= -1e-12 && cross2(a - c, p - c) >= -1e-12;
}

bool ponto_dentro_par_impar(const V2& pt, const std::vector<Seg2D>& segs) {
  int cruz = 0;
  for (const auto& s : segs) {
    const V2 &a = s.p[0], &b = s.p[1];
    if ((a.y > pt.y) != (b.y > pt.y) && pt.x < a.x + (pt.y - a.y) * (b.x - a.x) / (b.y - a.y)) ++cruz;
  }
  return (cruz & 1) != 0;
}

bool ponto_em_anel(const V2& pt, const std::vector<V2>& anel) {
  int cruz = 0;
  for (size_t i = 0; i < anel.size(); ++i) {
    const V2 &a = anel[i], &b = anel[(i + 1) % anel.size()];
    if ((a.y > pt.y) != (b.y > pt.y) && pt.x < a.x + (pt.y - a.y) * (b.x - a.x) / (b.y - a.y)) ++cruz;
  }
  return (cruz & 1) != 0;
}

void simplificar_anel(std::vector<V2>& poly, double eps) {
  bool mudou = true;
  while (mudou && poly.size() > 3) {
    mudou = false;
    for (size_t i = 0; i < poly.size() && poly.size() > 3; ++i) {
      size_t prev = (i + poly.size() - 1) % poly.size(), next = (i + 1) % poly.size();
      double len = std::sqrt(dist2(poly[prev], poly[next]));
      if (std::abs(cross2(poly[i] - poly[prev], poly[next] - poly[prev])) <= eps * std::max(len, eps)) {
        poly.erase(poly.begin() + ptrdiff_t(i)); mudou = true; break;
      }
    }
  }
}

/// Liga um furo horário ao anel externo anti-horário por uma ponte no vértice mais à direita.
void conectar_furo(std::vector<V2>& ext, const std::vector<V2>& furo) {
  size_t im = 0;
  for (size_t i = 1; i < furo.size(); ++i)
    if (std::tie(furo[i].x, furo[i].y) > std::tie(furo[im].x, furo[im].y)) im = i;
  const V2& M = furo[im];

  double melhor_x = std::numeric_limits<double>::infinity();
  size_t iv_a = 0, iv_b = 0;
  bool achou = false;
  size_t n = ext.size();
  for (size_t i = 0; i < n; ++i) {
    size_t j = (i + 1) % n;
    const V2 &A = ext[i], &B = ext[j];
    if ((A.y <= M.y && B.y > M.y) || (B.y <= M.y && A.y > M.y)) {
      double ix = A.x + (M.y - A.y) * (B.x - A.x) / (B.y - A.y);
      if (ix >= M.x - 1e-12 && ix < melhor_x) { melhor_x = ix; iv_a = i; iv_b = j; achou = true; }
    } else if (A.y == M.y && A.x >= M.x - 1e-12 && A.x < melhor_x) {
      melhor_x = A.x; iv_a = i; iv_b = i; achou = true;
    }
  }
  if (!achou) return;

  V2 I{melhor_x, M.y};
  size_t iv = (std::tie(ext[iv_a].x, ext[iv_a].y) >= std::tie(ext[iv_b].x, ext[iv_b].y)) ? iv_a : iv_b;
  const V2& V = ext[iv];
  if (dist2(I, V) > 1e-24) {
    double melhor_ang = std::numeric_limits<double>::infinity(), melhor_d2 = std::numeric_limits<double>::infinity();
    bool orient = cross2(I - M, V - M) >= 0.0;
    const V2 &t1 = orient ? I : V, &t2 = orient ? V : I;
    for (size_t i = 0; i < n; ++i) {
      if (i == iv) continue;
      const V2& R = ext[i];
      if (R.x < M.x - 1e-12 || dist2(R, M) <= 1e-24 || dist2(R, V) <= 1e-24) continue;
      if (!ponto_em_tri(R, M, t1, t2)) continue;
      double ang = std::atan2(std::abs(R.y - M.y), std::max(0.0, R.x - M.x)), d2 = dist2(M, R);
      if (std::tie(ang, d2) < std::tie(melhor_ang, melhor_d2)) { melhor_ang = ang; melhor_d2 = d2; iv = i; }
    }
  }

  std::vector<V2> novo;
  novo.reserve(n + furo.size() + 2);
  for (size_t i = 0; i <= iv; ++i) novo.push_back(ext[i]);
  for (size_t k = 0; k <= furo.size(); ++k) novo.push_back(furo[(im + k) % furo.size()]);
  for (size_t i = iv; i < n; ++i) novo.push_back(ext[i]);
  ext.swap(novo);
}

bool ear_clipping(std::vector<V2> poly, std::vector<std::array<V2, 3>>& tris) {
  if (poly.size() < 3) return true;
  size_t guard = poly.size() * poly.size() + 16;
  while (poly.size() > 3 && guard-- > 0) {
    bool achou = false;
    size_t m = poly.size();
    for (size_t i = 0; i < m; ++i) {
      size_t prev = (i + m - 1) % m, next = (i + 1) % m;
      const V2 &a = poly[prev], &b = poly[i], &c = poly[next];
      if (cross2(b - a, c - a) <= 0.0) continue;
      bool tem_dentro = false;
      for (size_t j = 0; j < m && !tem_dentro; ++j) {
        if (j == prev || j == i || j == next) continue;
        if (dist2(poly[j], a) <= 1e-24 || dist2(poly[j], b) <= 1e-24 || dist2(poly[j], c) <= 1e-24) continue;
        if (ponto_em_tri(poly[j], a, b, c)) tem_dentro = true;
      }
      if (!tem_dentro) { tris.push_back({a, b, c}); poly.erase(poly.begin() + ptrdiff_t(i)); achou = true; break; }
    }
    if (!achou) return false;
  }
  if (poly.size() == 3 && std::abs(cross2(poly[1] - poly[0], poly[2] - poly[0])) > 0.0)
    tris.push_back({poly[0], poly[1], poly[2]});
  return poly.size() == 3;
}

/// Recorta um triângulo 2D pelos demais semiplanos da caixa de corte e triangula em leque.
void recortar_triangulo_planos(const std::array<V2, 3>& tri, const V3& orig, const V3& u, const V3& v,
                               const std::vector<std::array<double, 4>>& planos, size_t idx_plano,
                               double eps, std::vector<std::array<V2, 3>>& saida) {
  std::vector<V2> poly = {tri[0], tri[1], tri[2]};
  for (size_t j = 0; j < planos.size(); ++j) {
    if (j == idx_plano) continue;
    V3 nj{planos[j][0], planos[j][1], planos[j][2]};
    double a = dot(u, nj), b = dot(v, nj), c = dot(orig, nj) + planos[j][3];
    if (std::hypot(a, b) <= 1e-12) {
      if (c < -eps) return;
      continue;
    }
    std::vector<V2> prox;
    prox.reserve(poly.size() + 2);
    for (size_t k = 0; k < poly.size(); ++k) {
      const V2 &A = poly[k], &B = poly[(k + 1) % poly.size()];
      double da = a * A.x + b * A.y + c, db = a * B.x + b * B.y + c;
      bool in_a = (da >= 0.0), in_b = (db >= 0.0);
      if (in_a) prox.push_back(A);
      if (in_a != in_b) {
        double t = std::clamp(da / (da - db), 0.0, 1.0);
        prox.push_back(A + (B - A) * t);
      }
    }
    double min_d2 = (0.1 * eps) * (0.1 * eps);
    poly.clear();
    for (const V2& p : prox)
      if (poly.empty() || dist2(poly.back(), p) > min_d2) poly.push_back(p);
    if (poly.size() >= 2 && dist2(poly.front(), poly.back()) <= min_d2) poly.pop_back();
    if (poly.size() < 3) return;
  }
  for (size_t k = 1; k + 1 < poly.size(); ++k) {
    if (std::abs(cross2(poly[k] - poly[0], poly[k + 1] - poly[0])) > eps * eps)
      saida.push_back({poly[0], poly[k], poly[k + 1]});
  }
}

bool processar_casca(const VerticeTampa* verts, const std::vector<uint32_t>& tri_indices,
                     const uint32_t* indices, const std::vector<std::array<double, 4>>& planos,
                     size_t idx_plano, double eps, double tol_fech, ResultadoTampa& out) {
  const auto& plano = planos[idx_plano];
  V3 n{plano[0], plano[1], plano[2]};
  V3 ref = (std::abs(n.x) < 0.9) ? V3{1, 0, 0} : V3{0, 1, 0};
  V3 u = cross(n, ref);
  u = u * (1.0 / std::sqrt(dot(u, u)));
  V3 v = cross(u, n);  // cross(u, v) = -n
  V3 orig = n * (-plano[3]);

  std::vector<Seg2D> segs;
  for (uint32_t ti : tri_indices) {
    uint32_t idx[3] = {indices[ti * 3], indices[ti * 3 + 1], indices[ti * 3 + 2]};
    V3 pos[3]; double dist[3]; bool lado[3]; int n_pos = 0;
    for (int k = 0; k < 3; ++k) {
      pos[k] = {verts[idx[k]].pos[0], verts[idx[k]].pos[1], verts[idx[k]].pos[2]};
      dist[k] = dot(pos[k], n) + plano[3];
      lado[k] = (dist[k] >= 0.0);
      n_pos += lado[k] ? 1 : 0;
    }
    if (n_pos == 0 || n_pos == 3) continue;
    V2 pts[2]; int np = 0;
    for (int e = 0; e < 3; ++e) {
      int ia = e, ib = (e + 1) % 3;
      if (lado[ia] == lado[ib]) continue;
      V3 pa = pos[ia], pb = pos[ib]; double da = dist[ia], db = dist[ib];
      if (std::tie(pb.x, pb.y, pb.z) < std::tie(pa.x, pa.y, pa.z)) { std::swap(pa, pb); std::swap(da, db); }
      V3 q = pa + (pb - pa) * std::clamp(da / (da - db), 0.0, 1.0);
      V3 rel = q - orig;
      pts[np++] = {dot(rel, u), dot(rel, v)};
    }
    if (np == 2 && dist2(pts[0], pts[1]) > eps * eps)
      segs.push_back({{pts[0], pts[1]}, {0, 0}, {verts[idx[0]].cor[0], verts[idx[0]].cor[1], verts[idx[0]].cor[2]}});
  }
  if (segs.empty()) return true;

  // Snap de nós em 2D dentro de tol_fech
  size_t n_pts = segs.size() * 2;
  std::vector<std::pair<V2, uint32_t>> pts_ord(n_pts);
  for (size_t i = 0; i < segs.size(); ++i) { pts_ord[2 * i] = {segs[i].p[0], uint32_t(2 * i)}; pts_ord[2 * i + 1] = {segs[i].p[1], uint32_t(2 * i + 1)}; }
  std::sort(pts_ord.begin(), pts_ord.end(), [](const auto& a, const auto& b) { return std::tie(a.first.x, a.first.y, a.second) < std::tie(b.first.x, b.first.y, b.second); });
  DSU dsu_pts(n_pts);
  double tol2 = tol_fech * tol_fech;
  for (size_t i = 0; i < n_pts; ++i)
    for (size_t j = i + 1; j < n_pts && pts_ord[j].first.x - pts_ord[i].first.x <= tol_fech; ++j)
      if (dist2(pts_ord[i].first, pts_ord[j].first) <= tol2) dsu_pts.unir(pts_ord[i].second, pts_ord[j].second);

  std::vector<uint32_t> raiz_para_no(n_pts, UINT32_MAX);
  std::vector<V2> pos_nos;
  for (size_t i = 0; i < n_pts; ++i) {
    uint32_t r = dsu_pts.find(uint32_t(i));
    if (raiz_para_no[r] == UINT32_MAX) { raiz_para_no[r] = uint32_t(pos_nos.size()); pos_nos.push_back(segs[i / 2].p[i % 2]); }
    uint32_t no_id = raiz_para_no[r];
    segs[i / 2].no[i % 2] = no_id; segs[i / 2].p[i % 2] = pos_nos[no_id];
  }
  segs.erase(std::remove_if(segs.begin(), segs.end(), [](const Seg2D& s) { return s.no[0] == s.no[1]; }), segs.end());

  // Divisão de junções em T
  bool dividiu = true;
  for (size_t iter_t = segs.size() + 8; dividiu && iter_t-- > 0;) {
    dividiu = false;
    for (size_t i = 0; i < segs.size() && !dividiu; ++i) {
      uint32_t a = segs[i].no[0], b = segs[i].no[1];
      V2 pa = pos_nos[a], pb = pos_nos[b], ab = pb - pa;
      double len2 = ab.x * ab.x + ab.y * ab.y;
      if (len2 <= tol2) continue;
      for (uint32_t k = 0; k < pos_nos.size(); ++k) {
        if (k == a || k == b) continue;
        const V2& pk = pos_nos[k];
        if (pk.x < std::min(pa.x, pb.x) - tol_fech || pk.x > std::max(pa.x, pb.x) + tol_fech ||
            pk.y < std::min(pa.y, pb.y) - tol_fech || pk.y > std::max(pa.y, pb.y) + tol_fech) continue;
        double t = ((pk.x - pa.x) * ab.x + (pk.y - pa.y) * ab.y) / len2;
        if (t <= 0.0 || t >= 1.0) continue;
        if (dist2(pk, pa + ab * t) < tol2 && dist2(pk, pa) > tol2 && dist2(pk, pb) > tol2) {
          Seg2D novo = segs[i];
          segs[i].no[1] = k; segs[i].p[1] = pk;
          novo.no[0] = k; novo.p[0] = pk;
          segs.push_back(novo); dividiu = true; break;
        }
      }
    }
  }

  // Adendo A4(a): apagar pares de segmentos iguais sem direção
  std::sort(segs.begin(), segs.end(), [](const Seg2D& a, const Seg2D& b) {
    return std::minmax(a.no[0], a.no[1]) < std::minmax(b.no[0], b.no[1]);
  });
  std::vector<Seg2D> segs_unicos;
  for (size_t i = 0; i < segs.size();) {
    auto k = std::minmax(segs[i].no[0], segs[i].no[1]);
    size_t j = i + 1;
    while (j < segs.size() && std::minmax(segs[j].no[0], segs[j].no[1]) == k) ++j;
    if ((j - i) % 2 == 1) segs_unicos.push_back(segs[i]);
    i = j;
  }
  segs.swap(segs_unicos);
  if (segs.empty()) return true;

  // Adendo A4(b, c): contagem de grau par e ordenação angular
  struct Inc { uint32_t seg; uint8_t ext; double ang; };
  std::vector<std::vector<Inc>> adj(pos_nos.size());
  for (uint32_t i = 0; i < segs.size(); ++i) {
    V2 d0 = pos_nos[segs[i].no[1]] - pos_nos[segs[i].no[0]];
    adj[segs[i].no[0]].push_back({i, 0, std::atan2(d0.y, d0.x)});
    adj[segs[i].no[1]].push_back({i, 1, std::atan2(-d0.y, -d0.x)});
  }
  std::vector<std::array<std::pair<uint32_t, uint8_t>, 2>> prox(segs.size());
  for (uint32_t no = 0; no < adj.size(); ++no) {
    auto& inc = adj[no];
    if (inc.empty()) continue;
    if (inc.size() % 2 != 0) return false;
    std::sort(inc.begin(), inc.end(), [](const Inc& a, const Inc& b) { return a.ang < b.ang; });
    size_t offset = 0;
    if (inc.size() > 2) {
      double min_len = std::numeric_limits<double>::infinity();
      for (const auto& it : inc) min_len = std::min(min_len, std::sqrt(dist2(segs[it.seg].p[0], segs[it.seg].p[1])));
      double ang_mid = 0.5 * (inc[0].ang + inc[1].ang), delta = 0.1 * min_len;
      V2 pt{pos_nos[no].x + delta * std::cos(ang_mid), pos_nos[no].y + delta * std::sin(ang_mid)};
      if (!ponto_dentro_par_impar(pt, segs)) offset = 1;
    }
    for (size_t k = 0; k < inc.size(); k += 2) {
      const auto &a = inc[(k + offset) % inc.size()], &b = inc[(k + offset + 1) % inc.size()];
      prox[a.seg][a.ext] = {b.seg, b.ext};
      prox[b.seg][b.ext] = {a.seg, a.ext};
    }
  }

  // Extração de anéis fechados
  std::vector<bool> visitado(segs.size(), false);
  struct Anel { std::vector<V2> pts; double area = 0.0; double max_x = 0.0; int depth = 0; int pai = -1; uint8_t cor[3] = {0, 0, 0}; };
  std::vector<Anel> aneis;
  for (uint32_t s0 = 0; s0 < segs.size(); ++s0) {
    if (visitado[s0]) continue;
    Anel anel;
    for (int c = 0; c < 3; ++c) anel.cor[c] = segs[s0].cor[c];
    uint32_t cur_seg = s0; uint8_t cur_ext = 0;
    while (!visitado[cur_seg]) {
      visitado[cur_seg] = true;
      anel.pts.push_back(segs[cur_seg].p[cur_ext]);
      auto [nx_seg, nx_ext] = prox[cur_seg][1 - cur_ext];
      cur_seg = nx_seg; cur_ext = nx_ext;
    }
    if (anel.pts.size() < 3) continue;
    simplificar_anel(anel.pts, eps);
    if (anel.pts.size() < 3) continue;
    double area2 = 0.0;
    for (size_t i = 0; i < anel.pts.size(); ++i) area2 += cross2(anel.pts[i], anel.pts[(i + 1) % anel.pts.size()]);
    if (std::abs(0.5 * area2) <= eps * eps) continue;
    anel.area = 0.5 * std::abs(area2);
    aneis.push_back(std::move(anel));
  }
  if (aneis.empty()) return true;

  // Classificação par-ímpar dentro da casca e orientação (exterior CCW, furo CW)
  for (size_t i = 0; i < aneis.size(); ++i) {
    double area_pai = std::numeric_limits<double>::infinity();
    for (size_t j = 0; j < aneis.size(); ++j) {
      if (i == j || aneis[j].area <= aneis[i].area) continue;
      if (ponto_em_anel(aneis[i].pts[0], aneis[j].pts)) {
        ++aneis[i].depth;
        if (aneis[j].area < area_pai) { area_pai = aneis[j].area; aneis[i].pai = int(j); }
      }
    }
    double area2 = 0.0;
    for (size_t k = 0; k < aneis[i].pts.size(); ++k)
      area2 += cross2(aneis[i].pts[k], aneis[i].pts[(k + 1) % aneis[i].pts.size()]);
    bool quer_ccw = (aneis[i].depth % 2 == 0);
    if ((quer_ccw && area2 < 0.0) || (!quer_ccw && area2 > 0.0))
      std::reverse(aneis[i].pts.begin(), aneis[i].pts.end());
    aneis[i].max_x = -std::numeric_limits<double>::infinity();
    for (const V2& p : aneis[i].pts) aneis[i].max_x = std::max(aneis[i].max_x, p.x);
  }

  // Triangulação com ponte para furos e checagem de área 1%
  double area_esperada = 0.0, area_tris = 0.0;
  std::vector<std::array<V2, 3>> tris_2d;
  std::vector<std::array<uint8_t, 3>> cores_tris;
  for (size_t i = 0; i < aneis.size(); ++i) {
    if (aneis[i].depth % 2 != 0) { area_esperada -= aneis[i].area; continue; }
    area_esperada += aneis[i].area;
    std::vector<size_t> furos;
    for (size_t j = 0; j < aneis.size(); ++j)
      if (aneis[j].depth % 2 == 1 && aneis[j].pai == int(i)) furos.push_back(j);
    std::sort(furos.begin(), furos.end(), [&](size_t a, size_t b) {
      return std::tie(aneis[a].max_x, a) > std::tie(aneis[b].max_x, b);
    });
    std::vector<V2> poly = aneis[i].pts;
    for (size_t f : furos) conectar_furo(poly, aneis[f].pts);
    size_t ini = tris_2d.size();
    if (!ear_clipping(std::move(poly), tris_2d)) return false;
    for (size_t k = ini; k < tris_2d.size(); ++k) {
      area_tris += 0.5 * std::abs(cross2(tris_2d[k][1] - tris_2d[k][0], tris_2d[k][2] - tris_2d[k][0]));
      cores_tris.push_back({aneis[i].cor[0], aneis[i].cor[1], aneis[i].cor[2]});
    }
  }
  if (std::abs(area_tris - area_esperada) > 0.01 * std::max(area_esperada, eps * eps)) return false;

  // Recorte pelos demais N - 1 planos da caixa (quando N > 1)
  if (planos.size() > 1) {
    std::vector<std::array<V2, 3>> tris_rec;
    std::vector<std::array<uint8_t, 3>> cores_rec;
    for (size_t k = 0; k < tris_2d.size(); ++k) {
      size_t ini = tris_rec.size();
      recortar_triangulo_planos(tris_2d[k], orig, u, v, planos, idx_plano, eps, tris_rec);
      for (size_t m = ini; m < tris_rec.size(); ++m) cores_rec.push_back(cores_tris[k]);
    }
    tris_2d.swap(tris_rec);
    cores_tris.swap(cores_rec);
  }

  // Orientação final, normal = -n e cor * 0.68
  V3 norm_tampa = n * (-1.0);
  float nf[3] = {float(norm_tampa.x), float(norm_tampa.y), float(norm_tampa.z)};
  for (size_t k = 0; k < tris_2d.size(); ++k) {
    V3 p3[3];
    for (int j = 0; j < 3; ++j) p3[j] = orig + u * tris_2d[k][j].x + v * tris_2d[k][j].y;
    if (dot(cross(p3[1] - p3[0], p3[2] - p3[0]), norm_tampa) < 0.0) std::swap(p3[1], p3[2]);
    uint8_t cor_t[4] = {
        uint8_t(std::clamp(int(std::lround(double(cores_tris[k][0]) * 0.68)), 0, 255)),
        uint8_t(std::clamp(int(std::lround(double(cores_tris[k][1]) * 0.68)), 0, 255)),
        uint8_t(std::clamp(int(std::lround(double(cores_tris[k][2]) * 0.68)), 0, 255)), 255};
    uint32_t base_v = uint32_t(out.vertices.size());
    for (int j = 0; j < 3; ++j) {
      out.vertices.push_back({{float(p3[j].x), float(p3[j].y), float(p3[j].z)}, {nf[0], nf[1], nf[2]},
                              {cor_t[0], cor_t[1], cor_t[2], cor_t[3]}});
      out.indices.push_back(base_v + uint32_t(j));
    }
  }
  return true;
}

}  // namespace

ResultadoTampa secao_malha(const VerticeTampa* vertices, size_t n_vertices,
                           const uint32_t* indices, size_t n_indices,
                           const std::vector<std::array<double, 4>>& planos) {
  if (planos.empty() || planos.size() > 6) throw std::invalid_argument("planos: esperado entre 1 e 6 planos");
  std::vector<std::array<double, 4>> ps(planos.size());
  for (size_t i = 0; i < planos.size(); ++i) {
    const auto& p = planos[i];
    for (double x : p) if (!std::isfinite(x)) throw std::invalid_argument("planos: coordenada com NaN ou infinito");
    double comp = std::sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
    if (!(comp >= 1e-9)) throw std::invalid_argument("planos: normal degenerada");
    ps[i] = {p[0] / comp, p[1] / comp, p[2] / comp, p[3] / comp};
  }
  if (n_indices % 3 != 0) throw std::invalid_argument("indices: deve ser múltiplo de 3");
  ResultadoTampa res;
  if (n_vertices == 0 || n_indices == 0) return res;
  for (size_t i = 0; i < n_indices; ++i)
    if (indices[i] >= n_vertices) throw std::invalid_argument("indices: índice fora do intervalo");

  double cmin[3] = {1e30, 1e30, 1e30}, cmax[3] = {-1e30, -1e30, -1e30};
  for (size_t i = 0; i < n_vertices; ++i)
    for (int k = 0; k < 3; ++k) { cmin[k] = std::min(cmin[k], double(vertices[i].pos[k])); cmax[k] = std::max(cmax[k], double(vertices[i].pos[k])); }
  double max_c = std::max({std::abs(cmin[0]), std::abs(cmax[0]), std::abs(cmin[1]), std::abs(cmax[1]), std::abs(cmin[2]), std::abs(cmax[2])});
  double ulp = double(std::nextafter(float(max_c), std::numeric_limits<float>::infinity()) - float(max_c));
  double eps = std::max(1e-5, 4.0 * ulp), tol_fech = 4.0 * eps;

  auto aabb_plano = [&](const std::array<double, 4>& p) {
    double min_d = 1e30, max_d = -1e30;
    for (int m = 0; m < 8; ++m) {
      double d = p[0] * ((m & 1) ? cmax[0] : cmin[0]) + p[1] * ((m & 2) ? cmax[1] : cmin[1]) +
                 p[2] * ((m & 4) ? cmax[2] : cmin[2]) + p[3];
      min_d = std::min(min_d, d); max_d = std::max(max_d, d);
    }
    return std::pair<double, double>{min_d, max_d};
  };
  for (const auto& p : ps)
    if (aabb_plano(p).second < -eps) return res;

  struct CelVert { int64_t qx, qy, qz; uint32_t idx; };
  std::vector<CelVert> cel(n_vertices);
  for (uint32_t i = 0; i < n_vertices; ++i)
    cel[i] = {std::llround(vertices[i].pos[0] / eps), std::llround(vertices[i].pos[1] / eps), std::llround(vertices[i].pos[2] / eps), i};
  auto cmp_cel = [](const CelVert& a, const CelVert& b) { return std::tie(a.qx, a.qy, a.qz, a.idx) < std::tie(b.qx, b.qy, b.qz, b.idx); };
  std::sort(cel.begin(), cel.end(), cmp_cel);

  DSU dsu(n_vertices);
  for (size_t i = 0; i < cel.size(); ++i) {
    uint32_t vi = cel[i].idx;
    for (int64_t dx = -1; dx <= 1; ++dx)
      for (int64_t dy = -1; dy <= 1; ++dy)
        for (int64_t dz = -1; dz <= 1; ++dz) {
          CelVert alvo{cel[i].qx + dx, cel[i].qy + dy, cel[i].qz + dz, 0};
          for (auto it = std::lower_bound(cel.begin(), cel.end(), alvo, cmp_cel);
               it != cel.end() && it->qx == alvo.qx && it->qy == alvo.qy && it->qz == alvo.qz; ++it) {
            uint32_t vj = it->idx;
            if (vj > vi && std::abs(double(vertices[vi].pos[0]) - vertices[vj].pos[0]) <= eps &&
                std::abs(double(vertices[vi].pos[1]) - vertices[vj].pos[1]) <= eps &&
                std::abs(double(vertices[vi].pos[2]) - vertices[vj].pos[2]) <= eps)
              dsu.unir(vi, vj);
          }
        }
  }
  size_t n_tris = n_indices / 3;
  for (size_t t = 0; t < n_tris; ++t) { dsu.unir(indices[t * 3], indices[t * 3 + 1]); dsu.unir(indices[t * 3], indices[t * 3 + 2]); }

  std::vector<uint32_t> raiz_para_casca(n_vertices, UINT32_MAX);
  std::vector<std::vector<uint32_t>> cascas;
  for (uint32_t t = 0; t < n_tris; ++t) {
    uint32_t r = dsu.find(indices[t * 3]);
    if (raiz_para_casca[r] == UINT32_MAX) { raiz_para_casca[r] = uint32_t(cascas.size()); cascas.emplace_back(); }
    cascas[raiz_para_casca[r]].push_back(t);
  }
  for (size_t pi = 0; pi < ps.size(); ++pi) {
    auto [min_d, max_d] = aabb_plano(ps[pi]);
    if (min_d > eps || max_d < -eps) continue;
    for (const auto& c : cascas)
      if (!processar_casca(vertices, c, indices, ps, pi, eps, tol_fech, res)) ++res.cascas_descartadas;
  }
  return res;
}

}  // namespace obim
