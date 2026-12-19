import os
import pathlib
import secrets
import sys

from psycopg2.extensions import parse_dsn

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(ROOT / 'simulator'), str(ROOT / 'tests')]

from local_pg import dsn

DATABASE = os.environ.get('DOCKFLOW_DATABASE', 'dockflow')
OWNER_DSN = dsn(DATABASE)
_p = parse_dsn(OWNER_DSN)


def _secret():
    if os.environ.get('DJANGO_SECRET_KEY'):
        return os.environ['DJANGO_SECRET_KEY']
    file = ROOT / '.secret_key'
    if not file.exists():
        file.write_text(secrets.token_urlsafe(48))
        file.chmod(0o600)
    return file.read_text()


SECRET_KEY = _secret()
DEMO = os.environ.get('DOCKFLOW_DEMO', '1') == '1'
DEBUG = False
ALLOWED_HOSTS = os.environ.get('DOCKFLOW_HOSTS', 'localhost,127.0.0.1,testserver').split(',')
HTTPS = os.environ.get('DOCKFLOW_HTTPS') == '1'

INSTALLED_APPS = ['django.contrib.staticfiles', 'rest_framework', 'drf_spectacular', 'drf_spectacular_sidecar', 'api']
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.middleware.common.CommonMiddleware',
    'api.middleware.SecurityHeaders',
    'api.middleware.DatabaseContext',
]
ROOT_URLCONF = 'dockflow.urls'
WSGI_APPLICATION = 'dockflow.wsgi.application'

DATABASES = {'default': {
    'ENGINE': 'django.db.backends.postgresql',
    'NAME': DATABASE,
    'USER': 'df_app',
    'PASSWORD': os.environ.get('DOCKFLOW_DB_PASSWORD', 'change-me'),
    'HOST': _p.get('host', ''),
    'PORT': _p.get('port', ''),
    'CONN_MAX_AGE': 60,
    'CONN_HEALTH_CHECKS': True,
    'OPTIONS': {'options': '-c search_path=dockflow'},
}}

PASSWORD_HASHERS = ['django.contrib.auth.hashers.Argon2PasswordHasher']
TOKEN_MINUTES = 15
SESSION_HOURS = 8
MAX_ATTEMPTS = 10
LOCK_MINUTES = 15

TEMPLATES = [{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True}]
SPECTACULAR_SETTINGS = {
    'TITLE': 'DockFlow API', 'DESCRIPTION': 'Slot booking and automatic dock allocation', 'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False, 'SCHEMA_PATH_PREFIX': '/api/', 'SWAGGER_UI_DIST': 'SIDECAR',
    'SWAGGER_UI_FAVICON_HREF': 'SIDECAR', 'SWAGGER_UI_SETTINGS': {'docExpansion': 'list', 'persistAuthorization': False},
}
REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': ['api.authentication.TokenAuthentication'],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'DEFAULT_THROTTLE_CLASSES': ['rest_framework.throttling.UserRateThrottle'],
    'DEFAULT_THROTTLE_RATES': {'user': '2000/min' if DEMO else '100/min', 'login': '30/min',
                               'refresh': '60/min', 'camera': '10/s'},
    'EXCEPTION_HANDLER': 'api.errors.handle',
    'UNAUTHENTICATED_USER': None,
}

EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend' if os.environ.get('EMAIL_HOST') \
    else 'django.core.mail.backends.filebased.EmailBackend'
EMAIL_FILE_PATH = ROOT / 'mail'
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
DEFAULT_FROM_EMAIL = 'reports@wrolog.example'

FRONTEND = ROOT / 'frontend' / 'dist'
WHITENOISE_ROOT = FRONTEND if FRONTEND.exists() else None
STATIC_URL = 'static/'
WHITENOISE_USE_FINDERS = True
USE_TZ = True
TIME_ZONE = 'Europe/Warsaw'
LANGUAGE_CODE = 'en'
APPEND_SLASH = False
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'
SECURE_SSL_REDIRECT = HTTPS
SECURE_HSTS_SECONDS = 31536000 if HTTPS else 0
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
LOGGING = {
    'version': 1, 'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'loggers': {'dockflow': {'handlers': ['console'], 'level': 'INFO'}, 'django.server': {'handlers': ['console'], 'level': 'ERROR', 'propagate': False}},
}
DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'
