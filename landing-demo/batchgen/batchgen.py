#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Пакетная генерация изображений через локальный Stable Diffusion Forge (A1111 API).

Использует ТОЛЬКО стандартную библиотеку Python 3.11+:
urllib.request, csv, json, argparse, pathlib, base64, time, logging, os.
Нет внешних зависимостей (без requests/httpx).

API: http://127.0.0.1:7860/sdapi/v1/txt2img (и /sdapi/v1/img2img при наличии init_image).
"""

import argparse
import base64
import csv
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlparse

LOGGER = logging.getLogger("batchgen")

# --- безопасные имена файлов -------------------------------------------------
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}
_MAX_NAME_LEN = 120


def sanitize_name(raw: str, default: str = "image") -> str:
    """Вернуть безопасное базовое имя файла без path traversal и запрещённых символов.

    Блокируются: '..', абсолютные пути, ведущие точки и слэши, запрещённые символы,
    зарезервированные имена Windows. Результат — только базовое имя файла.
    Санитизация выполняется в одном месте (нет двойной обработки).
    """
    if not raw or not raw.strip():
        name = default
    else:
        name = raw.strip()
    # абсолютный путь — недопустим
    if os.path.isabs(name):
        raise ValueError(f"имя файла не должно быть абсолютным: {raw!r}")
    # '..' в любом месте — недопустим
    parts = name.replace("\\", "/").split("/")
    if ".." in parts:
        raise ValueError(f"имя файла не должно содержать '..': {raw!r}")
    # убрать ведущие точки и слэши (защита от traversal)
    name = name.lstrip("./\\")
    # взять только базовое имя (отсечь возможные вложенные директории)
    name = Path(name).name
    # заменить запрещённые символы на _
    name = _FORBIDDEN.sub("_", name)
    # сжать пробелы
    name = re.sub(r"\s+", " ", name).strip()
    # Windows: запрещённые конечные точки и пробелы
    name = name.rstrip(" .")
    # обрезать до безопасной длины (оставив место для суффикса/расширения)
    if len(name) > _MAX_NAME_LEN:
        name = name[:_MAX_NAME_LEN]
        name = name.rstrip(" .")
    # защита от зарезервированных имён Windows (ПОСЛЕ обрезки до 120 символов)
    base = name.split(".")[0].upper()
    if base in _RESERVED_NAMES:
        name = "file_" + name
    if not name:
        name = default
    return name


def unique_path(output_dir: Path, safe_name: str) -> Path:
    """Вернуть уникальный путь внутри output_dir (при повторении добавить суффикс _1, _2...).

    safe_name — уже санитизированное имя с расширением. Если файл существует,
    подбирается несуществующий вариант (не перезаписывает существующие).
    """
    candidate = output_dir / safe_name
    if not candidate.exists():
        return candidate
    stem = Path(safe_name).stem
    suffix = Path(safe_name).suffix or ".png"
    counter = 1
    while True:
        candidate = output_dir / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Атомарная запись байт: во временный файл, затем os.replace."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def atomic_write_text(path: Path, text: str) -> None:
    """Атомарная запись текста UTF-8: во временный файл, затем os.replace."""
    atomic_write_bytes(path, text.encode("utf-8"))


def is_within_directory(directory: Path, target: Path) -> bool:
    """Проверить, что target лежит внутри directory (защита от traversal)."""
    try:
        target.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


# --- конфиг ------------------------------------------------------------------
def load_config(path: str | None) -> dict:
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        print(f"Файл не найден: {path}", file=sys.stderr)
        raise SystemExit(1)
    except json.JSONDecodeError:
        print(f"Файл конфига повреждён: {path} — некорректный JSON", file=sys.stderr)
        raise SystemExit(1)
    except OSError as exc:
        print(f"Не удалось прочитать файл конфига: {path} — {exc}", file=sys.stderr)
        raise SystemExit(1)


# --- CSV ---------------------------------------------------------------------
def read_rows(csv_path: str) -> list[dict]:
    rows: list[dict] = []
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                rows.append(row)
    except FileNotFoundError:
        print(f"Файл не найден: {csv_path}", file=sys.stderr)
        raise SystemExit(1)
    return rows


# --- валидация api_url -------------------------------------------------------
_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}


def validate_api_url(api_url: str, allow_external: bool) -> str:
    """Вернуть api_url, если он разрешён; иначе поднять ValueError с пояснением.

    Разрешены только http://127.0.0.1:*, http://localhost:*, http://[::1]:*
    (и https-аналоги для localhost). Любой другой адрес — отклоняется.
    Флаг --allow-external-api разрешает внешний адрес с предупреждением.
    """
    try:
        parsed = urlparse(api_url)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"некорректный api_url {api_url!r}: {exc}") from exc

    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(
            f"неподдерживаемая схема api_url {scheme!r}: допущены только http и https"
        )

    host = parsed.hostname or ""
    is_local = host in _ALLOWED_HOSTS

    # https разрешён только для локальных хостов
    if scheme == "https" and not is_local:
        raise ValueError(
            f"https разрешён только для локальных хостов ({', '.join(sorted(_ALLOWED_HOSTS))}), "
            f"получен {api_url!r}"
        )

    if not is_local:
        if allow_external:
            LOGGER.warning(
                "ВНИМАНИЕ: api_url указывает на внешний адрес %s — данные CSV покинут вашу машину.",
                api_url,
            )
            return api_url
        raise ValueError(
            f"api_url указывает на нелокальный адрес {api_url!r}. "
            f"Разрешены только http://127.0.0.1:*, http://localhost:*, http://[::1]:* "
            f"(и https-аналоги для localhost). "
            f"Используйте --allow-external-api, если внешний адрес нужен намеренно."
        )

    return api_url


# --- валидация output_dir ----------------------------------------------------
_SCRIPT_DIR = Path(__file__).resolve().parent


def validate_output_dir(output_dir: Path, allow_outside: bool) -> Path:
    """Проверить, что output_dir внутри каталога скрипта.

    По умолчанию output_dir — подпапка output рядом со скриптом.
    Если указывается путь за пределами каталога скрипта — требуется флаг
    --allow-outside-output с предупреждением.
    """
    output_dir = output_dir.expanduser().resolve()
    if is_within_directory(_SCRIPT_DIR, output_dir):
        return output_dir
    if allow_outside:
        LOGGER.warning(
            "ВНИМАНИЕ: output_dir %s находится вне каталога скрипта %s — "
            "результаты будут записаны за пределами проекта.",
            output_dir,
            _SCRIPT_DIR,
        )
        return output_dir
    raise ValueError(
        f"output_dir {output_dir} находится вне каталога скрипта {_SCRIPT_DIR}. "
        f"Используйте --allow-outside-output, если это необходимо намеренно."
    )


# --- валидация init_image ----------------------------------------------------
def validate_init_image(init_image: str, input_dir: Path, allow_outside: bool) -> str | None:
    """Вернуть путь к init_image, если он валиден; иначе None.

    Требования: файл существует, является файлом, лежит внутри input_dir.
    Если нарушение — возвращается None (задача пропускается, причина фиксируется в вызывающем коде).
    НИКОГДА не отправлять наружу путь, который не прошёл проверку.
    """
    if not init_image or not str(init_image).strip():
        return None
    path = Path(init_image).expanduser()
    try:
        resolved = path.resolve()
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("init_image %s не удалось разрешить: %s", init_image, exc)
        return None
    if not resolved.exists():
        LOGGER.warning("init_image не найден: %s", init_image)
        return None
    if not resolved.is_file():
        LOGGER.warning("init_image не является файлом: %s", init_image)
        return None
    try:
        input_dir_resolved = input_dir.expanduser().resolve()
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("не удалось разрешить input_dir %s: %s", input_dir, exc)
        return None
    if not is_within_directory(input_dir_resolved, resolved):
        if allow_outside:
            LOGGER.warning(
                "ВНИМАНИЕ: init_image %s находится вне input_dir %s — путь покинет "
                "разрешённую директорию.",
                init_image,
                input_dir,
            )
            return str(resolved)
        LOGGER.warning(
            "init_image %s находится вне input_dir %s — задача пропускается.",
            init_image,
            input_dir,
        )
        return None
    return str(resolved)


# --- чтение ключа API --------------------------------------------------------
def resolve_api_key(args: argparse.Namespace, config: dict) -> str | None:
    """Прочитать ключ API из приоритетных источников. Значение не логируется.

    Приоритет: --api-key-file > BATCHGEN_API_KEY > config.api_key.
    """
    if args.api_key_file:
        try:
            with open(args.api_key_file, "r", encoding="utf-8") as fh:
                return fh.read().strip()
        except OSError as exc:
            LOGGER.warning("не удалось прочитать файл ключа %s: %s", args.api_key_file, exc)
            return None
    env_key = os.environ.get("BATCHGEN_API_KEY")
    if env_key:
        return env_key
    return config.get("api_key")


# --- HTTP клиент -------------------------------------------------------------
def api_post(api_url: str, endpoint: str, payload: dict, api_key: str | None,
             timeout: int = 300) -> dict:
    """POST JSON на API, вернуть распарсенный JSON-ответ."""
    url = api_url.rstrip("/") + endpoint
    data = json.dumps(payload).encode("utf-8")
    req = urllib_request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    if api_key:
        req.add_header("Authorization", "Bearer " + api_key)
    try:
        with urllib_request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            return json.loads(body.decode("utf-8", errors="replace")) if body else {}
    except urllib_error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        hint = ""
        if exc.code == 404:
            hint = " (возможно, Forge запущен без флага --api)"
        raise RuntimeError(
            f"HTTP {exc.code} для {endpoint}: {body[:500]}{hint}"
        ) from exc
    except urllib_error.URLError as exc:
        msg = f"Не удалось подключиться к API {url}: {exc}"
        if isinstance(exc.reason, ConnectionRefusedError):
            msg += f" (проверьте, запущен ли Forge на {api_url} с флагом --api)"
        raise RuntimeError(msg) from exc
    except Exception as exc:  # noqa: BLE001 - сетевые ошибки любого вида
        raise RuntimeError(f"Ошибка запроса к {endpoint}: {exc}") from exc


# --- сборка payload ----------------------------------------------------------
def build_payload(row: dict, config: dict, api_key: str | None,
                  input_dir: Path, allow_outside_input: bool) -> tuple[dict, str | None]:
    """Собрать payload для txt2img из строки CSV + конфига (CSV приоритетнее).

    Возвращает (payload, init_image_resolved_or_None). init_image валидируется
    через validate_init_image; если не прошёл — возвращается None и задача
    пропускается вызывающим кодом.
    """

    def get(key: str, default=None):
        if key in row and row[key] not in (None, ""):
            return row[key]
        return config.get(key, default)

    def num(key: str, default):
        val = get(key, default)
        if val is None or val == "":
            return default
        try:
            if "." in str(val):
                return float(val)
            return int(val)
        except ValueError:
            return default

    prompt = str(get("prompt", ""))
    negative_prompt = str(get("negative_prompt", ""))

    width = num("width", config.get("width", 512))
    height = num("height", config.get("height", 512))
    steps = num("steps", config.get("steps", 20))
    seed = num("seed", config.get("seed", -1))
    cfg_scale = num("cfg_scale", config.get("cfg_scale", 7.0))
    sampler_name = str(get("sampler_name", config.get("sampler_name", "Euler a")))
    batch_size = num("batch_size", config.get("batch_size", 1))
    n_iter = num("n_iter", config.get("n_iter", 1))

    # --- валидация числовых полей (> 0) ---
    numeric_fields = {
        "width": width,
        "height": height,
        "steps": steps,
        "batch_size": batch_size,
        "n_iter": n_iter,
    }
    for fname, fval in numeric_fields.items():
        if not isinstance(fval, (int, float)) or fval <= 0:
            LOGGER.warning(
                "поле %s=%r некорректно (должно быть > 0), используется безопасное значение по умолчанию",
                fname, fval,
            )
            if fname == "width":
                width = 512
            elif fname == "height":
                height = 512
            elif fname == "steps":
                steps = 20
            elif fname == "batch_size":
                batch_size = 1
            elif fname == "n_iter":
                n_iter = 1

    payload: dict = {
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "width": width,
        "height": height,
        "steps": steps,
        "seed": seed,
        "cfg_scale": cfg_scale,
        "sampler_name": sampler_name,
        "batch_size": batch_size,
        "n_iter": n_iter,
    }

    # override_settings (модель и пр.) из конфига
    override_settings = config.get("override_settings")
    if override_settings:
        payload["override_settings"] = override_settings

    # img2img: если в CSV есть колонка init_image с путём к файлу
    init_image_raw = row.get("init_image")
    init_image_resolved = validate_init_image(
        init_image_raw, input_dir, allow_outside_input
    )
    if init_image_resolved:
        payload["init_images"] = [init_image_resolved]
        # опциональная сила деноизинга
        denoising = row.get("denoising_strength") or config.get("denoising_strength")
        if denoising not in (None, ""):
            try:
                payload["denoising_strength"] = float(denoising)
            except ValueError:
                pass

    return payload, init_image_resolved


def flush_manifest(manifest_path: Path, manifest: list[dict]) -> None:
    """Перезаписать manifest.json атомарно (периодический flush прогресса)."""
    text = json.dumps(manifest, ensure_ascii=False, indent=2)
    atomic_write_text(manifest_path, text)


# --- основной прогон ---------------------------------------------------------
def run(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    config = load_config(args.config)
    rows = read_rows(args.csv)

    if args.limit is not None:
        rows = rows[: args.limit]

    # api_url: валидация до любого сетевого действия
    api_url = args.api_url or config.get("api_url", "http://127.0.0.1:7860")
    try:
        api_url = validate_api_url(api_url, args.allow_external_api)
    except ValueError as exc:
        LOGGER.error("Ошибка api_url: %s", exc)
        return 2

    # output_dir: по умолчанию внутри каталога скрипта (подпапка output)
    config_output_dir = config.get("output_dir")
    if args.output_dir is not None:
        output_dir_raw = args.output_dir
    elif config_output_dir:
        output_dir_raw = config_output_dir
    else:
        output_dir_raw = str(_SCRIPT_DIR / "output")
    try:
        output_dir = validate_output_dir(Path(output_dir_raw), args.allow_outside_output)
    except ValueError as exc:
        LOGGER.error("Ошибка output_dir: %s", exc)
        return 2
    output_dir.mkdir(parents=True, exist_ok=True)

    # input_dir: по умолчанию ./input рядом со скриптом
    config_input_dir = config.get("input_dir", "./input")
    input_dir = Path(config_input_dir).expanduser().resolve()

    # ключ API: из env / файла / конфига, значение не печатается
    api_key = resolve_api_key(args, config)

    total = len(rows)
    LOGGER.info("Всего строк в плане: %d", total)
    if args.dry_run:
        LOGGER.info("Режим dry-run: запросы к API не выполняются")

    manifest: list[dict] = []
    done = 0
    skipped = 0
    failed = 0
    manifest_path = output_dir / "manifest.json"
    FLUSH_EVERY = 10

    for idx, row in enumerate(rows, start=1):
        out_name = row.get("out_name") or f"image_{idx:03d}"
        safe = sanitize_name(out_name)
        if not safe.lower().endswith(".png"):
            safe += ".png"
        candidate = output_dir / safe

        # --- --resume: проверять ОРИГИНАЛЬНОЕ имя primero ---
        if args.resume and candidate.exists():
            LOGGER.info("[%d/%d] пропуск (уже существует): %s", idx, total, candidate.name)
            manifest.append({
                "row": idx,
                "prompt": row.get("prompt", ""),
                "seed": int(row.get("seed", config.get("seed", -1)) or -1),
                "parameters": {},
                "out_file": candidate.name,
                "status": "skipped",
                "error": f"файл уже существует: {candidate.name}",
            })
            skipped += 1
            done += 1
            if done % FLUSH_EVERY == 0:
                flush_manifest(manifest_path, manifest)
            continue

        # если не resume и файл существует — уникализируем (не перезаписываем)
        target = unique_path(output_dir, safe)

        # --- валидация обязательной колонки prompt ---
        prompt_val = str(row.get("prompt", "") or "").strip()
        if not prompt_val:
            LOGGER.error("[%d/%d] пустой prompt — задача пропущена", idx, total)
            manifest.append({
                "row": idx,
                "prompt": prompt_val,
                "seed": int(row.get("seed", config.get("seed", -1)) or -1),
                "parameters": {},
                "out_file": target.name,
                "status": "error",
                "error": "пустой prompt: задача пропущена, в API не уходит",
            })
            failed += 1
            done += 1
            if done % FLUSH_EVERY == 0:
                flush_manifest(manifest_path, manifest)
            continue

        LOGGER.info("[%d/%d] генерация: %s -> %s", idx, total, out_name[:60], target.name)

        if args.dry_run:
            # валидация init_image и output_dir по тем же правилам
            init_image_raw = row.get("init_image")
            init_image_ok = False
            init_image_reason = ""
            if init_image_raw and str(init_image_raw).strip():
                resolved = validate_init_image(init_image_raw, input_dir, args.allow_outside_input)
                if resolved is not None:
                    init_image_ok = True
                else:
                    init_image_reason = "init_image не прошёл валидацию (см. логи выше)"
            else:
                init_image_ok = True

            # собрать параметры для плана (через build_payload для единообразия)
            try:
                payload_dry, _ = build_payload(
                    row, config, api_key, input_dir, args.allow_outside_input
                )
                params = {
                    "width": payload_dry.get("width"),
                    "height": payload_dry.get("height"),
                    "steps": payload_dry.get("steps"),
                    "cfg_scale": payload_dry.get("cfg_scale"),
                    "sampler_name": payload_dry.get("sampler_name"),
                    "batch_size": payload_dry.get("batch_size"),
                    "n_iter": payload_dry.get("n_iter"),
                }
                seed_dry = int(payload_dry.get("seed", config.get("seed", -1)) or -1)
            except Exception as exc:  # noqa: BLE001
                params = {}
                seed_dry = int(row.get("seed", config.get("seed", -1)) or -1)
                init_image_ok = False
                init_image_reason = str(exc)

            manifest.append({
                "row": idx,
                "prompt": prompt_val,
                "seed": seed_dry,
                "parameters": params,
                "out_file": target.name,
                "status": "dry-run" if init_image_ok else "error",
                "error": init_image_reason,
            })
            done += 1
            if done % FLUSH_EVERY == 0:
                flush_manifest(manifest_path, manifest)
            continue

        try:
            payload, init_image_resolved = build_payload(
                row, config, api_key, input_dir, args.allow_outside_input
            )
            # если init_image указан, но не прошёл валидацию — задача пропускается
            init_image_raw = row.get("init_image")
            if init_image_raw and str(init_image_raw).strip() and init_image_resolved is None:
                raise RuntimeError("init_image не прошёл валидацию (путь не существует, не файл или вне input_dir)")

            endpoint = "/sdapi/v1/img2img" if "init_images" in payload else "/sdapi/v1/txt2img"
            resp = api_post(api_url, endpoint, payload, api_key, timeout=args.timeout)

            images = resp.get("images", [])
            if not images:
                raise RuntimeError("API вернул ответ без изображений")

            # берём первое изображение из base64
            img_b64 = images[0]
            if "," in img_b64:
                img_b64 = img_b64.split(",", 1)[1]
            img_bytes = base64.b64decode(img_b64)

            if not is_within_directory(output_dir, target):
                raise RuntimeError(f"Имя файла ведёт вне output_dir: {target}")

            # атомарная запись изображения
            atomic_write_bytes(target, img_bytes)

            manifest.append({
                "row": idx,
                "prompt": row.get("prompt", ""),
                "seed": payload.get("seed"),
                "parameters": {
                    "width": payload.get("width"),
                    "height": payload.get("height"),
                    "steps": payload.get("steps"),
                    "cfg_scale": payload.get("cfg_scale"),
                    "sampler_name": payload.get("sampler_name"),
                    "endpoint": endpoint,
                },
                "out_file": target.name,
                "status": "ok",
            })
            done += 1

        except Exception as exc:  # noqa: BLE001
            LOGGER.error("[%d/%d] ошибка для %s: %s", idx, total, out_name, exc)
            # сохранить параметры/payload для воспроизведения сбоя
            try:
                payload_err, _ = build_payload(
                    row, config, api_key, input_dir, args.allow_outside_input
                )
                params_err = {
                    "width": payload_err.get("width"),
                    "height": payload_err.get("height"),
                    "steps": payload_err.get("steps"),
                    "cfg_scale": payload_err.get("cfg_scale"),
                    "sampler_name": payload_err.get("sampler_name"),
                    "batch_size": payload_err.get("batch_size"),
                    "n_iter": payload_err.get("n_iter"),
                }
            except Exception:  # noqa: BLE001
                params_err = {}
            manifest.append({
                "row": idx,
                "prompt": row.get("prompt", ""),
                "seed": int(row.get("seed", config.get("seed", -1)) or -1),
                "parameters": params_err,
                "out_file": target.name,
                "status": "error",
                "error": str(exc),
            })
            failed += 1
            done += 1

        # задержка между запросами (кроме последней строки)
        if args.delay > 0 and idx < total:
            time.sleep(args.delay)

        # периодический flush манифеста
        if done % FLUSH_EVERY == 0:
            flush_manifest(manifest_path, manifest)

    # финальная атомарная запись манифеста
    flush_manifest(manifest_path, manifest)

    LOGGER.info(
        "Готово: успешно=%d, пропущено=%d, ошибок=%d, всего=%d",
        done - skipped - failed, skipped, failed, total,
    )
    LOGGER.info("Манифест: %s", manifest_path)
    return 0 if failed == 0 else 1


# --- CLI ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Пакетная генерация изображений через Forge (A1111) API.",
    )
    parser.add_argument("--csv", required=True, help="Путь к CSV с промптами.")
    parser.add_argument("--config", default=None, help="Путь к JSON-конфигу.")
    parser.add_argument("--api-url", default=None, help="Базовый URL Forge API (по умолчанию http://127.0.0.1:7860; только локальные адреса).")
    parser.add_argument("--api-key-file", default=None, help="Путь к файлу с ключом API (значение не логируется).")
    parser.add_argument("--output-dir", default=None, help="Папка для результатов (по умолчанию output/ рядом со скриптом).")
    parser.add_argument("--input-dir", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--dry-run", action="store_true", help="Только показать план, не обращаться к сети.")
    parser.add_argument("--resume", action="store_true", help="Пропускать уже существующие файлы.")
    parser.add_argument("--limit", type=int, default=None, help="Максимальное число строк для обработки.")
    parser.add_argument("--delay", type=float, default=0.0, help="Задержка между запросами, сек.")
    parser.add_argument("--timeout", type=int, default=300, help="Таймаут HTTP-запроса, сек.")
    parser.add_argument("--allow-external-api", action="store_true", help="Разрешить внешний api_url (данные CSV покинет вашу машину).")
    parser.add_argument("--allow-outside-input", action="store_true", help="Разрешить init_image вне input_dir (данные могут покинуть разрешённую директорию).")
    parser.add_argument("--allow-outside-output", action="store_true", help="Разрешить output_dir вне каталога скрипта.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
