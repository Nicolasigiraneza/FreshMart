
FROM python:3.13-slim

WORKDIR /scan

RUN pip install --no-cache-dir bandit==1.8.6

COPY backend/app.py .

CMD ["bandit", "-r", "/scan", "-f", "json", "-o", "/scan/bandit-report.json", "--exit-zero"]
