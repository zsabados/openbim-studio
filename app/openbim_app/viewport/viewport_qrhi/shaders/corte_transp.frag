// SPDX-License-Identifier: AGPL-3.0-or-later
#version 440
layout(location = 0) in vec4 v_color;
layout(location = 1) in vec3 v_pos;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 1) uniform alfa_buf {
    vec4 alfa;
} ubuf_t;
layout(std140, binding = 2) uniform corte_buf {
    vec4 planos[6];
} ubuf_c;
void main()
{
    for (int i = 0; i < 6; ++i) {
        if (dot(ubuf_c.planos[i].xyz, v_pos) + ubuf_c.planos[i].w < 0.0)
            discard;
    }
    fragColor = vec4(v_color.rgb, ubuf_t.alfa.x);
}
