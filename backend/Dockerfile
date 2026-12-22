FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY data ./data
RUN useradd --create-home appuser
USER appuser
EXPOSE 8000
# Demo data comes from db/init/*.sql, which the Postgres container loads on first start; the app only adds missing tables/columns.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
