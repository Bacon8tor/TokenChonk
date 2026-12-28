; Windows installer. Built by build.py, which passes Version and App (the folder to install).
; Name and Id are only changed to install a test copy next to the real one.
#ifndef Name
  #define Name "TokenChonk"
  #define Pet "Clawd on screen"
  #define Id "6B1C2F0E-3D0B-4B57-9C35-7A2E64B2C1AD"
#endif
[Setup]
AppId={{{#Id}}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher=TokenChonk
DefaultDirName={localappdata}\Programs\{#Name}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
DisableDirPage=auto
WizardStyle=modern
SetupIconFile={#App}\tokenchonk.ico
UninstallDisplayIcon={app}\tokenchonk.ico
OutputBaseFilename=TokenChonk-Setup-{#Version}
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no

[Tasks]
Name: autostart; Description: "Start with Windows, so the clock shows before you open Claude"
Name: desktopicon; Description: "Put an icon on the desktop"

[InstallDelete]
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "{#App}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m clawd_cyd gui"; WorkingDir: "{app}"; IconFilename: "{app}\tokenchonk.ico"
Name: "{userprograms}\{#Pet}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m clawd_cyd pet"; WorkingDir: "{app}"; IconFilename: "{app}\tokenchonk.ico"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m clawd_cyd gui"; WorkingDir: "{app}"; IconFilename: "{app}\tokenchonk.ico"; Tasks: desktopicon
Name: "{userstartup}\{#Name}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m clawd_cyd start"; WorkingDir: "{app}"; IconFilename: "{app}\tokenchonk.ico"; Tasks: autostart

[Run]
Filename: "{app}\python\python.exe"; Parameters: "-m clawd_cyd refresh"; Flags: runhidden; StatusMsg: "Starting TokenChonk..."
Filename: "{app}\python\pythonw.exe"; Parameters: "-m clawd_cyd gui"; Description: "Open TokenChonk and set up the board"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: "-m clawd_cyd uninstall"; Flags: runhidden; RunOnceId: "Hooks"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"

[Code]
{ An update cannot replace files that are in use. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\python\python.exe')) then
    Exec(ExpandConstant('{app}\python\python.exe'), '-m clawd_cyd stop', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
