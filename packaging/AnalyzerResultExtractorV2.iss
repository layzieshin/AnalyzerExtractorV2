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
Source: "{tmp}\are-data.path"; DestDir: "{app}"; Flags: external ignoreversion; AfterInstall: RetireClientAssets

#ifndef SandboxCheck
[Icons]
Name: "{autoprograms}\Analyzer Result Extractor"; Filename: "{app}\{#ProgramExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\Analyzer Result Extractor"; Filename: "{app}\{#ProgramExe}"; WorkingDir: "{app}"; Tasks: desktopicon
#endif

[Code]
const
  EdgeKey = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
type
  TPreviousAsset = record
    Path, Backup, Hash: String;
    Moved: Boolean;
  end;
var
  OldAssets: array of TPreviousAsset;
  Completed: Boolean;
  ExistingRoot: String;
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
    ExistingRoot := RemoveBackslashUnlessRoot(Trim(DefaultRoot));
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

// An upgrade may change both Vite filenames. Only retire verified program
// assets, never a directory, a wildcard match or an unrecognised local file.
function VerifiedPreviousAsset(const Name, Hash: String; const Lines: TArrayOfString): Boolean;
var
  I: Integer;
  Entry: String;
begin
  // 2.6.0 replaced the 2.5.3 manifest but left these two assets on disk.
  Result := ((Name = 'index-0Kp9VhJ4.css') and
             (Hash = 'a452e1e31c2ab20058436e72a0b8b5a1f71dede66729d935bb44c5d9ac7d0345')) or
            ((Name = 'index-B-MSLvZ0.js') and
             (Hash = '23b3b483a31df2204b1cc236121c510d14d0d56cd25cf60bc8683ad79127a072'));
  if Result then exit;
  Entry := '"client/assets/' + Name + '": "' + Hash + '"';
  for I := 0 to GetArrayLength(Lines) - 1 do
    if (Trim(Lines[I]) = Entry) or (Trim(Lines[I]) = Entry + ',') then begin
      Result := True;
      exit;
    end;
end;

function UnsafeLink(const Path: String): Boolean;
var
  Item: TFindRec;
begin
  Result := False;
  if FindFirst(Path, Item) then try
    Result := (Item.Attributes and $400) <> 0;
  finally
    FindClose(Item);
  end;
end;

// The backup is deliberately outside rules. No [Files] entry or uninstaller owns it.
function SourceVersion(const AppDir: String): String;
var
  Lines: TArrayOfString;
  Line: String;
  I, J: Integer;
begin
  Result := 'Bestand';
  if not LoadStringsFromFile(AppDir + '\build-info.json', Lines) then exit;
  for I := 0 to GetArrayLength(Lines) - 1 do begin
    Line := Lines[I];
    if Pos('  "version": "', Line) <> 1 then continue;
    Delete(Line, 1, Length('  "version": "'));
    J := Pos('"', Line);
    if (J < 2) or (J > 32) then exit;
    Line := Copy(Line, 1, J - 1);
    for J := 1 to Length(Line) do
      if Pos(Copy(Line, J, 1), '0123456789.') = 0 then exit;
    Result := Line;
    exit;
  end;
end;

procedure ScanRules(const Source, Dest, Relative: String; Entries: TStringList);
var
  Item: TFindRec;
  Rel, Path, Target, JsonPath, Hash: String;
