import re

with open('interfaces/telegram_bot.py', 'r', encoding='utf-8') as f:
    content = f.read()

# 1. Add back state mapping in __init__
content = content.replace('def __init__(self):\n        self.app =', '''def __init__(self):
        self.app = Application.builder().token(settings.TG_BOT_TOKEN).build()
        self.state_map = {
            ASK_AI_PROVIDER: ConversationHandler.END,
            ASK_GEMINI_KEY: ASK_AI_PROVIDER,
            ASK_MT5_LOGIN: ASK_GEMINI_KEY,
            ASK_MT5_PASSWORD: ASK_MT5_LOGIN,
            ASK_MT5_SERVER: ASK_MT5_PASSWORD,
            ASK_TIMEFRAME: ASK_MT5_SERVER,
            ASK_PAIR: ASK_TIMEFRAME,
            ASK_NUM_POSITIONS: ASK_PAIR
        }''')
content = content.replace('self.app = Application.builder().token(settings.TG_BOT_TOKEN).build()\n        self.app = Application.builder().token(settings.TG_BOT_TOKEN).build()', 'self.app = Application.builder().token(settings.TG_BOT_TOKEN).build()') # clean duplicate

# 2. Add handlers
content = content.replace("fallbacks=[CommandHandler('cancel', self.cmd_cancel)],", "fallbacks=[CommandHandler('cancel', self.cmd_cancel), CommandHandler('back', self.cmd_back)],")
content = content.replace('self.app.add_handler(CommandHandler("trade", self.cmd_trade))', 'self.app.add_handler(CommandHandler("trade", self.cmd_trade))\n        self.app.add_handler(CommandHandler("market", self.cmd_market))')

# 3. Add helper functions
helpers = '''
    async def cleanup_msgs(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.message:
            try:
                await update.message.delete()
            except Exception: pass
        last_bot_msg = context.user_data.get('last_bot_msg')
        if last_bot_msg:
            try:
                await context.bot.delete_message(chat_id=update.effective_chat.id, message_id=last_bot_msg)
            except Exception: pass

    async def save_msg(self, msg, context: ContextTypes.DEFAULT_TYPE):
        context.user_data['last_bot_msg'] = msg.message_id
        
    async def cmd_back(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        current_state = context.user_data.get('current_state', ASK_AI_PROVIDER)
        prev_state = self.state_map.get(current_state, ConversationHandler.END)
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("?? Going back one step. Please type /start if you get stuck.")
        await self.save_msg(msg, context)
        return prev_state
        
    async def cmd_market(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not await self.verify_user(update): return
        if not context.args:
            await update.message.reply_text("Usage: /market <symbol> (e.g. /market EURUSDm)")
            return
        if self.engine:
            self.engine.active_symbols = [context.args[0].upper()]
            await update.message.reply_text(f"? Market target changed to {self.engine.active_symbols[0]}")
'''

content = content.replace('async def cmd_cancel(', helpers + '\\n    async def cmd_cancel(')

# 4. Inject cleanup and save_msg into start and handles
def repl_reply(m):
    return '''await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(''' + m.group(1) + ''')
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ''' + m.group(2) + '''
        return ''' + m.group(2)

content = re.sub(r'await update\.message\.reply_text\((.*?)\n        return (ASK_[A_Z_]+)', repl_reply, content, flags=re.DOTALL)

# Inject into cmd_start:
content = content.replace('''        await update.message.reply_text(
            f"?? Welcome! Your User ID ({update.effective_user.id}) is verified.\\n\\n"
            "Please select your preferred **AI Provider**:\\n"
            "(Type /cancel to abort at any time)",
            reply_markup=reply_markup
        )
        return ASK_AI_PROVIDER''', '''        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text(
            f"?? Welcome! Your User ID ({update.effective_user.id}) is verified.\\n\\n"
            "Please select your preferred **AI Provider**:\\n"
            "(Type /cancel to abort at any time)\\n"
            "You can type /back if you make a mistake.",
            reply_markup=reply_markup
        )
        await self.save_msg(msg, context)
        context.user_data['current_state'] = ASK_AI_PROVIDER
        return ASK_AI_PROVIDER''')

# For the final step (ASK_NUM_POSITIONS):
content = content.replace('''await update.message.reply_text("? Configuration Complete! Starting the engine...", reply_markup=ReplyKeyboardRemove())''', '''await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("? Configuration Complete! Starting the engine...", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)''')


with open('interfaces/telegram_bot.py', 'w', encoding='utf-8') as f:
    f.write(content)

print("Telegram bot patched!")
