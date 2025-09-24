import os
import logging
import psycopg2
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler, filters, CallbackQueryHandler

# Enable logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

# --- Database Functions ---
def get_db_connection():
    """Establishes a connection to the database."""
    try:
        conn = psycopg2.connect(os.getenv("DATABASE_URL"))
        return conn
    except psycopg2.OperationalError as e:
        logging.error(f"Could not connect to the database: {e}")
        return None

def init_db():
    """Initializes the database and creates the groups table if it doesn't exist."""
    conn = get_db_connection()
    if conn is None: return
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS groups (
                    id SERIAL PRIMARY KEY,
                    chat_id BIGINT UNIQUE NOT NULL,
                    welcome_message TEXT,
                    rules TEXT
                );
            """)
            conn.commit()
        logging.info("Database initialized successfully.")
    except psycopg2.Error as e:
        logging.error(f"Error initializing database: {e}")
    finally:
        if conn: conn.close()

# --- Utility Functions ---
async def is_user_admin(chat_id: int, user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Checks if a user is an administrator of a chat."""
    if chat_id == user_id: return True
    try:
        admins = await context.bot.get_chat_administrators(chat_id)
        return user_id in {admin.user.id for admin in admins}
    except Exception as e:
        logging.error(f"Could not get admins for chat {chat_id}: {e}")
        return False

# --- Bot Command Handlers ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sends a welcome message."""
    await context.bot.send_message(chat_id=update.effective_chat.id, text="Hello! I am your group management bot.")

async def welcome_new_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Greets new users and adds the group to the database if new."""
    chat_id = update.effective_chat.id
    new_members = update.message.new_chat_members
    conn = get_db_connection()
    if conn is None: return
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO groups (chat_id) VALUES (%s) ON CONFLICT (chat_id) DO NOTHING;", (chat_id,))
            conn.commit()
            cur.execute("SELECT welcome_message FROM groups WHERE chat_id = %s;", (chat_id,))
            result = cur.fetchone()
            custom_message_format = result[0] if result and result[0] else None
    except psycopg2.Error as e:
        logging.error(f"DB error during welcome: {e}")
        custom_message_format = None
    finally:
        if conn: conn.close()

    for member in new_members:
        if member.is_bot and member.id == context.bot.id: continue
        message = f"Welcome to the group, {member.mention_html()}!"
        if custom_message_format:
            message = custom_message_format.format(user=member.mention_html())
        await context.bot.send_message(chat_id=chat_id, text=message, parse_mode='HTML')

async def settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Shows the settings menu to admins."""
    if update.message.chat.type == 'private' or not await is_user_admin(update.effective_chat.id, update.effective_user.id, context):
        await update.message.reply_text("This command is only available for administrators in group chats.")
        return
    keyboard = [
        [InlineKeyboardButton("View Settings", callback_data='view_settings')],
        [InlineKeyboardButton("Set Welcome Message", callback_data='set_welcome')],
        [InlineKeyboardButton("Set Rules", callback_data='set_rules')],
        [InlineKeyboardButton("Moderation", callback_data='moderation_menu')],
    ]
    await update.message.reply_text('Group Settings:', reply_markup=InlineKeyboardMarkup(keyboard))

