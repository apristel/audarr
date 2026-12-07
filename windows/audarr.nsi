; Audarr for Windows - NSIS installer. Built on Linux by windows/build.sh.
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "nsDialogs.nsh"
!include "WinMessages.nsh"
!include "FileFunc.nsh"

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
!define MUI_WELCOMEPAGE_TEXT "This installs Audarr, a music collection manager, on this computer.$\r$\n$\r$\nAudarr runs in the background and you use it in your web browser at http://localhost:${PORT}.$\r$\n$\r$\nAudarr includes Python, FLAC, 7-Zip, FFmpeg and SongRec. No separate song-recognition tools need to be installed."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Open Audarr in my browser"
!define MUI_FINISHPAGE_RUN_FUNCTION OpenAudarr
!define MUI_FINISHPAGE_LINK "Audarr on GitHub"
!define MUI_FINISHPAGE_LINK_LOCATION "${URL}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "stage\LICENSE.txt"
Page custom ModePage ModeLeave
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Var Mode            ; "service" | "signin"
Var RadLocal
Var RadNas
Var BoldFont
Var CommandLineArgs

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Audarr needs 64-bit Windows 10 or 11."
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext all          ; $APPDATA = C:\ProgramData, $SMPROGRAMS = all users' Start menu
  StrCpy $Mode ""
  ReadRegStr $0 HKLM "Software\Audarr" "InstallDir"
  ${If} $0 != ""
    ${If} ${FileExists} "$0\AudarrService.exe"
      StrCpy $Mode "service"
    ${ElseIf} ${FileExists} "$SMSTARTUP\Audarr.lnk"
      StrCpy $Mode "signin"
    ${EndIf}
  ${EndIf}
  ${GetParameters} $CommandLineArgs
  ClearErrors
  ${GetOptions} $CommandLineArgs "/MODE=" $1
  ${IfNot} ${Errors}
    ${If} $1 != "service"
    ${AndIf} $1 != "signin"
      SetErrorLevel 1
      Abort "Invalid /MODE. Use /MODE=service or /MODE=signin."
    ${EndIf}
    StrCpy $Mode $1
  ${EndIf}
  ${If} ${Silent}
  ${AndIf} $Mode == ""
    SetErrorLevel 1
    Abort "A fresh silent installation requires /MODE=service or /MODE=signin."
  ${EndIf}
FunctionEnd

Function un.onInit
  SetRegView 64
  SetShellVarContext all
FunctionEnd

; ---------------------------------------------------------------- "Where is your music?" (decides how Audarr runs)
Function ModePage
  !insertmacro MUI_HEADER_TEXT "Where is your music?" "This decides how Audarr runs on this computer. Pick one."
  nsDialogs::Create 1018
  Pop $0
  CreateFont $BoldFont "Segoe UI" 10 700

  ${NSD_CreateRadioButton} 0 4u 100% 12u "On this computer's drives  (C:, D:, USB disks)"
  Pop $RadLocal
  SendMessage $RadLocal ${WM_SETFONT} $BoldFont 1
  ${NSD_OnClick} $RadLocal ModePicked
  ${NSD_CreateLabel} 14u 18u 95% 28u "Audarr installs as a Windows service: it starts with Windows and keeps running even when nobody is signed in.$\r$\nIt CANNOT see network shares or mapped drives."
  Pop $0

  ${NSD_CreateRadioButton} 0 54u 100% 12u "On a NAS or network share  (\\server\share, mapped drives)"
  Pop $RadNas
  SendMessage $RadNas ${WM_SETFONT} $BoldFont 1
  ${NSD_OnClick} $RadNas ModePicked
  ${NSD_CreateLabel} 14u 68u 95% 28u "Audarr starts when you sign in to Windows and runs as you, so it can use every share File Explorer can.$\r$\nIt runs while you are signed in."
  Pop $0

  ${NSD_CreateLabel} 0 108u 100% 20u "Not sure? If your music folder starts with \\ (like \\pristel-nas\Music) or is a mapped drive letter, pick the second one. You can switch later in Audarr: Settings > Media Management."
  Pop $0

  ; upgrade: pre-select what is installed now; fresh install: nothing selected, Next disabled until a choice is made
  ${If} $Mode == "service"
    ${NSD_Check} $RadLocal
  ${ElseIf} $Mode == "signin"
    ${NSD_Check} $RadNas
  ${Else}
    GetDlgItem $0 $HWNDPARENT 1
    EnableWindow $0 0
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function ModePicked
  ${NSD_GetState} $RadLocal $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $Mode "service"
  ${Else}
    StrCpy $Mode "signin"
  ${EndIf}
  GetDlgItem $0 $HWNDPARENT 1
  EnableWindow $0 1
