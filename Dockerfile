# ==============================================================================
# K.I.S.A.N. AI - Multi-Agent Agricultural Advisory Platform
# Hardened, containerized Docker configuration
# ==============================================================================

FROM python:3.11-slim

# Set container working directory
WORKDIR /app

# Ensure Python outputs stdout/stderr unbuffered and skips bytecode generation
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Install minimal essential runtime packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Create a dedicated non-root user for runtime isolation
RUN groupadd --system appuser && \
    useradd --system --gid appuser --create-home appuser

# Install Python dependencies first for optimal Docker layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -U pip setuptools wheel && \
    pip install --no-cache-dir -r requirements.txt

# Copy application configuration, models, data, and source code owned by appuser
COPY --chown=appuser:appuser config/ /app/config/
COPY --chown=appuser:appuser models/ /app/models/
COPY --chown=appuser:appuser data/ /app/data/
COPY --chown=appuser:appuser src/ /app/src/
COPY --chown=appuser:appuser app.py /app/

# Drop root privileges
USER appuser

# Expose web service port
EXPOSE 5000

# Container healthcheck targeting the dedicated /health readiness endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=25s --retries=3 \
    CMD curl -f http://localhost:5000/health || exit 1

# Single-worker threaded Gunicorn keeps in-memory chat sessions & rate limits
# consistent across requests while preventing 30s timeouts on external API calls
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "4", "--timeout", "90", "--access-logfile", "-", "--error-logfile", "-", "app:app"]
