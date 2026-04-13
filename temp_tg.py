from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove, BotCommand
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler
from config import settings
from utils.logger import logger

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
        
        keyboard = [["Gemini", "DeepSeek"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)

        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"👋 Welcome! Your User ID ({update.effective_user.id}) is verified.\n\n"
            "Please select your preferred **AI Provider**:\n"
            "(Type /cancel to abort or /back to jump back a step)",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_AI_PROVIDER
        return ASK_AI_PROVIDER

    async def handle_ai_provider(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        provider = update.message.text.strip().lower()
        if provider not in ["gemini", "deepseek"]:
            await self.cleanup_msgs(update, context)
            msg = await update.message.reply_text("Please choose either 'Gemini' or 'DeepSeek'.")
            await self.save_msg(msg, context)
            return ASK_AI_PROVIDER
            
        settings.AI_PROVIDER = provider
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(f"✅ AI Provider set to {provider.capitalize()}.\n\nNow, enter your **{provider.capitalize()} API Key**:", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_GEMINI_KEY
        return ASK_GEMINI_KEY

    async def handle_api_key(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        key = update.message.text.strip()
        if settings.AI_PROVIDER == 'deepseek':
            settings.DEEPSEEK_API_KEY = key
        else:
            settings.GEMINI_API_KEY = key
            
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ API Key saved!\n\nNow, enter your **Exness / MT5 Login Number**:")
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_MT5_LOGIN
        return ASK_MT5_LOGIN

    async def handle_mt5_login(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_LOGIN = update.message.text.strip()
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ MT5 Login saved!\n\nNext, enter your **MT5 Password**:")
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_MT5_PASSWORD
        return ASK_MT5_PASSWORD

    async def handle_mt5_password(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_PASSWORD = update.message.text.strip()
        
        keyboard = [["Exness-MT5Trial", "Exness-MT5Real"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
        
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ Password saved!\n\nAre you connecting to a Demo or Real Account?\nSelect your **MT5 Server** below, or type your custom server name (e.g. Exness-MT5Trial6):", reply_markup=reply_markup)
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_MT5_SERVER
        return ASK_MT5_SERVER

    async def handle_mt5_server(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_SERVER = update.message.text.strip()
        
        keyboard = [["M5", "M15"], ["H1", "H4"], ["D1"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
        
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            "✅ MT5 Server saved!\n\nSelect your **Preferred Timeframe**:",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_TIMEFRAME
        return ASK_TIMEFRAME

    async def handle_timeframe(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        timeframe = update.message.text
        context.user_data['timeframe'] = timeframe
        
        keyboard = [["BTCUSD", "EURUSDm", "XAUUSDm"], ["🤖 AI Overview (Auto Selection)"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
        
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"✅ Timeframe set to {timeframe}.\n\nSelect a **Preferred Pair** or choose 'AI Overview' for automatic selection:",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_PAIR
        return ASK_PAIR

    async def handle_pair(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        selection = update.message.text
        context.user_data['pair'] = selection
        
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ Pair selected.\n\n"
                                        "How many total open positions do you wish to allow simultaneously? (e.g., 3)", 
                                        reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_NUM_POSITIONS
        return ASK_NUM_POSITIONS

    async def handle_num_positions(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            num = int(update.message.text.strip())
            settings.MAX_OPEN_POSITIONS = num
        except ValueError:
            await self.cleanup_msgs(update, context)
            msg = await update.message.reply_text("Please enter a valid number.")
            await self.save_msg(msg, context)
            return ASK_NUM_POSITIONS
            
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ Configuration Complete! Starting the engine...", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)
        
        selection = context.user_data['pair']
        if not self.engine.is_running:
            # Re-init broker to pick up new creds
            self.engine.broker.initialized = False
            
            if "AI Overview" in selection:
                pass
            else:
                self.engine.active_symbols = [selection]
                
            context.application.create_task(self.engine.start())
            await update.message.reply_text(f"🚀 Trading Engine Started for pair(s): {self.engine.active_symbols if hasattr(self.engine, 'active_symbols') else 'AI Managed'}")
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
            await update.message.reply_text("Usage: /market <symbol> (e.g. /market EURUSDm)")
            return
        if self.engine:
            self.engine.active_symbols = [context.args[0].upper()]
            await update.message.reply_text(f"✅ Target pair changed to {self.engine.active_symbols[0]}")
        else:
            await update.message.reply_text("⚠️ Engine is not running yet.")

    async def cmd_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.cleanup_msgs(update, context)
        await update.message.reply_text("Setup cancelled. Type /start to try again.", reply_markup=ReplyKeyboardRemove())
        return ConversationHandler.END

    async def cmd_stop(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        self.engine.stop()
        await update.message.reply_text("🛑 Engine stop requested.")

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        state = "Running" if self.engine.is_running else "Stopped"
        mode = "Paper Trading" if settings.DRY_RUN else "LIVE TRADING"
        positions_count = len(self.engine.open_positions) if hasattr(self.engine, 'open_positions') else 0
        await update.message.reply_text(f"📊 **Status:** {state}\n⚙️ **Mode:** {mode}\n📈 **Open Positions:** {positions_count}/{settings.MAX_OPEN_POSITIONS}")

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
        msg = f"⚙️ **Current Config:**\nRisk Per Trade: {settings.MAX_RISK_PER_TRADE_PCT}%\nMax Daily Loss: {settings.MAX_DAILY_LOSS_PCT}%\nMax Positions: {settings.MAX_OPEN_POSITIONS}"
        await update.message.reply_text(msg)

    async def cmd_dryrun(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        if not context.args:
            await update.message.reply_text("Usage: /dryrun on | off")
            return
        val = context.args[0].lower()
        if val == 'on':
            settings.DRY_RUN = True
            await update.message.reply_text("✅ Dry Run ENABLED.")
        elif val == 'off':
            settings.DRY_RUN = False
            await update.message.reply_text("⚠️ WARNING: Dry Run DISABLED. LIVE TRADING ACTIVE.")

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        commands = """🤖 **Trading Bot Commands**
/start   - Initiate configuration & start engine
/stop    - Stop trading engine
/market  - Change the active pair (eg: /market XAUUSDm) 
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