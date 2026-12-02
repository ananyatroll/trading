"""
Qwen Trading Bot v2 — professional edition.

Broker: Exness Trader API (the website / Web Terminal API). No MT5.
Brain: quant confluence strategy. Qwen only reviews finished signals.
Default: PAPER trading (DRY_RUN=True). Live requires DRY_RUN=False in .env
plus a working Exness API key — see README before you ever flip it.
"""
import asyncio

from ai.llm_client import LLMReviewer
from brokers.exness_web import ExnessWebBroker
from brokers.paper import PaperBroker
from config import settings
from core.engine import TradingEngine
from interfaces.telegram_bot import TelegramInterface
from utils.logger import logger


async def main():
    # Paper mode still uses the Exness-shaped interface, so switching to
    # live changes only the broker class and DRY_RUN — nothing else.
    if settings.DRY_RUN:
        broker = PaperBroker()
        logger.info("PAPER mode — no real orders will be sent.")
    else:
        broker = ExnessWebBroker()
        if not await broker.connect():
            logger.error("Could not connect to the Exness Web API. Staying down for safety.")
            return

    reviewer = LLMReviewer()
    tg = TelegramInterface()
    engine = TradingEngine(broker, reviewer, tg.send_message)
    tg.set_engine(engine, broker)

    await tg.start_polling()
    if settings.TG_ALLOWED_CHATS:
        await tg.send_message("🤖 Qwen Trading Bot v2 online. Mode: " +
                              ("PAPER" if settings.DRY_RUN else "LIVE"))
    engine.start_background(tg.app)
    logger.info("Engine running in background. Send /status on Telegram.")

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        engine.stop()
        await broker.close()
        await reviewer.close()


if __name__ == "__main__":
    asyncio.run(main())
