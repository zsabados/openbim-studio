// SPDX-License-Identifier: AGPL-3.0-or-later
#version 440
layout(location = 0) in vec3 position;
layout(location = 1) in vec3 normal;
layout(location = 0) out vec4 v_color;
layout(location = 1) out vec3 v_pos;
layout(std140, binding = 0) uniform buf {
    mat4 mvp;
    vec4 luz;   // direção da câmera, no mundo
    vec4 cor;   // rgb; a = 1 pinta chapado (contorno), a = 0 sombreia como malha.vert (preenchimento)
    vec4 desloc; // xy: deslocamento em NDC (contorno = peça deslocada alguns pixels)
} ubuf;
void main()
{
    float k = 0.35 + 0.65 * abs(dot(normalize(normal), ubuf.luz.xyz));
    v_color = vec4(ubuf.cor.rgb * mix(k, 1.0, ubuf.cor.a), 1.0);
    v_pos = position;
    gl_Position = ubuf.mvp * vec4(position, 1.0);
    gl_Position.xy += ubuf.desloc.xy * gl_Position.w;
}