begin
  if not FindFirst(Source + Relative + '*', Item) then
    RaiseException('Regelverzeichnis nicht lesbar: ' + Source + Relative);
  try
    repeat
      if (Item.Name = '.') or (Item.Name = '..') then continue;
      Rel := Relative + Item.Name;
      Path := Source + Rel;
      Target := Dest + Rel;
      if (Item.Attributes and $400) <> 0 then
        RaiseException('Umgeleiteter Regelpfad: ' + Rel);
      if CompareText(ExtractFileExt(Item.Name), '.lock') = 0 then
        RaiseException('Regeln werden bearbeitet. Analyzer auf allen Geräten schließen: ' + Rel);
      JsonPath := Rel;
      StringChangeEx(JsonPath, '\', '/', True);
      if (Item.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then begin
        if (Dest <> '') and not CreateDir(Target) then
          RaiseException('Ordner nicht kopierbar: ' + Rel);
        Entries.Add('"' + JsonPath + '/":null');
        ScanRules(Source, Dest, Rel + '\', Entries);
      end else begin
        Hash := Lowercase(GetSHA256OfFile(Path));
        if (Dest <> '') and not CopyFile(Path, Target, True) then
          RaiseException('Datei nicht kopierbar: ' + Rel);
        Entries.Add('"' + JsonPath + '":"' + Hash + '"');
      end;
    until not FindNext(Item);
  finally
    FindClose(Item);
  end;
end;

function Inventory(const Source, Dest: String): String;
var
  Entries: TStringList;
  I: Integer;
begin
  Entries := TStringList.Create;
  try
    ScanRules(Source, Dest, '', Entries);
    Entries.Sort;
    Result := '';
    for I := 0 to Entries.Count - 1 do begin
      if I > 0 then Result := Result + ',';
      Result := Result + Entries[I];
    end;
  finally
    Entries.Free;
  end;
end;

procedure BackupFolder(const Path: String);
begin
  if UnsafeLink(Path) or (not DirExists(Path) and not CreateDir(Path)) then
    RaiseException('Sicherungsordner nicht verfügbar: ' + Path);
end;

function RulesBeforeSetup(const DataDir: String): String;
var
  Source: String;
begin
  Source := AddBackslash(DataDir) + 'rules';
  if UnsafeLink(DataDir) or UnsafeLink(Source) then
    RaiseException('Umgeleiteter Daten- oder Regelordner.');
  Result := '';
  if DirExists(Source) then
    Result := Inventory(AddBackslash(Source), '')
  else if CompareText(DataDir, ExistingRoot) = 0 then
    RaiseException('Bisheriger Regelordner nicht erreichbar. Datenpfad und Zugriffsrechte prüfen.');
end;

function BackUpRules(const DataDir, AppDir, Expected: String): String;
var
  Source, Parent, Stamp, Version, FinalPath, Stage, ManifestPath: String;
  Lines, Check: TArrayOfString;
  N: Integer;
  Step: String;
begin
  Result := '';
  Source := AddBackslash(DataDir) + 'rules\';
  try
    Step := 'Dateiliste';
    if RulesBeforeSetup(DataDir) <> Expected then
      RaiseException('Regelbestand seit Beginn der Prüfung geändert.');
    if Expected = '' then exit;
    Step := 'Ziel';
    Parent := AddBackslash(DataDir) + 'storage';
    BackupFolder(Parent);
    Parent := Parent + '\Regelsicherungen';
    BackupFolder(Parent);
    Step := 'Version';
    Version := SourceVersion(AppDir);
    Step := 'Zeitstempel';
    Stamp := Parent + '\' + GetDateTimeString('yyyymmdd_hhnnss', '-', ':') + '_v' + Version;
    FinalPath := Stamp;
    N := 0;
    while DirExists(FinalPath) or DirExists(FinalPath + '.partial') do begin
      N := N + 1;
      FinalPath := Stamp + '_' + IntToStr(N);
    end;
    Stage := FinalPath + '.partial';
    Step := 'Kopie';
    if not CreateDir(Stage) or not CreateDir(Stage + '\rules') then
      RaiseException('Neuer Sicherungsordner nicht beschreibbar.');
    if (Inventory(Source, Stage + '\rules\') <> Expected) or
       (Inventory(Stage + '\rules\', '') <> Expected) then
      RaiseException('Regelbestand geändert oder Kopie unvollständig.');
    ManifestPath := Stage + '\manifest.json';
    Step := 'Manifest';
    SetArrayLength(Lines, 1);
    Lines[0] := '{"from":"' + Version + '","to":"{#ProductVersion}","sha256":{' + Expected + '}}';
    if not SaveStringsToUTF8File(ManifestPath, Lines, True) or
       not LoadStringsFromFile(ManifestPath, Check) or (GetArrayLength(Check) <> 1) or
       (Check[0] <> Lines[0]) or (RulesBeforeSetup(DataDir) <> Expected) then
      RaiseException('Sicherungsnachweis oder Regelbestand hat sich geändert.');
    if not RenameFile(Stage, FinalPath) then
      RaiseException('Sicherung konnte nicht abgeschlossen werden.');
    Log('Regeln gesichert und geprüft: ' + FinalPath);
  except
    Result := 'Regelsicherung fehlgeschlagen. Update abgebrochen. ' + Step + ': ' + GetExceptionMessage;
  end;
end;

function InspectClient(const Dir, Incoming: String; Assets: Boolean;
  const Lines: TArrayOfString): String;
var
  Item: TFindRec;
  Path, Hash, Target: String;
  N: Integer;
begin
  Result := '';
  if not DirExists(Dir) then exit;
  if FindFirst(Dir + '\*', Item) then try
    repeat
      if (Item.Name <> '.') and (Item.Name <> '..') then begin
        Path := Dir + '\' + Item.Name;
        Target := Incoming + '\' + Item.Name;
        Result := 'Unbekannte oder veränderte WebView-Datei. Bitte vor dem Update prüfen: ' + Path;
        if (Item.Attributes and $400) <> 0 then exit;
        if (Item.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then begin
          if Assets or (Item.Name <> 'assets') then exit;
          Result := InspectClient(Path, Target, True, Lines);
          if Result <> '' then exit;
        end else if not FileExists(Target) then begin
          if not Assets or (Copy(Item.Name, 1, 6) <> 'index-') or
             ((ExtractFileExt(Item.Name) <> '.js') and (ExtractFileExt(Item.Name) <> '.css')) then exit;
          Hash := Lowercase(GetSHA256OfFile(Path));
          if not VerifiedPreviousAsset(Item.Name, Hash, Lines) then exit;
          N := GetArrayLength(OldAssets);
          SetArrayLength(OldAssets, N + 1);
          OldAssets[N].Path := Path;
          OldAssets[N].Hash := Hash;
          OldAssets[N].Backup := ExpandConstant('{app}\are-upgrade-') + Item.Name;
          if FileExists(OldAssets[N].Backup) or DirExists(OldAssets[N].Backup) then exit;
        end;
        Result := '';
      end;
    until not FindNext(Item);
  finally
    FindClose(Item);
  end;
end;

function PlanClient(const AppDir: String): String;
var
  Dir, Manifest: String;
  Lines: TArrayOfString;
begin
  SetArrayLength(OldAssets, 0);
  Dir := AppDir + '\_internal\AREWebView\client';
  Manifest := AppDir + '\build-info.json';
  Result := 'Umgeleiteter WebView-Ordner oder Katalog. Bitte Installation prüfen.';
  if UnsafeLink(AppDir) or UnsafeLink(AppDir + '\_internal') or
     UnsafeLink(AppDir + '\_internal\AREWebView') or UnsafeLink(Dir) or UnsafeLink(Manifest) then exit;
  if FileExists(Manifest) and not LoadStringsFromFile(Manifest, Lines) then begin
    Result := 'Der bisherige Programmstand kann nicht gelesen werden.';
    exit;
  end;
  Result := InspectClient(Dir, ExpandConstant('{tmp}\') + '{app}\_internal\AREWebView\client', False, Lines);
end;

// Last [Files] action: retain the previous assets until setup succeeds.
procedure RetireClientAssets;
var
  I: Integer;
begin
  for I := 0 to GetArrayLength(OldAssets) - 1 do begin
    if UnsafeLink(OldAssets[I].Path) or
       (Lowercase(GetSHA256OfFile(OldAssets[I].Path)) <> OldAssets[I].Hash) or
       not RenameFile(OldAssets[I].Path, OldAssets[I].Backup) then
      RaiseException('Alte WebView-Datei konnte nicht gesichert werden: ' + OldAssets[I].Path);
    OldAssets[I].Moved := True;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  I: Integer;
begin
  if CurStep <> ssDone then exit;
  Completed := True;
  for I := 0 to GetArrayLength(OldAssets) - 1 do
    if OldAssets[I].Moved and FileExists(OldAssets[I].Backup) and
       not UnsafeLink(OldAssets[I].Backup) and
       (Lowercase(GetSHA256OfFile(OldAssets[I].Backup)) = OldAssets[I].Hash) then
      if not DeleteFile(OldAssets[I].Backup) then
        Log('Gesicherte Vorgängerversion blieb erhalten: ' + OldAssets[I].Backup);
end;

procedure DeinitializeSetup;
var
  I: Integer;
begin
  if Completed then exit;
  for I := 0 to GetArrayLength(OldAssets) - 1 do
    if OldAssets[I].Moved and not RenameFile(OldAssets[I].Backup, OldAssets[I].Path) then
      Log('Bitte WebView-Sicherung wiederherstellen: ' + OldAssets[I].Backup);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  DataDir, AppDir, OriginalRules: String;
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
    OriginalRules := RulesBeforeSetup(DataDir);
  except
    Result := 'Regelsicherung fehlgeschlagen. Update abgebrochen. ' + GetExceptionMessage;
    exit;
  end;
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
  Result := PlanClient(AppDir);
  if Result <> '' then exit;
  SetArrayLength(Lines, 1);
  Lines[0] := DataDir;
  if not SaveStringsToUTF8File(ExpandConstant('{tmp}\are-data.path'), Lines, False) then
    Result := 'Datenordner konnte nicht gespeichert werden.'
  else begin
    WizardForm.PreparingLabel.Caption := 'Vorhandene Regeln werden gesichert und geprüft …';
    Result := BackUpRules(DataDir, AppDir, OriginalRules);
  end;
end;
