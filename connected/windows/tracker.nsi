Target amd64-unicode
Unicode true
RequestExecutionLevel user
SetCompressor /SOLID lzma
Name "Time AI"
Caption "Time AI"
OutFile "${OUTPUT}"
Icon "tracker.ico"
UninstallIcon "tracker.ico"
InstallDir "$LOCALAPPDATA\DailyTracker"
BrandingText "Time AI"
ShowInstDetails nevershow
AutoCloseWindow true
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
UninstallText "Remove Time AI and the connections it configured? Your tasks and history will stay in your Windows profile."
VIProductVersion "1.1.0.0"
VIAddVersionKey "ProductName" "Time AI"
VIAddVersionKey "FileDescription" "Time AI for Windows"
VIAddVersionKey "FileVersion" "1.1.0"
VIAddVersionKey "ProductVersion" "1.1.0"
VIAddVersionKey "LegalCopyright" "Time AI"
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
  ReadRegStr $1 HKCU "${ARP}" "DisplayIcon"
  StrCmp $1 "$INSTDIR\app\tracker.ico" 0 create_link
  IfFileExists "$DESKTOP\Time AI.lnk" create_link
  IfFileExists "$DESKTOP\Daily Tracker.lnk" 0 create_link
  Rename "$DESKTOP\Daily Tracker.lnk" "$DESKTOP\Time AI.lnk"
  create_link:
  CreateShortcut "$DESKTOP\Time AI.lnk" "$INSTDIR\app\pythonw.exe" '"$INSTDIR\app\desktop.py"' "$INSTDIR\app\tracker.ico" 0 SW_SHOWNORMAL "" "Open Time AI"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${ARP}" "DisplayName" "Time AI"
  WriteRegStr HKCU "${ARP}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${ARP}" "DisplayIcon" "$INSTDIR\app\tracker.ico"
  WriteRegStr HKCU "${ARP}" "DisplayVersion" "1.1.0"
  WriteRegDWORD HKCU "${ARP}" "NoModify" 1
  WriteRegDWORD HKCU "${ARP}" "NoRepair" 1
  ClearErrors
  Exec '"$INSTDIR\app\pythonw.exe" "$INSTDIR\app\desktop.py"'
  IfErrors 0 done
  MessageBox MB_ICONSTOP "Windows could not launch Time AI. Please open the desktop shortcut."
  done:
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  ExecWait '"$INSTDIR\app\pythonw.exe" "$INSTDIR\app\desktop.py" --uninstall'
  Delete "$DESKTOP\Time AI.lnk"
  Delete "$INSTDIR\app\registered"
  Delete "$INSTDIR\app\registered-claude"
  Delete "$INSTDIR\app\build-${BUILDID}"
  !include "${DELETE_LIST}"
  RMDir "$INSTDIR\app"
  DeleteRegKey HKCU "${ARP}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
