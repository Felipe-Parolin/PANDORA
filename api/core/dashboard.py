from collections import Counter
from datetime import date, timedelta

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from assets.models import Equipment
from customers.models import Customer
from logistics.models import TransportTask
from maintenance.models import MaintenancePlan, ServiceOrder
from maintenance.services import maintenance_alert_status
from rentals.models import RentalInspection, RentalQuote


def dashboard_snapshot(user, start_raw=None, end_raw=None):
    dates = _period(start_raw, end_raw)
    today = timezone.localdate()
    payload = {}
    if user.has_acl("assets.view"):
        payload.update(_fleet())
    if user.has_acl("customers.view"):
        payload["customers"] = Customer.objects.filter(is_active=True).count()
    can_maintain = user.has_acl("maintenance.view")
    can_rent = user.has_acl("rentals.view")
    if can_maintain:
        payload.update(_maintenance(today))
    if can_rent:
        payload.update(_rentals(today, dates, start_raw, end_raw))
    if can_maintain or can_rent:
        payload.update(_inspections())
    if user.has_acl("logistics.view"):
        payload.update(_logistics(today))
    return payload


def _period(start_raw, end_raw):
    try:
        start = date.fromisoformat(start_raw) if start_raw else None
        end = date.fromisoformat(end_raw) if end_raw else None
    except ValueError as error:
        raise ValidationError({"period": "Informe datas no formato AAAA-MM-DD."}) from error
    if start and end and end < start:
        raise ValidationError({"period": "A data final deve ser igual ou posterior à inicial."})
    return start, end


def _fleet():
    status = Equipment.Status
    counts = {
        row["status"]: row["total"]
        for row in Equipment.objects.order_by().values("status").annotate(total=Count("pk"))
    }
    return {
        "equipment": sum(counts.values()),
        "equipment_by_status": counts,
        "available_equipment": counts.get(status.AVAILABLE, 0),
        "rented_equipment": counts.get(status.RENTED, 0),
        "reserved_equipment": counts.get(status.RESERVED, 0),
        "maintenance_equipment": counts.get(status.MAINTENANCE, 0),
        "blocked_equipment": counts.get(status.INSPECTION, 0) + counts.get(status.INACTIVE, 0),
    }


def _maintenance(today):
    status = ServiceOrder.Status
    plans = MaintenancePlan.objects.filter(active=True)
    alerts = Counter(maintenance_alert_status(plan) for plan in plans.select_related("equipment").iterator())
    orders = ServiceOrder.objects.aggregate(
        open_orders=Count("pk", filter=~Q(status__in=(status.COMPLETED, status.CANCELLED))),
        orders_in_progress=Count("pk", filter=Q(status=status.IN_PROGRESS)),
        orders_waiting=Count("pk", filter=Q(status__in=(status.OPEN, status.SCHEDULED, status.WAITING_PARTS))),
        orders_open_count=Count("pk", filter=Q(status=status.OPEN)),
        orders_waiting_parts=Count("pk", filter=Q(status=status.WAITING_PARTS)),
        waiting_technical_release=Count("pk", filter=Q(status=status.COMPLETED, released=False)),
    )
    plan_counts = plans.aggregate(
        maintenance_due_today=Count("pk", filter=Q(next_due_date__lte=today)),
        upcoming_maintenance=Count("pk", filter=Q(next_due_date__gt=today, next_due_date__lte=today + timedelta(days=15))),
    )
    return {
        **orders,
        **plan_counts,
        "overdue_maintenance": alerts["OVERDUE"] + alerts["CRITICAL"],
        "maintenance_alerts": {level: alerts[level] for level in ("UPCOMING", "OVERDUE", "CRITICAL")},
    }


def _rentals(today, dates, start_raw, end_raw):
    status = RentalQuote.Status
    proposal = (status.DRAFT, status.SENT)
    contracted = (status.ACTIVE, status.RETURNED, status.COMPLETED)
    in_funnel = (*proposal, status.APPROVED, status.ACTIVE, status.RETURNED)
    quotes = RentalQuote.objects.all()
    totals = quotes.aggregate(
        quote_count=Count("pk"),
        conversion_count=Count("pk", filter=Q(status__in=(status.APPROVED, *contracted))),
        active_quotes=Count("pk", filter=Q(status__in=in_funnel)),
        quotes_waiting_approval=Count("pk", filter=Q(status__in=proposal)),
        rentals_in_progress=Count("pk", filter=Q(status=status.ACTIVE)),
        quotes_total=Sum("total", filter=Q(status__in=in_funnel), default=0),
    )
    converted = totals.pop("conversion_count")
    quote_count = totals.pop("quote_count")

    revenue = quotes.filter(status__in=contracted)
    start, end = dates
    if start or end:
        revenue = revenue.alias(registered_at=Coalesce("delivered_at", "created_at"))
    if start:
        revenue = revenue.filter(registered_at__date__gte=start)
    if end:
        revenue = revenue.filter(registered_at__date__lte=end)
    total_revenue = revenue.aggregate(total=Sum("total", default=0))["total"]
    return {
        **totals,
        "conversion_percent": round(100 * converted / max(quote_count, 1)),
        "overdue_rentals": quotes.filter(
            status=status.ACTIVE, items__stage="DELIVERED", items__end_date__lt=today
        ).distinct().count(),
        "realized_revenue": total_revenue,
        "recent_quotes": list(quotes.order_by("-created_at", "-pk").values(
            "id", "number", "customer__name", "status", "total", "created_at",
        )[:10]),
        "revenue_period": {"start_date": start_raw, "end_date": end_raw, "total": total_revenue},
    }


def _inspections():
    result = RentalInspection.Result
    return RentalInspection.objects.aggregate(
        pending_inspections=Count("pk", filter=Q(result=result.PENDING)),
        blocked_inspections=Count("pk", filter=Q(result=result.BLOCKED)),
    )


def _logistics(today):
    status = TransportTask.Status
    leg = TransportTask.Leg
    tasks = TransportTask.objects.exclude(status=status.CANCELLED)
    counters = tasks.aggregate(
        deliveries_today=Count("pk", filter=Q(scheduled_at__date=today, leg=leg.DELIVERY)),
        collections_today=Count("pk", filter=Q(scheduled_at__date=today, leg=leg.RETURN)),
        overdue_collections=Count("pk", filter=Q(
            scheduled_at__date__lt=today, leg=leg.RETURN,
        ) & ~Q(status=status.COMPLETED)),
    )
    agenda = tasks.filter(
        scheduled_at__date__gte=today, scheduled_at__date__lt=today + timedelta(days=7),
    ).order_by("scheduled_at", "pk").values(
        "id", "leg", "status", "scheduled_at", "address",
        "quote__number", "quote__customer__name", "vehicle__plate", "driver__full_name",
    )[:30]
    return {**counters, "agenda_next_7_days": list(agenda)}
