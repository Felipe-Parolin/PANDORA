import json
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from time import monotonic

from django.conf import settings
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from accounts.models import User
from ai.providers import LLMError, get_llm_provider
from rentals.models import RentalItem
from .geo import ensure_task_coordinates, origin_point
from .models import RoutePlan, TransportTask, Vehicle
from .services import planning_items, prefetch_delivery_releases, released_pre_rental_inspections, task_items


ACTIVE_TASKS = (TransportTask.Status.PLANNED, TransportTask.Status.IN_TRANSIT)
MAX_STOPS = 8
MAX_CANDIDATES = 120
MAX_AI_STOPS = 24


@dataclass
class Stop:
    task: TransportTask
    weight: Decimal
    items: frozenset[int]


def available_drivers():
    return [
        user for user in User.objects.filter(is_active=True).select_related("access_group").order_by("full_name", "pk")
        if user.has_acl("logistics.view")
    ]


def local_moment(day, hour):
    return timezone.make_aware(datetime.combine(day, hour))


def planning_queryset():
    return TransportTask.objects.select_related("quote").prefetch_related(
        "rental_items__equipment", "quote__items__equipment", prefetch_delivery_releases(),
    )


def schedulable(day):
    deliveries = Q(leg=TransportTask.Leg.DELIVERY, quote__start_date=day)
    collections = Q(leg=TransportTask.Leg.RETURN, quote__end_date=day)
    legacy = Q(batch_date__isnull=True) & (deliveries | collections)
    return planning_queryset().filter(
        Q(scheduled_at__date=day) | Q(scheduled_at__isnull=True) & (Q(batch_date=day) | legacy),
        status=TransportTask.Status.PLANNED,
        route_plan__isnull=True,
        vehicle__isnull=True,
        driver__isnull=True,
        trip_reference="",
    ).order_by("scheduled_at", "pk")


def planning_candidates(day):
    # A fila de inspeção não ocupa o limite de paradas consultadas pelo planejador.
    release = released_pre_rental_inspections().filter(quote_id=OuterRef("quote_id"), equipment_id=OuterRef("equipment_id"))
    released_lines = RentalItem.objects.filter(
        quote_id=OuterRef("quote_id"), stage=RentalItem.Stage.PENDING,
    ).filter(Exists(release))
    return schedulable(day).filter(
        Q(leg=TransportTask.Leg.RETURN)
        | Q(Exists(released_lines.filter(transport_tasks=OuterRef("pk"))), items_scoped=True)
        | Q(Exists(released_lines), items_scoped=False)
    )


def stop_load(task, item_ids=None):
    if not task.address.strip():
        return None, "Informe o endereço da parada."
    lines = list(task_items(task))
    if item_ids is not None:
        selected = set(item_ids)
        lines = [line for line in lines if line.pk in selected]
        if len(lines) != len(selected):
            return None, "Os equipamentos desta parada mudaram. Gere um novo roteiro."
    delivery = task.leg == TransportTask.Leg.DELIVERY
    stages = {"PENDING"} if delivery else {"DELIVERED"}
    quote_stages = {"APPROVED", "ACTIVE"} if delivery else {"ACTIVE"}
    if not lines or task.quote.status not in quote_stages or any(line.stage not in stages for line in lines):
        return None, "Equipamentos fora da etapa operacional para transporte."
    if len(planning_items(task, lines)) != len(lines):
        return None, "A entrega possui equipamentos sem liberação na inspeção pré-locação."
    weights = [line.equipment.estimated_weight_kg for line in lines]
    if any(weight is None or weight <= 0 for weight in weights):
        return None, "Cadastre o peso estimado de todos os equipamentos desta parada."
    return Stop(task, sum(weights, Decimal("0")), frozenset(line.pk for line in lines)), None


class ResourceSchedule:
    def __init__(self, date, start, end):
        self.intervals = defaultdict(list)
        self.unavailable = set()
        tasks = TransportTask.objects.filter(status__in=ACTIVE_TASKS).filter(
            Q(scheduled_at__lt=end) & (
                Q(scheduled_end_at__gt=start) | Q(scheduled_end_at__isnull=True, scheduled_at__gt=start - timedelta(hours=2))
            ) | Q(status=TransportTask.Status.IN_TRANSIT)
        ).values_list("vehicle_id", "driver_id", "scheduled_at", "scheduled_end_at", "status", "route_plan_id")
        for vehicle, driver, begins, finishes, status, route_id in tasks:
            if route_id is None and begins:
                self.reserve(vehicle, driver, begins, finishes or begins + timedelta(hours=2))
            if status == TransportTask.Status.IN_TRANSIT and date == timezone.localdate():
                self.unavailable.update({("vehicle", vehicle), ("driver", driver)})
        routes = RoutePlan.objects.filter(cancelled_at__isnull=True, starts_at__lt=end, ends_at__gt=start)
        for vehicle, driver, begins, finishes in routes.values_list("vehicle_id", "driver_id", "starts_at", "ends_at"):
            self.reserve(vehicle, driver, begins, finishes)

    def reserve(self, vehicle, driver, start, end):
        self.intervals["vehicle", vehicle].append((start, end))
        self.intervals["driver", driver].append((start, end))

    def first_slot(self, vehicle, driver, start, end, duration):
        keys = (("vehicle", vehicle), ("driver", driver))
        if any(key in self.unavailable for key in keys):
            return None
        candidate = start
        for begins, finishes in sorted(period for key in keys for period in self.intervals[key]):
            if finishes <= candidate:
                continue
            if candidate + duration <= begins:
                break
            candidate = finishes
        return candidate if candidate + duration <= end else None


