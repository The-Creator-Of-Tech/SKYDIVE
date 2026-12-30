; Per-user x64 installer. Inno writes an uninstall log and removes only
; installed files/shortcuts; do not recursively delete arbitrary user folders.
#ifndef SourceDir
  #error SourceDir is required
#endif
#ifndef OutputDir
  #error OutputDir is required
#endif
#define ProductVersion "0.4.2-freefall-dev"
[Setup]
AppId={{AB6D0832-FD6A-4E26-9064-5C2D7705D12C}
AppName=Aero Workbench
AppVersion={#ProductVersion}
AppPublisher=Independent Aero Workbench contributors
DefaultDirName={localappdata}\Programs\AeroWorkbench
DefaultGroupName=Aero Workbench
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=Aero-Workbench-Windows-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\AeroWorkbench.exe
UninstallDisplayName=Aero Workbench
ChangesEnvironment=no
CloseApplications=no
RestartApplications=no
UsePreviousAppDir=no
[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked
[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\Aero Workbench"; Filename: "{app}\AeroWorkbench.exe"; WorkingDir: "{app}"
Name: "{group}\Aero Workbench Controls"; Filename: "{app}\AeroWorkbench.exe"; Parameters: "--controls"; WorkingDir: "{app}"
Name: "{group}\Uninstall Aero Workbench"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Aero Workbench"; Filename: "{app}\AeroWorkbench.exe"; WorkingDir: "{app}"; Tasks: desktopicon
[Run]
Filename: "{app}\AeroWorkbench.exe"; Description: "Launch Aero Workbench"; Flags: nowait postinstall skipifsilent
