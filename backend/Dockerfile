FROM python:3.12-slim

WORKDIR /app

COPY backend/pyproject.toml /app/pyproject.toml
COPY backend/app /app/app
COPY backend/migrations /app/migrations
COPY backend/alembic.ini /app/alembic.ini
COPY twiggy_genie_v1_dataset /app/twiggy_genie_v1_dataset

RUN pip install --no-cache-dir .

ENV DATASET_PATH=/app/twiggy_genie_v1_dataset \
    PYTHONUNBUFFERED=1 \
    GENIE_CHECKPOINTER=postgres

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && python -m app.seed && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
