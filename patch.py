import re

with open(r'c:\Users\User\trading_bot\interfaces\telegram_bot.py', 'r', encoding='utf-8') as f:
    text = f.read()

# adding imports
text = text.replace('from utils.logger import logger', 'from utils.logger import logger\nimport dotenv\nimport os\n\ndef update_env(key, value):\n    try:\n        dotenv.set_key(\".env\", key, str(value))\n    except Exception as e:\n        logger.error(f\"Error saving {key} to .env: {e}\")\n')

# update cmd_start
start_old = '''    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return

        keyboard = [["Gemini", "DeepSeek"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)'''

start_new = '''    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return

        keyboard = [["Gemini", "DeepSeek"]]
        has_creds = bool((settings.GEMINI_API_KEY or settings.DEEPSEEK_API_KEY) and settings.EXNESS_LOGIN and settings.EXNESS_PASSWORD and settings.EXNESS_SERVER)
        if has_creds:
            keyboard.insert(0, ["🔄 Load Saved Settings"])
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)'''

text = text.replace(start_old, start_new)

# add _show_account_and_ask_timeframe and update handle_ai_provider
provider_old = '''    async def handle_ai_provider(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        provider = update.message.text.strip().lower()
        if provider not in ["gemini", "deepseek"]:'''

provider_new = '''    async def _show_account_and_ask_timeframe(self, update, context):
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
            msg_str = "✅ **Connected to MT5!**\\n\\n💰 **Account Balance:**\\n"
            for asset, amt in total.items():
                if amt > 0:
                    msg_str += f"• {asset}: {amt:.2f}\\n"
        except Exception as e:
            msg_str = f"❌ **Failed to connect or fetch balance:**\\n{e}\\nPlease start over /start."
            await self.cleanup_msgs(update, context)
            msg = await update.message.reply_text(msg_str, reply_markup=ReplyKeyboardRemove())
            await self.save_msg(msg, context)
            return ConversationHandler.END

        keyboard = [["M5", "M15"], ["H1", "H4"], ["D1"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)

        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"{msg_str}\\n\\nSelect your **Preferred Timeframe**:",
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
        if provider not in ["gemini", "deepseek"]:'''

text = text.replace(provider_old, provider_new)

# add update_env to handle_ai_provider
text = text.replace('        settings.AI_PROVIDER = provider\n        await self.cleanup_msgs', '        settings.AI_PROVIDER = provider\n        update_env("AI_PROVIDER", provider)\n        await self.cleanup_msgs')

# add to handle_api_key
text = text.replace('settings.DEEPSEEK_API_KEY = key', 'settings.DEEPSEEK_API_KEY = key\n            update_env("DEEPSEEK_API_KEY", key)')
text = text.replace('settings.GEMINI_API_KEY = key', 'settings.GEMINI_API_KEY = key\n            update_env("GEMINI_API_KEY", key)')

# handle_mt5_login
text = text.replace('settings.EXNESS_LOGIN = update.message.text.strip()', 'settings.EXNESS_LOGIN = update.message.text.strip()\n        update_env("EXNESS_LOGIN", settings.EXNESS_LOGIN)')
# handle_mt5_password
text = text.replace('settings.EXNESS_PASSWORD = update.message.text.strip()', 'settings.EXNESS_PASSWORD = update.message.text.strip()\n        update_env("EXNESS_PASSWORD", settings.EXNESS_PASSWORD)')
# handle_mt5_server
server_old = '''    async def handle_mt5_server(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_SERVER = update.message.text.strip()

        keyboard = [["M5", "M15"], ["H1", "H4"], ["D1"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)

        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            "✅ MT5 Server saved!\\n\\nSelect your **Preferred Timeframe**:",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_TIMEFRAME
        return ASK_TIMEFRAME'''

server_new = '''    async def handle_mt5_server(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings.EXNESS_SERVER = update.message.text.strip()
        update_env("EXNESS_SERVER", settings.EXNESS_SERVER)
        return await self._show_account_and_ask_timeframe(update, context)'''

text = text.replace(server_old, server_new)

with open(r'c:\Users\User\trading_bot\interfaces\telegram_bot.py', 'w', encoding='utf-8') as f:
    f.write(text)
print('Done!')
