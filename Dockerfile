FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Do not create migrations during the image build.
# Migrations are applied when the container starts.
RUN python manage.py collectstatic --noinput

# Run the Django smoke/regression suite in every image build.
# Disable HTTPS redirects only inside the isolated build-time test process.
RUN ALLOWED_HOSTS='*' SECURE_SSL_REDIRECT='False' python manage.py test --noinput

EXPOSE 8000

CMD sh -c "python manage.py migrate && python manage.py seed_cities && python manage.py seed_categories && python manage.py bootstrap_admin && gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 2 --access-logfile - --error-logfile - --capture-output --log-level info"
