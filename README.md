# Канбан техподдержки (демо)

Мини-проект: веб-приложение для управления задачами техподдержки (канбан-доска, грейды, эскалация, аналитика).

## Запуск

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

Открыть в браузере: http://127.0.0.1:5000

Логин: `admin` / пароль: `333` (или любой пользователь из `app/config.py`).

## Структура

- `app.py` — точка входа
- `app/` — приложение Flask (config, models, routes, templates, utils, workers)
- `requirements.txt` — зависимости

База SQLite создаётся при первом запуске (`support_kanban.db`).
