#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8C1F4E2A-6B7D-4F39-9A51-2D7E0C4B8F16}
AppName=NegroBlip VPN
AppVersion={#AppVersion}
AppVerName=NegroBlip VPN {#AppVersion}
AppPublisher=NegroBlip
DefaultDirName={autopf}\NegroBlip VPN
DefaultGroupName=NegroBlip VPN
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=NegroBlip-VPN-{#AppVersion}-windows-setup
SetupIconFile=negroblip.ico
UninstallDisplayIcon={app}\NegroBlipVPN.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
MinVersion=10.0.17763
WizardStyle=modern
CloseApplications=force
SetupLogging=yes
ExtraDiskSpaceRequired=104857600

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\service"

[Files]
Source: "out\app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "out\service\*"; DestDir: "{app}\service"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "deps\wireguard.msi"; DestDir: "{app}\deps"; Flags: ignoreversion
Source: "deps\openvpn.msi"; DestDir: "{app}\deps"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\NegroBlip VPN"; Filename: "{app}\NegroBlipVPN.exe"
Name: "{autodesktop}\NegroBlip VPN"; Filename: "{app}\NegroBlipVPN.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\NegroBlipVPN.exe"; Description: "Launch NegroBlip VPN"; Flags: nowait postinstall skipifsilent runasoriginaluser; Check: SetupSucceeded

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM NegroBlipVPN.exe"; Flags: runhidden; RunOnceId: "KillApp"
Filename: "{sys}\net.exe"; Parameters: "stop NegroBlipVPN"; Flags: runhidden; RunOnceId: "StopSvc"
Filename: "{sys}\sc.exe"; Parameters: "delete NegroBlipVPN"; Flags: runhidden; RunOnceId: "DelSvc"
Filename: "{app}\service\negroblip-service.exe"; Parameters: "--uninstall"; Flags: runhidden; RunOnceId: "Restore"
Filename: "{sys}\sc.exe"; Parameters: "stop WinDivert"; Flags: runhidden; RunOnceId: "StopWD"
Filename: "{sys}\sc.exe"; Parameters: "delete WinDivert"; Flags: runhidden; RunOnceId: "DelWD"

[UninstallDelete]
Type: files; Name: "{app}\setup-result.txt"
Type: filesandordirs; Name: "{commonappdata}\NegroBlip"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "NegroBlipVPN"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[Code]
var
  SetupFailed: Boolean;

function SetupSucceeded: Boolean;
begin
  Result := not SetupFailed;
end;

function Run(const FileName, Params: String): Integer;
begin
  if not Exec(FileName, Params, '', SW_HIDE, ewWaitUntilTerminated, Result) then
    Result := -1;
  Log(FileName + ' ' + Params + ' -> ' + IntToStr(Result));
end;

function Sys(const Name: String): String;
begin
  Result := ExpandConstant('{sys}\') + Name;
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if not IsAdminInstallMode then
  begin
    SuppressibleMsgBox('NegroBlip VPN needs administrator rights to install.', mbCriticalError, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  if not FileExists(Sys('msiexec.exe')) or not FileExists(Sys('sc.exe')) then
  begin
    SuppressibleMsgBox('Required Windows components (Windows Installer or the Service Control Manager) are missing.', mbCriticalError, MB_OK, IDOK);
    Result := False;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  I: Integer;
begin
  Result := '';
  Run(Sys('taskkill.exe'), '/F /IM NegroBlipVPN.exe');
  Run(Sys('net.exe'), 'stop NegroBlipVPN');
  Run(Sys('sc.exe'), 'stop WinDivert');
  Run(Sys('sc.exe'), 'delete WinDivert');
  for I := 1 to 10 do
  begin
    if not FileExists(ExpandConstant('{app}\service\negroblip-service.exe')) then
      break;
    if DeleteFile(ExpandConstant('{app}\service\negroblip-service.exe')) then
      break;
    Sleep(1000);
    if I = 10 then
      Result := 'The previous NegroBlip VPN service is still running. Restart Windows and run this installer again.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Message: AnsiString;
  Detail: String;
begin
  if CurStep <> ssPostInstall then
    exit;
  WizardForm.StatusLabel.Caption := 'Setting up VPN drivers and services. This can take a minute...';
  Code := Run(ExpandConstant('{app}\service\negroblip-service.exe'), '--setup');
  if Code <> 0 then
  begin
    SetupFailed := True;
    Detail := 'Setup could not finish (code ' + IntToStr(Code) + ').';
    if LoadStringFromFile(ExpandConstant('{app}\setup-result.txt'), Message) then
      Detail := Utf8Decode(Message);
    DeleteFile(ExpandConstant('{app}\setup-result.txt'));
    Log('Setup failed: ' + Detail);
    SuppressibleMsgBox(Detail + #13#10#13#10 + 'Details are in ' + ExpandConstant('{commonappdata}\NegroBlip\install.log'),
      mbCriticalError, MB_OK, IDOK);
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  if SetupFailed then
    Result := 100
  else
    Result := 0;
end;
