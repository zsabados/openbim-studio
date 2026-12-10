#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Teste do instalador no CI (ADR-005 teste 7): instala em silêncio, confere arquivos e licenças,
# abre o app isolado (--selftest) com variáveis de ambiente "sujas", troca uma DLL do Qt, instala por cima,
# confirma que a desinstalação preserva arquivos do usuário e não deixa sobras.
# Uso: test_installer.sh INSTALADOR.exe PASTA_DESTINO_WINDOWS (sem espaços: o /D= do NSIS não aceita)
set -u
# O bash do Git for Windows converte argumentos como /S em caminhos; o NSIS precisa recebê-los como estão.
export MSYS2_ARG_CONV_EXCL="*"
EXE="$1"; DEST="$2"
D="$(cygpath -u "$DEST")"
falha() { echo "FALHA: $*"; exit 1; }
passo() { echo "==> $(date +%H:%M:%S) $*"; }

instalar() {  # $1 = pasta de destino (padrão: $DEST)
  local alvo="${1:-$DEST}" t0=$(date +%s)
  "$EXE" /S "/D=$alvo" &
  local pid=$! t=0
  while kill -0 "$pid" 2>/dev/null; do
    sleep 15; t=$((t + 15))
    echo "   ${t}s: destino $(du -sm "$(cygpath -u "$alvo")" 2>/dev/null | cut -f1) MB"
    [ "$t" -ge 420 ] && { kill "$pid" 2>/dev/null; falha "instalador não terminou em ${t}s"; }
  done
  wait "$pid" || falha "instalador saiu com código $?"
  local dur=$(( $(date +%s) - t0 ))
  echo "   instalação levou ${dur}s"
  [ "$dur" -le 300 ] || falha "instalação levou ${dur}s (meta: até 300 s)"
}

