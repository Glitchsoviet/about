# batchgen — пакетная генерация изображений через Forge API

Скрипт читает CSV с промптами и по очереди отправляет их в локальный Stable Diffusion Forge (A1111 API `http://127.0.0.1:7860`). Результат — PNG-файлы в `output/` и `manifest.json` с параметрами и статусами.

## Требования

- Python 3.11+ (только стандартная библиотека, внешних зависимостей нет).
- Stable Diffusion Forge, запущенный с флагом `--api` на `127.0.0.1:7860`.
- Установленная SD-модель в Forge (SD1.5 или SDXL).

## Колонки CSV

| Колонка | Описание | Пример |
|---|---|---|
| `prompt` | Промпт (обязательно) | `Product photo: ceramic mug, white background` |
| `negative_prompt` | Негативный промпт | `blurry, text, watermark` |
| `width`, `height` | Размер | `768` |
| `steps` | Число шагов | `25` |
| `seed` | Seed (`-1` — случайный) | `42` |
| `cfg_scale` | CFG | `7.0` |
| `sampler_name` | Сэмплер | `Euler a` |
| `batch_size`, `n_iter` | Сколько изображений за запрос | `1` |
| `out_name` | Имя выходного файла | `mug.png` |
| `denoising_strength` | Сила для img2img (0.0–1.0) | `0.6` |
| `init_image` | Картинка для img2img (путь или имя файла в `input_dir`) | `input/base.png` |

Параметры можно задавать и в `config.json`; значения из CSV имеют приоритет.

## Использование

```bash
pip install -r requirements.txt
python batchgen.py --dry-run --csv prompts.csv --config config.example.json
python batchgen.py --csv prompts.csv --config config.example.json
```

Полезные ключи:

- `--dry-run` — проверить план без запросов к API.
- `--resume` — пропускать строки, для которых файл уже существует.
- `--limit N` — обработать первые N строк.
- `--delay 1.0` — пауза между запросами.
- `--input-dir DIR` — папка для `init_image`.
- `--allow-external-api` — разрешить API не на localhost (по умолчанию только локальные адреса).
- `--allow-outside-input` / `--allow-outside-output` — разрешить файлы вне рабочих папок.

## Результат

- `output/<имя>.png` — изображения (существующие файлы не перезаписываются, добавляется `_1`, `_2`…).
- `output/manifest.json` — список строк: промпт, seed, параметры, файл, статус (`ok`, `error`, `skipped`, `dry-run`), ошибка.
