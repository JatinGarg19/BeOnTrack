FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY data ./data
COPY demo-data ./demo-data
RUN useradd --create-home appuser && mkdir /data && chown appuser /data
USER appuser
EXPOSE 8000
# The database is a SQLite file in the /data volume. On first start it is a copy of the team's demo snapshot
# (demo-data/beontrack-demo.db); after that the volume keeps your changes. New columns are added on start (db.ensure_schema()).
CMD ["sh", "-c", "[ -f /data/beontrack.db ] || cp demo-data/beontrack-demo.db /data/beontrack.db; exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
