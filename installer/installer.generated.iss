; Inno Setup script for Mac Fan Control.
; Compile with:  iscc installer\installer.iss
; (or use build_installer.ps1 to do everything end-to-end)

#define AppName        "Mac Fan Control"
#define AppVersion     "1.0.0"
#define AppPublisher   "Mac Fan Control"
#define AppURL         "https://github.com/"
#define AppExeName     "MacFanControl.exe"

[Setup]
; A stable, randomly-generated GUID identifying this app to Windows.
; Do NOT change this between releases or upgrades will break.
AppId={{B7D3F8C2-9E14-4B5A-9F62-3C8A7D1F4E20}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}
DefaultDirName={autopf}\MacFanControl
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile=
OutputDir=..\dist\installer
OutputBaseFilename=MacFanControlInstaller
; SetupIconFile intentionally omitted for local rebuild reliability. Some
; antivirus/resource hooks lock the setup EXE during icon injection.
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
CloseApplications=yes
RestartApplications=no
DisableWelcomePage=no
ShowLanguageDialog=auto
WizardSizePercent=110
UsedUserAreasWarning=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon";   Description: "Create a &desktop shortcut";          GroupDescription: "Additional shortcuts:"
Name: "startmenuicon"; Description: "Create a &Start Menu shortcut";        GroupDescription: "Additional shortcuts:"; Flags: checkedonce

[Files]
Source: "..\dist-build\MacFanControl\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Always clean prior builds so repeated local installer runs don't leave stale
; PyInstaller files, old shortcuts, or the earlier per-user install behind.
Type: filesandordirs; Name: "{app}\*"
Type: filesandordirs; Name: "{localappdata}\Programs\MacFanControl"
Type: filesandordirs; Name: "{userprograms}\Mac Fan Control"
Type: filesandordirs; Name: "{commonprograms}\Mac Fan Control"
Type: files;        Name: "{userdesktop}\Mac Fan Control.lnk"
Type: files;        Name: "{commondesktop}\Mac Fan Control.lnk"

[Icons]
Name: "{group}\{#AppName}";                Filename: "{app}\{#AppExeName}"; Tasks: startmenuicon
Name: "{group}\Uninstall {#AppName}";       Filename: "{uninstallexe}";       Tasks: startmenuicon
Name: "{autodesktop}\{#AppName}";          Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent shellexec

[UninstallDelete]
; Clean up PyInstaller's __pycache__ folders that may appear at runtime.
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
procedure RunOldUninstaller(Path: String);
var
  ResultCode: Integer;
begin
  if FileExists(Path) then
  begin
    Exec(
      Path,
      '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
      '',
      SW_HIDE,
      ewWaitUntilTerminated,
      ResultCode
    );
  end;
end;

function InitializeSetup(): Boolean;
begin
  // Remove our old all-users and earlier per-user installs before laying down
  // the new bundle. Do not touch CrystalIdea's "Macs Fan Control" install.
  RunOldUninstaller(ExpandConstant('{autopf}\MacFanControl\unins000.exe'));
  RunOldUninstaller(ExpandConstant('{localappdata}\Programs\MacFanControl\unins000.exe'));
  Result := True;
end;

