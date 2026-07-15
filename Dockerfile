FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Seoul

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        tzdata ffmpeg \
    && rm -rf /var/lib/apt/lists/*
# ffmpeg: 관리자가 업로드한 mp3의 길이(duration_sec)를 읽는 데 쓴다

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# 생성곡 · 업로드 트랙 · 시드곡 mp3 (도커 볼륨이 마운트된다)
RUN mkdir -p /var/mtune/audio

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