def _distance(first, second):
    if not first or not second:
        return None
    lat1, lon1 = map(math.radians, first)
    lat2, lon2 = map(math.radians, second)
    term = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return round(12742 * math.asin(math.sqrt(min(1, term))), 1)


def plan_duration(stops, depot):
    points = [depot, *(ensure_task_coordinates(stop.task, allow_network=False) for stop in stops), depot]
    distance = sum(_distance(first, second) or 0 for first, second in zip(points, points[1:]))
    # Reserva tempo de carga, atendimento e deslocamento. A navegação calcula a rota viária.
    return timedelta(minutes=45 + 30 * len(stops) + math.ceil(distance * 2))


def schedule_selected_stops(stops, starts):
    """Fit the chosen order around appointments, keeping the time already booked with each customer."""
    appointments = {}
    cursor = starts
    previous = None
    for stop in stops:
        task = stop.task
        point = ensure_task_coordinates(task, allow_network=False)
        if appointments:
            distance = _distance(previous, point)
            cursor += timedelta(minutes=max(10, math.ceil((distance or 0) * 2)))
        scheduled = task.scheduled_at or cursor
        if scheduled < cursor:
            return None, None, f"O horário marcado para {task.quote.number} conflita com a ordem das paradas. Antecipe a saída ou reorganize o roteiro."
        end = task.scheduled_end_at or scheduled + timedelta(minutes=30)
        if end <= scheduled:
            return None, None, f"Confira o horário informado para {task.quote.number}."
        appointments[str(task.pk)] = (scheduled, end)
        cursor = end
        previous = point
    origin = origin_point()
    return_distance = _distance(previous, (origin["latitude"], origin["longitude"]))
    ends = cursor + timedelta(minutes=max(15, math.ceil((return_distance or 0) * 2)))
    return appointments, ends, None


def rank_flexible_stops(stops, fleet, use_ai, depot):
    if len(stops) < 2:
        return stops, RoutePlan.Source.RULES
    deadline = monotonic() + 8
    located = {
        stop.task.pk: ensure_task_coordinates(stop.task, allow_network=settings.GEOCODING_ENABLED and monotonic() < deadline)
        for stop in stops
    }
    ordered = []
    for leg in (TransportTask.Leg.DELIVERY, TransportTask.Leg.RETURN):
        remaining = [stop for stop in stops if stop.task.leg == leg]
        point = depot
        while remaining:
            nearest = min(remaining, key=lambda stop: (
                _distance(point, located[stop.task.pk]) if located[stop.task.pk] else math.inf, stop.task.pk,
            ))
            ordered.append(nearest)
            remaining.remove(nearest)
            point = located[nearest.task.pk] or point
    if not use_ai or len(ordered) > MAX_AI_STOPS:
        return ordered, RoutePlan.Source.RULES
    provider = get_llm_provider()
    if not provider.available:
        return ordered, RoutePlan.Source.RULES

    stops = ordered
    points = [located[stop.task.pk] for stop in stops]
    index = {stop.task.pk: stop for stop in stops}
    payload = {
        "capacity_kg": [vehicle.capacity_kg for vehicle in fleet],
        "stops": [{"id": stop.task.pk, "weight_kg": float(stop.weight), "leg": stop.task.leg} for stop in stops],
        "distance_km": [[_distance(first, second) for second in points] for first in points],
    }
    instruction = (
        'Sugira a sequência das paradas flexíveis para agrupar trajetos próximos e cargas compatíveis. '
        'A matriz segue a ordem de stops; null indica distância desconhecida. '
        'Agrupe entregas e coletas separadamente. Devolva somente {"order":[ids]} com todos os IDs exatamente uma vez.'
    )
    try:
        result = provider.complete_json(instruction, json.dumps(payload), max_tokens=350, temperature=0)
        order = result.get("order") if isinstance(result, dict) else None
        if (isinstance(order, list) and len(order) == len(stops)
                and all(type(pk) is int for pk in order) and set(order) == set(index)):
            return [index[pk] for pk in order], RoutePlan.Source.AI
    except LLMError:
        pass
    return stops, RoutePlan.Source.RULES