async def set_welcome_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sets a custom welcome message."""
    chat_id, user_id = update.effective_chat.id, update.effective_user.id
    if update.message.chat.type == 'private' or not await is_user_admin(chat_id, user_id, context):
        await update.message.reply_text("Only group admins can use this command.")
        return
    if not context.args:
        await update.message.reply_text("Usage: `/setwelcome Welcome, {user}!` (must include `{user}`)", parse_mode='Markdown')
        return
    welcome_message = ' '.join(context.args)
    if '{user}' not in welcome_message:
        await update.message.reply_text("The message must include the `{user}` placeholder.")
        return
    conn = get_db_connection()
    if conn is None:
        await update.message.reply_text("Database connection error.")
        return
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO groups (chat_id, welcome_message) VALUES (%s, %s) ON CONFLICT (chat_id) DO UPDATE SET welcome_message = EXCLUDED.welcome_message;", (chat_id, welcome_message))
            conn.commit()
        await update.message.reply_text("Welcome message updated successfully!")
    except psycopg2.Error as e:
        logging.error(f"DB error setting welcome: {e}")
        await update.message.reply_text("Failed to update welcome message.")
    finally:
        if conn: conn.close()

async def set_rules(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sets the group rules."""
    chat_id, user_id = update.effective_chat.id, update.effective_user.id
    if update.message.chat.type == 'private' or not await is_user_admin(chat_id, user_id, context):
        await update.message.reply_text("Only group admins can use this command.")
        return
    if not context.args:
        await update.message.reply_text("Usage: `/setrules 1. Be kind. 2. No spam.`", parse_mode='Markdown')
        return
    rules_text = ' '.join(context.args)
    conn = get_db_connection()
    if conn is None:
        await update.message.reply_text("Database connection error.")
        return
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO groups (chat_id, rules) VALUES (%s, %s) ON CONFLICT (chat_id) DO UPDATE SET rules = EXCLUDED.rules;", (chat_id, rules_text))
            conn.commit()
        await update.message.reply_text("Rules updated successfully!")
    except psycopg2.Error as e:
        logging.error(f"DB error setting rules: {e}")
        await update.message.reply_text("Failed to update rules.")
    finally:
        if conn: conn.close()

