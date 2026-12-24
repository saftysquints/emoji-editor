# The emoji-editor Flask app with face detection and background removal, under waitress.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    U2NET_HOME=/opt/models \
    NUMBA_CACHE_DIR=/tmp/numba \
    PATH=/opt/venv/bin:$PATH

COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --all-extras --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --all-extras \
    && uv pip install --python /opt/venv/bin/python 'waitress>=3.0,<4'

# The sites network has no internet access, so the cutout model ships in the image.
RUN python -c "from rembg import new_session; from emoji_editor.prep import CUTOUT_MODEL; new_session(CUTOUT_MODEL)" \
    && chmod -R a+rX /opt/models

COPY deploy/serve.py /app/serve.py

USER 1000:1000
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=3s --start-period=120s --start-interval=1s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/')" || exit 1
# One process: uploads and cutouts are kept in this process's memory.
CMD ["python", "/app/serve.py"]
