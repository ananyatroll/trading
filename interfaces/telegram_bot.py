from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove, BotCommand
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler
from config import settings
from utils.logger import logger
import dotenv
import os

def update_env(key, value):
    try:
        dotenv.set_key('.env', key, str(value))
    except Exception as e:
        logger.error(f"Error saving {key} to .env: {e}")

(
    ASK_USER_ID,
    ASK_AI_PROVIDER,
    ASK_GEMINI_KEY, 
    ASK_MT5_LOGIN, 
    ASK_MT5_PASSWORD, 
    ASK_MT5_SERVER, 
    ASK_TIMEFRAME, 
    ASK_PAIR,
    ASK_NUM_POSITIONS
) = range(9)

class TelegramInterface:
    def __init__(self):
        self.app = Application.builder().token(settings.TG_BOT_TOKEN).build()
        self.engine = None
        self.state_map = {
            ASK_AI_PROVIDER: ConversationHandler.END,
            ASK_GEMINI_KEY: ASK_AI_PROVIDER,
            ASK_MT5_LOGIN: ASK_GEMINI_KEY,
            ASK_MT5_PASSWORD: ASK_MT5_LOGIN,
            ASK_MT5_SERVER: ASK_MT5_PASSWORD,
            ASK_TIMEFRAME: ASK_MT5_SERVER,
            ASK_PAIR: ASK_TIMEFRAME,
            ASK_NUM_POSITIONS: ASK_PAIR
        }
        
        # Build the conversation handler
        conv_handler = ConversationHandler(
            entry_points=[CommandHandler('start', self.cmd_start)],
            states={
                ASK_AI_PROVIDER: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_ai_provider)],
                ASK_GEMINI_KEY: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_api_key)],
                ASK_MT5_LOGIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_mt5_login)],
                ASK_MT5_PASSWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_mt5_password)],
                ASK_MT5_SERVER: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_mt5_server)],
                ASK_TIMEFRAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_timeframe)],
                ASK_PAIR: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_pair)],
                ASK_NUM_POSITIONS: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_num_positions)],
            },
            fallbacks=[CommandHandler('cancel', self.cmd_cancel), CommandHandler('back', self.cmd_back_process)],
        )

        self.app.add_handler(conv_handler)
        self.app.add_handler(CommandHandler("stop", self.cmd_stop))
        self.app.add_handler(CommandHandler("status", self.cmd_status))
        self.app.add_handler(CommandHandler("balance", self.cmd_balance))
        self.app.add_handler(CommandHandler("trade", self.cmd_trade))
        self.app.add_handler(CommandHandler("market", self.cmd_market))
        self.app.add_handler(CommandHandler("config", self.cmd_config))
        self.app.add_handler(CommandHandler("dryrun", self.cmd_dryrun))
        self.app.add_handler(CommandHandler("help", self.cmd_help))

    def set_engine(self, engine):
        self.engine = engine

    def _normalize_symbol(self, symbol: str) -> str:
        sym = symbol.strip().upper()
        if sym.endswith("M"):
            sym = sym[:-1] + "m"
        elif sym.endswith("C"):
            sym = sym[:-1] + "c"
        return sym

    def _parse_pairs_input(self, raw_text: str):
        normalized = raw_text.replace(";", ",").replace(" ", ",")
        pairs = [self._normalize_symbol(p) for p in normalized.split(",") if p.strip()]
        deduped = []
        seen = set()
        for pair in pairs:
            if pair not in seen:
                seen.add(pair)
                deduped.append(pair)
        return deduped

    def _is_all_pairs_selection(self, selection: str) -> bool:
        text = selection.strip().upper()
        return text == "ALL" or "SCAN ALL" in text or "AI OVERVIEW" in text

    async def verify_user(self, update: Update) -> bool:
        user_id = update.effective_user.id
        chat_id = update.effective_chat.id
        allowed = settings.allowed_chats
        
        if user_id not in allowed and chat_id not in allowed:
            logger.warning(f"Unauthorized access attempt! User ID: {user_id}, Chat ID: {chat_id}. Allowed: {allowed}")
            await update.message.reply_text(f"⛔ Unauthorized user. Your ID is {user_id}")
            return False
        return True

    async def cleanup_msgs(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.message:
            try:
                await update.message.delete()
            except Exception:
                pass
        
        last_bot_msg = context.user_data.get('last_bot_msg')
        if last_bot_msg:
            try:
                await context.bot.delete_message(chat_id=update.effective_chat.id, message_id=last_bot_msg)
            except Exception:
                pass

    async def save_msg(self, msg, context: ContextTypes.DEFAULT_TYPE):
        context.user_data['last_bot_msg'] = msg.message_id

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return

        keyboard = [["DeepSeek"]]
        has_creds = bool(settings.DEEPSEEK_API_KEY and settings.EXNESS_LOGIN and settings.EXNESS_PASSWORD and settings.EXNESS_SERVER)
        if has_creds:
            keyboard.insert(0, ["🔄 Load Saved Settings"])
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)

        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"👋 Welcome! Your User ID ({update.effective_user.id}) is verified.\n\n"
            "This bot is configured for **DeepSeek** AI mode.\n"
            "Select DeepSeek to continue:\n"
            "(Type /cancel to abort or /back to jump back a step)",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_AI_PROVIDER
        return ASK_AI_PROVIDER

    async def _show_account_and_ask_timeframe(self, update, context):
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("⏳ Connecting to MT5 and fetching account info...", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)
        
        try:
            self.engine.broker.initialized = False
            success = await self.engine.broker._init_mt5()
            if not success:
                raise Exception("MT5 initialization or login failed.")
                
            balance = await self.engine.broker.fetch_balance()
            total = balance.get("total", {})
            msg_str = "✅ **Connected to MT5!**\n\n💰 **Account Balance:**\n"
            for asset, amt in total.items():
                if amt > 0:
                    msg_str += f"• {asset}: {amt:.2f}\n"
        except Exception as e:
            msg_str = f"❌ **Failed to connect or fetch balance:**\n`{e}`\nPlease start over /start."
            await self.cleanup_msgs(update, context)
            msg = await update.message.reply_text(msg_str, reply_markup=ReplyKeyboardRemove())
            await self.save_msg(msg, context)
            return ConversationHandler.END

        keyboard = [["M5", "M15"], ["H1", "H4"], ["D1"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)

        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"{msg_str}\n\nSelect your **Preferred Timeframe**:",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data["current_state"] = ASK_TIMEFRAME
        return ASK_TIMEFRAME

    async def handle_ai_provider(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        provider = update.message.text.strip()
        if provider == "🔄 Load Saved Settings":
            return await self._show_account_and_ask_timeframe(update, context)
        
        provider = provider.lower()
        if provider != "deepseek":
            await self.cleanup_msgs(update, context)
            msg = await update.message.reply_text("Please choose 'DeepSeek'.")
            await self.save_msg(msg, context)
            return ASK_AI_PROVIDER

        settings.AI_PROVIDER = "deepseek"
        update_env("AI_PROVIDER", "deepseek")
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ AI Provider set to DeepSeek.\n\nNow, enter your **DeepSeek API Key**:", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_GEMINI_KEY
        return ASK_GEMINI_KEY

    async def handle_api_key(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        key = update.message.text.strip()
        settings.DEEPSEEK_API_KEY = key
        settings.AI_PROVIDER = "deepseek"
        update_env("DEEPSEEK_API_KEY", key)
        update_env("AI_PROVIDER", "deepseek")

        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ API Key saved!\n\nNow, enter your **Exness / MT5 Login Number**:")
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_MT5_LOGIN
        return ASK_MT5_LOGIN

    async def handle_mt5_login(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_LOGIN = update.message.text.strip()
        update_env("EXNESS_LOGIN", settings.EXNESS_LOGIN)
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ MT5 Login saved!\n\nNext, enter your **MT5 Password**:")
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_MT5_PASSWORD
        return ASK_MT5_PASSWORD

    async def handle_mt5_password(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_PASSWORD = update.message.text.strip()
        update_env("EXNESS_PASSWORD", settings.EXNESS_PASSWORD)
        
        keyboard = [["Exness-MT5Trial", "Exness-MT5Real"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
        
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ Password saved!\n\nAre you connecting to a Demo or Real Account?\nSelect your **MT5 Server** below, or type your custom server name (e.g. Exness-MT5Trial6):", reply_markup=reply_markup)
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_MT5_SERVER
        return ASK_MT5_SERVER

    async def handle_mt5_server(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_SERVER = update.message.text.strip()
        update_env("EXNESS_SERVER", settings.EXNESS_SERVER)
        
        return await self._show_account_and_ask_timeframe(update, context)

    async def handle_timeframe(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        timeframe = update.message.text
        context.user_data['timeframe'] = timeframe
        
        keyboard = [
            ["BTCUSD", "ETHUSD", "XAUUSDm"],
            ["EURUSDm", "GBPUSDm", "USDJPYm"],
            ["AUDUSDm", "USDCADm", "USDCHFm"],
            ["NZDUSDm", "EURJPYm", "GBPJPYm"],
            ["🌐 Scan All Pairs (Auto)"]
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
        
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"✅ Timeframe set to {timeframe}.\n\n"
            f"Select your **Preferred Pair** from the keyboard, choose **Scan All Pairs**,\n"
            f"or type custom pair(s) like: EURUSDm,GBPUSDm",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_PAIR
        return ASK_PAIR

    async def handle_pair(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        selection = update.message.text.strip()

        if self._is_all_pairs_selection(selection):
            context.user_data['pair'] = "ALL"
            pair_msg = f"🌐 All configured pairs selected ({len(settings.scan_symbols)} pairs)."
        else:
            parsed_pairs = self._parse_pairs_input(selection)
            if not parsed_pairs:
                await self.cleanup_msgs(update, context)
                msg = await update.message.reply_text(
                    "Please choose a pair from the keyboard or type valid pair(s), e.g. EURUSDm,GBPUSDm."
                )
                await self.save_msg(msg, context)
                return ASK_PAIR
            context.user_data['pair'] = ",".join(parsed_pairs)
            pair_msg = f"✅ Pair selection saved: {', '.join(parsed_pairs)}"
        
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"{pair_msg}\n\n"
            "How many total open positions do you wish to allow simultaneously? (1-10)",
            reply_markup=ReplyKeyboardRemove()
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_NUM_POSITIONS
        return ASK_NUM_POSITIONS

    async def handle_num_positions(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            num = int(update.message.text.strip())
            if num < 1 or num > 10:
                await self.cleanup_msgs(update, context)
                msg = await update.message.reply_text("Please enter a number from 1 to 10.")
                await self.save_msg(msg, context)
                return ASK_NUM_POSITIONS
            settings.MAX_OPEN_POSITIONS = num
            update_env("MAX_OPEN_POSITIONS", num)
        except ValueError:
            await self.cleanup_msgs(update, context)
            msg = await update.message.reply_text("Please enter a valid number.")
            await self.save_msg(msg, context)
            return ASK_NUM_POSITIONS
            
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ Configuration Complete! Starting the engine...", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)
        
        selection = context.user_data['pair']

        if self._is_all_pairs_selection(selection):
            self.engine.active_symbols = list(settings.scan_symbols)
            update_env("PREFERRED_PAIRS", "ALL")
        else:
            parsed_pairs = self._parse_pairs_input(selection)
            self.engine.active_symbols = parsed_pairs if parsed_pairs else list(settings.scan_symbols)
            update_env("PREFERRED_PAIRS", ",".join(self.engine.active_symbols))

        if not self.engine.is_running:
            # Re-init broker to pick up new creds
            self.engine.broker.initialized = False

            started = self.engine.start_background(context.application)
            if started:
                await update.message.reply_text(
                    f"🚀 Trading Engine Started\n"
                    f"Pairs: {', '.join(self.engine.active_symbols)}\n"
                    f"Interval: {int(settings.SCAN_INTERVAL_SECONDS)}s"
                )
                await update.message.reply_text("🔍 Initial market scan is running now...")
            else:
                await update.message.reply_text("⚠️ Engine start request ignored because it is already running.")
        else:
            triggered = self.engine.trigger_scan(context.application)
            if triggered:
                await update.message.reply_text("⚠️ Engine was already running, configuration updated.\n🔍 Triggered an immediate market scan.")
            else:
                await update.message.reply_text("⚠️ Engine was already running, configuration updated.")
            
        return ConversationHandler.END

    async def cmd_back_process(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        current_state = context.user_data.get('current_state', ASK_AI_PROVIDER)
        prev_state = self.state_map.get(current_state, ConversationHandler.END)
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("🔙 Stepped back. Send your previous detail again. Or type /start to restart.", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)
        context.user_data['current_state'] = prev_state
        return prev_state
        
    async def cmd_market(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        if not context.args:
            await update.message.reply_text("Usage: /market all OR /market EURUSDm,GBPUSDm")
            return
        if self.engine:
            raw = " ".join(context.args).strip()
            if self._is_all_pairs_selection(raw):
                self.engine.active_symbols = list(settings.scan_symbols)
                update_env("PREFERRED_PAIRS", "ALL")
                await update.message.reply_text(
                    f"✅ Market scope updated to ALL configured pairs ({len(self.engine.active_symbols)})."
                )
            else:
                pairs = self._parse_pairs_input(raw)
                if not pairs:
                    await update.message.reply_text("Please provide valid pair(s), e.g. /market EURUSDm,GBPUSDm")
                    return
                self.engine.active_symbols = pairs
                update_env("PREFERRED_PAIRS", ",".join(pairs))
                await update.message.reply_text(f"✅ Target pair(s) changed to: {', '.join(self.engine.active_symbols)}")
        else:
            await update.message.reply_text("⚠️ Engine is not running yet.")

    async def cmd_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.cleanup_msgs(update, context)
        await update.message.reply_text("Setup cancelled. Type /start to try again.", reply_markup=ReplyKeyboardRemove())
        return ConversationHandler.END

    async def cmd_stop(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        self.engine.stop()
        await update.message.reply_text("🛑 Engine stopped.")

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        state = "Running" if self.engine.is_running else "Stopped"
        mode = "Paper Trading" if settings.DRY_RUN else "LIVE TRADING"
        positions_count = len(self.engine.open_positions) if hasattr(self.engine, 'open_positions') else 0
        max_positions = min(int(settings.MAX_OPEN_POSITIONS), 10)
        await update.message.reply_text(f"📊 **Status:** {state}\n⚙️ **Mode:** {mode}\n📈 **Open Positions:** {positions_count}/{max_positions}")

    async def cmd_balance(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        try:
            balance = await self.engine.broker.fetch_balance()
            total = balance.get('total', {})
            msg = "💰 **Balances:**\n"
            for asset, amt in total.items():
                if amt > 0:
                    msg += f"{asset}: {amt:.4f}\n"
            await update.message.reply_text(msg)
        except Exception as e:
            await update.message.reply_text(f"Error fetching balance: {e}")

    async def cmd_trade(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        await update.message.reply_text("Manual trade execution will go here!")

    async def cmd_config(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        max_positions = min(int(settings.MAX_OPEN_POSITIONS), 10)
        active_symbols = self.engine.active_symbols if self.engine and hasattr(self.engine, 'active_symbols') else settings.scan_symbols
        msg = (
            f"⚙️ **Current Config:**\n"
            f"Risk Per Trade: {settings.MAX_RISK_PER_TRADE_PCT}%\n"
            f"Max Daily Loss: {settings.MAX_DAILY_LOSS_PCT}%\n"
            f"Max Weekly Loss: {settings.MAX_WEEKLY_LOSS_PCT}%\n"
            f"Max Monthly Loss: {settings.MAX_MONTHLY_LOSS_PCT}%\n"
            f"Min Confidence: {settings.MIN_CONFIDENCE_TO_TRADE}\n"
            f"Min R:R: {settings.MIN_RISK_REWARD_RATIO}\n"
            f"Research Pass Score: {settings.RESEARCH_PASS_SCORE_PCT}%\n"
            f"Max Positions: {max_positions}\n"
            f"Autonomous Mode: {settings.AUTONOMOUS_MODE}\n"
            f"Scan Interval: {int(settings.SCAN_INTERVAL_SECONDS)}s\n"
            f"Pairs ({len(active_symbols)}): {', '.join(active_symbols)}"
        )
        await update.message.reply_text(msg)

    async def cmd_dryrun(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        if not context.args:
            await update.message.reply_text("Usage: /dryrun on | off")
            return
        val = context.args[0].lower()
        if val == 'on':
            settings.DRY_RUN = True
            update_env("DRY_RUN", "True")
            await update.message.reply_text("✅ Dry Run ENABLED. Orders are simulated only.")
        elif val == 'off':
            settings.DRY_RUN = False
            update_env("DRY_RUN", "False")
            await update.message.reply_text("⚠️ WARNING: Dry Run DISABLED. LIVE TRADING ACTIVE.")
        else:
            await update.message.reply_text("Usage: /dryrun on | off")

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        commands = """🤖 **Trading Bot Commands**
/start   - Initiate configuration & start engine
/stop    - Stop trading engine
/market  - Change pair scope (eg: /market all or /market EURUSDm,GBPUSDm)
/back    - Rewind the setup process by one step
/status  - View engine status
/balance - View exchange balance
/trade   - Execute manual trade
/config  - View risk configuration
/dryrun  - Toggle paper trading (on/off)
/help    - View this help message"""
        await update.message.reply_text(commands)

    async def send_message(self, text: str):
        for chat_id in settings.allowed_chats:
            try:
                await self.app.bot.send_message(chat_id=chat_id, text=text, parse_mode='Markdown')
            except Exception as e:
                logger.error(f"Telegram send failed: {e}")
                # Retry without Markdown if the message contains unescaped characters.
                try:
                    await self.app.bot.send_message(chat_id=chat_id, text=text)
                except Exception as retry_err:
                    logger.error(f"Telegram send retry failed: {retry_err}")

    async def start_polling(self):
        await self.app.initialize()
        
        # Set bot commands in the menu
        commands = [
            BotCommand("start", "Initiate configuration & start engine"),
            BotCommand("stop", "Stop trading engine"),
            BotCommand("market", "Change the active pair"),
            BotCommand("back", "Rewind setup process"),
            BotCommand("status", "View engine status"),
            BotCommand("balance", "View exchange balance"),
            BotCommand("trade", "Execute manual trade"),
            BotCommand("config", "View risk configuration"),
            BotCommand("dryrun", "Toggle paper trading"),
            BotCommand("help", "View help message")
        ]
        await self.app.bot.set_my_commands(commands)
        
        await self.app.start()
        await self.app.updater.start_polling()