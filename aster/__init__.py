PROJECT_NAME = "Helios"
APP_TITLE = "Helios System Agent"
APP_VERSION = "1.0.0"
APP_DESCRIPTION = "Helios local AI assistant platform with the Aster system agent"

from .app_factory import create_app

__all__ = [
    "create_app",
    "PROJECT_NAME",
    "APP_TITLE",
    "APP_VERSION",
    "APP_DESCRIPTION",
]
