import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import BOT_TOKEN
from services import archive, arxiv, wayback

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(r"https?://[^\s]+|(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?:/[^\s]*)?")

MAIN_KEYBOARD = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton("🕰 Wayback", callback_data="mode:wayback"),
            InlineKeyboardButton("💾 Сохранить", callback_data="mode:save"),
        ],
        [
            InlineKeyboardButton("📚 Archive.org", callback_data="mode:archive"),
            InlineKeyboardButton("📄 arXiv", callback_data="mode:arxiv"),
        ],
        [InlineKeyboardButton("ℹ️ Помощь", callback_data="help")],
    ]
)

MODE_HINTS = {
    "wayback": "Отправьте ссылку — покажу архивные копии страницы в Wayback Machine.",
    "save": "Отправьте ссылку — сохраню страницу в Internet Archive.",
    "archive": "Введите запрос — найду книги, фильмы и другие материалы на archive.org.",
    "arxiv": "Введите тему или ключевые слова — найду научные статьи на arXiv.",
}


def main_menu_text(first_name: str) -> str:
    return (
        f"Привет, {first_name}! 👋\n\n"
        "🌐 <b>Интернет Архивы</b> — бот-архив интернета.\n\n"
        "Что умею:\n"
        "• искать снимки сайтов в Wayback Machine\n"
        "• сохранять страницы в архив\n"
        "• искать материалы на archive.org\n"
        "• искать научные статьи на arXiv\n\n"
        "Выберите действие кнопкой или используйте команды из /help."
    )


def help_text() -> str:
    return (
        "<b>Internet Arxiv — команды</b>\n\n"
        "/start — главное меню\n"
        "/help — эта справка\n"
        "/wayback &lt;url&gt; — архивные копии сайта\n"
        "/save &lt;url&gt; — сохранить страницу в архив\n"
        "/search &lt;запрос&gt; — поиск на archive.org\n"
        "/arxiv &lt;запрос&gt; — поиск статей на arXiv\n\n"
        "Можно нажать кнопку и затем отправить ссылку или текст запроса."
    )


def extract_url(text: str) -> str | None:
    match = URL_PATTERN.search(text.strip())
    return match.group(0) if match else None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("mode", None)
    user = update.effective_user
    await update.message.reply_text(
        main_menu_text(user.first_name),
        reply_markup=MAIN_KEYBOARD,
        parse_mode="HTML",
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(help_text(), parse_mode="HTML")


async def wayback_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        context.user_data["mode"] = "wayback"
        await update.message.reply_text(MODE_HINTS["wayback"])
        return

    await send_wayback_result(update, " ".join(context.args))


async def save_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        context.user_data["mode"] = "save"
        await update.message.reply_text(MODE_HINTS["save"])
        return

    await send_save_result(update, " ".join(context.args))


async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        context.user_data["mode"] = "archive"
        await update.message.reply_text(MODE_HINTS["archive"])
        return

    await send_archive_results(update, " ".join(context.args))


async def arxiv_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        context.user_data["mode"] = "arxiv"
        await update.message.reply_text(MODE_HINTS["arxiv"])
        return

    await send_arxiv_results(update, " ".join(context.args))


async def send_wayback_result(update: Update, url: str) -> None:
    message = update.effective_message
    await message.reply_text("Ищу архивные копии...")

    try:
        snapshots = await wayback.get_snapshots(url)
    except Exception:
        logger.exception("Wayback lookup failed")
        await message.reply_text("Не удалось получить данные Wayback Machine. Попробуйте позже.")
        return

    if not snapshots:
        await message.reply_text(
            f"Архивных копий для <code>{wayback.normalize_url(url)}</code> не найдено.",
            parse_mode="HTML",
        )
        return

    lines = [f"<b>Архивные копии:</b> {wayback.normalize_url(url)}\n"]
    for item in snapshots:
        ts = item["timestamp"]
        link = wayback.snapshot_link(ts, item["original"])
        lines.append(f"• {wayback.format_timestamp(ts)} — <a href=\"{link}\">открыть</a>")

    await message.reply_text("\n".join(lines), parse_mode="HTML", disable_web_page_preview=True)


async def send_save_result(update: Update, url: str) -> None:
    message = update.effective_message
    await message.reply_text("Сохраняю страницу в Internet Archive...")

    try:
        archived_url = await wayback.save_page(url)
    except Exception:
        logger.exception("Save page failed")
        await message.reply_text("Не удалось сохранить страницу. Проверьте ссылку и попробуйте снова.")
        return

    await message.reply_text(
        f"✅ Страница сохранена:\n<a href=\"{archived_url}\">{archived_url}</a>",
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


async def send_archive_results(update: Update, query: str) -> None:
    message = update.effective_message
    await message.reply_text("Ищу на archive.org...")

    try:
        items = await archive.search_items(query)
    except Exception:
        logger.exception("Archive search failed")
        await message.reply_text("Ошибка поиска на archive.org. Попробуйте позже.")
        return

    if not items:
        await message.reply_text(f"По запросу «{query}» ничего не найдено.")
        return

    lines = [f"<b>Результаты archive.org:</b> «{query}»\n"]
    for item in items:
        title = item.get("title") or item.get("identifier", "Без названия")
        creator = item.get("creator", "Неизвестный автор")
        mediatype = item.get("mediatype", "unknown")
        link = archive.item_link(item["identifier"])
        lines.append(f"• <a href=\"{link}\">{title}</a>\n  {creator} · {mediatype}")

    await message.reply_text("\n".join(lines), parse_mode="HTML", disable_web_page_preview=True)


async def send_arxiv_results(update: Update, query: str) -> None:
    message = update.effective_message
    await message.reply_text("Ищу статьи на arXiv...")

    try:
        papers = await arxiv.search_papers(query)
    except Exception:
        logger.exception("arXiv search failed")
        await message.reply_text("Ошибка поиска на arXiv. Попробуйте позже.")
        return

    if not papers:
        await message.reply_text(f"По запросу «{query}» статьи не найдены.")
        return

    lines = [f"<b>Результаты arXiv:</b> «{query}»\n"]
    for paper in papers:
        lines.append(
            f"• <a href=\"{paper['id']}\">{paper['title']}</a>\n"
            f"  {paper['authors']}\n"
            f"  {paper['summary']}..."
        )

    await message.reply_text("\n".join(lines), parse_mode="HTML", disable_web_page_preview=True)


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    if query.data == "help":
        await query.message.reply_text(help_text(), parse_mode="HTML")
        return

    if query.data.startswith("mode:"):
        mode = query.data.split(":", 1)[1]
        context.user_data["mode"] = mode
        await query.message.reply_text(MODE_HINTS[mode])


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    mode = context.user_data.get("mode")
    text = update.message.text.strip()

    if mode == "wayback":
        url = extract_url(text) or text
        await send_wayback_result(update, url)
        return

    if mode == "save":
        url = extract_url(text) or text
        await send_save_result(update, url)
        return

    if mode == "archive":
        await send_archive_results(update, text)
        return

    if mode == "arxiv":
        await send_arxiv_results(update, text)
        return

    url = extract_url(text)
    if url:
        context.user_data["mode"] = "wayback"
        await send_wayback_result(update, url)
        return

    await update.message.reply_text(
        "Выберите действие в меню или используйте /help.",
        reply_markup=MAIN_KEYBOARD,
    )


def main() -> None:
    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("wayback", wayback_command))
    application.add_handler(CommandHandler("save", save_command))
    application.add_handler(CommandHandler("search", search_command))
    application.add_handler(CommandHandler("arxiv", arxiv_command))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logger.info("Internet Arxiv bot запущен...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
