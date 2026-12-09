; ClipFlow Inno Setup Script
; Compile with: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss

#define MyAppName "ClipFlow"
#define MyAppVersion "2.1.0"
#define MyAppPublisher "ClipFlow Contributors"
#define MyAppURL "https://github.com/tu-usuario/clipflow"
#define MyAppExeName "ClipFlow.exe"
#define MyAppDirName "ClipFlow"

[Setup]
AppId={{A1B2C3D4-E5F6-7890-ABCD-EF1234567890}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppDirName}
DisableDirPage=yes
DefaultGroupName={#MyAppDirName}
DisableProgramGroupPage=yes
OutputDir=installer_output
OutputBaseFilename=ClipFlow_Setup_v{#MyAppVersion}_x64
Compression=lzma/ultra64
SolidCompression=yes
WizardStyle=modern
SetupIconFile=clipflow\static\favicon.ico
UninstallIconFile=clipflow\static\favicon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
LicenseFile=LICENSE.txt
InfoBeforeFile=README.txt
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64
ArchitecturesAllowed=x64

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "quicklaunchicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked; OnlyBelowVersion: 0,6.1
Name: "startup"; Description: "Iniciar ClipFlow al encender el PC"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\ClipFlow\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "clipflow\static\favicon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "Recortador local de videos y streams con subtítulos en español"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"; Comment: "Desinstalar ClipFlow"
Name: "{commondesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "Recortador local de videos y streams con subtítulos en español"; Tasks: desktopicon
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "Recortador local de videos y streams con subtítulos en español"; Tasks: quicklaunchicon
Name: "{commonstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "Iniciar ClipFlow automáticamente"; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\data"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ClipFlow"; ValueData: "{app}\{#MyAppExeName}"; Flags: uninsdeletevalue; Tasks: startup

[Code]
var
  DepCheckPage: TWizardPage;
  DepLabelFFmpeg: TLabel;
  DepLabelOllama: TLabel;
  DepLabelModel: TLabel;
  DepStatusFFmpeg: TLabel;
  DepStatusOllama: TLabel;
  DepStatusModel: TLabel;
  DepBtnRecheck: TButton;
  DepAllOK: Boolean;

function InitializeSetup(): Boolean;
begin
  // Verificar si ya hay una instancia corriendo
  Result := True;
end;

function CheckFFmpeg(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  if Exec('cmd.exe', '/c where ffmpeg >nul 2>nul', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then begin
    Result := (ResultCode = 0);
  end;
end;

function CheckOllama(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  // Verificar si ollama.exe está en PATH o en ubicación estándar
  if Exec('cmd.exe', '/c where ollama >nul 2>nul', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then begin
    Result := (ResultCode = 0);
  end else if FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama.exe')) then begin
    Result := True;
  end else if FileExists(ExpandConstant('{pf}\Ollama\ollama.exe')) then begin
    Result := True;
  end;
end;

function CheckOllamaModel(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  // Verificar si el modelo llama3.2:3b está descargado
  if Exec('cmd.exe', '/c ollama list | findstr /i "llama3.2:3b" >nul 2>nul', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then begin
    Result := (ResultCode = 0);
  end;
end;

function GetDependencyStatus(): String;
var
  FFmpegOK, OllamaOK, ModelOK: Boolean;
begin
  FFmpegOK := CheckFFmpeg();
  OllamaOK := CheckOllama();
  ModelOK := CheckOllamaModel();
  
  DepAllOK := FFmpegOK and OllamaOK and ModelOK;
  
  Result := '';
  if FFmpegOK then
    Result := Result + '✓ FFmpeg: ENCONTRADO en PATH' + #13#10
  else
    Result := Result + '✗ FFmpeg: NO ENCONTRADO (requerido)' + #13#10;
    
  if OllamaOK then
    Result := Result + '✓ Ollama: ENCONTRADO' + #13#10
  else
    Result := Result + '✗ Ollama: NO ENCONTRADO (requerido)' + #13#10;
    
  if ModelOK then
    Result := Result + '✓ Modelo llama3.2:3b: DESCARGADO' + #13#10
  else
    Result := Result + '⚠ Modelo llama3.2:3b: NO DESCARGADO (ejecutar: ollama pull llama3.2:3b)' + #13#10;
end;

procedure UpdateDependencyLabels();
var
  StatusText: String;
begin
  StatusText := GetDependencyStatus();
  
  DepStatusFFmpeg.Caption := '';
  DepStatusOllama.Caption := '';
  DepStatusModel.Caption := '';
  
  // Parsear y asignar a cada label
  if CheckFFmpeg() then
    DepStatusFFmpeg.Caption := '✓ ENCONTRADO'
  else
    DepStatusFFmpeg.Caption := '✗ NO ENCONTRADO';
    
  if CheckOllama() then
    DepStatusOllama.Caption := '✓ ENCONTRADO'
  else
    DepStatusOllama.Caption := '✗ NO ENCONTRADO';
    
  if CheckOllamaModel() then
    DepStatusModel.Caption := '✓ DESCARGADO'
  else
    DepStatusModel.Caption := '⚠ NO DESCARGADO';
end;

procedure RecheckButtonClick(Sender: TObject);
begin
  UpdateDependencyLabels();
end;

procedure CreateDependencyPage();
begin
  DepCheckPage := CreateCustomPage(wpWelcome, 
    'Verificación de dependencias', 
    'ClipFlow requiere ciertas herramientas instaladas en tu sistema. ' +
    'Verifica el estado a continuación:');
  
  // Etiquetas de título
  DepLabelFFmpeg := TLabel.Create(DepCheckPage);
  DepLabelFFmpeg.Parent := DepCheckPage.Surface;
  DepLabelFFmpeg.Left := 0;
  DepLabelFFmpeg.Top := 10;
  DepLabelFFmpeg.Width := DepCheckPage.Surface.Width;
  DepLabelFFmpeg.Height := 20;
  DepLabelFFmpeg.Caption := 'FFmpeg (requerido para procesar video/audio):';
  DepLabelFFmpeg.Font.Style := [fsBold];
  
  DepStatusFFmpeg := TLabel.Create(DepCheckPage);
  DepStatusFFmpeg.Parent := DepCheckPage.Surface;
  DepStatusFFmpeg.Left := 20;
  DepStatusFFmpeg.Top := 35;
  DepStatusFFmpeg.Width := DepCheckPage.Surface.Width - 20;
  DepStatusFFmpeg.Height := 20;
  DepStatusFFmpeg.Caption := 'Comprobando...';
  
  DepLabelOllama := TLabel.Create(DepCheckPage);
  DepLabelOllama.Parent := DepCheckPage.Surface;
  DepLabelOllama.Left := 0;
  DepLabelOllama.Top := 65;
  DepLabelOllama.Width := DepCheckPage.Surface.Width;
  DepLabelOllama.Height := 20;
  DepLabelOllama.Caption := 'Ollama (requerido para IA local - títulos, subtítulos):';
  DepLabelOllama.Font.Style := [fsBold];
  
  DepStatusOllama := TLabel.Create(DepCheckPage);
  DepStatusOllama.Parent := DepCheckPage.Surface;
  DepStatusOllama.Left := 20;
  DepStatusOllama.Top := 90;
  DepStatusOllama.Width := DepCheckPage.Surface.Width - 20;
  DepStatusOllama.Height := 20;
  DepStatusOllama.Caption := 'Comprobando...';
  
  DepLabelModel := TLabel.Create(DepCheckPage);
  DepLabelModel.Parent := DepCheckPage.Surface;
  DepLabelModel.Left := 0;
  DepLabelModel.Top := 120;
  DepLabelModel.Width := DepCheckPage.Surface.Width;
  DepLabelModel.Height := 20;
  DepLabelModel.Caption := 'Modelo llama3.2:3b (para títulos y puntuación semántica):';
  DepLabelModel.Font.Style := [fsBold];
  
  DepStatusModel := TLabel.Create(DepCheckPage);
  DepStatusModel.Parent := DepCheckPage.Surface;
  DepStatusModel.Left := 20;
  DepStatusModel.Top := 145;
  DepStatusModel.Width := DepCheckPage.Surface.Width - 20;
  DepStatusModel.Height := 20;
  DepStatusModel.Caption := 'Comprobando...';
  
  // Botón de re-verificar
  DepBtnRecheck := TButton.Create(DepCheckPage);
  DepBtnRecheck.Parent := DepCheckPage.Surface;
  DepBtnRecheck.Left := 20;
  DepBtnRecheck.Top := 180;
  DepBtnRecheck.Width := 150;
  DepBtnRecheck.Height := 30;
  DepBtnRecheck.Caption := 'Re-verificar';
  DepBtnRecheck.OnClick := @RecheckButtonClick;
  
  // Nota informativa
  with TLabel.Create(DepCheckPage) do begin
    Parent := DepCheckPage.Surface;
    Left := 0;
    Top := 220;
    Width := DepCheckPage.Surface.Width;
    Height := 60;
    Caption := 'Nota: ClipFlow funcionará sin estas dependencias, pero con funcionalidad limitada.' + #13#10 +
             '• Sin FFmpeg: No se pueden crear clips' + #13#10 +
             '• Sin Ollama/modelo: Se usa método heurístico básico (sin IA)' + #13#10 +
             'Instala lo que falte y pulsa "Re-verificar" o continúa la instalación.';
    WordWrap := True;
  end;
end;

procedure InitializeWizard();
begin
  CreateDependencyPage();
  UpdateDependencyLabels();
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    // Crear directorios de datos si no existen
    ForceDirectories(ExpandConstant('{app}\data\clips'));
    ForceDirectories(ExpandConstant('{app}\data\jobs'));
    ForceDirectories(ExpandConstant('{app}\data\live'));
    ForceDirectories(ExpandConstant('{app}\data\tmp'));
    ForceDirectories(ExpandConstant('{app}\data\sources'));
    ForceDirectories(ExpandConstant('{app}\data\editor'));
    ForceDirectories(ExpandConstant('{app}\data\fonts'));
    ForceDirectories(ExpandConstant('{app}\data\brand'));
    ForceDirectories(ExpandConstant('{app}\data\music'));
    ForceDirectories(ExpandConstant('{app}\data\models'));
    ForceDirectories(ExpandConstant('{app}\data\templates'));
    ForceDirectories(ExpandConstant('{app}\data\logs'));
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  // Si estamos en la página de dependencias, siempre permitir continuar
  // (solo es informativa, no bloqueante)
  Result := True;
end;