async def show_rules(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays the group rules."""
    if update.message.chat.type == 'private':
        await update.message.reply_text("This command works only in groups.")
        return
    conn = get_db_connection()
    if conn is None:
        await update.message.reply_text("Database connection error.")
        return
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT rules FROM groups WHERE chat_id = %s;", (update.effective_chat.id,))
            result = cur.fetchone()
            if result and result[0]:
                await update.message.reply_text(f"<b>Group Rules:</b>\n\n{result[0]}", parse_mode='HTML')
            else:
                await update.message.reply_text("No rules set. An admin can use `/setrules`.")
    except psycopg2.Error as e:
        logging.error(f"DB error showing rules: {e}")
        await update.message.reply_text("Failed to fetch rules.")
    finally:
        if conn: conn.close()

async def kick_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Kicks a user by replying to their message."""
    chat_id, user_id = update.effective_chat.id, update.effective_user.id
    if update.message.chat.type == 'private' or not update.message.reply_to_message or not await is_user_admin(chat_id, user_id, context):
        await update.message.reply_text("To kick a user, reply to their message with this command. Only admins can do this.")
        return
    bot_member = await context.bot.get_chat_member(chat_id, context.bot.id)
    if not bot_member.can_restrict_members:
        await update.message.reply_text("I need 'Ban users' permission to kick members.")
        return
    user_to_kick = update.message.reply_to_message.from_user
    if await is_user_admin(chat_id, user_to_kick.id, context):
        await update.message.reply_text("I cannot kick an administrator.")
        return
    try:
        await context.bot.ban_chat_member(chat_id=chat_id, user_id=user_to_kick.id)
        await context.bot.unban_chat_member(chat_id=chat_id, user_id=user_to_kick.id)
        await update.message.reply_text(f"Successfully kicked {user_to_kick.mention_html()}.", parse_mode='HTML')
    except Exception as e:
        logging.error(f"Error kicking user {user_to_kick.id}: {e}")
        await update.message.reply_text(f"Failed to kick user. Reason: {e}")

async def ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Bans a user by replying to their message."""
    chat_id, user_id = update.effective_chat.id, update.effective_user.id
    if update.message.chat.type == 'private' or not update.message.reply_to_message or not await is_user_admin(chat_id, user_id, context):
        await update.message.reply_text("To ban a user, reply to their message with this command. Only admins can do this.")
        return
    bot_member = await context.bot.get_chat_member(chat_id, context.bot.id)
    if not bot_member.can_restrict_members:
        await update.message.reply_text("I need 'Ban users' permission to ban members.")
        return
    user_to_ban = update.message.reply_to_message.from_user
    if await is_user_admin(chat_id, user_to_ban.id, context):
        await update.message.reply_text("I cannot ban an administrator.")
        return
    try:
        await context.bot.ban_chat_member(chat_id=chat_id, user_id=user_to_ban.id)
        await update.message.reply_text(f"Successfully banned {user_to_ban.mention_html()}.", parse_mode='HTML')
    except Exception as e:
        logging.error(f"Error banning user {user_to_ban.id}: {e}")
        await update.message.reply_text(f"Failed to ban user. Reason: {e}")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Parses the CallbackQuery from the settings menu."""
    query = update.callback_query
    await query.answer()
    if not await is_user_admin(query.message.chat.id, query.from_user.id, context): return
    data = query.data
    if data == 'view_settings':
        conn = get_db_connection()
        if conn is None:
            await query.edit_message_text("Database connection error.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT welcome_message, rules FROM groups WHERE chat_id = %s;", (query.message.chat.id,))
                result = cur.fetchone()
                welcome_msg = result[0] if result and result[0] else "Not set."
                rules_msg = result[1] if result and result[1] else "Not set."
                text = (f"<b>Current Group Settings</b>\n\n"
                        f"<b>Welcome Message:</b>\n<pre>{welcome_msg}</pre>\n\n"
                        f"<b>Rules:</b>\n<pre>{rules_msg}</pre>")
                await query.edit_message_text(text=text, parse_mode='HTML', reply_markup=query.message.reply_markup)
        except Exception as e:
            logging.error(f"Error in view_settings: {e}")
            await query.edit_message_text("Failed to fetch settings.")
        finally:
            if conn: conn.close()
    elif data == 'set_welcome':
        await query.message.reply_text("Use: `/setwelcome Your message. Use {user} for mentions.`", parse_mode='Markdown')
    elif data == 'set_rules':
        await query.message.reply_text("Use: `/setrules Your rules here.` Members can see them with `/rules`.", parse_mode='Markdown')
    elif data == 'moderation_menu':
        keyboard = [[InlineKeyboardButton("« Back", callback_data='back_to_main_settings')]]
        text = ("<b>Moderation Commands</b>\n\n"
                "Reply to a user's message with:\n"
                "• `/kick` - Kicks a user (they can rejoin).\n"
                "• `/ban` - Bans a user permanently.")
        await query.edit_message_text(text=text, parse_mode='HTML', reply_markup=InlineKeyboardMarkup(keyboard))
    elif data == 'back_to_main_settings':
        keyboard = [
            [InlineKeyboardButton("View Settings", callback_data='view_settings')],
            [InlineKeyboardButton("Set Welcome Message", callback_data='set_welcome')],
            [InlineKeyboardButton("Set Rules", callback_data='set_rules')],
            [InlineKeyboardButton("Moderation", callback_data='moderation_menu')],
        ]
        await query.edit_message_text('Group Settings:', reply_markup=InlineKeyboardMarkup(keyboard))

def main():
    """Starts the bot."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    db_url = os.getenv("DATABASE_URL")
    if not token or not db_url:
        logging.error("TELEGRAM_BOT_TOKEN and DATABASE_URL must be set.")
        return
    init_db()
    application = ApplicationBuilder().token(token).build()
    handlers = [
        CommandHandler('start', start),
        CommandHandler('settings', settings),
        CommandHandler('setwelcome', set_welcome_message),
        CommandHandler('setrules', set_rules),
        CommandHandler('rules', show_rules),
        CommandHandler('kick', kick_user),
        CommandHandler('ban', ban_user),
        CallbackQueryHandler(button_handler),
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome_new_members)
    ]
    application.add_handlers(handlers)
    application.run_polling()

if __name__ == '__main__':
    main()
