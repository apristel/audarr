; Audarr for Windows - NSIS installer. Built on Linux by windows/build.sh.
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!define APP "Audarr"
!define PUBLISHER "Audarr"
!define URL "https://github.com/apristel/audarr"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Audarr"
!define PORT "8690"

Name "${APP} ${VERSION}"
OutFile "dist\AudarrSetup-${VERSION}.exe"
InstallDir "$PROGRAMFILES64\Audarr"
InstallDirRegKey HKLM "Software\Audarr" "InstallDir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
BrandingText "Audarr ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "Audarr"
VIAddVersionKey "FileDescription" "Audarr installer"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "GPL-3.0"

!define MUI_ICON "stage\audarr.ico"
!define MUI_UNICON "stage\audarr.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "This installs Audarr, a music collection manager, on this computer.$\r$\n$\r$\nAudarr runs in the background and you use it in your web browser at http://localhost:${PORT}.$\r$\n$\r$\nNothing else needs to be installed: Audarr brings its own Python, FLAC encoder and 7-Zip."
!define MUI_COMPONENTSPAGE_TEXT_TOP "Choose how Audarr runs. Pick ONE:$\r$\n  Service: starts with Windows, even when nobody is signed in (best for music on this PC's drives).$\r$\n  Sign-in: starts when you sign in (needed if your music is on a NAS share or mapped drive)."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Open Audarr in my browser"
!define MUI_FINISHPAGE_RUN_FUNCTION OpenAudarr
!define MUI_FINISHPAGE_LINK "Audarr on GitHub"
!define MUI_FINISHPAGE_LINK_LOCATION "${URL}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "stage\LICENSE.txt"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

InstType "Windows service (starts with Windows)"
InstType "Start when I sign in (music on a NAS share)"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Audarr needs 64-bit Windows 10 or 11."
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext all          ; $APPDATA = C:\ProgramData, $SMPROGRAMS = all users' Start menu
FunctionEnd

Function un.onInit
  SetRegView 64
  SetShellVarContext all
FunctionEnd

Function OpenAudarr
  ; give the server a moment to start
  Sleep 2500
  ExecShell "open" "http://localhost:${PORT}/"
FunctionEnd

Function StopRunning
  ; upgrade: stop a running service or sign-in copy before replacing files
  IfFileExists "$INSTDIR\AudarrService.exe" 0 +3
    nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" stop'
    Sleep 1500
  nsExec::ExecToLog 'powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name=''pythonw.exe''\" | Where-Object { $$_.ExecutablePath -like ''$INSTDIR\python\*'' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"'
FunctionEnd

Section "-Audarr (required)" SecCore
  SectionIn RO
  Call StopRunning
  SetOutPath "$INSTDIR"
  File /r "stage\python"
  File /r "stage\app"
  File /r "stage\tools"
  File "stage\audarr.ico"
  File "stage\LICENSE.txt"
  ; settings live outside Program Files so upgrades and uninstalls keep them
  CreateDirectory "$APPDATA\Audarr"
  nsExec::ExecToLog 'icacls "$APPDATA\Audarr" /grant *S-1-5-32-545:(OI)(CI)M /T /Q'
  ; long paths (Artist\Album (Year)\Artist - Album - 01 - Long Title.flac)
  WriteRegDWORD HKLM "SYSTEM\CurrentControlSet\Control\FileSystem" "LongPathsEnabled" 1
  ; firewall: phones and other PCs on the network can reach Audarr
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="Audarr"'
  nsExec::ExecToLog 'netsh advfirewall firewall add rule name="Audarr" dir=in action=allow protocol=TCP localport=${PORT} profile=private,domain'
  ; shortcuts
  CreateDirectory "$SMPROGRAMS\Audarr"
  WriteINIStr "$INSTDIR\Open Audarr.url" "InternetShortcut" "URL" "http://localhost:${PORT}/"
  WriteINIStr "$INSTDIR\Open Audarr.url" "InternetShortcut" "IconFile" "$INSTDIR\audarr.ico"
  WriteINIStr "$INSTDIR\Open Audarr.url" "InternetShortcut" "IconIndex" "0"
  CreateShortcut "$SMPROGRAMS\Audarr\Open Audarr.lnk" "$INSTDIR\Open Audarr.url" "" "$INSTDIR\audarr.ico"
  CreateShortcut "$SMPROGRAMS\Audarr\Audarr settings and logs.lnk" "$APPDATA\Audarr"
  CreateShortcut "$SMPROGRAMS\Audarr\Uninstall Audarr.lnk" "$INSTDIR\Uninstall.exe"
  ; uninstaller + Apps & features entry
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKLM "Software\Audarr" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayName" "Audarr"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${UNINST_KEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKLM "${UNINST_KEY}" "URLInfoAbout" "${URL}"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\audarr.ico"
  WriteRegStr HKLM "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKLM "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINST_KEY}" "NoRepair" 1
