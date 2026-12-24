; Inno Setup script для LiveLibCompare (LLC-078).
;
; Компиляция: iscc installer.iss (требуется Inno Setup 6, не входит в build.py —
; portable ZIP является primary distribution, installer опционален).
;
; Принципы:
; - user-local install ({localappdata}\Programs) — не требует прав администратора
;   и не конфликтует с записываемыми paths: данные приложения всегда в
;   LOCALAPPDATA\LiveLibCompare независимо от каталога установки;
; - uninstall НЕ удаляет пользовательские данные (saves/settings/logs) —
;   они переживают reinstall/update по умолчанию.

#define AppVersion "3.2.63"
; синхронизация версии: build.py/CI должны сверять AppVersion с config.APP_VERSION
; (см. tests/offline/test_build_script.py — installer script покрыт проверкой)

[Setup]
AppId={{8F3A2B71-4E6D-4C9A-B5E1-7D2F0A9C3B44}
AppName=LiveLib Compare
AppVersion={#AppVersion}
AppVerName=LiveLib Compare {#AppVersion}
DefaultDirName={localappdata}\Programs\LiveLibCompare
DefaultGroupName=LiveLib Compare
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=LiveLibCompare-{#AppVersion}-setup
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=LiveLib Compare
; single-instance mutex приложения: инсталлятор умеет закрывать/дожидаться
; завершения работающего экземпляра — критично для автообновления
AppMutex=LiveLibCompareSingleInstance
CloseApplications=yes
CloseApplicationsFilter=LiveLibCompare.exe
SetupIconFile=static/icons/app.ico
UninstallDisplayIcon={app}\LiveLibCompare.exe

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
; onedir content целиком, включая _internal
Source: "dist\LiveLibCompare\LiveLibCompare.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\LiveLibCompare\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\LiveLibCompare\extension\*"; DestDir: "{app}\extension"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\LiveLib Compare"; Filename: "{app}\LiveLibCompare.exe"
Name: "{group}\Удалить LiveLib Compare"; Filename: "{uninstallexe}"
Name: "{userdesktop}\LiveLib Compare"; Filename: "{app}\LiveLibCompare.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"

[Run]
Filename: "{app}\LiveLibCompare.exe"; Description: "Запустить LiveLib Compare"; Flags: nowait postinstall

[UninstallDelete]
; только artifacts самой установки; LOCALAPPDATA\LiveLibCompare (данные) не трогаем
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\extension"
