# Портфолио: Telegram-боты и автоматизация

В репозитории три проекта:

| Папка | Что внутри |
|---|---|
| [`landing-demo/`](landing-demo/) | Демо-лендинг на HTML/CSS/JS с формой заявки |
| [`landing-demo/bot/`](landing-demo/bot/) | Telegram-бот для приёма заявок: согласие 152-ФЗ, анкета из 5 шагов, карточка администратору с кнопками «Связаться» и «Принять», экспорт CSV |
| [`landing-demo/batchgen/`](landing-demo/batchgen/) | Пакетная генерация изображений через локальный Stable Diffusion Forge API (CSV → PNG + manifest.json) |

Демо-лендинг: https://glitchsoviet.github.io/portfolio/landing-demo/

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

## Быстрый старт batchgen

```bash
cd landing-demo/batchgen
python batchgen.py --dry-run --csv prompts.csv --config config.example.json
python batchgen.py --csv prompts.csv --config config.example.json
```

Подробности — в README внутри каждой папки.
