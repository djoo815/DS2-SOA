#!/bin/sh
# Django container start-up: migrate, deploy the contract on Anvil (if needed), seed demo data, serve ASGI.
set -e
python manage.py migrate --noinput
python manage.py deploy_contract
python manage.py seed_demo
exec daphne -b 0.0.0.0 -p 8000 config.asgi:application
