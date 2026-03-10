FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DISPLAY=:99 \
    CHROME_PATH=/usr/bin/chromium \
    AYA_APP_HOST=0.0.0.0 \
    AYA_APP_PORT=8000 \
    BROWSER_HITL_WINDOW_WIDTH=1920 \
    BROWSER_HITL_WINDOW_HEIGHT=1080 \
    BROWSER_HITL_NOVNC_URL=http://localhost:6080/vnc.html?autoconnect=true&resize=scale&view_only=0

RUN set -eux; \
    apt-get -o Acquire::Retries=5 update; \
    chrome_pkg="chromium"; \
    if ! apt-cache show chromium >/dev/null 2>&1; then \
      chrome_pkg="chromium-browser"; \
    fi; \
    apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
      "${chrome_pkg}" \
      fonts-liberation \
      fontconfig \
      novnc \
      websockify \
      x11vnc \
      xvfb \
    || ( \
      apt-get -o Acquire::Retries=5 update && \
      apt-get -o Acquire::Retries=5 install -y --fix-missing --no-install-recommends \
        "${chrome_pkg}" \
        fonts-liberation \
        fontconfig \
        novnc \
        websockify \
        x11vnc \
        xvfb \
    ); \
    for pkg in fonts-noto-cjk fonts-wqy-microhei fonts-wqy-zenhei; do \
      if apt-cache show "${pkg}" >/dev/null 2>&1; then \
        apt-get install -y --no-install-recommends "${pkg}"; \
      fi; \
    done; \
    if command -v chromium >/dev/null 2>&1; then \
      chrome_bin="$(command -v chromium)"; \
      if [ "${chrome_bin}" != "/usr/bin/chromium" ]; then \
        ln -sf "${chrome_bin}" /usr/bin/chromium; \
      fi; \
    elif command -v chromium-browser >/dev/null 2>&1; then \
      ln -sf "$(command -v chromium-browser)" /usr/bin/chromium; \
    fi; \
    fc-cache -f; \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000 6080
CMD ["bash", "scripts/start_browser_hitl_stack.sh"]