selftest() {  # $1 = rótulo; ambiente sujo e Python isolado (-I), como o atalho
  local t0=$(date +%s) out dur
  out="$(timeout 120 env -i SYSTEMROOT="$SYSTEMROOT" TEMP="$TEMP" QT_QPA_PLATFORM=offscreen OPENBIM_SEM_DIALOGO=1 \
        OPENBIM_LOG_DIR="$TEMP/openbim-selftest-logs" \
        PYTHONPATH='C:\nao-existe' PYTHONHOME='C:\nao-existe' PYTHONUSERBASE='C:\nao-existe' \
        "$D/env/python.exe" -I "$D/app/OpenBIM-Studio.pyw" --selftest 2>&1)"
  dur=$(( $(date +%s) - t0 ))
  todo="$(printf "%s" "$out" | tr -d '\r')"
  out="$(printf "%s" "$todo" | tail -n 1)"
  if [ "$out" != "OK" ]; then echo "--- saída completa do selftest ---"; printf "%s\n" "$todo" | tail -n 40; cat "$TEMP"/openbim-selftest-logs/*.log 2>/dev/null | tail -n 40; fi
  echo "   $1: '$out' em ${dur}s"
  [ "$out" = "OK" ] || falha "$1: selftest não imprimiu OK"
  [ "$dur" -le 10 ] || falha "$1: abriu em ${dur}s (meta: até 10 s)"
}

limpar_ifc_teste=0
if ! reg query 'HKCU\Software\Classes\.ifc' /ve >/dev/null 2>&1; then
  reg add 'HKCU\Software\Classes\.ifc' /ve /t REG_SZ /d 'OutroPrograma.ifc' /f >/dev/null
  limpar_ifc_teste=1
fi
limpar_ifc_openwith=0
if ! reg query 'HKCU\Software\Classes\.ifc\OpenWithProgids' /v 'OutroPrograma.ifc' >/dev/null 2>&1; then
  reg add 'HKCU\Software\Classes\.ifc\OpenWithProgids' /v 'OutroPrograma.ifc' /t REG_NONE /f >/dev/null
  limpar_ifc_openwith=1
fi

passo "pasta que já tem arquivos de outra coisa: nada pode ser apagado"
DEST_OCUPADA="${DEST}-ocupada"; DO="$(cygpath -u "$DEST_OCUPADA")"
mkdir -p "$DO/app" "$DO/env" && echo "do usuario" > "$DO/app/meu.txt" && echo "do usuario" > "$DO/env/meu.txt"
instalar "$DEST_OCUPADA"
[ -f "$DO/app/meu.txt" ] && [ -f "$DO/env/meu.txt" ] || falha "o instalador apagou arquivo do usuário numa pasta já ocupada"
[ -f "$DO/OpenBIM Studio/app/OpenBIM-Studio.pyw" ] || falha "não instalou na subpasta 'OpenBIM Studio' da pasta ocupada"
rm -rf "$DO"

passo "instalando em $DEST"
instalar
passo "conteúdo instalado"
for f in app/OpenBIM-Studio.pyw Uninstall.exe LGPL-COMO-TROCAR.md FONTES.md licenses/AGPL-3.0-or-later.txt \
         licenses/LGPL-3.0.txt licenses/LGPL-2.1.txt licenses/GPL-3.0.txt licenses/OCCT-exception-1.0.txt \
         licenses/INVENTARIO.md licenses/REMOVIDOS.md env/python.exe env/Library/bin/Qt6Core.dll; do
  [ -f "$D/$f" ] || falha "faltou $f"
done
grep -rqi "GNU LESSER GENERAL PUBLIC LICENSE" "$D/licenses/pacotes" || falha "sem texto da LGPL em licenses/pacotes"
ach=$(find "$D/env" \( -iname 'avcodec*' -o -iname 'avformat*' -o -iname 'x264*' -o -iname 'x265*' -o -iname 'vtk*.dll' -o -iname 'TKIVtk*' -o -iname 'mkl*.dll' \) -not -path '*/conda-meta/*' | head -n 5)
[ -z "$ach" ] || falha "achou arquivo podado: $ach"

passo "associação de arquivos no registro"
reg query 'HKCU\Software\Classes\.obim' /ve | grep -q 'OpenBIM\.Studio' || falha ".obim não aponta para OpenBIM.Studio"
reg query 'HKCU\Software\Classes\OpenBIM.Studio\DefaultIcon' /ve | grep -qi 'openbim-studio\.ico,0' || falha "DefaultIcon sem openbim-studio.ico"
cmd_reg="$(reg query 'HKCU\Software\Classes\OpenBIM.Studio\shell\open\command' /ve)" || falha "faltou shell\\open\\command"
printf '%s\n' "$cmd_reg" | grep -qi 'pythonw\.exe' || falha "command sem pythonw.exe"
printf '%s\n' "$cmd_reg" | grep -q -- '-I' || falha "command sem -I"
printf '%s\n' "$cmd_reg" | grep -q 'OpenBIM-Studio\.pyw' || falha "command sem OpenBIM-Studio.pyw"
printf '%s\n' "$cmd_reg" | grep -q '"%1"' || falha 'command sem "%1" entre aspas'
reg query 'HKCU\Software\Classes\.ifc\OpenWithProgids' /v 'OpenBIM.Studio' >/dev/null || falha "faltou OpenWithProgids para .ifc"
if [ "$limpar_ifc_openwith" -eq 1 ]; then
  reg query 'HKCU\Software\Classes\.ifc\OpenWithProgids' /v 'OutroPrograma.ifc' >/dev/null 2>&1 || falha "instalador apagou OpenWithProgids alheio de .ifc"
fi
if [ "$limpar_ifc_teste" -eq 1 ]; then
  reg query 'HKCU\Software\Classes\.ifc' /ve | grep -q 'OutroPrograma\.ifc' || falha "instalador alterou associação padrão de .ifc"
elif reg query 'HKCU\Software\Classes\.ifc' /ve 2>/dev/null | grep -q 'OpenBIM\.Studio'; then
  falha "instalador mudou programa padrão de .ifc para OpenBIM.Studio"
fi

passo "abrindo o app (isolado, com variáveis de ambiente sujas)"
selftest "primeira abertura"

passo "reinstalar com o programa aberto: recusa, sem apagar nada"
"$D/env/python.exe" -I -c "import time; time.sleep(180)" &
aberto=$!
sleep 3
"$EXE" /S "/D=$DEST" &
pid=$!; wait "$pid"; rc=$?
kill "$aberto" 2>/dev/null; wait "$aberto" 2>/dev/null
[ "$rc" -ne 0 ] || falha "o instalador seguiu em frente com o programa aberto"
[ -f "$D/app/OpenBIM-Studio.pyw" ] && [ -f "$D/env/python.exe" ] || falha "a recusa apagou arquivos da instalação"
sleep 2
selftest "depois da recusa"

selftest_pythonw() {  # o atalho usa pythonw.exe (sem janela de texto): o registro de erros tem de funcionar sem console
  local logdir logw rc
  logdir="$(mktemp -d)"; logw="$(cygpath -w "$logdir")"
  timeout 120 env -i SYSTEMROOT="$SYSTEMROOT" TEMP="$TEMP" QT_QPA_PLATFORM=offscreen OPENBIM_LOG_DIR="$logw" OPENBIM_SEM_DIALOGO=1 \
        "$D/env/pythonw.exe" -I "$D/app/OpenBIM-Studio.pyw" --selftest; rc=$?
  [ "$rc" -eq 0 ] || falha "pythonw --selftest saiu com código $rc"
  grep -q "selftest OK" "$logdir/openbim.log" || falha "pythonw: o registro não tem 'selftest OK' ($(ls "$logdir" | tr '\n' ' '))"
  timeout 120 env -i SYSTEMROOT="$SYSTEMROOT" TEMP="$TEMP" QT_QPA_PLATFORM=offscreen OPENBIM_LOG_DIR="$logw" OPENBIM_SEM_DIALOGO=1 \
        "$D/env/pythonw.exe" -I "$D/app/OpenBIM-Studio.pyw" --selftest-falha; rc=$?
  [ "$rc" -ne 0 ] || falha "pythonw: a falha provocada não deu código de erro"
  grep -q "falha provocada" "$logdir/abertura.log" || falha "pythonw: a falha na abertura não ficou em abertura.log"
  rm -rf "$logdir"
}
passo "atalho do Windows (pythonw, sem console): abre e, se falhar, deixa registro"
selftest_pythonw

passo "troca de uma DLL do Qt (sem trava de hash/assinatura)"
Q="$D/env/Library/bin/Qt6Core.dll"
a=$(sha256sum "$Q" | cut -d' ' -f1); printf '\0' >> "$Q"; b=$(sha256sum "$Q" | cut -d' ' -f1)
[ "$a" != "$b" ] || falha "a troca não mudou a DLL"
selftest "com a DLL trocada"

passo "instalando por cima (a DLL trocada deve voltar ao original)"
instalar
c=$(sha256sum "$Q" | cut -d' ' -f1)
[ "$c" = "$a" ] || falha "instalar por cima não restaurou a DLL original"
selftest "depois da reinstalação"

passo "reinstalar sem escolher pasta lembra a pasta da vez anterior"
printf '\0' >> "$Q"
"$EXE" /S &
pid=$!; wait "$pid"; rc=$?
[ "$rc" -eq 0 ] || falha "instalador sem /D saiu com código $rc"
d=$(sha256sum "$Q" | cut -d' ' -f1)
[ "$d" = "$a" ] || falha "instalar sem /D não foi para a pasta anterior (DLL não voltou ao original)"
selftest "depois da reinstalação sem /D"

passo "desinstalando (um arquivo do usuário na pasta deve sobreviver)"
echo "meu arquivo" > "$D/arquivo-do-usuario.txt"
MSYS2_ARG_CONV_EXCL="*" timeout 300 "$D/Uninstall.exe" /S "_?=$DEST" || falha "desinstalador saiu com código $?"
sleep 3
rm -f "$D/Uninstall.exe"
[ -f "$D/arquivo-do-usuario.txt" ] || falha "a desinstalação apagou um arquivo do usuário"
rm -f "$D/arquivo-do-usuario.txt"
for x in env app licenses; do [ ! -e "$D/$x" ] || falha "sobrou $x depois de desinstalar"; done
rmdir "$D" 2>/dev/null
if reg query 'HKCU\Software\Classes\OpenBIM.Studio' >/dev/null 2>&1; then
  falha "sobrou ProgID OpenBIM.Studio após desinstalar"
fi
if reg query 'HKCU\Software\Classes\.obim' /ve 2>/dev/null | grep -q 'OpenBIM\.Studio'; then
  falha "sobrou associação de .obim após desinstalar"
fi
if reg query 'HKCU\Software\Classes\.ifc\OpenWithProgids' /v 'OpenBIM.Studio' >/dev/null 2>&1; then
  falha "sobrou OpenWithProgids de .ifc após desinstalar"
fi
if [ "$limpar_ifc_openwith" -eq 1 ]; then
  reg query 'HKCU\Software\Classes\.ifc\OpenWithProgids' /v 'OutroPrograma.ifc' >/dev/null 2>&1 || falha "desinstalador apagou OpenWithProgids alheio de .ifc"
  reg delete 'HKCU\Software\Classes\.ifc\OpenWithProgids' /v 'OutroPrograma.ifc' /f >/dev/null 2>&1 || true
fi
if [ "$limpar_ifc_teste" -eq 1 ]; then
  reg query 'HKCU\Software\Classes\.ifc' /ve | grep -q 'OutroPrograma\.ifc' || falha "desinstalador apagou associação .ifc de outro programa"
  reg delete 'HKCU\Software\Classes\.ifc' /ve /f >/dev/null 2>&1 || true
fi
passo "pasta com acento e espaço, IFC acentuado e caminho mais longo"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$REPO/packaging/windows/test_acento.ps1")" \
  -Exe "$(cygpath -w "$EXE")" -Base "$(cygpath -w "$(dirname "$D")")" -Ifc "$(cygpath -w "$REPO/tests/amostras/casa-simples.ifc")" || falha "teste com acento e espaço"
passo "OK: instalação, abertura isolada, troca de DLL, reinstalação e desinstalação sem sobras"