SectionEnd

Section "Windows service (starts with Windows)" SecService
  SectionIn 1
  SetOutPath "$INSTDIR"
  File "stage\AudarrService.exe"
  File "stage\AudarrService.xml"
  Delete "$SMSTARTUP\Audarr.lnk"
  Delete "$SMPROGRAMS\Audarr\Start Audarr.lnk"
  SetShellVarContext current
  Delete "$SMSTARTUP\Audarr.lnk"
  SetShellVarContext all
  nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" stop'
  nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" uninstall'
  nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" install'
  nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" start'
SectionEnd

Section /o "Start when I sign in (music on a NAS share)" SecStartup
  SectionIn 2
  ${If} ${SectionIsSelected} ${SecService}
    DetailPrint "Service selected; skipping the sign-in start-up."
  ${Else}
    IfFileExists "$INSTDIR\AudarrService.exe" 0 +4
      nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" stop'
      nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" uninstall'
      Delete "$INSTDIR\AudarrService.exe"
    SetOutPath "$INSTDIR\app"
    CreateShortcut "$SMSTARTUP\Audarr.lnk" "$INSTDIR\python\pythonw.exe" "-m audarr" "$INSTDIR\audarr.ico"
    CreateShortcut "$SMPROGRAMS\Audarr\Start Audarr.lnk" "$INSTDIR\python\pythonw.exe" "-m audarr" "$INSTDIR\audarr.ico"
    SetOutPath "$INSTDIR\app"
    Exec '"$INSTDIR\python\pythonw.exe" -m audarr'
  ${EndIf}
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecService} "Runs Audarr as a background service that starts with Windows, even when nobody is signed in. Use this when your music is on this computer's own drives."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecStartup} "Starts Audarr when you sign in to Windows, as you. Use this when your music is on a NAS share or a mapped drive (services can't see those)."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  SetRegView 64
  IfFileExists "$INSTDIR\AudarrService.exe" 0 +4
    nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" stop'
    nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" uninstall'
    Sleep 1500
  nsExec::ExecToLog 'powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name=''pythonw.exe''\" | Where-Object { $$_.ExecutablePath -like ''$INSTDIR\python\*'' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"'
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="Audarr"'
  nsExec::ExecToLog 'schtasks /delete /tn AudarrSwitch /f'
  SetShellVarContext current
  Delete "$SMSTARTUP\Audarr.lnk"
  SetShellVarContext all
  Delete "$SMSTARTUP\Audarr.lnk"
  RMDir /r "$SMPROGRAMS\Audarr"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\tools"
  Delete "$INSTDIR\AudarrService.*"
  Delete "$INSTDIR\Open Audarr.url"
  Delete "$INSTDIR\audarr.ico"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNINST_KEY}"
  DeleteRegKey HKLM "Software\Audarr"
  MessageBox MB_YESNO "Also delete Audarr's settings and database?$\r$\n($APPDATA\Audarr - your music is never touched)" /SD IDNO IDNO keep
    RMDir /r "$APPDATA\Audarr"
  keep:
SectionEnd
