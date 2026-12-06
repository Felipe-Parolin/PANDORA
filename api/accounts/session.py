from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from .serializers import UserSerializer


class LoginThrottle(SimpleRateThrottle):
    scope = "login"

    def get_cache_key(self, request, view):
        if request.method != "POST":
            return None
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, max_length=4096)


@method_decorator([never_cache, csrf_protect], name="dispatch")
class BrowserSessionView(APIView):
    # Django's session middleware identifies the browser. CSRF also protects login.
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    def session_data(self, request, user=None):
        return {
            "user": UserSerializer(user).data if user and user.is_authenticated else None,
            "csrfToken": get_token(request),
        }

    def get(self, request):
        return Response(self.session_data(request, request.user))

    def post(self, request):
        credentials = LoginSerializer(data=request.data)
        credentials.is_valid(raise_exception=True)
        user = authenticate(request, **credentials.validated_data)
        if user is None:
            return Response({"detail": "E-mail ou senha inválidos."}, status=status.HTTP_401_UNAUTHORIZED)
        login(request, user)
        return Response(self.session_data(request, user))

    def delete(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)
