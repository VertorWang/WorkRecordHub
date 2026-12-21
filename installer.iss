; Inno Setup 安装脚本：把 dist\Typora\ 目录封装成单个安装包。
; 编译：iscc installer.iss    产物：dist\WorkRecordHubSetup-<版本>.exe
; 说明：安装到当前用户目录，不需要管理员权限，config.json 可正常写入。

#define MyAppName "工作笔记助手"
#define MyAppExeName "Typora.exe"
#define MyAppVersion "1.9.0"

[Setup]
AppId={{C8FC71DD-5D3B-4FEA-82F0-0221A98003CA}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=工作笔记助手
DefaultDirName={localappdata}\Programs\WorkRecordHub
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=WorkRecordHubSetup-{#MyAppVersion}
SetupIconFile=resources\icon.ico
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
UninstallDisplayIcon={app}\{#MyAppExeName}

; Inno Setup 官方安装包不自带简体中文语言文件，
; 直接在 [Messages] 覆盖默认语言的关键文案（键名均取自 Default.isl）。
[Messages]
WizardSelectDir=选择安装位置
WizardSelectTasks=选择附加任务
WizardReady=准备安装
WelcomeLabel1=欢迎使用 [name] 安装向导
WelcomeLabel2=这将安装 [name/ver] 到您的电脑。%n%n建议继续前关闭其他应用程序。
SelectDirDesc=应该把 [name] 安装到哪里？
SelectDirLabel3=安装程序将把 [name] 安装到以下文件夹。
SelectDirBrowseLabel=点击「下一步」继续。如需选择其他文件夹，请点击「浏览」。
DiskSpaceMBLabel=至少需要 [mb] MB 可用磁盘空间。
SelectTasksDesc=需要执行哪些附加任务？
SelectTasksLabel2=请选择安装 [name] 时希望执行的附加任务，然后点击「下一步」。
ReadyLabel1=安装程序已准备好，即将开始在您的电脑上安装 [name]。
ReadyLabel2a=点击「安装」开始安装；如需检查或修改设置，请点击「上一步」。
ReadyLabel2b=点击「安装」开始安装。
ReadyMemoDir=安装位置：
ReadyMemoTasks=附加任务：
PreparingDesc=安装程序正在准备安装 [name]。
InstallingLabel=正在安装 [name]，请稍候。
FinishedHeadingLabel=[name] 安装完成
FinishedLabel=已完成 [name] 的安装。可以通过开始菜单或桌面快捷方式启动。
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&B)...

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Files]
Source: "dist\Typora\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; 不携带开发机配置；首次启动由 AppSettings 自动生成 config.json

[Icons]
Name: "{userprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
const
  { 与 [Setup] 的 AppId 对应，用于在注册表中查询已安装版本 }
  UninstallRegKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{8C4B1E52-7A3D-4C2B-9E71-3F5A2C8D6B14}_is1';
  RunRegKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  { 与程序内 ui/dialogs/settings_panel.py 的 APP_REG_NAME 保持一致 }
  AutoStartValueName = 'WorkRecordHub';

var
  PrevVersion: String;
  PrevLocation: String;
  PrevAutoStart: String;
  NeedUninstall: Boolean;

function GetPreviousInstall(var Version, Location: String): Boolean;
begin
  Result := RegQueryStringValue(HKCU, UninstallRegKey, 'DisplayVersion', Version);
  if Result and (not RegQueryStringValue(HKCU, UninstallRegKey, 'InstallLocation', Location)) then
    Location := '';
end;

function ReadAutoStart(): String;
var
  Value: String;
begin
  if RegQueryStringValue(HKCU, RunRegKey, AutoStartValueName, Value) then
    Result := Value
  else
    Result := '';
end;

function InitializeSetup(): Boolean;
var
  Msg: String;
begin
  Result := True;
  NeedUninstall := False;
  { 记录用户原有的开机自启状态：卸载会清掉 Run 项，装完再恢复 }
  PrevAutoStart := ReadAutoStart();

  if not GetPreviousInstall(PrevVersion, PrevLocation) then
    Exit;

  { 静默安装不弹窗，按同样流程先卸载旧版本 }
  if WizardSilent then
  begin
    NeedUninstall := True;
    Exit;
  end;

  Msg := '检测到已安装的旧版本：' + PrevVersion;
  if PrevLocation <> '' then
    Msg := Msg + #13#10 + '安装位置：' + PrevLocation;
  Msg := Msg + #13#10#13#10 +
         '安装前会先卸载旧版本，避免新旧文件混在一起。' + #13#10 +
         '卸载不会删除 config.json、日志和笔记数据。' + #13#10 +
         '请先退出正在运行的旧版本程序。' + #13#10 +
         '如需更改安装目录，可在下一步的「选择安装位置」中修改。' + #13#10#13#10 +
         '是否继续安装？';

  if MsgBox(Msg, mbConfirmation, MB_YESNO) = IDNO then
  begin
    Result := False;
    Exit;
  end;
  NeedUninstall := True;
end;

function UninstallPrevious(): String;
var
  Uninst: String;
  Code: Integer;
begin
  Result := '';
  if PrevLocation = '' then
  begin
    Result := '无法确定旧版本的安装位置，请从「设置 → 应用」手动卸载后重试。';
    Exit;
  end;
  Uninst := AddBackslash(RemoveQuotes(PrevLocation)) + 'unins000.exe';
  if not FileExists(Uninst) then
  begin
    Result := '未找到旧版本的卸载程序：' + #13#10 + Uninst + #13#10#13#10 +
              '请从「设置 → 应用」手动卸载旧版本后重试。';
    Exit;
  end;
  if not Exec(Uninst, '/SILENT /NORESTART', '', SW_SHOW, ewWaitUntilTerminated, Code) then
    Result := '启动旧版本卸载程序失败，请手动卸载后重试。';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  NeedsRestart := False;
  Result := '';
  if NeedUninstall then
    Result := UninstallPrevious();
end;

{ 安装完成后恢复开机自启（指向新目录的 exe），避免升级丢失自启设置 }
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (PrevAutoStart <> '') then
    RegWriteStringValue(HKCU, RunRegKey, AutoStartValueName,
      ExpandConstant('{app}\{#MyAppExeName}'));
end;

{ 卸载时清理开机自启项，避免遗留指向已删除 exe 的启动项 }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKCU, RunRegKey, AutoStartValueName);
end;

{ 程序需要在自己目录写 config.json 和 logs，
  装到 Program Files 这类受保护目录会导致设置保存失败，这里提前拦住。 }
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    if Pos('\PROGRAM FILES', Uppercase(WizardDirValue)) > 0 then
    begin
      MsgBox('不能安装在 Program Files 目录下：' + #13#10 + #13#10 +
             '该目录需要管理员权限，程序无法在里面保存配置文件。' + #13#10 +
             '请保持默认位置，或改选其他个人目录（例如 D:\Tools\WorkRecordHub）。',
             mbError, MB_OK);
      Result := False;
    end;
  end;
end;
