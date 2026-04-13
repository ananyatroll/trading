import re

with open('interfaces/telegram_bot.py', 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('''def __init__(self):
        self.app = Application.builder().token(settings.TG_BOT_TOKEN).build()''', '''def __init__(self):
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

text = text.replace('''fallbacks=[CommandHandler('cancel', self.cmd_cancel)],''', '''fallbacks=[CommandHandler('cancel', self.cmd_cancel), CommandHandler('back', self.cmd_back_conversation)],''')
text = text.replace('''self.app.add_handler(CommandHandler("trade", self.cmd_trade))''', '''self.app.add_handler(CommandHandler("trade", self.cmd_trade))
        self.app.add_handler(CommandHandler("market", self.cmd_market))
        self.app.add_handler(CommandHandler("back", self.cmd_back))''')

helpers = '''    async def cleanup_msgs(self, update, context):
        if update.message:
            try: await update.message.delete()
            except Exception: pass
        last = context.user_data.get('last_bot_msg')
        if last:
            try: await context.bot.delete_message(chat_id=update.effective_chat.id, message_id=last)
            except Exception: pass

    async def save_msg(self, msg, context):
        context.user_data['last_bot_msg'] = msg.message_id
        
    async def cmd_back_conversation(self, update, context):
        current_state = context.user_data.get('current_state', ASK_AI_PROVIDER)
        prev_state = self.state_map.get(current_state, ConversationHandler.END)
        await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text('🔙 Going back. Type /start to restart from the beginning.')
        await self.save_msg(msg, context)
        return prev_state

    async def cmd_back(self, update, context):
        await update.message.reply_text('🔙 /back is for setup steps. Use /start if you want to configure.')
        
    async def cmd_market(self, update, context):
        if not await self.verify_user(update): return
        if not context.args:
            await update.message.reply_text('Usage: /market <symbol> (e.g. /market EURUSDm)')
            return
        if self.engine:
            self.engine.active_symbols = [context.args[0].upper()]
            await update.message.reply_text(f'✅ Target pair changed to {self.engine.active_symbols[0]}')

    async def cmd_cancel('''

text = text.replace('async def cmd_cancel(', helpers)

def repl(m):
    return f"""await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text({m.group(1)}
        await self.save_msg(msg, context)
        context.user_data['current_state'] = {m.group(2)}
        return {m.group(2)}"""

text = re.sub(r'await update\.message\.reply_text\(\s*(.*?)\s*\)\n\s*return (ASK_[A_Z_]+)', repl, text, flags=re.DOTALL)

# Tweak start and num_positions manually
text = text.replace('''await update.message.reply_text("✅ Configuration Complete! Starting the engine...", reply_markup=ReplyKeyboardRemove())''', 
'''await self.cleanup_msgs(update, context)
        msg = await update.message.reply_text("✅ Configuration Complete! Starting the engine...", reply_markup=ReplyKeyboardRemove())
        await self.save_msg(msg, context)''')

commands = '''/start - Initiate configuration & start engine
/back - Go back a step in setup
/stop - Stop trading engine
/market <pair> - Change active market directly
/status - View engine status'''

text = text.replace('''/start - Initiate configuration & start engine
/stop - Stop trading engine
/status - View engine status''', commands)

with open('interfaces/telegram_bot.py', 'w', encoding='utf-8') as f:
    f.write(text)
print("Done patching telegram!")