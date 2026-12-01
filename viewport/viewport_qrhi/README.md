<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# viewport_qrhi

Atalhos de desenvolvimento. O codigo mora em `app/openbim_app/viewport/viewport_qrhi/` (viewport, camera, cubo_rhi, carregador, selecao, foto_arquivo, __main__).

A geometria e o formato das malhas ficam em `geometria/obim_geometria/` (`processo_malhas.py`, `malha_ifc.py`).

Os shaders `.qsb` e o GLSL ficam em `app/openbim_app/viewport/viewport_qrhi/shaders/`.

Rodar (precisa de tela): `cd viewport && python -m viewport_qrhi [--api opengl|vulkan]`.

Controles: arrasto esquerdo orbita, meio ou Shift+esquerdo move, roda aproxima e afasta.
