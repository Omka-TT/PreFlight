# syntax=docker/dockerfile:1
# Образ API и воркера (одна сборка, разные команды в docker-compose.prod.yml).
# Сборка из корня репозитория не нужна: контекст — apps/api; config и scripts монтируются.

# ffmpeg 9.0.2 — та же версия, на которой калибровался пайплайн (громкость, тишина, копия
# для поиска склеек). Статическая сборка закреплена по дайджесту: тег не «уплывёт».
FROM mwader/static-ffmpeg:9.0.2-1@sha256:f5d100184884eb3e82b0eb14bb5ebf98da99826ac824989720297fb9ef21c822 AS ffmpeg

FROM python:3.13-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Каталоги рядом, как в репозитории: /srv/config, /srv/scripts, /srv/tmp (квоты Gemini).
    CONFIG_DIR=/srv/config

# libgl1 и libglib2.0-0 нужны opencv-python; ffmpeg — из статической сборки выше.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ffmpeg /ffmpeg /ffprobe /usr/local/bin/

WORKDIR /srv/api

# Сначала зависимости (кешируются, пока не меняется pyproject.toml), потом код.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install . && rm -rf app build
COPY alembic.ini ./
COPY app ./app
RUN pip install --no-deps .

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /srv/tmp && chown appuser /srv/tmp
USER appuser

EXPOSE 8000
# Адрес клиента за прокси разбирает приложение (TRUSTED_PROXY_IPS), а не uvicorn.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-proxy-headers"]
