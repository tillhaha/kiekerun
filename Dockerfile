FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY tcoach ./tcoach
COPY server ./server
COPY index.html mat.html ./
COPY img ./img
RUN mkdir -p /data
ENV PYTHONUNBUFFERED=1 TZ_NAME=Europe/Berlin
EXPOSE 8000
CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8000"]
