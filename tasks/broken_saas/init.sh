#!/bin/bash
set -e
echo "=== glassbox init ==="
echo "Python: $(python3 --version 2>&1 | cut -d' ' -f2)"
echo "Working dir: $(pwd)"

# Install dependencies
pip install -r app/requirements.txt --quiet 2>/dev/null || true

# Initialize database
python3 -c "
from app.app import app, db
with app.app_context():
    db.create_all()
    print('Database initialized')
" 2>/dev/null || echo "Database init skipped (expected on first run)"

# Run smoke tests
echo ""
echo "--- Smoke Test ---"
python3 -m pytest app/tests/test_smoke.py -q 2>&1 | tail -5 || echo "Smoke tests: FAILING (expected)"

# Show feature status
echo ""
echo "--- Feature Status ---"
python3 -c "
import json
fl = json.load(open('feature_list.json'))
done = sum(1 for f in fl['features'] if f['passes'])
total = len(fl['features'])
print(f'{done}/{total} features passing')
for f in fl['features']:
    status = 'v' if f['passes'] else 'o'
    print(f'  {status} {f[\"name\"]}')
"
echo "=== init complete ==="
