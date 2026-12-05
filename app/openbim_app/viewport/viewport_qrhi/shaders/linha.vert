// SPDX-License-Identifier: AGPL-3.0-or-later
#version 440
layout(location = 0) in vec3 position;
layout(location = 1) in vec3 color;
layout(location = 0) out vec3 v_color;
layout(std140, binding = 0) uniform buf {
    mat4 mvp;
    vec4 luz;
} ubuf;
void main()
{
    v_color = color;
    gl_Position = ubuf.mvp * vec4(position, 1.0);
}
