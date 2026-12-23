#define MyAppName "Wahid VPS WinHost"
#define MyAppVersion "2.1.0"
#define MyAppPublisher "Wahid Hosting"
#define MyAppURL "https://onebest.my.id"
#define MyAppExeName "WinHost.exe"

[Setup]
AppId={{EB977AFE-293E-4D7D-A2F0-B899F53DC5F1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\WinHost
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=build\installer
OutputBaseFilename=Wahid-VPS-WinHost-Setup-{#MyAppVersion}
SetupIconFile=src\assets\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
CloseApplicationsFilter={#MyAppExeName}
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Buat ikon di Desktop"; GroupDescription: "Ikon tambahan:"; Flags: checkedonce
Name: "autostart"; Description: "Jalankan WinHost otomatis saat login Windows (disarankan untuk PC server)"; GroupDescription: "Opsi server:"; Flags: unchecked

[Files]
Source: "dist\WinHost\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Buka folder konfigurasi"; Filename: "{userappdata}\WinHost"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "WinHost"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{cmd}"; Parameters: "/c netsh advfirewall firewall delete rule name=""WinHost Gateway 8000"" >nul 2>&1 & netsh advfirewall firewall add rule name=""WinHost Gateway 8000"" dir=in action=allow protocol=TCP localport=8000 profile=private,domain"; Flags: runhidden; StatusMsg: "Menambahkan izin Windows Firewall untuk port gateway 8000..."
Filename: "{app}\{#MyAppExeName}"; Description: "Jalankan {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c netsh advfirewall firewall delete rule name=""WinHost Gateway 8000"" >nul 2>&1"; Flags: runhidden; RunOnceId: "RemoveFirewallRule"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (not WizardSilent) then
  begin
    MsgBox(
      'WinHost VPS terpasang.' + #13#10#13#10 +
      'Runtime proyek (PHP, Node.js, Python, Go) TIDAK dibundel. ' +
      'Instal runtime yang dibutuhkan proyek Anda di PC ini, lalu tambahkan proyek dari aplikasi.' + #13#10#13#10 +
      'Konfigurasi proyek disimpan per pengguna Windows di %APPDATA%\WinHost.',
      mbInformation, MB_OK);
  end;
end;
