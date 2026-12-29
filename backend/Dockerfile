FROM python:3.14-slim

WORKDIR /srv
RUN useradd --create-home app

# Dependencies are installed before the code is copied, so editing the code
# does not reinstall them.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py \
    && pip install --no-cache-dir . \
    && pip uninstall --yes citeback

# Bake both local models into the image, so the container starts without a download.
ENV MODEL_CACHE_DIR=/srv/.models
COPY app ./app
RUN python -c "from app.config import Settings; from app.embeddings import LocalEmbeddings, LocalReranker; LocalEmbeddings(Settings()); LocalReranker(Settings())" \
    && chown -R app .models

USER app
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=30s --retries=12 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
