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
#define StandardIndexHash GetSHA256OfFile(Bundle + "\rules\index.json")

[Setup]
AppId=AnalyzerResultExtractorV2.User
AppName=Analyzer Result Extractor
SetupIconFile=analyzer.ico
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
Source: "{#RuleInventory}"; DestName: "standard-rules.txt"; Flags: dontcopy
Source: "{#Bootstrapper}"; DestName: "MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy
Source: "{#Bundle}\{#ProgramExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Bundle}\build-info.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Bundle}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs
; Publish the index and then the pointer only after the rule files.
Source: "{#Bundle}\rules\*"; Excludes: "index.json"; DestDir: "{code:DataRoot}\rules"; Flags: onlyifdoesntexist uninsneveruninstall; Check: SeedRules
Source: "{#Bundle}\rules\index.json"; DestDir: "{code:DataRoot}\rules"; Flags: onlyifdoesntexist uninsneveruninstall; Check: FreshCatalog
Source: "{tmp}\are-data.path"; DestDir: "{app}"; Flags: external ignoreversion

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
  Fresh, Repair: Boolean;
  StandardRules: TArrayOfString;

function DataRoot(Param: String): String;
begin
  Result := RemoveBackslashUnlessRoot(Trim(DataPage.Values[0]));
end;

function SeedRules: Boolean;
var
  I: Integer;
begin
  Result := Fresh;
  if Repair then
    for I := 0 to GetArrayLength(StandardRules) - 1 do
      if CompareText(ExtractFileName(CurrentFileName), StandardRules[I]) = 0 then begin
        Result := True;
        exit;
      end;
end;

function FreshCatalog: Boolean;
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
    'Neu: Den Vorschlag übernehmen. Das Setup legt „rules“ und den Standardkatalog an. Umstieg: Den bisherigen Ordner oberhalb von „rules“ wählen. Vorhandene Regeln bleiben erhalten.',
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

function HasEntries(const Dir: String; IgnoreRulesDir: Boolean): Boolean;
var
  Item: TFindRec;
begin
  Result := False;
  if FindFirst(AddBackslash(Dir) + '*', Item) then try
    repeat
      if (Item.Name <> '.') and (Item.Name <> '..') and
         not (IgnoreRulesDir and (CompareText(Item.Name, 'rules') = 0)) then begin
        Result := True;
        exit;
      end;
    until not FindNext(Item);
  finally
    FindClose(Item);
  end;
end;

function ConfirmRules(const Question: String): Boolean;
begin
  if WizardSilent then
    Result := ExpandConstant('{param:CONFIRMRULES|0}') = '1'
  else
    Result := MsgBox(Question + #13#10#13#10 + DataRoot('') + #13#10#13#10 +
        'Vorhandene Dateien bleiben unverändert. Fortfahren?',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;

function PlanRules(const DataDir: String): String;
var
  RulesDir, IndexPath, Question, Missing, Target: String;
  I: Integer;
begin
  Result := '';
  Fresh := False;
  Repair := False;
  RulesDir := AddBackslash(DataDir) + 'rules';
  IndexPath := RulesDir + '\index.json';
  if (CompareText(ExtractFileName(DataDir), 'rules') = 0) then begin
    Result := 'Bitte den Datenordner oberhalb von „rules“ auswählen.';
    exit;
  end;
  if FileExists(DataDir) or FileExists(RulesDir) or DirExists(IndexPath) then begin
    Result := 'Der Pfad für den Datenordner, „rules“ oder „index.json“ ist belegt. Bitte Ordner prüfen.';
    exit;
  end;
  Fresh := not FileExists(IndexPath);
  if not Fresh then begin
    // Never infer gaps in a custom catalog from the contents of the default catalog.
    if CompareText(GetSHA256OfFile(IndexPath), '{#StandardIndexHash}') <> 0 then begin
      Log('Individuellen Regelkatalog unverändert beibehalten.');
      exit;
    end;
  end;
  if GetArrayLength(StandardRules) = 0 then begin
    ExtractTemporaryFile('standard-rules.txt');
    if not LoadStringsFromFile(ExpandConstant('{tmp}\standard-rules.txt'), StandardRules) or
       (GetArrayLength(StandardRules) = 0) then begin
      Result := 'Liste der Standardregeln konnte nicht geladen werden.';
      exit;
    end;
  end;
  Missing := '';
  for I := 0 to GetArrayLength(StandardRules) - 1 do begin
    Target := RulesDir + '\' + StandardRules[I];
    if DirExists(Target) then begin
      Result := 'Ein Ordner blockiert die Regeldatei „' + StandardRules[I] + '“. Bitte Ordner prüfen.';
      exit;
    end;
    if not FileExists(Target) then
      Missing := Missing + #13#10 + StandardRules[I];
  end;
  Question := '';
  if Fresh then begin
    if HasEntries(RulesDir, False) then
      Question := 'Der Katalog fehlt. Den Standardkatalog und fehlende Standarddateien ergänzen? ' +
                  'Eigene Regeln werden nicht automatisch zugeordnet. Bei einem eigenen Katalog stattdessen die Sicherung wiederherstellen.'
    else if HasEntries(DataDir, True) then
      Question := 'Der Ordner enthält bereits Daten, aber keine Regeln. Den Standardkatalog hier neu anlegen?';
  end else if Missing <> '' then begin
    Repair := True;
    Question := 'Den Standardkatalog reparieren und diese fehlenden Regeln wiederherstellen?' + Missing;
  end;
  if Question <> '' then
    if not ConfirmRules(Question) then
      Result := 'Regeln nicht geändert. Bitte einen anderen Datenordner wählen oder die Ergänzung bestätigen.';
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
  if HasEntries(AppDir, False) and not FileExists(AppDir + '\are-data.path') then exit;
  try
    Result := PlanRules(DataDir);
  except
    Log(GetExceptionMessage);
    Result := 'Regelordner konnte nicht geprüft werden. Bitte Pfad und Leserechte prüfen.';
  end;
  if Result <> '' then exit;
  Result := EnsureEdge;
  if Result <> '' then exit;
  Result := ProbeHost;
  if Result <> '' then exit;
  SetArrayLength(Lines, 1);
  Lines[0] := DataDir;
  if not SaveStringsToUTF8File(ExpandConstant('{tmp}\are-data.path'), Lines, False) then
    Result := 'Datenordner konnte nicht gespeichert werden.';
end;
