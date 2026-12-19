from rest_framework.authentication import BaseAuthentication


class TokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        u = getattr(request._request, 'current_user', None)
        return (u, None) if u else None

    def authenticate_header(self, request):
        return 'Bearer'
