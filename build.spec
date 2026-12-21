# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置: 目录模式(onedir) + 无控制台 + 精简体积。

用法: python -m PyInstaller build.spec
产物: dist/Typora/ （文件夹，内含 Typora.exe）

注意: exe 名必须保持 Typora。本机装有透明加密/文档加密客户端，
      笔记目录下的文件对白名单进程才返回解密明文；Typora.exe 在白名单内，
      改名后读到的是密文，会导致任务文件解析失败。

onedir 而非 onefile 的原因:
  onefile 每次启动都要把约 46MB 内容解压到 %TEMP%\\_MEIxxxx，
  启动 1-3 秒且容易被杀毒软件误报；onedir 直接加载，启动亚秒级。
  分发给用户时由 installer.iss 封装成单个安装包。

体积优化:
  - 不再 collect_data_files('PySide6')（避免 QML/翻译/素材文件）
  - 排除 40+ 个未使用的 Qt 模块
  - 关闭 UPX（避免杀毒误报，按用户要求）
"""
import os

block_cipher = None

BASE_DIR = os.path.dirname(os.path.abspath(SPEC))

# 打包资源: locales JSON + changelog（必需）+ 图标（可选）
# datas = [(源路径, 包内目标目录), ...]
# 注意: 第二元素是"目录", 不是文件路径
datas = [
    (os.path.join(BASE_DIR, 'resources', 'locales'),
     os.path.join('resources', 'locales')),
    (os.path.join(BASE_DIR, 'resources', 'changelog.json'),
     'resources'),
    (os.path.join(BASE_DIR, 'docs', '周报提示词'),
     'docs'),
]
icon_path = os.path.join(BASE_DIR, 'resources', 'icon.ico')
if os.path.exists(icon_path):
    datas.append((icon_path, 'resources'))

# 排除大量未使用的 PySide6 Qt 模块 + Python 重型模块
# 本项目仅用 QtCore/QtGui/QtWidgets + shiboken6
excludes = [
    # Python 标准库 / 第三方重型模块
    'tkinter', 'matplotlib', 'numpy', 'scipy', 'pandas', 'PIL',
    'PyQt5', 'PyQt6', 'IPython', 'jupyter', 'notebook',
    'pytest', 'doctest', 'pydoc', 'unittest', 'test', 'tests',

    # PySide6 - Qt 3D 模块
    'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.Qt3DAnimation',
    'PySide6.Qt3DExtras', 'PySide6.Qt3DInput', 'PySide6.Qt3DLogic',

    # PySide6 - 图表/数据可视化
    'PySide6.QtCharts', 'PySide6.QtDataVisualization',
    'PySide6.QtDataVisualization2D', 'PySide6.QtDataVisualization3D',
    'PySide6.QtChartsQml', 'PySide6.QtDataVisualizationQml',

    # PySide6 - 多媒体
    'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets',
    'PySide6.QtSpatialAudio',

    # PySide6 - 网络/WebEngine
    'PySide6.QtNetwork', 'PySide6.QtNetworkAuth',
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
    'PySide6.QtWebEngineQuick', 'PySide6.QtWebSockets',
    'PySide6.QtWebChannel', 'PySide6.QtWebCore',
    'PySide6.QtHttpServer',

    # PySide6 - QML/Quick（本项目用 QtWidgets 不用 QML）
    'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuick3D',
    'PySide6.QtQuick3DUtils', 'PySide6.QtQuickControls2',
    'PySide6.QtQuickTemplates2', 'PySide6.QtQuickWidgets',
    'PySide6.QtQuickTest', 'PySide6.QtQuickParticles',
    'PySide6.QtQuickShapes', 'PySide6.QtQuickTimeline',
    'PySide6.QtLabsQmlModels', 'PySide6.QtLabsSettings',
    'PySide6.QtLabsWavechart', 'PySide6.QtLabsFolderListModel',

    # PySide6 - 其他不需要的模块
    'PySide6.QtTest', 'PySide6.QtHelp', 'PySide6.QtLocation',
    'PySide6.QtPositioning', 'PySide6.QtSensors', 'PySide6.QtSerialPort',
    'PySide6.QtBluetooth', 'PySide6.QtNfc', 'PySide6.QtPdf',
    'PySide6.QtPrintSupport', 'PySide6.QtOpenGL',
    'PySide6.QtOpenGLWidgets', 'PySide6.QtDesigner',
    'PySide6.QtUiTools', 'PySide6.QtUiPlugin',
    'PySide6.QtTextToSpeech', 'PySide6.QtScxml',
    'PySide6.QtScxmlQml', 'PySide6.QtStateMachine',
    'PySide6.QtStateMachineQml', 'PySide6.QtShaderTools',
    'PySide6.QtConcurrent', 'PySide6.QtAsync',
    'PySide6.QtRemoteObjects', 'PySide6.QtRepParser',
    'PySide6.QtVirtualKeyboard', 'PySide6.QtVirtualKeyboardQml',
    'PySide6.QtAxContainer', 'PySide6.QtPrintSupport',
    'PySide6.QtPdfWidgets', 'PySide6.QtQuickEffects',
    'PySide6.QtQuickDialogs', 'PySide6.QtQuickDialogs2',
    'PySide6.QtQuickLayout', 'PySide6.QtQuick3DParticles',
    'PySide6.QtQuickNatronizer',
]

a = Analysis(
    ['main.py'],
    pathex=[BASE_DIR],
    binaries=[],
    datas=datas,
    # 项目内通过延迟导入使用的模块必须显式声明，
    # 否则 PyInstaller 可能因编译异常将其判定为 InvalidSourceModule 而漏包。
    hiddenimports=[
        'packaging', 'packaging.version',
        'core.ai_weekly',
        'ui.dialogs.settings_panel', 'ui.dialogs.knowledge_dialogs',
        'ui.dialogs.task_dialogs', 'ui.dialogs.about_dialog',
        'ui.dialogs.git_sync_dialog', 'ui.dialogs.weekly_dialogs',
        'ui.dialogs.search_dialog', 'ui.dialogs.update_dialog',
        'data.index_db', 'services.task_service', 'services.reminder_service',
        'ui.theme', 'ui.icons', 'ui.components', 'ui.shell', 'ui.quick_add',
        'ui.tray',
        'ui.pages.today', 'ui.pages.tasks', 'ui.pages.settings',
        'ui.pages.reminders', 'ui.pages.search', 'ui.pages.knowledge',
        'ui.pages.stats', 'ui.pages.calendar', 'ui.pages.publish',
        'ui.pages.toolbox', 'ui.pages.placeholder',
        'PySide6.QtSvg',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,     # onedir: 依赖放到 COLLECT 目录，不打进 exe
    name='Typora',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # 按用户要求不启用 UPX
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,            # --windowed 无控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path if os.path.exists(icon_path) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Typora',
)
