import asyncio
from interfaces.telegram_bot import TelegramInterface
from core.engine import TradingEngine
from utils.logger import logger
from config import settings

async def main():
    logger.info("Initializing bot components...")
    
    tg_bot = TelegramInterface()
    engine = TradingEngine(tg_bot)
    tg_bot.set_engine(engine)

    try:
        # Start Telegram polling with retries for transient network timeouts.
        started = False
        for attempt in range(1, 4):
            try:
                await tg_bot.start_polling()
                started = True
                logger.info("Telegram Bot connected. Send /start to begin trading loop.")
                break
            except Exception as e:
                logger.error(f"Telegram startup attempt {attempt}/3 failed: {e}")
                if attempt < 3:
                    await asyncio.sleep(3 * attempt)
                else:
                    raise

        if not started:
            return

        if settings.AUTONOMOUS_MODE:
            has_creds = bool(
                settings.DEEPSEEK_API_KEY and
                settings.EXNESS_LOGIN and
                settings.EXNESS_PASSWORD and
                settings.EXNESS_SERVER
            )
            if has_creds:
                engine.active_symbols = list(settings.scan_symbols)
                auto_started = engine.start_background(tg_bot.app)
                if auto_started:
                    logger.info(
                        f"Autonomous mode enabled: scanning {len(engine.active_symbols)} pairs every "
                        f"{int(settings.SCAN_INTERVAL_SECONDS)}s"
                    )
                    await tg_bot.send_message(
                        f"🤖 **Autonomous Mode Enabled**\n"
                        f"Scanning {len(engine.active_symbols)} pairs every {int(settings.SCAN_INTERVAL_SECONDS)}s.\n"
                        f"Use /market to set preferred pair(s) anytime."
                    )
            else:
                logger.warning("Autonomous mode enabled but credentials are incomplete. Run /start to configure.")
        
        # Keep main thread alive
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutting down...")
    finally:
        engine.stop()
        updater = getattr(tg_bot.app, "updater", None)
        if updater and getattr(updater, "running", False):
            await updater.stop()
        if getattr(tg_bot.app, "running", False):
            await tg_bot.app.stop()
        try:
            await tg_bot.app.shutdown()
        except Exception as e:
            logger.warning(f"Telegram shutdown warning: {e}")

if __name__ == "__main__":
    asyncio.run(main())