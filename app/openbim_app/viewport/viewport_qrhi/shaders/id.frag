// SPDX-License-Identifier: AGPL-3.0-or-later
#version 440
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 mvp;
    uvec4 faixa;
} ubuf;
// faixas ordenadas por triângulo inicial: x = 1º triângulo, y = nº de triângulos, z = índice do candidato + 1
layout(std430, binding = 1) readonly buffer Faixas { uvec4 f[]; } faixas;
void main()
{
    uint lo = ubuf.faixa.x, hi = ubuf.faixa.y, pid = uint(gl_PrimitiveID);
    while (lo < hi) { // 1º elemento com início > pid
        uint m = (lo + hi) >> 1;
        if (faixas.f[m].x <= pid) lo = m + 1; else hi = m;
    }
    if (lo == ubuf.faixa.x) discard;
    uvec4 r = faixas.f[lo - 1];
    if (pid >= r.x + r.y) discard; // triângulo de peça que não é candidata
    fragColor = vec4(float((r.z >> 16) & 255u) / 255.0, float((r.z >> 8) & 255u) / 255.0, float(r.z & 255u) / 255.0, 1.0);
}
