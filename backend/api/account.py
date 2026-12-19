import dataclasses
import datetime as dt

import jwt
import pyotp
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import connection
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

DUMMY_HASH = make_password('no-account', salt='dockflow-no-account')
ACCOUNT_SQL = """SELECT u.id, u.keycloak_id::text AS sub, u.email, u.role, u.organisation_id, o.name AS organisation,
                        o.country_code, u.active, k.driver_id, k.password_hash, k.totp_secret, k.totp_enabled,
                        k.failed_attempts, k.locked_until
                   FROM users u JOIN organisations o ON o.id = u.organisation_id JOIN accounts k ON k.user_id = u.id
                  WHERE {} = %s"""


@dataclasses.dataclass
class CurrentUser:
    id: int
    email: str
    role: str
    organisation_id: int
    organisation: str = ''
    country: str = ''
    driver_id: int | None = None
    totp: bool = False
    is_authenticated: bool = True

    @property
    def pk(self):
        return f'{self.role}-{self.id}'


def account(field, value):
    with connection.cursor() as cur:
        cur.execute(ACCOUNT_SQL.format({'email': 'lower(u.email)', 'sub': 'u.keycloak_id::text', 'id': 'u.id'}[field]), [value])
        w = cur.fetchone()
        return dict(zip([k.name for k in cur.description], w)) if w else None


def issue(k, kind, lifetime):
    now = dt.datetime.now(dt.timezone.utc)
    return jwt.encode({'sub': k['sub'], 'role': k['role'], 'kind': kind, 'iat': now, 'exp': now + lifetime},
                      settings.SECRET_KEY, algorithm='HS256')


def verify(token, kind):
    try:
        data = jwt.decode(token, settings.SECRET_KEY, algorithms=['HS256'])
    except jwt.InvalidTokenError:
        return None
    if data.get('kind') != kind:
        return None
    k = account('sub', data['sub'])
    return k if k and k['active'] and k['role'] == data['role'] else None


def read_token(request):
    header = request.headers.get('Authorization', '')
    k = verify(header[7:], 'access') if header.startswith('Bearer ') else None
    return CurrentUser(k['id'], k['email'], k['role'], k['organisation_id'], k['organisation'], k['country_code'],
                       k['driver_id'], k['totp_enabled']) if k else None


def has_role(*roles):
    class RolePermission(BasePermission):
        message = 'Not allowed for your role'

        def has_permission(self, request, view):
            return bool(request.user and request.user.role in roles)
    return RolePermission


def profile(k):
    return {'email': k['email'], 'role': k['role'], 'organisation': k['organisation'], 'country': k['country_code'],
            'totp': k['totp_enabled']}


def respond(k):
    response = Response({'access': issue(k, 'access', dt.timedelta(minutes=settings.TOKEN_MINUTES)), 'user': profile(k)})
    response.set_cookie('refresh', issue(k, 'refresh', dt.timedelta(hours=settings.SESSION_HOURS)),
                        max_age=settings.SESSION_HOURS * 3600, httponly=True, samesite='Strict',
                        secure=settings.HTTPS, path='/api/auth/')
    return response


class LoginLimit(AnonRateThrottle):
    scope = 'login'


class RefreshLimit(AnonRateThrottle):
    scope = 'refresh'


class LoginData(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(max_length=128)
    code = serializers.CharField(max_length=6, required=False, allow_blank=True)


class Login(APIView):
    permission_classes = []
    throttle_classes = [LoginLimit]

    def post(self, request):
        d = LoginData(data=request.data)
        d.is_valid(raise_exception=True)
        k = account('email', d.validated_data['email'].lower())
        now = dt.datetime.now(dt.timezone.utc)
        if k and k['locked_until'] and k['locked_until'] > now:
            return Response({'detail': 'Account locked after too many attempts. Try again later.'}, status=423)
        valid = check_password(d.validated_data['password'], k['password_hash'] if k else DUMMY_HASH)
        if not k or not k['active'] or not valid:
            if k:
                self.register_failure(k, now)
            raise AuthenticationFailed('Wrong e-mail or password')
        if k['totp_enabled']:
            code = d.validated_data.get('code')
            if not code:
                return Response({'detail': 'Enter the 6-digit code', 'totp_required': True}, status=401)
            if not pyotp.TOTP(k['totp_secret']).verify(code, valid_window=1):
                self.register_failure(k, now)
                return Response({'detail': 'Wrong code', 'totp_required': True}, status=401)
        with connection.cursor() as cur:
            cur.execute('UPDATE accounts SET failed_attempts = 0, locked_until = NULL WHERE user_id = %s', [k['id']])
        return respond(k)

    def register_failure(self, k, now):
        locked_until = now + dt.timedelta(minutes=settings.LOCK_MINUTES) if k['failed_attempts'] + 1 >= settings.MAX_ATTEMPTS else None
        with connection.cursor() as cur:
            cur.execute("""UPDATE accounts SET locked_until = %s,
                                  failed_attempts = CASE WHEN %s::timestamptz IS NULL THEN failed_attempts + 1 ELSE 0 END
                            WHERE user_id = %s""", [locked_until, locked_until, k['id']])


class Refresh(APIView):
    permission_classes = []
    throttle_classes = [RefreshLimit]

    def post(self, request):
        k = verify(request.COOKIES.get('refresh', ''), 'refresh')
        return respond(k) if k else Response({'detail': 'Session expired'}, status=401)


class Logout(APIView):
    permission_classes = []

    def post(self, request):
        response = Response(status=204)
        response.delete_cookie('refresh', path='/api/auth/', samesite='Strict')
        return response


class TwoFactor(APIView):
    def post(self, request):
        k = account('id', request.user.id)
        if k['totp_enabled']:
            return Response({'detail': 'Already enabled'}, status=409)
        secret = pyotp.random_base32()
        with connection.cursor() as cur:
            cur.execute('UPDATE accounts SET totp_secret = %s WHERE user_id = %s', [secret, k['id']])
        return Response({'secret': secret, 'uri': pyotp.TOTP(secret).provisioning_uri(k['email'], issuer_name='DockFlow')})

    def put(self, request):
        k = account('id', request.user.id)
        if not k['totp_secret'] or not pyotp.TOTP(k['totp_secret']).verify(str(request.data.get('code', '')), valid_window=1):
            return Response({'detail': 'Wrong code'}, status=400)
        with connection.cursor() as cur:
            cur.execute('UPDATE accounts SET totp_enabled = true WHERE user_id = %s', [k['id']])
        return Response({'totp': True})
