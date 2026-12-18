FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --system --home /var/lib/lattice lattice && mkdir -p /var/lib/lattice /etc/lattice \
    && chown lattice /var/lib/lattice
USER lattice
ENV LATTICE_CONFIG=/etc/lattice/config.yaml LATTICE_DATA_DIR=/var/lib/lattice PYTHONUNBUFFERED=1
EXPOSE 8095
VOLUME ["/var/lib/lattice"]
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8095/healthz')"
CMD ["lattice", "serve"]
