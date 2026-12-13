[Setup]
AppId={{7BB6E37C-0D91-4E75-A28C-329CCAD65CB2}
AppName=Tandem
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\Tandem
DefaultGroupName=Tandem
UninstallDisplayIcon={app}\Tandem.exe
SetupIconFile=..\desktop\assets\icon.ico
OutputDir=..\dist
OutputBaseFilename=Tandem-{#Version}-windows-x64
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
WizardStyle=modern
ChangesEnvironment=yes

[Files]
Source: "..\build\electron\win-unpacked\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\engine\tdm.exe"; DestDir: "{app}"; Flags: ignoreversion

[Tasks]
Name: cli; Description: "Add tdm to my PATH"

[Icons]
Name: "{group}\Tandem"; Filename: "{app}\Tandem.exe"
Name: "{autodesktop}\Tandem"; Filename: "{app}\Tandem.exe"

[Code]
procedure UpdatePath(Adding: Boolean);
var
  Current, Entry, Padded: String;
  Position: Integer;
begin
  RegQueryStringValue(HKCU, 'Environment', 'Path', Current);
  Entry := ExpandConstant('{app}');
  Padded := ';' + Current + ';';
  Position := Pos(';' + Lowercase(Entry) + ';', Lowercase(Padded));
  if Adding and (Position = 0) then begin
    if Current <> '' then Current := Current + ';';
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Current + Entry);
  end;
  if not Adding and (Position > 0) then begin
    Delete(Padded, Position + 1, Length(Entry) + 1);
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Copy(Padded, 2, Length(Padded) - 2));
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('cli') then UpdatePath(True);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then UpdatePath(False);
end;
