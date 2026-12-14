Target amd64-unicode
Unicode true
RequestExecutionLevel user
SetCompressor /SOLID lzma
Name "Daily Tracker"
Caption "Daily Tracker"
OutFile "${OUTPUT}"
Icon "tracker.ico"
UninstallIcon "tracker.ico"
InstallDir "$LOCALAPPDATA\DailyTracker"
BrandingText "Daily Tracker"
ShowInstDetails nevershow
AutoCloseWindow true
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
UninstallText "Remove Daily Tracker and the connections it configured? Your tasks and history will stay in your Windows profile."
VIProductVersion "1.1.0.0"
VIAddVersionKey "ProductName" "Daily Tracker"
VIAddVersionKey "FileDescription" "Daily Tracker for Windows"
VIAddVersionKey "FileVersion" "1.1.0"
VIAddVersionKey "ProductVersion" "1.1.0"
VIAddVersionKey "LegalCopyright" "Daily Tracker"
!define ARP "Software\Microsoft\Windows\CurrentVersion\Uninstall\DailyTracker"
!include "LogicLib.nsh"
Section
  SetShellVarContext current
  SetOutPath "$INSTDIR\app"
  IfFileExists "$INSTDIR\app\build-${BUILDID}" shortcuts
  File "${PAYLOAD}\*.*"
  FileOpen $0 "$INSTDIR\app\build-${BUILDID}" w
  FileClose $0
  shortcuts:
  CreateShortcut "$DESKTOP\Daily Tracker.lnk" "$INSTDIR\app\pythonw.exe" '"$INSTDIR\app\desktop.py"' "$INSTDIR\app\tracker.ico" 0 SW_SHOWNORMAL "" "Open Daily Tracker"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${ARP}" "DisplayName" "Daily Tracker"
  WriteRegStr HKCU "${ARP}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${ARP}" "DisplayIcon" "$INSTDIR\app\tracker.ico"
  WriteRegStr HKCU "${ARP}" "DisplayVersion" "1.1.0"
  WriteRegDWORD HKCU "${ARP}" "NoModify" 1
  WriteRegDWORD HKCU "${ARP}" "NoRepair" 1
  ClearErrors
  Exec '"$INSTDIR\app\pythonw.exe" "$INSTDIR\app\desktop.py"'
  IfErrors 0 done
  MessageBox MB_ICONSTOP "Windows could not launch Daily Tracker. Please open the desktop shortcut."
  done:
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  ExecWait '"$INSTDIR\app\pythonw.exe" "$INSTDIR\app\desktop.py" --uninstall'
  Delete "$DESKTOP\Daily Tracker.lnk"
  Delete "$INSTDIR\app\registered"
  Delete "$INSTDIR\app\registered-claude"
  Delete "$INSTDIR\app\build-${BUILDID}"
  !include "${DELETE_LIST}"
  RMDir "$INSTDIR\app"
  DeleteRegKey HKCU "${ARP}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
