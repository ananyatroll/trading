import sys

from loguru import logger

logger.remove()
logger.add(sys.stderr, level="INFO")
logger.add("logs/bot.log", rotation="10 MB", retention="14 days", level="DEBUG")

__all__ = ["logger"]
