; Instalador do Extrator PJe (Inno Setup 6).
;
;   iscc /DVersao=0.1.0 empacotamento\instalador.iss
;
; Usa a pasta montada por empacotamento/construir.py (dist\Extrator PJe).
; Instalação por usuário, sem administrador: máquinas corporativas costumam
; bloquear a instalação como administrador. Os dados (extrações, configurações,
; chaves no cofre do Windows) não são apagados na desinstalação.

#ifndef Versao
  #define Versao "0.0.0"
#endif
#define Nome "Extrator PJe"
#define Origem "..\dist\Extrator PJe"

[Setup]
; AppId fixo: atualizações substituem a versão instalada.
AppId={{1ba8635d-218c-4fa1-a2b6-ac4f389174e7}
AppName={#Nome}
AppVersion={#Versao}
AppVerName={#Nome} {#Versao}
AppPublisher=Extrator PJe
AppPublisherURL=https://github.com/cmsdutra/extrator-pje
AppSupportURL=https://github.com/cmsdutra/extrator-pje/issues
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#Nome}
DisableProgramGroupPage=yes
DisableDirPage=auto
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=ExtratorPJe-{#Versao}-instalador
SetupIconFile=build\icone.ico
UninstallDisplayIcon={app}\{#Nome}.exe
UninstallDisplayName={#Nome}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Fecha o programa aberto antes de atualizar.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "atalho"; Description: "Criar atalho na área de trabalho"; Flags: unchecked

[Files]
Source: "{#Origem}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Versão anterior: bibliotecas que deixaram de existir não podem sobrar.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\tesseract"

[Icons]
Name: "{autoprograms}\{#Nome}"; Filename: "{app}\{#Nome}.exe"
Name: "{autodesktop}\{#Nome}"; Filename: "{app}\{#Nome}.exe"; Tasks: atalho

[Run]
Filename: "{app}\{#Nome}.exe"; Description: "Abrir o {#Nome}"; Flags: nowait postinstall skipifsilent
