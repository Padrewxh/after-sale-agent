# 用 3.12 而不是 3.13：容器里求稳，wheel 覆盖最全
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY db ./db
COPY scripts ./scripts

RUN mkdir -p data

EXPOSE 8000

# 单 worker 起步；上多 worker 前先确认会话状态没有放进程内存
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
