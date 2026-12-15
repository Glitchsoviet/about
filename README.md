# Портфолио: Telegram-боты и автоматизация

В репозитории четыре проекта:

| Папка | Что внутри |
|---|---|
| [`bot-demo/`](bot-demo/) | Интерактивное веб-демо бота-менеджера заявок: чат клиента и чат администратора, живые статусы, видео и GIF |
| [`landing-demo/`](landing-demo/) | Демо-лендинг на HTML/CSS/JS с формой заявки |
| [`landing-demo/bot/`](landing-demo/bot/) | Telegram-бот для приёма заявок: согласие 152-ФЗ, анкета в одном сообщении с прогресс-баром, витрина услуг, карточка администратору с живыми статусами, стикеры, `/tour`, вебхук и CSV |
| [`landing-demo/batchgen/`](landing-demo/batchgen/) | Пакетная генерация изображений через локальный Stable Diffusion Forge API (CSV → PNG + manifest.json) |

- Демо-лендинг: https://glitchsoviet.github.io/about/landing-demo/
- Интерактивное демо бота: https://glitchsoviet.github.io/about/bot-demo/
- Видео-демо: [`bot-demo/showcase.mp4`](bot-demo/showcase.mp4)

![Демо бота-менеджера заявок](bot-demo/showcase.gif)

Стикеры бота: [`landing-demo/bot/assets/stickers/`](landing-demo/bot/assets/stickers/) — приветствие, «Заявка принята», «В работе», «Готово».

## Быстрый старт бота

```bash
cd landing-demo/bot
pip install -r requirements.txt
```

Скопируйте `.env.example` в `.env`, укажите `TELEGRAM_TOKEN` и `ADMIN_CHAT_ID`, затем:

```bash
python bot.py
```

Без заполненных секретов бот запускается в демо-режиме и прогоняет диалог в консоли.

Команды в Telegram: `/start` — заявка, `/tour` — экскурсия по возможностям, `/faq` — частые вопросы, `/status`, `/export`, `/log`, `/delete`.

## Быстрый старт batchgen

```bash
cd landing-demo/batchgen
python batchgen.py --dry-run --csv prompts.csv --config config.example.json
python batchgen.py --csv prompts.csv --config config.example.json
```

Подробности — в README внутри каждой папки.
