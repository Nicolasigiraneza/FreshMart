FROM python:3.13-slim

WORKDIR /app

COPY backend/requirements.txt backend/requirements-dev.txt ./backend/

RUN pip install --no-cache-dir -r backend/requirements-dev.txt

COPY backend/ ./backend/
COPY tests/ ./tests/

ENV PYTHONPATH=/app

CMD ["python", "-m", "pytest", "tests", "-v"]