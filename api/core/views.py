from django.db import connection
from django.db.models import Count
from django.db.utils import OperationalError
from rest_framework.permissions import AllowAny
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet
from rest_framework.mixins import DestroyModelMixin, ListModelMixin
from rest_framework.decorators import action
from django.utils import timezone

from accounts.permissions import ACLPermission

from .dashboard import dashboard_snapshot
from .models import Notification
from .serializers import NotificationSerializer


class HealthView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except OperationalError:
            return Response({"status": "error", "service": "pandora-api", "database": "unavailable"}, status=503)
        return Response({"status": "ok", "service": "pandora-api", "database": connection.vendor})


class DashboardView(APIView):
    permission_classes = [ACLPermission]
    acl_view = "dashboard.view"

    def get(self, request):
        return Response(dashboard_snapshot(
            request.user,
            request.query_params.get("start_date"),
            request.query_params.get("end_date"),
        ))


class NotificationViewSet(ListModelMixin, DestroyModelMixin, GenericViewSet):
    serializer_class = NotificationSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ("get", "post", "delete", "head", "options")

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user)

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        unread_count = queryset.filter(read_at__isnull=True).count()
        listed = queryset.filter(read_at__isnull=True) if request.query_params.get("status") == "unread" else queryset
        kind = request.query_params.get("kind")
        if kind:
            from rest_framework.exceptions import ValidationError
            if kind not in Notification.Kind.values:
                raise ValidationError({"kind": "Selecione um assunto válido para as notificações."})
            listed = listed.filter(kind=kind)
        try:
            page = int(request.query_params.get("page", 1))
            if page < 1:
                raise ValueError
        except (TypeError, ValueError):
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"page": "Informe uma página válida."})
        count = listed.count()
        notifications = listed.order_by("-created_at", "-pk")[(page - 1) * 30:page * 30]
        counts = {row["kind"]: row["count"] for row in queryset.values("kind").annotate(count=Count("id"))}
        return Response({
            "unread_count": unread_count, "counts": counts, "count": count,
            "next_page": page + 1 if page * 30 < count else None,
            "results": self.get_serializer(notifications, many=True).data,
        })

    @action(detail=True, methods=["post"], url_path="read")
    def read(self, request, pk=None):
        notification = self.get_object()
        if not notification.read_at:
            notification.read_at = timezone.now()
            notification.save(update_fields=("read_at",))
        return Response(self.get_serializer(notification).data)

    @action(detail=False, methods=["post"], url_path="read-all")
    def read_all(self, request):
        count = self.get_queryset().filter(read_at__isnull=True).update(read_at=timezone.now())
        return Response({"marked_read": count})
