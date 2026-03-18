#!/bin/bash
set -e
echo "Building glassbox sandbox image..."
docker build -t glassbox-agent:latest .
echo "Starting PostgreSQL..."
docker compose up -d postgres
echo "Waiting for PostgreSQL to be healthy..."
until docker compose exec postgres pg_isready -U agent -d glassbox 2>/dev/null; do
  sleep 1
done
echo "Sandbox ready. Run: python3 agent.py --task broken_saas --dry-run"
