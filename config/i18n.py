"""I18n 多语言管理器。

用法:
    I18n.set_language("en_US")
    I18n.tr("tray.menu.daily")
    I18n.tr("updater.new_version", version="1.1.0")
"""
import json
import os
import sys


def _resources_dir() -> str:
    """返回 locales 资源目录。

    开发环境: 项目根 resources/locales/
    打包环境(PyInstaller --onefile): sys._MEIPASS/resources/locales/
    """
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, "resources", "locales")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "resources", "locales")


class I18n:
    """单例多语言管理器。"""

    _instance = None
    _lang = "zh_CN"
    _texts: dict = {}
    _fallback_texts: dict = {}

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def set_language(cls, lang: str):
        cls._lang = lang
        cls._load(lang, primary=True)

    @classmethod
    def _load(cls, lang: str, primary: bool):
        path = os.path.join(_resources_dir(), f"{lang}.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if primary:
                cls._texts = data
            else:
                cls._fallback_texts = data
        except (OSError, json.JSONDecodeError):
            if primary:
                cls._texts = {}

    @classmethod
    def load_fallback(cls, lang: str = "zh_CN"):
        """加载备用语言（缺失 key 时回退）。"""
        cls._load(lang, primary=False)

    @classmethod
    def reload(cls):
        """重新加载当前语言文本（切换语言后调用）。"""
        cls._load(cls._lang, primary=True)

    @classmethod
    def tr(cls, key: str, **kwargs) -> str:
        """根据 key 翻译，支持 {name} 格式化参数。缺失时回退到备用语言或 key 本身。"""
        text = cls._texts.get(key)
        if text is None:
            text = cls._fallback_texts.get(key)
        if text is None:
            return key
        if kwargs:
            try:
                return text.format(**kwargs)
            except (KeyError, IndexError):
                return text
        return text

    @classmethod
    def current_lang(cls) -> str:
        return cls._lang
