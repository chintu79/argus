FROM python:3.12-slim

RUN useradd --create-home --shell /bin/bash app
WORKDIR /home/app

COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev 2>/dev/null || uv sync --no-dev

COPY src/ ./src/
COPY configs/ ./configs/
COPY data/tasks/ ./data/tasks/
COPY examples/ ./examples/

RUN chown -R app:app /home/app
USER app

EXPOSE 8000

ENTRYPOINT ["uv", "run", "--no-sync"]
CMD ["argus", "serve", "--host", "127.0.0.1", "--port", "8000"]
