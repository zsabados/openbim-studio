// SPDX-License-Identifier: AGPL-3.0-or-later
#version 440
layout(location = 0) in vec4 v_color;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 1) uniform alfa_buf {
    vec4 alfa;
} ubuf_t;
void main()
{
    fragColor = vec4(v_color.rgb, ubuf_t.alfa.x);
}
