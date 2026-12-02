"""Telegram control panel. Only chat IDs in TG_ALLOWED_CHATS can command it."""
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from config import settings
from utils.logger import logger


class TelegramInterface:
    def __init__(self, engine=None, broker=None):
        self.engine = engine
        self.broker = broker
        self.app = Application.builder().token(settings.TG_BOT_TOKEN).build()
        for name, fn in (("start", self._start), ("stop", self._stop_cmd),
                         ("status", self._status), ("positions", self._positions),
                         ("balance", self._balance), ("halt", self._halt),
                         ("resume", self._resume)):
            self.app.add_handler(CommandHandler(name, fn))

    def set_engine(self, engine, broker=None):
        self.engine = engine
        self.broker = broker or getattr(engine, "broker", None)

    def _allowed(self, update: Update) -> bool:
        allowed = settings.allowed_chats
        return not allowed or update.effective_chat.id in allowed

    async def send_message(self, text: str):
        for chat_id in settings.allowed_chats:
            try:
                await self.app.bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown")
            except Exception as e:
                logger.warning(f"Telegram send failed for {chat_id}: {e}")

    async def _guard(self, update: Update) -> bool:
        if not self._allowed(update):
            await update.message.reply_text("Not authorised.")
            return False
        return True

    async def _start(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        if self.engine and self.engine.start_background(self.app):
            await update.message.reply_text("▶️ Engine started. Mode: " +
                                            ("PAPER (dry run)" if settings.DRY_RUN else "LIVE"))
        else:
            await update.message.reply_text("Engine is already running.")

    async def _stop_cmd(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        if self.engine:
            self.engine.stop()
        await update.message.reply_text("⏹ Engine stopped.")

    async def _status(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        st = self.engine.state.data if self.engine else {}
        await update.message.reply_text(
            f"Running: {bool(self.engine and self.engine.is_running)}\n"
            f"Mode: {'PAPER' if settings.DRY_RUN else 'LIVE'}\n"
            f"Halted: {st.get('halted')} {st.get('halt_reason', '')}\n"
            f"Consecutive losses: {st.get('consecutive_losses')}")

    async def _balance(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        acc = await self.broker.get_account()
        await update.message.reply_text(
            f"Balance: {acc['balance']:.2f} {acc['currency']}\nEquity: {acc['equity']:.2f}\nFree margin: {acc['free_margin']:.2f}")

    async def _positions(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        rows = await self.broker.get_positions()
        if not rows:
            await update.message.reply_text("No open positions.")
            return
        text = "\n".join(f"{p['symbol']} {p['side']} {p['volume']} @ {p['open_price']} "
                         f"SL {p['sl']} TP {p['tp']} P/L {p.get('profit', 0):.2f}" for p in rows)
        await update.message.reply_text(text)

    async def _halt(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        self.engine.state.halt("manual halt from Telegram")
        await update.message.reply_text("⛔ Halted. No new trades until /resume.")

    async def _resume(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not await self._guard(update):
            return
        self.engine.state.resume()
        await update.message.reply_text("✅ Resumed.")

    async def start_polling(self):
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling()
        logger.info("Telegram bot polling.")