def _proposal(stops, fleet, drivers, schedule, start, end, source, depot, *, fixed=False):
    load = sum(stop.weight for stop in stops)
    task = stops[0].task
    duration = (task.scheduled_end_at - task.scheduled_at if task.scheduled_end_at else timedelta(hours=2)) if fixed else plan_duration(stops, depot)
    if duration <= timedelta(0):
        return None
    if fixed and (task.scheduled_at < start or task.scheduled_at + duration > end):
        return None
    first, last = (task.scheduled_at, task.scheduled_at + duration) if fixed else (start, end)
    options = [
        (slot, vehicle.capacity_kg, vehicle.pk, driver.pk, vehicle, driver)
        for vehicle in fleet if vehicle.capacity_kg >= load
        for driver in drivers
        if (slot := schedule.first_slot(vehicle.pk, driver.pk, first, last, duration)) is not None
    ]
    if not options:
        return None
    slot, _, _, _, vehicle, driver = min(options)
    return {
        "vehicle": vehicle.pk, "vehicle_label": str(vehicle), "driver": driver.pk, "driver_name": driver.full_name,
        "starts_at": slot.isoformat(), "ends_at": (slot + duration).isoformat(), "source": str(source),
        "capacity_kg": vehicle.capacity_kg, "load_kg": float(load),
        "stops": [{
            "id": stop.task.pk, "address": stop.task.address, "leg": stop.task.leg, "item_ids": sorted(stop.items),
        } for stop in stops],
    }


def suggest_routes(day, start_time, end_time, driver_ids, use_ai):
    start, end = local_moment(day, start_time), local_moment(day, end_time)
    if day == timezone.localdate():
        start = max(start, (timezone.localtime() + timedelta(minutes=1)).replace(second=0, microsecond=0))
    fleet = list(Vehicle.objects.filter(status=Vehicle.Status.AVAILABLE, capacity_kg__gt=0).order_by("capacity_kg", "pk"))
    drivers = [driver for driver in available_drivers() if driver.pk in driver_ids]
    schedule = ResourceSchedule(day, start, end)
    proposals, rejected, fixed, flexible = [], [], [], []
    candidates = list(planning_candidates(day)[:MAX_CANDIDATES + 1])
    for task in candidates[:MAX_CANDIDATES]:
        ready = planning_items(task)
        if not ready and task.leg == TransportTask.Leg.DELIVERY:
            continue
        stop, problem = stop_load(task, [line.pk for line in ready])
        if problem:
            rejected.append({"id": task.pk, "reason": problem})
        elif not fleet or stop.weight > fleet[-1].capacity_kg:
            rejected.append({"id": task.pk, "reason": "Nenhum veículo disponível comporta esta carga."})
        elif task.scheduled_at:
            fixed.append(stop)
        else:
            flexible.append(stop)

    origin = origin_point()
    depot = (origin["latitude"], origin["longitude"])
    flexible, source = rank_flexible_stops(flexible, fleet, use_ai, depot)
    for stop in fixed:
        proposal = _proposal([stop], fleet, drivers, schedule, start, end, RoutePlan.Source.RULES, depot, fixed=True)
        if proposal:
            proposals.append(proposal)
            schedule.reserve(proposal["vehicle"], proposal["driver"], datetime.fromisoformat(proposal["starts_at"]), datetime.fromisoformat(proposal["ends_at"]))
        else:
            rejected.append({"id": stop.task.pk, "reason": "Veículo ou motorista indisponível no horário agendado."})

    for leg in (TransportTask.Leg.DELIVERY, TransportTask.Leg.RETURN):
        pending = [stop for stop in flexible if stop.task.leg == leg]
        while pending:
            group = []
            proposal = None
            for stop in pending:
                if len(group) >= MAX_STOPS:
                    break
                if any(stop.items & member.items for member in group):
                    continue
                candidate = _proposal([*group, stop], fleet, drivers, schedule, start, end, source, depot)
                if candidate:
                    group.append(stop)
                    proposal = candidate
            if not proposal:
                rejected.extend({"id": stop.task.pk, "reason": "Sem capacidade ou horário disponível na janela informada."} for stop in pending)
                break
            pending = [stop for stop in pending if stop not in group]
            proposals.append(proposal)
            schedule.reserve(proposal["vehicle"], proposal["driver"], datetime.fromisoformat(proposal["starts_at"]), datetime.fromisoformat(proposal["ends_at"]))

    return {
        "routes": proposals,
        "unplanned": rejected,
        "limited": len(candidates) > MAX_CANDIDATES,
        "ai_used": any(proposal["source"] == RoutePlan.Source.AI for proposal in proposals),
    }
