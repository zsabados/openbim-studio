# Componentes de terceiros

Licença do projeto: AGPL-3.0-or-later

Nenhum código de terceiros foi copiado para o repositório até agora (2026-10-10).

| Componente | Versão | Licença SPDX | Origem | Arquivos | Atribuição |
|---|---|---|---|---|---|
| (nenhum copiado) | | | | | |

## Fontes (copiadas para o repositório, 2026-12-18, com ok do PO)
| Fonte | Versão | Licença SPDX | Origem | Arquivos | SHA-256 |
|---|---|---|---|---|---|
| Inter | 4.1 | OFL-1.1 | https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip (`extras/ttf/`) | `app/openbim_app/recursos/fontes/Inter-{Regular,Medium,SemiBold,Bold}.ttf` | ver lista abaixo |
| JetBrains Mono | 2.304 | OFL-1.1 | https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip (`fonts/ttf/`) | `app/openbim_app/recursos/fontes/JetBrainsMono-{Regular,Medium,SemiBold}.ttf` | ver lista abaixo |

Texto da licença e avisos de copyright: `LICENSES/OFL-1.1.txt` (também copiado para `licenses/` nos pacotes). Arquivos sem modificação.

SHA-256: Inter-Regular `40d692fce188e4471e2b3cba937be967878f631ad3ebbbdcd587687c7ebe0c82`, Inter-Medium `97ad806f526e41546d46365bb3a393145f75b7b1568913db74549ad8b8dba872`, Inter-SemiBold `78a843fade9d4612a5567302fb595b56976eb5fcebf4fea5a5912d638bafcde3`, Inter-Bold `288316099b1e0a47a4716d159098005eef7c0066921f34e3200393dbdb01947f`, JetBrainsMono-Regular `a0bf60ef0f83c5ed4d7a75d45838548b1f6873372dfac88f71804491898d138f`, JetBrainsMono-Medium `31c92d01a8a08528b718a43addf0ad3df0af2ca4b7b3290a452f70f358e14d3d`, JetBrainsMono-SemiBold `1b3bfa1ed5665a4ce3f9feb68d2d4e40e70bf8b4b7d9a3edd418f321b4e166a0`.

## Distribuídos nos pacotes (não copiados para o repositório)
O instalador e o AppImage levam centenas de pacotes de terceiros (Python, Qt, OCCT, IfcOpenShell e dependências). A lista exata, com versão e licença, é gerada do ambiente: `licenses/INVENTARIO.md` dentro de cada pacote e `license-inventory.md` no artefato do CI. A tabela gerada pelo CI (`license-inventory.md`, no artefato de cada execução) lista cada pacote com versão e licença SPDX; o texto das licenças que exigem aviso está em [packaging/licenses-texts/](packaging/licenses-texts/). Código copiado para o repositório entra na tabela acima.

### Compilado dentro do módulo `obimcore` ou usado só como cabeçalho (só nos pacotes)
| Componente | Versão | Licença SPDX | Origem | Atribuição |
|---|---|---|---|---|
| nanobind | 3.1.0 | BSD-3-Clause | pacote conda-forge `nanobind` (só no ambiente de desenvolvimento) | Aviso de copyright em `licenses/nanobind-BSD-3-Clause.txt` (AppImage e instalador); texto em `packaging/licenses-texts/nanobind-BSD-3-Clause.txt`. Compilado dentro de `_obimcore`; não foi copiado para o repositório. |
| tsl::robin_map (vem dentro do nanobind) | versão embutida no nanobind 3.1.0 | MIT | `nanobind/ext/robin_map` do pacote conda-forge `nanobind` | Aviso de copyright em `licenses/tsl-robin-map-MIT.txt` (AppImage e instalador); texto em `packaging/licenses-texts/tsl-robin-map-MIT.txt`. Compilado dentro de `_obimcore`. |
| Eigen, Boost (só cabeçalhos na compilação) | do ambiente de desenvolvimento | MPL-2.0, BSL-1.0 | pacotes conda-forge | Não vão no módulo como biblioteca; o Eigen consta em `licenses/INVENTARIO.md` e `licenses/pacotes/`. |
| shapely | 2.2.0 | BSD-3-Clause | pacote conda-forge `shapely` (travado em `environment.linux-64.lock` e `environment.win-64.lock`) | Validação, união e divisão 2D de pisos e cômodos; distribuído nos pacotes, não copiado para o repositório. |

### Runtimes da Microsoft (somente no instalador Windows)
`ucrt` (Universal CRT do Windows SDK 10), `vc14_runtime` e `vcomp14` (runtimes do Visual C++ 2015-2022) são DLLs proprietárias que a Microsoft permite **redistribuir** junto de programas, e todo programa em C++ no Windows as leva. Aceitas por exceção nomeada e amarrada à versão em `scripts/license_inventory.py` (decidido em 2026-10-11). Condição: distribuir só como estão, sem modificar, e manter os arquivos de licença em `licenses/pacotes/`. Não é parecer jurídico. O MKL da Intel (licença proprietária) **não** entra: o ambiente de runtime usa OpenBLAS.

## Corpus público de modelos de teste (`corpus/lista.json`)
| Fonte | Licença | Origem | Atribuição |
|---|---|---|---|
| buildingSMART Sample-Test-Files (11 modelos) | CC-BY-4.0 | https://github.com/buildingSMART/Sample-Test-Files (commit `80d976a9`) | (C) buildingSMART International Ltd., CC BY 4.0 |
| bim-whale-ifc-samples (6 modelos) | MIT | https://github.com/andrewisen/bim-whale-ifc-samples (commit `595fa90e`) | Copyright (c) 2020 Andre "MG" Wisen |
| KIT IFC Examples (3 modelos, somente download local fora do git) | KIT ("unrestricted use") | https://www.ifcwiki.org/index.php?title=KIT_IFC_Examples (acesso 2026-11-14) | Institute for Automation and Applied Informatics (IAI) / Karlsruhe Institute of Technology (KIT) |

