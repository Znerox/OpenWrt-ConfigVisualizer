FROM python:3.13-slim

LABEL org.opencontainers.image.source=https://github.com/Znerox/OpenWrt-ConfigVisualizer

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY openwrt_visualizer/ ./openwrt_visualizer/
COPY wsgi.py .

RUN useradd -m appuser
USER appuser

ENV NWDIAG_FONT_PATH=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
EXPOSE 8000

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "30", "wsgi:app"]
