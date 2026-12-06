import json
import logging
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone

from ai.models import UnfulfilledDemand
from ai.providers import LLMError, get_llm_provider
from assets.models import Equipment
from maintenance.models import ServiceOrder
from rentals.models import RentalItem, RentalQuote

from .models import PurchaseRecommendation

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 90
MAX_AI_CATEGORIES = 10


def suggest_models(assets, rental_items, service_orders, requested_names, limit=3):
    rentals_by_equipment = dict(
        rental_items.order_by().values("equipment_id")
        .annotate(total=Count("quote_id", distinct=True)).values_list("equipment_id", "total")
    )
    orders_by_equipment = dict(
        service_orders.order_by().values("equipment_id")
        .annotate(total=Count("id")).values_list("equipment_id", "total")
    )
    models = {}
    for asset in assets.exclude(status=Equipment.Status.INACTIVE):
        name, brand, model = (value.strip() for value in (asset.name, asset.brand, asset.model))
        key = (name.lower(), brand.lower(), model.lower())
        group = models.setdefault(key, {
            "name": name, "brand": brand, "model": model, "units": 0, "available": 0,
            "rentals_90d": 0, "service_orders_90d": 0, "rate_sum": Decimal("0.00"),
        })
        group["units"] += 1
        group["available"] += int(asset.status == Equipment.Status.AVAILABLE)
        group["rentals_90d"] += rentals_by_equipment.get(asset.pk, 0)
        group["service_orders_90d"] += orders_by_equipment.get(asset.pk, 0)
        group["rate_sum"] += asset.daily_rate

    if not models:
        return [
            {"name": name, "brand": "", "model": "", "units": 0, "available": 0,
             "rentals_90d": 0, "service_orders_90d": 0, "avg_daily_rate": None, "source": "requested"}
            for name in requested_names[:limit]
        ]

    ranked = sorted(models.values(), key=lambda group: (
        -group["rentals_90d"], -group["service_orders_90d"], group["available"], group["name"].lower(),
    ))
    for group in ranked[:limit]:
        group["avg_daily_rate"] = float(round(group.pop("rate_sum") / group["units"], 2))
        group["source"] = "catalog"
    return ranked[:limit]


def summarize_unfulfilled_demand(requests):
    potential_revenue = Decimal("0.00")
    missing_rates = 0
    units_by_reason = {}
    for request in requests:
        rate = request.expected_daily_rate
        if rate is None and request.equipment_id:
            rate = request.equipment.daily_rate
        if rate is None:
            missing_rates += 1
        else:
            potential_revenue += rate * request.requested_days * request.quantity
        reason = request.get_reason_display()
        units_by_reason[reason] = units_by_reason.get(reason, 0) + request.quantity

    return {
        "lost_requests": len(requests),
        "lost_units": sum(request.quantity for request in requests),
        "lost_customers": len({request.customer_id or f"anonymous-{request.pk}" for request in requests}),
        "lost_revenue": float(round(potential_revenue, 2)),
        "lost_by_reason": units_by_reason,
        "lost_requested_items": sorted({
            request.requested_item.strip() for request in requests if request.requested_item.strip()
        }),
        "lost_missing_rates": missing_rates,
    }


