FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
    git \
    bash \
    curl \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies for the broken_saas task
RUN pip install --no-cache-dir \
    flask==3.0.0 \
    sqlalchemy==2.0.23 \
    flask-sqlalchemy==3.1.1 \
    pillow==9.0.0 \
    pyjwt==2.8.0 \
    pytest==7.4.0 \
    pytest-cov==4.1.0 \
    requests==2.31.0 \
    flask-limiter==3.5.0

WORKDIR /workspace

CMD ["/bin/bash"]
