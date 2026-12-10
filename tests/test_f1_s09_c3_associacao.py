# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do cartao F1-S09-C3: associacao de arquivos no instalador Windows."""
from pathlib import Path
import re

RAIZ = Path(__file__).resolve().parents[1]
NSI = RAIZ / "packaging/windows/openbim-studio.nsi"
TEST_SH = RAIZ / "packaging/windows/test_installer.sh"


def _secoes_nsi():
    texto = NSI.read_text(encoding="utf-8")
    m_inst = re.search(r'Section "OpenBIM Studio"(.*?)SectionEnd', texto, re.S)
    m_un = re.search(r'Section "Uninstall"(.*?)SectionEnd', texto, re.S)
    assert m_inst and m_un
    return texto, m_inst.group(1), m_un.group(1)


def test_instalador_por_usuario_registra_progid_e_comando_com_aspas():
    texto, inst, _ = _secoes_nsi()
    assert "RequestExecutionLevel user" in texto
    assert "HKLM" not in texto
    assert 'WriteRegStr HKCU "Software\\Classes\\OpenBIM.Studio" ""' in inst
    assert 'WriteRegStr HKCU "Software\\Classes\\OpenBIM.Studio\\DefaultIcon" "" "$INSTDIR\\app\\openbim-studio.ico,0"' in inst
    assert 'WriteRegStr HKCU "Software\\Classes\\OpenBIM.Studio\\shell\\open" "FriendlyAppName" "OpenBIM Studio"' in inst
    # Mesmo lancador dos atalhos com "%1" entre aspas
    assert '"$INSTDIR\\env\\pythonw.exe" \'-I "$INSTDIR\\app\\OpenBIM-Studio.pyw"\'' in inst
    assert (
        'WriteRegStr HKCU "Software\\Classes\\OpenBIM.Studio\\shell\\open\\command" "" '
        '\'"$INSTDIR\\env\\pythonw.exe" -I "$INSTDIR\\app\\OpenBIM-Studio.pyw" "%1"\''
    ) in inst


def test_obim_padrao_e_ifc_apenas_abrir_com():
    _, inst, _ = _secoes_nsi()
    assert 'WriteRegStr HKCU "Software\\Classes\\.obim" "" "OpenBIM.Studio"' in inst
    assert 'WriteRegNone HKCU "Software\\Classes\\.ifc\\OpenWithProgids" "OpenBIM.Studio"' in inst
    # Nunca muda o programa padrao de .ifc
    assert not re.search(r'WriteReg\w*\s+HKCU\s+"Software\\Classes\\.ifc"\s+""', inst)


def test_shell_notificado_na_instalacao_e_desinstalacao():
    _, inst, uninst = _secoes_nsi()
    chamada = "System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'"
    assert chamada in inst
    assert chamada in uninst


def test_desinstalador_remove_so_o_que_criou():
    _, _, uninst = _secoes_nsi()
    # .obim so se ainda apontar para OpenBIM.Studio
    assert 'ReadRegStr $0 HKCU "Software\\Classes\\.obim" ""' in uninst
    assert 'StrCmp $0 "OpenBIM.Studio"' in uninst
    assert 'DeleteRegValue HKCU "Software\\Classes\\.obim" ""' in uninst
    assert 'DeleteRegKey /ifempty HKCU "Software\\Classes\\.obim"' in uninst
    # .ifc: remove apenas a entrada em OpenWithProgids e usa /ifempty
    assert 'DeleteRegValue HKCU "Software\\Classes\\.ifc\\OpenWithProgids" "OpenBIM.Studio"' in uninst
    assert 'DeleteRegKey /ifempty HKCU "Software\\Classes\\.ifc\\OpenWithProgids"' in uninst
    assert 'DeleteRegKey /ifempty HKCU "Software\\Classes\\.ifc"' in uninst
    assert not re.search(r'DeleteRegKey\s+HKCU\s+"Software\\Classes\\.ifc"', uninst)
    assert not re.search(r'DeleteRegKey\s+HKCU\s+"Software\\Classes\\.obim"', uninst)
    assert 'DeleteRegKey HKCU "Software\\Classes\\OpenBIM.Studio"' in uninst


def test_ci_test_installer_confere_registro_e_desinstalacao():
    sh = TEST_SH.read_text(encoding="utf-8")
    assert "HKCU\\Software\\Classes\\.obim" in sh
    assert "HKCU\\Software\\Classes\\OpenBIM.Studio\\DefaultIcon" in sh
    assert "HKCU\\Software\\Classes\\OpenBIM.Studio\\shell\\open\\command" in sh
    assert "HKCU\\Software\\Classes\\.ifc\\OpenWithProgids" in sh
    assert 'OutroPrograma.ifc' in sh
    assert '"%1"' in sh
