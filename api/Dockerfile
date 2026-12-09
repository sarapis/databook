FROM python:3.14-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy dependencies first for caching
COPY dependencies ./dependencies

# Install Python dependencies
# uv installs the same pinned set as pip, ~7x faster (14.7s -> 2.2s for
# `dependencies`, identical `pip freeze`; measured 2026-10-09). The binary is
# copied from its pinned image; --compile-bytecode keeps pip's .pyc behaviour.
COPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /usr/local/bin/uv
RUN uv pip install --system --no-cache --compile-bytecode -r dependencies

# DuckDB extensions, baked in for this exact DuckDB version. Without this each
# `INSTALL httpfs` downloads from extensions.duckdb.org at first use after every
# rebuild, so a network blip at startup fails a lake endpoint. The code's own
# `INSTALL` then finds them installed and does not reach the network.
# One list for the code and the image: test_duckdb_extensions_baked.py.
RUN python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('httpfs', 'spatial', 'postgres')]; print(duckdb.__version__, sorted(r[0] for r in c.execute(\"SELECT extension_name FROM duckdb_extensions() WHERE installed\").fetchall()))"

# Copy application code
COPY . .

# Expose port
EXPOSE 8000

# Run uvicorn
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
