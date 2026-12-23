"""版本号定义。这里是版本号的唯一来源，源码运行与打包运行一致。"""

APP_NAME = "WorkRecordHub"
APP_NAME_ZH = "工作笔记助手"
__version__ = "1.9.1"


def get_version() -> str:
    """返回当前版本号。"""
    return __version__


if __name__ == "__main__":
    print(get_version())
