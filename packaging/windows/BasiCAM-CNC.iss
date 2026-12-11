; Windows installer of BasiCAM CNC (Inno Setup 6.3 or newer). Built by packaging/build_packages.py:
;   ISCC /DAppVersion=1.8.1 /DProgramDir=<dist\BasiCAM CNC> /DAcceleratorDir=<folder with basicam_rs.pyd> BasiCAM-CNC.iss
;
; The language list comes first and shows each language by its own name; every later page is in the chosen language.
; Nothing is unpacked and no folder is created before Install is pressed on the summary page.
; Silent: setup.exe /VERYSILENT /LANG=de /DIR="C:\BasiCAM" /COMPONENTS="program,engine\rust" /TASKS="desktopicon"

#ifndef AppVersion
  #error Pass /DAppVersion
#endif
#define AppName "BasiCAM CNC"
#define AppExe "BasiCAM CNC.exe"

[Setup]
AppId={{6E0C2C0B-6A55-4C83-9E0B-2F6B3D1B7A18}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=BasiCAM CNC
AppPublisherURL=https://github.com/sharxbyte/BasiCAM_CNC
AppSupportURL=https://github.com/sharxbyte/BasiCAM_CNC/issues
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
LicenseFile={#SourcePath}\..\..\LICENSE
InfoBeforeFile={#SourcePath}\..\..\TERMS_OF_USE.md
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
OutputBaseFilename=BasiCAM-CNC-{#AppVersion}-windows-x64-setup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; For the current user without administrator rights. /ALLUSERS installs for everyone; choosing a protected folder
; offers to start again that way. (Setup's own question for this would come before the language list.)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
ShowLanguageDialog=yes
UsePreviousLanguage=yes
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=no
AllowNoIcons=yes
DisableReadyPage=no
AlwaysShowDirOnReadyPage=yes
AlwaysShowGroupOnReadyPage=yes
AlwaysShowComponentsList=yes
WizardStyle=modern
WizardSizePercent=120,110
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
CloseApplications=yes

[Languages]
Name: "en_US"; MessagesFile: "compiler:Default.isl,en-US.isl"
Name: "en_GB"; MessagesFile: "compiler:Default.isl,en-GB.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "pt_BR"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"

[CustomMessages]
en_US.StandardEdition=Standard (Python)
en_GB.StandardEdition=Standard (Python)
de.StandardEdition=Standard (Python)
es.StandardEdition=Estándar (Python)
fr.StandardEdition=Standard (Python)
it.StandardEdition=Standard (Python)
pt_BR.StandardEdition=Padrão (Python)
ja.StandardEdition=標準 (Python)
en_US.RustEdition=Rust expansion: the standard program plus the native engine
en_GB.RustEdition=Rust expansion: the standard program plus the native engine
de.RustEdition=Rust-Erweiterung: das Standardprogramm plus die native Engine
es.RustEdition=Expansión Rust: el programa estándar más el motor nativo
fr.RustEdition=Extension Rust : le programme standard plus le moteur natif
it.RustEdition=Espansione Rust: il programma standard più il motore nativo
pt_BR.RustEdition=Expansão Rust: o programa padrão mais o motor nativo
ja.RustEdition=Rust 拡張: 標準プログラムとネイティブエンジン
en_US.ProgramFiles=BasiCAM CNC program files
en_GB.ProgramFiles=BasiCAM CNC program files
de.ProgramFiles=Programmdateien von BasiCAM CNC
es.ProgramFiles=Archivos del programa BasiCAM CNC
fr.ProgramFiles=Fichiers du programme BasiCAM CNC
it.ProgramFiles=File di programma di BasiCAM CNC
pt_BR.ProgramFiles=Arquivos do programa BasiCAM CNC
ja.ProgramFiles=BasiCAM CNC プログラムファイル
en_US.EngineGroup=Engine (choose one)
en_GB.EngineGroup=Engine (choose one)
de.EngineGroup=Engine (bitte eine wählen)
es.EngineGroup=Motor (elija uno)
fr.EngineGroup=Moteur (choisissez-en un)
it.EngineGroup=Motore (sceglierne uno)
pt_BR.EngineGroup=Motor (escolha um)
ja.EngineGroup=エンジン (1 つ選択)
en_US.EngineHelp=Both editions have the same features and open the same projects. The Rust expansion streams G-code from its own thread and speeds up fonts, large models, motion checks and nesting. If it cannot be loaded, the program runs on the standard engine.
en_GB.EngineHelp=Both editions have the same features and open the same projects. The Rust expansion streams G-code from its own thread and speeds up fonts, large models, motion checks and nesting. If it cannot be loaded, the program runs on the standard engine.
de.EngineHelp=Beide Ausgaben haben dieselben Funktionen und öffnen dieselben Projekte. Die Rust-Erweiterung sendet G-Code aus einem eigenen Thread und beschleunigt Schriften, große Modelle, Bewegungsprüfung und Verschachtelung. Kann sie nicht geladen werden, läuft das Programm mit der Standard-Engine.
es.EngineHelp=Ambas ediciones tienen las mismas funciones y abren los mismos proyectos. La expansión Rust envía el G-code desde su propio hilo y acelera fuentes, modelos grandes, comprobación de movimientos y anidado. Si no se puede cargar, el programa usa el motor estándar.
fr.EngineHelp=Les deux éditions ont les mêmes fonctions et ouvrent les mêmes projets. L'extension Rust envoie le G-code depuis son propre fil d'exécution et accélère les polices, les grands modèles, le contrôle des mouvements et l'imbrication. Si elle ne peut pas être chargée, le programme utilise le moteur standard.
it.EngineHelp=Le due edizioni hanno le stesse funzioni e aprono gli stessi progetti. L'espansione Rust invia il G-code da un thread proprio e velocizza caratteri, modelli grandi, controllo dei movimenti e nesting. Se non può essere caricata, il programma usa il motore standard.
pt_BR.EngineHelp=As duas edições têm as mesmas funções e abrem os mesmos projetos. A expansão Rust envia o G-code em uma thread própria e acelera fontes, modelos grandes, verificação de movimentos e agrupamento. Se não puder ser carregada, o programa usa o motor padrão.
ja.EngineHelp=どちらのエディションも機能は同じで、同じプロジェクトを開けます。Rust 拡張は専用スレッドから G コードを送信し、フォント、大きなモデル、動作チェック、ネスティングを高速化します。読み込めない場合は標準エンジンで動作します。
en_US.ProgramLanguage=Program language:
en_GB.ProgramLanguage=Program language:
de.ProgramLanguage=Programmsprache:
es.ProgramLanguage=Idioma del programa:
fr.ProgramLanguage=Langue du programme :
it.ProgramLanguage=Lingua del programma:
pt_BR.ProgramLanguage=Idioma do programa:
ja.ProgramLanguage=プログラムの言語:
en_US.NeedsAdmin=Installing in this folder needs administrator rights and makes the program available to every user of this computer. Start Setup again as administrator?
de.NeedsAdmin=Für diesen Ordner sind Administratorrechte nötig; das Programm steht dann allen Benutzern dieses Computers zur Verfügung. Setup als Administrator neu starten?
es.NeedsAdmin=Instalar en esta carpeta requiere permisos de administrador y pone el programa a disposición de todos los usuarios de este equipo. ¿Reiniciar la instalación como administrador?
fr.NeedsAdmin=L'installation dans ce dossier demande des droits d'administrateur et rend le programme disponible pour tous les utilisateurs de cet ordinateur. Relancer l'installation en tant qu'administrateur ?
it.NeedsAdmin=Per installare in questa cartella servono i diritti di amministratore; il programma sarà disponibile per tutti gli utenti di questo computer. Riavviare l'installazione come amministratore?
pt_BR.NeedsAdmin=Instalar nesta pasta exige direitos de administrador e disponibiliza o programa para todos os usuários deste computador. Reiniciar a instalação como administrador?
ja.NeedsAdmin=このフォルダーへのインストールには管理者権限が必要で、このコンピューターのすべてのユーザーがプログラムを使えるようになります。管理者としてセットアップを起動し直しますか?
en_GB.NeedsAdmin=Installing in this folder needs administrator rights and makes the program available to every user of this computer. Start Setup again as administrator?

[Types]
Name: "standard"; Description: "{cm:StandardEdition}"
Name: "rust"; Description: "{cm:RustEdition}"
Name: "custom"; Description: "{cm:EngineGroup}"; Flags: iscustom

[Components]
Name: "program"; Description: "{cm:ProgramFiles}"; Types: standard rust custom; Flags: fixed
Name: "engine"; Description: "{cm:EngineGroup}"; Types: standard rust custom; Flags: fixed
Name: "engine\standard"; Description: "{cm:StandardEdition}"; Types: standard; Flags: exclusive
Name: "engine\rust"; Description: "{cm:RustEdition}"; Types: rust; Flags: exclusive

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; changing from the Rust expansion to Standard takes the old engine away
Type: filesandordirs; Name: "{app}\accelerator"

[Files]
Source: "{#ProgramDir}\*"; DestDir: "{app}"; Components: program; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#AcceleratorDir}\*"; DestDir: "{app}\accelerator"; Components: engine\rust; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; QSettings("BasiCAM", "BasiCAM CNC"), key view/language: the program starts in the language chosen here
Root: HKA; Subkey: "Software\BasiCAM\BasiCAM CNC\view"; ValueType: string; ValueName: "language"; ValueData: "{code:ProgramLanguage}"; Check: LanguageWasChosen

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
var
  EngineNote: TNewStaticText;
  Restarting: Boolean;

function ProgramLanguage(Param: String): String;
begin
  case ActiveLanguage of
    'en_GB': Result := 'en-GB';
    'de': Result := 'de-DE';
    'es': Result := 'es-ES';
    'fr': Result := 'fr-FR';
    'it': Result := 'it-IT';
    'pt_BR': Result := 'pt-BR';
    'ja': Result := 'ja-JP';
  else
    Result := 'en-US';
  end;
end;

function LanguageWasChosen: Boolean;
begin
  // a silent update keeps the language set in the program, unless /LANG names one
  Result := (not WizardSilent) or (ExpandConstant('{param:LANG|}') <> '');
end;

procedure InitializeWizard;
begin
  EngineNote := TNewStaticText.Create(WizardForm);
  EngineNote.Parent := WizardForm.SelectComponentsPage;
  EngineNote.AutoSize := False;
  EngineNote.WordWrap := True;
  EngineNote.Caption := CustomMessage('EngineHelp');
  EngineNote.Left := WizardForm.ComponentsList.Left;
  EngineNote.Width := WizardForm.ComponentsList.Width;
  EngineNote.Height := ScaleY(92);
  EngineNote.Top := WizardForm.ComponentsDiskSpaceLabel.Top - EngineNote.Height - ScaleY(6);
  WizardForm.ComponentsList.Height := EngineNote.Top - WizardForm.ComponentsList.Top - ScaleY(8);
  EngineNote.Anchors := [akLeft, akRight, akBottom];
end;

function IsProtected(Dir: String): Boolean;
var
  Roots: array of String;
  I: Integer;
begin
  Roots := [ExpandConstant('{commonpf64}'), ExpandConstant('{commonpf32}'), ExpandConstant('{win}')];
  Result := False;
  for I := 0 to GetArrayLength(Roots) - 1 do
    if Pos(Lowercase(AddBackslash(Roots[I])), Lowercase(AddBackslash(Dir))) = 1 then
      Result := True;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Code: Integer;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and (not IsAdmin) and IsProtected(WizardDirValue) then
  begin
    Result := False;
    if SuppressibleMsgBox(CustomMessage('NeedsAdmin'), mbConfirmation, MB_YESNO, IDNO) = IDYES then
      if ShellExec('runas', ExpandConstant('{srcexe}'), '/ALLUSERS /LANG=' + ActiveLanguage + ' /DIR="' + WizardDirValue + '"',
        '', SW_SHOWNORMAL, ewNoWait, Code) then
      begin
        Restarting := True;
        WizardForm.Close;
      end;
  end;
end;

procedure CancelButtonClick(CurPageID: Integer; var Cancel, Confirm: Boolean);
begin
  if Restarting then
    Confirm := False;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
var
  Engine: String;
begin
  if WizardIsComponentSelected('engine\rust') then
    Engine := CustomMessage('RustEdition')
  else
    Engine := CustomMessage('StandardEdition');
  Result := MemoDirInfo + NewLine + NewLine + CustomMessage('EngineGroup') + NewLine + Space + Engine + NewLine + NewLine +
    CustomMessage('ProgramLanguage') + NewLine + Space + ProgramLanguage('');
  if MemoGroupInfo <> '' then
    Result := Result + NewLine + NewLine + MemoGroupInfo;
  if MemoTasksInfo <> '' then
    Result := Result + NewLine + NewLine + MemoTasksInfo;
end;
