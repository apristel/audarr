Unicode true
!include "MUI2.nsh"
Name "AudarrSync"
OutFile "..\dist\AudarrSyncSetup-0.1.0.exe"
InstallDir "$LOCALAPPDATA\Programs\AudarrSync"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Section "AudarrSync"
  SetOutPath "$INSTDIR"
  File "..\dist\AudarrSync.exe"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\AudarrSync"
  CreateShortcut "$SMPROGRAMS\AudarrSync\AudarrSync.lnk" "$INSTDIR\AudarrSync.exe"
  CreateShortcut "$DESKTOP\AudarrSync.lnk" "$INSTDIR\AudarrSync.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\AudarrSync" "DisplayName" "AudarrSync"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\AudarrSync" "DisplayVersion" "0.1.0"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\AudarrSync" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\AudarrSync" "InstallLocation" "$INSTDIR"
SectionEnd
Section /o "Start at Windows sign-in"
  CreateShortcut "$SMSTARTUP\AudarrSync.lnk" "$INSTDIR\AudarrSync.exe"
SectionEnd
Section "Uninstall"
  Delete "$SMSTARTUP\AudarrSync.lnk"
  Delete "$DESKTOP\AudarrSync.lnk"
  Delete "$SMPROGRAMS\AudarrSync\AudarrSync.lnk"
  RMDir "$SMPROGRAMS\AudarrSync"
  Delete "$INSTDIR\AudarrSync.exe"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\AudarrSync"
  ; Connection settings, mirrored music and recovery files are intentionally kept.
SectionEnd
