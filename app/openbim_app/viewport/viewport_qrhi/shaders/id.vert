// SPDX-License-Identifier: AGPL-3.0-or-later
#version 440
layout(location = 0) in vec3 position;
layout(std140, binding = 0) uniform buf {
    mat4 mvp;
    uvec4 faixa; // x, y: intervalo [x, y) das faixas deste lote em `faixas`
} ubuf;
void main()
{
    gl_Position = ubuf.mvp * vec4(position, 1.0);
}
