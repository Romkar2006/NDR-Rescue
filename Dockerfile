FROM python:3.12-slim

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ app/
COPY console/dist/ console/dist/
COPY data/ndr_events.jsonl data/sample_conversations.jsonl data/

# Create data directory for SQLite
RUN mkdir -p data

EXPOSE 8000

# Environment defaults
ENV APP_ENV=prod
ENV DATABASE_URL=sqlite:///./data/app.db
ENV EVAL_HOOKS_ENABLED=0
ENV LLM_MODE=live

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
