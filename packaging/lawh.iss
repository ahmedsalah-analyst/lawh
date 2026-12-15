; Inno Setup script for Lawh. Built by tools/build.py, which passes:
;   /DAppVersion=1.0.0  /DSourceDir=...\dist\Lawh  /DWebView2Setup=...\MicrosoftEdgeWebview2Setup.exe
;   /DOutputDir=...\build\installer
; Per-user install (no administrator rights needed).

#ifndef AppVersion
  #error AppVersion must be defined
#endif

[Setup]
AppId={{EF35D523-1877-4B42-AE5D-737F6734815C}
AppName=لوح (Lawh)
AppVersion={#AppVersion}
AppVerName=لوح {#AppVersion}
AppPublisher=Lawh
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Lawh
DefaultDirName={autopf}\Lawh
DefaultGroupName=لوح
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename=Lawh-Setup-{#AppVersion}
SetupIconFile=..\lawh\ui\assets\lawh.ico
UninstallDisplayIcon={app}\Lawh.exe
UninstallDisplayName=لوح (Lawh)
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Tasks]
Name: "desktopicon"; Description: "إنشاء اختصار على سطح المكتب"; GroupDescription: "اختصارات:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebView2Setup}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: not WebView2Installed

[Icons]
Name: "{autoprograms}\لوح"; Filename: "{app}\Lawh.exe"; Comment: "إدارة قواعد بيانات MySQL"
Name: "{autodesktop}\لوح"; Filename: "{app}\Lawh.exe"; Tasks: desktopicon

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "جارٍ تثبيت مكوّن Microsoft WebView2 اللازم لعرض الواجهة…"; Check: not WebView2Installed; Flags: waituntilterminated
Filename: "{app}\Lawh.exe"; Description: "تشغيل لوح الآن"; Flags: nowait postinstall skipifsilent

[Code]
const
  WV2Key = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasVersion(Root: Integer; Key: String): Boolean;
var
  V: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0');
end;

function WebView2Installed: Boolean;
begin
  Result := HasVersion(HKLM, 'SOFTWARE\WOW6432Node\' + WV2Key)
         or HasVersion(HKLM, 'SOFTWARE\' + WV2Key)
         or HasVersion(HKCU, 'Software\' + WV2Key);
end;
