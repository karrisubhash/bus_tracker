release: python manage.py migrate --noinput
web: gunicorn bus_tracker.asgi:application -k uvicorn_worker.UvicornWorker --bind 0.0.0.0:$PORT --workers ${WEB_CONCURRENCY:-2} --timeout 60 --graceful-timeout 30 --keep-alive 75 --access-logfile - --forwarded-allow-ips "*"
