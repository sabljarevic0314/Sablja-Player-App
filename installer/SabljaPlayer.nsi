; Sablja Player - per-user installer (NSIS). No admin rights. Running a newer one installs over the old version.
; Build with:  installer\make_setup.ps1   (after .\build.ps1)
; The library and settings are in %LOCALAPPDATA%\Sablja Player, apart from the program, and are never deleted here.
Unicode true
!include "MUI2.nsh"

!ifndef APP_VERSION
  !define APP_VERSION "0.0.0"
!endif
!define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\SabljaPlayer"

Name "Sablja Player"
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "Sablja Player"
VIAddVersionKey "CompanyName" "Sablja"
VIAddVersionKey "FileDescription" "Sablja Player Setup"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "Sablja"
OutFile "..\dist\SabljaPlayer-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\SabljaPlayer"
InstallDirRegKey HKCU "Software\SabljaPlayer" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
Icon "..\assets\icon.ico"
!define MUI_ICON "..\assets\icon.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\SabljaPlayer.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start Sablja Player"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  System::Call 'kernel32::SetEnvironmentVariable(t "PYINSTALLER_RESET_ENVIRONMENT", t "1")'
FunctionEnd

!macro ClosePlayer
  ; ask first, so that it saves its queue and positions; then force
  nsExec::Exec 'taskkill /IM SabljaPlayer.exe'
  Sleep 2500
  nsExec::Exec 'taskkill /IM SabljaPlayer.exe /F'
  Sleep 500
!macroend

Section
  SetShellVarContext current
  !insertmacro ClosePlayer
  RMDir /r "$INSTDIR\_internal"        ; no files of the old version stay behind
  SetOutPath "$INSTDIR"
  File /r "..\dist\SabljaPlayer\*.*"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "Software\SabljaPlayer" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "DisplayName" "Sablja Player"
  WriteRegStr HKCU "${UNINST}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINST}" "Publisher" "Sablja"
  WriteRegStr HKCU "${UNINST}" "DisplayIcon" "$INSTDIR\SabljaPlayer.exe"
  WriteRegStr HKCU "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKCU "${UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST}" "NoRepair" 1
  CreateShortCut "$SMPROGRAMS\Sablja Player.lnk" "$INSTDIR\SabljaPlayer.exe"
  CreateShortCut "$DESKTOP\Sablja Player.lnk" "$INSTDIR\SabljaPlayer.exe"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro ClosePlayer
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\SabljaPlayer.exe"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Sablja Player.lnk"
  Delete "$DESKTOP\Sablja Player.lnk"
  DeleteRegKey HKCU "Software\SabljaPlayer"
  DeleteRegKey HKCU "${UNINST}"
SectionEnd
