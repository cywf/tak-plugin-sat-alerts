FROM python:3.11-slim

LABEL maintainer="TAK Plugin Contributors"
LABEL description="Satellite pass prediction and alerts for TAK-Server"

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY src/ ./src/

# Create data directory
RUN mkdir -p /app/data /app/logs

# Run as non-root user
RUN useradd -m -u 1000 satuser && \
    chown -R satuser:satuser /app
USER satuser

# Health check
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import sys; sys.exit(0)"

CMD ["python", "-u", "src/sat_alerts.py"]
