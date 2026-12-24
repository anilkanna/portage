FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
RUN useradd -u 10001 -m app && mkdir -p /data/objects && chown app /data/objects
COPY requirements.lock .
# pip is not needed afterwards and brings old copies of libraries
RUN pip install --no-cache-dir -r requirements.lock && pip uninstall -y pip
COPY alembic.ini ./
COPY migrations migrations
COPY app app
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-access-log", "--no-server-header"]
