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
Filename: "{app}\NegroBlipVPN.exe"; Description: "Launch NegroBlip VPN"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM NegroBlipVPN.exe"; Flags: runhidden; RunOnceId: "KillApp"
Filename: "{sys}\net.exe"; Parameters: "stop NegroBlipVPN"; Flags: runhidden; RunOnceId: "StopSvc"
Filename: "{sys}\sc.exe"; Parameters: "delete NegroBlipVPN"; Flags: runhidden; RunOnceId: "DelSvc"
Filename: "{app}\service\negroblip-service.exe"; Parameters: "--uninstall"; Flags: runhidden; RunOnceId: "Restore"
Filename: "{sys}\sc.exe"; Parameters: "stop WinDivert"; Flags: runhidden; RunOnceId: "StopWD"
Filename: "{sys}\sc.exe"; Parameters: "delete WinDivert"; Flags: runhidden; RunOnceId: "DelWD"

[UninstallDelete]
Type: filesandordirs; Name: "{commonappdata}\NegroBlip"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "NegroBlipVPN"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[Code]
function Run(const FileName, Params: String): Integer;
begin
  if not Exec(FileName, Params, '', SW_HIDE, ewWaitUntilTerminated, Result) then
    Result := -1;
end;

function Sys(const Name: String): String;
begin
  Result := ExpandConstant('{sys}\') + Name;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Run(Sys('taskkill.exe'), '/F /IM NegroBlipVPN.exe');
  Run(Sys('net.exe'), 'stop NegroBlipVPN');
  Run(Sys('sc.exe'), 'stop WinDivert');
  Run(Sys('sc.exe'), 'delete WinDivert');
  Result := '';
end;

procedure InstallMsi(const Name, Check: String);
var
  Code: Integer;
begin
  if FileExists(Check) then
    exit;
  WizardForm.StatusLabel.Caption := 'Installing ' + Name + '...';
  Code := Run(Sys('msiexec.exe'), '/i "' + ExpandConstant('{app}\deps\') + Name + '.msi" /qn /norestart DO_NOT_LAUNCH=1');
  if (Code <> 0) and (Code <> 3010) and (Code <> 1638) then
    SuppressibleMsgBox(Name + ' could not be installed (code ' + IntToStr(Code) + ').', mbError, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Bin: String;
begin
  if CurStep <> ssPostInstall then
    exit;
  InstallMsi('wireguard', ExpandConstant('{commonpf64}\WireGuard\wireguard.exe'));
  InstallMsi('openvpn', ExpandConstant('{commonpf64}\OpenVPN\bin\openvpn.exe'));
  WizardForm.StatusLabel.Caption := 'Starting the NegroBlip VPN service...';
  Bin := '"\"' + ExpandConstant('{app}\service\negroblip-service.exe') + '\""';
  Run(Sys('sc.exe'), 'delete NegroBlipVPN');
  Sleep(500);
  if Run(Sys('sc.exe'), 'create NegroBlipVPN binPath= ' + Bin + ' start= auto DisplayName= "NegroBlip VPN"') <> 0 then
    SuppressibleMsgBox('The NegroBlip VPN service could not be installed.', mbError, MB_OK, IDOK);
  Run(Sys('sc.exe'), 'description NegroBlipVPN "Manages VPN connections for NegroBlip VPN."');
  Run(Sys('sc.exe'), 'failure NegroBlipVPN reset= 86400 actions= restart/5000/restart/10000/restart/30000');
  Run(Sys('net.exe'), 'start NegroBlipVPN');
end;
