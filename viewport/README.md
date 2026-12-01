# viewport

Atalhos de desenvolvimento. O codigo de verdade mora fora daqui.

- `app/openbim_app/viewport/`: viewport com `QRhiWidget`, camera, selecao por clique, carregador e abertura de IFC em processo auxiliar. Ver o `README.md` da pasta.
- `geometria/obim_geometria/`: geometria pura, com `processo_malhas.py`, `malha_ifc.py` e o formato das malhas.
- `viewport/`: so os atalhos `viewport_qrhi/` e `formato_malha.py`, que poem `app/` e `geometria/` no caminho e reexportam o modulo real.

Os testes ficam em `tests/`.