def analyze_category(category_id, total, since, unfulfilled_requests):
    assets = Equipment.objects.filter(category_id=category_id)
    available = assets.filter(status=Equipment.Status.AVAILABLE).count()
    rented = assets.filter(status=Equipment.Status.RENTED).count()
    utilization = round(rented / total * 100, 1) if total else 0

    service_orders = ServiceOrder.objects.filter(equipment__category_id=category_id, opened_at__date__gte=since)
    service_orders = service_orders.exclude(status=ServiceOrder.Status.CANCELLED)
    order_count = service_orders.count()
    completed_orders = service_orders.filter(closed_at__isnull=False)
    completed_count = completed_orders.count()
    downtime_hours = sum(
        (closed - opened).total_seconds() / 3600
        for opened, closed in completed_orders.values_list("opened_at", "closed_at")
        if opened and closed >= opened
    )
    average_downtime = round(downtime_hours / completed_count, 1) if completed_count else 0
    open_orders = service_orders.exclude(status=ServiceOrder.Status.COMPLETED).count()
    recurrent_equipment = (
        service_orders.values("equipment_id").annotate(total_orders=Count("id")).filter(total_orders__gte=2).count()
    )

    rental_items = RentalItem.objects.filter(equipment__category_id=category_id, quote__created_at__date__gte=since)
    rental_items = rental_items.exclude(quote__status__in=(RentalQuote.Status.CANCELLED, RentalQuote.Status.EXPIRED))
    rental_count = rental_items.values("quote_id").distinct().count()
    requested_units = rental_items.count()
    lost = summarize_unfulfilled_demand(unfulfilled_requests)
    lost_requests = lost["lost_requests"]
    lost_units = lost["lost_units"]

    reasons = []
    if total and available == 0:
        reasons.append("Nenhuma unidade está marcada como disponível no momento.")
    if utilization >= 75:
        reasons.append(f"Ocupação atual de {utilization}% da frota.")
    if open_orders >= 3:
        reasons.append(f"{open_orders} ordens de serviço ainda não concluídas no período.")
    if rental_count >= 5 and available <= max(1, total / 4):
        reasons.append(
            f"{rental_count} pedidos de locação e {requested_units} itens solicitados em {LOOKBACK_DAYS} dias."
        )
    if average_downtime >= 24:
        reasons.append(f"Tempo médio de indisponibilidade por ordem concluída: {average_downtime:.1f} horas.")
    if recurrent_equipment:
        reasons.append(f"{recurrent_equipment} equipamento(s) tiveram duas ou mais ordens de serviço no período.")
    if lost_requests:
        reasons.append(
            f"Ruptura: {lost_requests} pedido(s) não atendido(s) em {LOOKBACK_DAYS} dias, somando {lost_units} unidade(s)."
        )
    if not reasons:
        return None

    monthly_rentals = (
        rental_items.annotate(month=TruncMonth("quote__created_at")).values("month")
        .annotate(requests=Count("quote_id", distinct=True)).order_by("month")
    )
    high_priority = (total > 0 and available == 0) or open_orders >= 5 or utilization >= 90
    high_priority = high_priority or lost_requests >= 3 or lost_units >= 4
    return {
        "current_total": total,
        "current_available": available,
        "demand_events": rental_count,
        "maintenance_orders": order_count,
        "unavailable_days": round(downtime_hours / 24, 2),
        "suggested_quantity": max(1, min(10, max(rental_count // 5, lost_units))),
        "priority": "HIGH" if high_priority else "MEDIUM",
        "rationale": " ".join(reasons),
        "evidence": {
            "window_days": LOOKBACK_DAYS,
            "as_of": timezone.localdate().isoformat(),
            "rented": rented,
            "unavailable": total - available,
            "utilization_percent": utilization,
            "open_service_orders": open_orders,
            "service_orders_total": order_count,
            "completed_service_orders": completed_count,
            "downtime_hours": round(downtime_hours, 1),
            "average_downtime_hours": average_downtime,
            "unavailable_events": order_count + assets.filter(
                status__in=(Equipment.Status.MAINTENANCE, Equipment.Status.INSPECTION),
            ).count(),
            "equipment_with_recurrent_service": recurrent_equipment,
            "monthly_demand": [
                {"month": row["month"].strftime("%Y-%m"), "requests": row["requests"]} for row in monthly_rentals
            ],
            "distinct_rentals": rental_count,
            "requested_equipment_items": requested_units,
            **lost,
            "lost_requested_items": lost["lost_requested_items"][:10],
            "suggested_equipment": suggest_models(assets, rental_items, service_orders, lost["lost_requested_items"]),
            "limitations": (
                "A estimativa considera os pedidos registrados pela equipe e os orçamentos e locações válidos no período."
            ),
        },
    }


def add_ai_analysis(recommendations):
    if not recommendations:
        return
    provider = get_llm_provider()
    if not provider.available:
        return

    # Send only aggregate figures, even for categories created from search terms entered by a customer.
    ranked = sorted(recommendations, key=lambda category_id: (
        recommendations[category_id]["priority"] != "HIGH",
        -recommendations[category_id]["evidence"]["lost_requests"],
        category_id,
    ))
    selected = {category_id: recommendations[category_id] for category_id in ranked[:MAX_AI_CATEGORIES]}
    metrics = (
        "lost_requests", "lost_units", "lost_customers", "lost_missing_rates", "utilization_percent",
        "open_service_orders", "average_downtime_hours", "equipment_with_recurrent_service",
    )
    payload = [
        {
            "category_id": category_id,
            "current_total": recommendation["current_total"],
            "current_available": recommendation["current_available"],
            **{metric: recommendation["evidence"][metric] for metric in metrics},
        }
        for category_id, recommendation in selected.items()
    ]
    instruction = (
        'Escreva em português do Brasil uma observação curta por categoria para ajudar o gestor a avaliar uma compra. '
        'Aponte o principal sinal e uma verificação prática. Use apenas os dados agregados informados. '
        'Evite repetir contagens, estimar valores, afirmar causalidade ou decidir a compra. '
        'Devolva somente JSON no formato {"analyses":[{"category_id":1,"text":"..."}]}. '
        'Use até 240 caracteres por observação.'
    )
    try:
        result = provider.complete_json(instruction, json.dumps(payload), max_tokens=950, temperature=0.1)
    except LLMError:
        logger.info("Análise complementar de compras indisponível; usando as evidências calculadas.")
        return

    analyses = result.get("analyses")
    if not isinstance(analyses, list):
        return
    for analysis in analyses:
        if not isinstance(analysis, dict):
            continue
        category_id = analysis.get("category_id")
        content = analysis.get("text")
        if type(category_id) is int and category_id in selected and isinstance(content, str):
            content = content.strip()
            if 0 < len(content) <= 300:
                selected[category_id]["evidence"]["ai_analysis"] = content


def analyze_purchases():
    since = timezone.localdate() - timedelta(days=LOOKBACK_DAYS)
    fleet = dict(
        Equipment.objects.order_by().values("category_id")
        .annotate(total=Count("id")).values_list("category_id", "total")
    )
    requests_by_category = {}
    uncategorized = 0
    for request in UnfulfilledDemand.objects.filter(requested_at__gte=since).select_related("equipment"):
        category_id = request.category_id or (request.equipment.category_id if request.equipment_id else None)
        if category_id is None:
            uncategorized += 1
        else:
            requests_by_category.setdefault(category_id, []).append(request)

    recommendations = {}
    for category_id in sorted(fleet.keys() | requests_by_category.keys()):
        recommendation = analyze_category(
            category_id, fleet.get(category_id, 0), since, requests_by_category.get(category_id, ()),
        )
        if recommendation is not None:
            recommendations[category_id] = recommendation

    add_ai_analysis(recommendations)
    created = []
    for category_id, recommendation in recommendations.items():
        record, was_created = PurchaseRecommendation.objects.update_or_create(
            category_id=category_id, status=PurchaseRecommendation.Status.PENDING, defaults=recommendation,
        )
        if was_created:
            created.append(record)
    return created, uncategorized
