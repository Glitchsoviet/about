# Telegram-бот «Заявка на услуги»

Бот принимает заявки в Telegram: согласие на обработку персональных данных, анкета из 5 шагов, карточка заявки администратору с кнопками «Связаться» и «Принять», сохранение в JSON и экспорт в CSV.

## Состав

| Файл | Назначение |
|---|---|
| `bot.py` | Логика бота |
| `config.json` | Тексты, кнопки, услуги, бюджеты, FAQ |
| `requirements.txt` | Зависимости |
| `.env.example` | Пример файла с секретами |
| `README.md` | Инструкция |

## Быстрый старт

1. Установите Python 3.11 или новее.
2. Установите зависимость:
   ```bash
   pip install -r requirements.txt
   ```
3. Создайте бота через [@BotFather](https://t.me/BotFather) и получите токен.
4. Узнайте свой ID в Telegram (например, через @userinfobot).
5. Скопируйте `.env.example` в `.env` и заполните:
   ```
   TELEGRAM_TOKEN=123456:ABC-DEF...
   ADMIN_CHAT_ID=123456789
   ```
6. Запустите:
   ```bash
   python bot.py
   ```

Бот работает через polling — белый IP и вебхук не нужны.

## Демо-режим

Если `TELEGRAM_TOKEN` или `ADMIN_CHAT_ID` не заполнены, бот запускается без подключения к Telegram и прогоняет диалог в консоли. Заявка сохраняется в `data/applications.json`. Удобно для проверки текстов и сценария до создания бота.

## Команды

| Команда | Кто | Действие |
|---|---|---|
| `/start` | все | Начать заявку |
| `/cancel` | все | Отменить заполнение |
| `/help` | все | Список команд |
| `/faq` | все | Частые вопросы |
| `/status` | все | Количество заявок; администратору — последние заявки и аптайм |
| `/export` | администратор | Выгрузка заявок в CSV (файл приходит в чат) |
| `/log` | администратор | Последние строки журнала |
| `/delete` | все | Удалить свои заявки |

## Карточка заявки

Заявка приходит в чат `ADMIN_CHAT_ID` с двумя кнопками:

- **Связаться** — бот присылает имя, телефон и username клиента.
- **Принять** — помечает заявку принятой в сообщении и в `data/applications.json`.

## Настройки

Все тексты и варианты меняются в `config.json`, код править не нужно:

- `start_message`, `button_*` — приветствие и кнопки.
- `messages` — справка, отмена, подтверждение.
- `questions` — тексты шагов.
- `services` — кнопки услуг (`key` и `label`).
- `budgets` — варианты бюджета.
- `faq` — вопросы и ответы.
- `consent_text`, `privacy_url` — согласие на обработку данных и ссылка на политику.
- `export` — разделитель и кодировка CSV.

После правки файла перезапустите бота.

## Запуск на сервере (systemd)

```ini
[Unit]
Description=Telegram application bot
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/application-bot
EnvironmentFile=/opt/application-bot/.env
ExecStart=/usr/bin/python3 bot.py
Restart=always
User=bot

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now application-bot
```

## Частые проблемы

| Ошибка | Причина | Решение |
|---|---|---|
| `InvalidToken` | Неверный токен | Проверьте `TELEGRAM_TOKEN` в `.env` |
| `Conflict: terminated by other getUpdates request` | Запущено два экземпляра бота | Оставьте один процесс |
| `Forbidden: bot was blocked by the user` | Администратор заблокировал бота | Разблокируйте бота в Telegram |
| `Chat not found` | Неверный `ADMIN_CHAT_ID` | Проверьте ID и напишите боту `/start` |
| Заявка не приходит администратору | Бот не запущен или неверный ID чата | Проверьте `/status` и `ADMIN_CHAT_ID` |
