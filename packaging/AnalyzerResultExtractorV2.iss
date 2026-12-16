#ifndef ProductVersion
  #error ProductVersion must be supplied by the release build
#endif
#ifndef Bundle
  #error Bundle must point to a qualified --webview onedir
#endif
#ifndef Bootstrapper
  #error Supply the verified Microsoft Evergreen bootstrapper
#endif
#define Product "AnalyzerResultExtractorV2"
#define ProgramExe Product + ".exe"

[Setup]
AppId=AnalyzerResultExtractorV2.User
AppName=Analyzer Result Extractor
AppVersion={#ProductVersion}
VersionInfoVersion={#ProductVersion}
DefaultDirName={localappdata}\Programs\{#Product}
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
MinVersion=10.0.22000
AllowNetworkDrive=no
AllowUNCPath=no
UsePreviousTasks=yes
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#ProgramExe}
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
OutputBaseFilename={#Product}-v{#ProductVersion}-Setup-x64
CloseApplications=yes
RestartApplications=no
SetupLogging=no
#ifdef SandboxCheck
; Isolated throw-away qualification without shortcuts or Add/Remove Programs changes.
Uninstallable=no
#endif

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Desktopverknüpfung erstellen"; Flags: unchecked

[Files]
Source: "{#Bootstrapper}"; DestName: "MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy
Source: "{#Bundle}\{#ProgramExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Bundle}\build-info.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Bundle}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs
Source: "{tmp}\are-data.path"; DestDir: "{app}"; Flags: external ignoreversion
Source: "{#Bundle}\rules\*"; DestDir: "{code:DataRoot}\rules"; Flags: onlyifdoesntexist uninsneveruninstall; Check: SeedRules

#ifndef SandboxCheck
[Icons]
Name: "{autoprograms}\Analyzer Result Extractor"; Filename: "{app}\{#ProgramExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\Analyzer Result Extractor"; Filename: "{app}\{#ProgramExe}"; WorkingDir: "{app}"; Tasks: desktopicon
#endif

[Code]
const
  EdgeKey = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
var
  DataPage: TInputDirWizardPage;
  Fresh: Boolean;

function DataRoot(Param: String): String;
begin
  Result := RemoveBackslashUnlessRoot(Trim(DataPage.Values[0]));
end;

function SeedRules: Boolean;
begin
  Result := Fresh;
end;

function EdgePresent: Boolean;
var
  Version: String;
begin
  Result := (RegQueryStringValue(HKLM32, EdgeKey, 'pv', Version) and
             (Version <> '') and (Version <> '0.0.0.0')) or
            (RegQueryStringValue(HKCU32, EdgeKey, 'pv', Version) and
             (Version <> '') and (Version <> '0.0.0.0'));
end;

function EnsureEdge: String;
var
  Code: Integer;
begin
  Result := '';
  if EdgePresent then exit;
  Result := 'Microsoft Edge WebView2 fehlt. Bitte die Evergreen Runtime installieren und das Setup neu starten.';
  if WizardSilent then exit;
  if MsgBox('WebView2 fehlt. Jetzt von Microsoft herunterladen und installieren?' + #13#10 +
            'Dafür ist Internet erforderlich.', mbConfirmation, MB_YESNO) <> IDYES then exit;
  ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
  if Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install',
          '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0) and EdgePresent then
    Result := '';
end;

procedure InitializeWizard;
var
  Existing: TArrayOfString;
  DefaultRoot, Marker: String;
begin
  DataPage := CreateInputDirPage(wpSelectDir, 'Datenordner', 'Wo arbeitet der Analyzer?',
    'Neu: Leeren Ordner verwenden. Umstieg von ZIP: Bisherigen Analyzer-Ordner mit dem Unterordner „rules“ auswählen. Es wird nichts verschoben oder ersetzt.',
    False, '');
  DataPage.Add('Daten, Regeln und Einstellungen:');
  DefaultRoot := ExpandConstant('{localappdata}\{#Product}\Daten');
  Marker := AddBackslash(WizardDirValue) + 'are-data.path';
  if FileExists(Marker) then begin
    if not LoadStringsFromFile(Marker, Existing) or (GetArrayLength(Existing) <> 1) then
      RaiseException('Der bisherige Datenordner konnte nicht ermittelt werden.');
    DefaultRoot := Existing[0];
  end;
  if GetEnv('ARE_HOME') <> '' then begin
    DataPage.Values[0] := GetEnv('ARE_HOME');
    DataPage.Edits[0].Enabled := False;
    DataPage.Buttons[0].Enabled := False;
    DataPage.SubCaptionLabel.Caption := 'Der Datenordner ist durch ARE_HOME vorgegeben.';
  end else
    DataPage.Values[0] := ExpandConstant('{param:DATADIR|' + DefaultRoot + '}');
end;

function HasEntries(const Dir: String): Boolean;
var
  Item: TFindRec;
begin
  Result := False;
  if FindFirst(AddBackslash(Dir) + '*', Item) then try
    repeat
      if (Item.Name <> '.') and (Item.Name <> '..') then begin
        Result := True;
        exit;
      end;
    until not FindNext(Item);
  finally
    FindClose(Item);
  end;
end;

function ProbeHost: String;
var
  HostDir: String;
  Code: Integer;
  Output: TExecOutput;
begin
  Result := 'WebView-Startprüfung fehlgeschlagen. WebView2 und die Ausführungsrechte des Programmordners prüfen.';
  try
    WizardForm.PreparingLabel.Caption := 'WebView2 und Oberfläche werden geprüft …';
    ExtractTemporaryFiles('{app}\_internal\AREWebView\*');
    HostDir := ExpandConstant('{tmp}\') + '{app}\_internal\AREWebView';
    if ExecAndCaptureOutput(HostDir + '\AREWebView.exe', '--probe', HostDir,
          SW_HIDE, ewWaitUntilTerminated, Code, Output) and (Code = 0) and
          (GetArrayLength(Output.StdOut) = 1) and (Trim(Output.StdOut[0]) = 'ARE_WEBVIEW_READY') then
      Result := '';
  except
    Log(GetExceptionMessage);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  DataDir, AppDir: String;
  Lines: TArrayOfString;
begin
  DataDir := DataRoot('');
  AppDir := RemoveBackslashUnlessRoot(ExpandFileName(WizardDirValue));
  Result := 'Bitte einen separaten, absoluten Datenordner auswählen.';
  if (DataDir = '') or (CompareText(DataDir, ExpandFileName(DataDir)) <> 0) or
     (Pos(Uppercase(AddBackslash(AppDir)), Uppercase(AddBackslash(DataDir))) = 1) or
     (Pos(Uppercase(AddBackslash(DataDir)), Uppercase(AddBackslash(AppDir))) = 1) then exit;
  Result := 'Programmordner ist nicht leer. Bitte keine portable Version überschreiben.';
  if HasEntries(AppDir) and not FileExists(AppDir + '\are-data.path') then exit;
  Fresh := not FileExists(DataDir + '\rules\index.json');
  Result := 'Datenordner enthält keinen vollständigen Regelkatalog. Bitte Ordner prüfen.';
  if Fresh and (HasEntries(DataDir) or DirExists(DataDir + '\rules') or FileExists(AppDir + '\are-data.path')) then exit;
  Result := EnsureEdge;
  if Result <> '' then exit;
  Result := ProbeHost;
  if Result <> '' then exit;
  SetArrayLength(Lines, 1);
  Lines[0] := DataDir;
  if not SaveStringsToUTF8File(ExpandConstant('{tmp}\are-data.path'), Lines, False) then
    Result := 'Datenordner konnte nicht gespeichert werden.';
end;
