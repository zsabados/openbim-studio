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

#include "preludio.h"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <iterator>
#include <limits>
#include <stdexcept>
#include <utility>
#include <vector>

namespace obim::visib {
namespace {

constexpr int64_t kMaxI31 = int64_t{1} << 31;

inline void ordenar3(int64_t& a, int64_t& b, int64_t& c) noexcept {
    if (a > b) std::swap(a, b);
    if (b > c) std::swap(b, c);
    if (a > b) std::swap(a, b);
}

inline uint64_t hash_trio(int64_t s0, int64_t s1, int64_t s2) noexcept {
    uint64_t h = static_cast<uint64_t>(s0) * 0x9e3779b97f4a7c15ULL;
    h ^= static_cast<uint64_t>(s1) * 0xbf58476d1ce4e5b9ULL;
    h ^= static_cast<uint64_t>(s2) * 0x94d049bb133111ebULL;
    h ^= h >> 33;
    h *= 0xff51afd7ed558ccdULL;
    h ^= h >> 33;
    return h;
}

}  // namespace

std::vector<int64_t> dedup_triangulos(View2D<int64_t> Tw) {
    if (Tw.n1 != 3) {
        throw std::invalid_argument("Tw deve ter 3 colunas");
    }
    if (Tw.n0 < 0 || Tw.n0 > kMaxI31) {
        throw std::invalid_argument("numero de linhas de Tw excede o limite");
    }
    const int64_t m = Tw.n0;
    if (m == 0) {
        return {};
    }

    size_t cap = 8;
    const size_t min_cap = static_cast<size_t>(m) * 2ULL;
    while (cap < min_cap) {
        cap <<= 1;
    }
    std::vector<int64_t> tabela(cap, -1);
    const size_t mask = cap - 1ULL;

    std::vector<int64_t> keep;
    keep.reserve(static_cast<size_t>(m));

    for (int64_t i = 0; i < m; ++i) {
        const int64_t a = Tw(i, 0);
        const int64_t b = Tw(i, 1);
        const int64_t c = Tw(i, 2);
        if (a < 0 || b < 0 || c < 0) {
            throw std::out_of_range("indice de vertice negativo em Tw");
        }
        if (a == b || b == c || a == c) {
            continue;
        }
        int64_t s0 = a, s1 = b, s2 = c;
        ordenar3(s0, s1, s2);
        size_t pos = static_cast<size_t>(hash_trio(s0, s1, s2)) & mask;
        while (true) {
            const int64_t prev = tabela[pos];
            if (prev < 0) {
                tabela[pos] = i;
                keep.push_back(i);
                break;
            }
            int64_t p0 = Tw(prev, 0);
            int64_t p1 = Tw(prev, 1);
            int64_t p2 = Tw(prev, 2);
            ordenar3(p0, p1, p2);
            if (p0 == s0 && p1 == s1 && p2 == s2) {
                break;
            }
            pos = (pos + 1ULL) & mask;
        }
    }
    return keep;
}

AgruparArestasOut agrupar_arestas(View2D<int64_t> Tw_ok, int64_t nP) {
    if (Tw_ok.n1 != 3) {
        throw std::invalid_argument("Tw_ok deve ter 3 colunas");
    }
    if (nP < 1 || nP > kMaxI31) {
        throw std::invalid_argument("nP deve estar entre 1 e 2**31");
    }
    if (Tw_ok.n0 < 0) {
        throw std::invalid_argument("numero de linhas de Tw_ok invalido");
    }
    const int64_t nt = Tw_ok.n0;
    AgruparArestasOut out;
    if (nt == 0) {
        return out;
    }

    if (static_cast<uint64_t>(nt) > std::numeric_limits<size_t>::max() / 3ULL) {
        throw std::invalid_argument("numero de arestas excede o limite");
    }
    const size_t ne = static_cast<size_t>(nt) * 3ULL;
    const uint64_t stride_p = static_cast<uint64_t>(nP) + 1ULL;

    struct Item {
        uint64_t chave;
        int64_t fid;
    };
    std::vector<Item> buf_a(ne);
    uint64_t max_chave = 0;

    size_t w = 0;
    for (int64_t f = 0; f < nt; ++f) {
        const int64_t v0 = Tw_ok(f, 0);
        const int64_t v1 = Tw_ok(f, 1);
        const int64_t v2 = Tw_ok(f, 2);
        if (v0 < 0 || v0 >= nP || v1 < 0 || v1 >= nP || v2 < 0 || v2 >= nP) {
            throw std::out_of_range("indice de vertice fora dos limites [0, nP)");
        }
        const int64_t e0a = (v0 < v1) ? v0 : v1, e0b = (v0 < v1) ? v1 : v0;
        const int64_t e1a = (v1 < v2) ? v1 : v2, e1b = (v1 < v2) ? v2 : v1;
        const int64_t e2a = (v2 < v0) ? v2 : v0, e2b = (v2 < v0) ? v0 : v2;

        const uint64_t c0 = static_cast<uint64_t>(e0a) * stride_p + static_cast<uint64_t>(e0b);
        const uint64_t c1 = static_cast<uint64_t>(e1a) * stride_p + static_cast<uint64_t>(e1b);
        const uint64_t c2 = static_cast<uint64_t>(e2a) * stride_p + static_cast<uint64_t>(e2b);

        buf_a[w++] = {c0, f};
        buf_a[w++] = {c1, f};
        buf_a[w++] = {c2, f};
        if (c0 > max_chave) max_chave = c0;
        if (c1 > max_chave) max_chave = c1;
        if (c2 > max_chave) max_chave = c2;
    }

    Item* src = buf_a.data();
    std::vector<Item> buf_b;
    Item* dst = nullptr;

    constexpr unsigned kBits = 11;
    constexpr size_t kBuckets = size_t{1} << kBits;
    constexpr uint64_t kMask = kBuckets - 1ULL;
    size_t count[kBuckets];

    for (unsigned shift = 0; shift < 64 && (max_chave >> shift) != 0ULL; shift += kBits) {
        std::fill(std::begin(count), std::end(count), size_t{0});
        for (size_t i = 0; i < ne; ++i) {
            ++count[static_cast<size_t>((src[i].chave >> shift) & kMask)];
        }
        bool unico_balde = false;
        size_t pos = 0;
        for (size_t b = 0; b < kBuckets; ++b) {
            const size_t c = count[b];
            if (c == ne) {
                unico_balde = true;
                break;
            }
            count[b] = pos;
            pos += c;
        }
        if (unico_balde) {
            continue;
        }
        if (buf_b.empty()) {
            buf_b.resize(ne);
            dst = buf_b.data();
        }
        for (size_t i = 0; i < ne; ++i) {
            const Item& item = src[i];
            const size_t b = static_cast<size_t>((item.chave >> shift) & kMask);
            dst[count[b]++] = item;
        }
        std::swap(src, dst);
    }

    int64_t n_m1 = 0;
    int64_t n_m2 = 0;
    for (size_t i = 0; i < ne;) {
        const uint64_t ch = src[i].chave;
        size_t j = i + 1;
        while (j < ne && src[j].chave == ch) {
            ++j;
        }
        if (j - i == 2) {
            ++n_m2;
        } else {
            ++n_m1;
        }
        i = j;
    }

    const size_t total = static_cast<size_t>(n_m1 + n_m2);
    out.ea.resize(total);
    out.eb.resize(total);
    out.f1.resize(static_cast<size_t>(n_m2));
    out.f2.resize(static_cast<size_t>(n_m2));
    out.n_m1 = n_m1;

    size_t p1 = 0;
    size_t p2 = static_cast<size_t>(n_m1);
    size_t k2 = 0;
    for (size_t i = 0; i < ne;) {
        const uint64_t ch = src[i].chave;
        size_t j = i + 1;
        while (j < ne && src[j].chave == ch) {
            ++j;
        }
        const int64_t lo = static_cast<int64_t>(ch / stride_p);
        const int64_t hi = static_cast<int64_t>(ch % stride_p);
        if (j - i == 2) {
            out.ea[p2] = lo;
            out.eb[p2] = hi;
            out.f1[k2] = src[i].fid;
            out.f2[k2] = src[i + 1].fid;
            ++p2;
            ++k2;
        } else {
            out.ea[p1] = lo;
            out.eb[p1] = hi;
            ++p1;
        }
        i = j;
    }
    return out;
}

}  // namespace obim::visib
