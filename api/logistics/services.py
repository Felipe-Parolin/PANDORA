from collections import defaultdict

from django.db.models import Prefetch

from maintenance.models import ServiceOrder
from rentals.addresses import item_destination
from rentals.models import RentalInspection

from .models import TransportTask


def released_pre_rental_inspections():
    return RentalInspection.objects.filter(
        inspection_type=RentalInspection.Type.PRE_RENTAL,
        result__in=(RentalInspection.Result.APPROVED, RentalInspection.Result.APPROVED_WITH_NOTES),
        critical_impediment=False,
        service_order__status=ServiceOrder.Status.COMPLETED,
        service_order__released=True,
    ).order_by()


def prefetch_delivery_releases():
    return Prefetch(
        "quote__inspections", queryset=released_pre_rental_inspections(), to_attr="released_pre_rental_inspections",
    )


def task_items(task):
    owner, name = (task, "rental_items") if task.items_scoped else (task.quote, "items")
    cached = getattr(owner, "_prefetched_objects_cache", {}).get(name)
    return cached if cached is not None else getattr(owner, name).select_related("equipment")


def planning_items(task, lines=None):
    lines = list(task_items(task)) if lines is None else lines
    if task.leg != TransportTask.Leg.DELIVERY:
        return lines
    inspections = getattr(task.quote, "released_pre_rental_inspections", None)
    if inspections is None:
        inspections = released_pre_rental_inspections().filter(quote_id=task.quote_id)
    released = {inspection.equipment_id for inspection in inspections}
    return [line for line in lines if line.equipment_id in released]


def cargo_profile(stops):
    """Return the weight at departure, the maximum on board, and the weight on return."""
    initial = sum(weight for leg, weight in stops if leg == TransportTask.Leg.DELIVERY)
    current = peak = initial
    for leg, weight in stops:
        current += -weight if leg == TransportTask.Leg.DELIVERY else weight
        peak = max(peak, current)
    return initial, peak, current


def split_task_items(task, selected_ids, user, *, exclude_merge_ids=()):
    lines = list(task_items(task))
    selected = [line for line in lines if line.pk in selected_ids]
    remaining = [line for line in lines if line.pk not in selected_ids]
    if remaining or not task.items_scoped:
        task.items_scoped = True
        task.save(update_fields=("items_scoped",))
        task.rental_items.set(selected)
    if remaining:
        ensure_transport_task(
            task.quote, task.leg, user, items=remaining, exclude_merge_ids={task.pk, *exclude_merge_ids},
        )


def ensure_transport_task(quote, leg, created_by, items=None, exclude_merge_ids=None):
    required = quote.delivery_transport_required if leg == "DELIVERY" else quote.return_transport_required
    if not required:
        return None
    lines = list(items) if items is not None else list(quote.items.filter(stage="PENDING" if leg == "DELIVERY" else "DELIVERED"))
    if not lines:
        return None
    tasks = list(quote.transport_tasks.filter(leg=leg).exclude(status="CANCELLED"))
    assigned = {line.pk for task in tasks for line in task_items(task)}
    groups = defaultdict(list)
    destinations = {}
    for line in lines:
        if line.pk not in assigned:
            destination = item_destination(quote, line, leg)
            key = (destination['date'], ' '.join(destination['address'].casefold().split()), destination['complement'].strip(), destination['cep'], destination['scheduled_at'])
            groups[key].append(line)
            destinations[key] = destination
    result = tasks[0] if tasks else None
    for key, selected in groups.items():
        day, address_key, complement, cep, schedule = key
        destination = destinations[key]
        task = next((
            task for task in tasks
            if task.batch_date == day and task.status == TransportTask.Status.PLANNED and task.items_scoped
            and task.pk not in (exclude_merge_ids or ())
            and not (task.route_plan_id or task.vehicle_id or task.driver_id or task.trip_reference)
            and ' '.join(task.address.casefold().split()) == address_key and task.complement.strip() == complement
            and task.address_cep == cep and task.scheduled_at == schedule
        ), None)
        if task is None:
            number = quote.transport_tasks.filter(leg=leg, batch_date=day).count()+1
            task = TransportTask.objects.create(quote=quote, leg=leg, batch_date=day, batch_key=f"{day}:{number}", items_scoped=True, address=destination['address'], address_cep=cep, complement=complement, created_by=created_by, scheduled_at=schedule)
            tasks.append(task)
        task.rental_items.add(*selected)
        result = result or task
    return result


def transport_completed(quote, leg, items=None):
    tasks = quote.transport_tasks.filter(leg=leg, status="COMPLETED")
    if items is None:
        # Compatibilidade com os chamadores que verificam o trecho completo.
        lines = list(quote.items.all())
    else:
        lines = list(items)
    completed_ids = {line.pk for task in tasks for line in task_items(task)}
    return bool(lines) and all(line.pk in completed_ids for line in lines)
