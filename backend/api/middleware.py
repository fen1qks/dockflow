import hashlib

from django.db import connection, transaction
from django.http import JsonResponse

from .database import set_context
from .account import CurrentUser, read_token

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


class SecurityHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response['Content-Security-Policy'] = CSP
        if request.path.startswith('/api/'):
            response['Cache-Control'] = 'no-store'
        return response


class DatabaseContext:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.current_user = None
        if not request.path.startswith('/api/') or request.path.startswith('/api/demo/'):
            if request.path.startswith('/api/demo/'):
                request.current_user = read_token(request)
            return self.get_response(request)
        user = self.camera(request) or read_token(request)
        request.current_user = user
        if user is None or request.path.startswith('/api/auth/'):
            return self.get_response(request)
        with transaction.atomic():
            set_context(user.role, user.organisation_id, user.email, user.driver_id)
            response = self.get_response(request)
            if response.status_code >= 400:
                transaction.set_rollback(True)
            return response

    def camera(self, request):
        key = request.headers.get('X-Api-Key')
        if request.path != '/api/camera-events/' or not key:
            return None
        digest = hashlib.sha256(key.encode()).hexdigest()
        with connection.cursor() as cur:
            cur.execute("""SELECT k.id, c.organisation_id FROM cameras k JOIN centres c ON c.id = k.centre_id
                            WHERE k.api_key_hash = %s AND k.active""", [digest])
            w = cur.fetchone()
        return CurrentUser(id=w[0], email=f'camera {w[0]}', role='camera', organisation_id=w[1]) if w else None
