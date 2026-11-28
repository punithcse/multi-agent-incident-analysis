# One container: the Streamlit UI is public, and the API is reachable only inside it.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FASTEMBED_CACHE_PATH=/home/app/models \
    LANGSMITH_TRACING=false \
    REQUIRE_ACCESS_KEY=on

RUN useradd --create-home app
WORKDIR /srv

COPY requirements.txt .
RUN pip install -r requirements.txt

# Copy only what the app needs, so that local files such as .env never reach the image.
COPY .streamlit/config.toml .streamlit/config.toml
COPY app app
COPY runbooks runbooks
COPY samples samples
COPY scripts scripts
COPY ui ui

USER app
# Download the embedding model now, so that the first analysis does not wait for it.
RUN python -c "from app.rag.index import RunbookIndex; RunbookIndex().search('warm up')"

EXPOSE 8501
CMD ["python", "scripts/start.py"]
