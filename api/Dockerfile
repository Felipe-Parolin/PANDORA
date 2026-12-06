FROM docker.io/library/python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && groupadd --system pandora \
    && useradd --system --gid pandora --no-create-home pandora
COPY . .
RUN mkdir -p /app/staticfiles /app/media \
    && chown pandora:pandora /app/staticfiles /app/media
USER pandora
RUN DB_ENGINE=sqlite python manage.py collectstatic --noinput --clear
ENV DJANGO_SETTINGS_MODULE=config.production

EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind=0.0.0.0:8000", "--workers=2", "--threads=4", "--timeout=75", "--worker-tmp-dir=/tmp"]