FunctionEnd

Function ModeLeave
  ${If} $Mode == ""
    MessageBox MB_ICONEXCLAMATION "Please choose where your music is."
    Abort
  ${EndIf}
FunctionEnd

Function OpenAudarr
  ; give the server a moment to start
  Sleep 4000
  ExecShell "open" "http://localhost:${PORT}/"
FunctionEnd

Function StopRunning
  InitPluginsDir
  File /oname=$PLUGINSDIR\installer-control.ps1 "installer-control.ps1"
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\installer-control.ps1" -Action Stop -InstallDir "$INSTDIR" -DataDir "$APPDATA\Audarr" -Version "${VERSION}"'
  Pop $0
  ${If} $0 != 0
    SetErrorLevel 1
    Abort "Audarr could not stop safely. No program files were replaced. See C:\ProgramData\Audarr\logs\installer.log."
  ${EndIf}
FunctionEnd

Section "-Audarr" SecCore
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
  CreateShortcut "$DESKTOP\Audarr.lnk" "$INSTDIR\Open Audarr.url" "" "$INSTDIR\audarr.ico"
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

Section "-service" SecService
  ${If} $Mode != "service"
    Return
  ${EndIf}
  SetOutPath "$INSTDIR"
  File "stage\AudarrService.exe"
  File "stage\AudarrService.xml"
  Delete "$SMSTARTUP\Audarr.lnk"
  Delete "$SMPROGRAMS\Audarr\Start Audarr.lnk"
  SetShellVarContext current
  Delete "$SMSTARTUP\Audarr.lnk"
  SetShellVarContext all
  nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" stop'
  ; Preserve the service identity and permissions on upgrade.
  nsExec::ExecToLog '"$SYSDIR\sc.exe" query Audarr'
  Pop $0
  ${If} $0 != 0
    nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" install'
    Pop $0
    ${If} $0 != 0
      SetErrorLevel 1
      Abort "Audarr could not register its Windows service. Run the installer as administrator and retry."
    ${EndIf}
  ${EndIf}
  nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" start'
  Pop $0
  ${If} $0 != 0
    SetErrorLevel 1
    Abort "Audarr could not start its Windows service. Check the Audarr logs and Windows Services."
  ${EndIf}
SectionEnd

Section "-verify" SecVerify
  ${If} $Mode == "service"
    nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\installer-control.ps1" -Action Verify -InstallDir "$INSTDIR" -DataDir "$APPDATA\Audarr" -Version "${VERSION}"'
    Pop $0
    ${If} $0 != 0
      SetErrorLevel 1
      Abort "Audarr was installed but did not start correctly. See C:\ProgramData\Audarr\logs\installer.log."
    ${EndIf}
  ${EndIf}
SectionEnd

Section "-signin" SecStartup
  ${If} $Mode == "signin"
    ${If} ${FileExists} "$INSTDIR\AudarrService.exe"
      nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" stop'
      nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" uninstall'
      Delete "$INSTDIR\AudarrService.exe"
      Delete "$INSTDIR\AudarrService.xml"
    ${EndIf}
    SetOutPath "$INSTDIR\app"
    CreateShortcut "$SMSTARTUP\Audarr.lnk" "$INSTDIR\python\pythonw.exe" "-m audarr" "$INSTDIR\audarr.ico"
    CreateShortcut "$SMPROGRAMS\Audarr\Start Audarr.lnk" "$INSTDIR\python\pythonw.exe" "-m audarr" "$INSTDIR\audarr.ico"
    ; start it as the signed-in user, NOT elevated like this installer (elevated processes don't see mapped drives)
    Exec '"$WINDIR\explorer.exe" "$SMPROGRAMS\Audarr\Start Audarr.lnk"'
  ${EndIf}
SectionEnd



Section "Uninstall"
  SetRegView 64
  IfFileExists "$INSTDIR\AudarrService.exe" 0 +4
    nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" stop'
    nsExec::ExecToLog '"$INSTDIR\AudarrService.exe" uninstall'
    Sleep 1500
  ; backtick-delimited so PowerShell keeps its own quotes; stops any Audarr python started from this install
  nsExec::ExecToLog `powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $$_.ExecutablePath -like '$INSTDIR\*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"`
  Sleep 1500
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="Audarr"'
  nsExec::ExecToLog 'schtasks /delete /tn AudarrSwitch /f'
  SetShellVarContext current
  Delete "$SMSTARTUP\Audarr.lnk"
  SetShellVarContext all
  Delete "$SMSTARTUP\Audarr.lnk"
  Delete "$DESKTOP\Audarr.lnk"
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
