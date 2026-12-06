from datetime import datetime
from time import monotonic

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.viewsets import GenericViewSet

from accounts.models import User
from accounts.permissions import ACLPermission
from core.models import AuditLog
from rentals.models import RentalQuote
from .geo import ensure_task_coordinates, origin_point
from .models import RoutePlan, TransportTask, Vehicle
from .planner import (
    MAX_STOPS, ResourceSchedule, available_drivers, local_moment, planning_candidates, schedulable,
    schedule_selected_stops, stop_load, suggest_routes,
)
from .services import cargo_profile, planning_items, split_task_items

PROPOSAL_SALT = "pandora.logistics.route-proposal"


class RouteConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "O roteiro mudou desde a sugestão. Gere novas rotas para atualizar a disponibilidade."


class SuggestRoutesSerializer(serializers.Serializer):
    date = serializers.DateField()
    start = serializers.TimeField()
    end = serializers.TimeField()
    drivers = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=30)
    use_ai = serializers.BooleanField(default=True)

    def validate(self, attrs):
        if attrs["date"] < timezone.localdate():
            raise serializers.ValidationError({"date": "Selecione hoje ou uma data futura."})
        if attrs["start"] >= attrs["end"]:
            raise serializers.ValidationError({"end": "O fim da janela deve ser posterior ao início."})
        return attrs


class SelectedStopSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    item_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1)

    def validate_item_ids(self, values):
        if len(values) != len(set(values)):
            raise serializers.ValidationError("Selecione cada equipamento uma única vez por parada.")
        return values


class ComposeRouteSerializer(serializers.Serializer):
    date = serializers.DateField()
    start = serializers.TimeField()
    vehicle = serializers.IntegerField(min_value=1)
    driver = serializers.IntegerField(min_value=1)
    stops = SelectedStopSerializer(many=True, min_length=1, max_length=MAX_STOPS)

    def validate(self, attrs):
        starts = local_moment(attrs["date"], attrs["start"])
        if starts < timezone.now():
            raise serializers.ValidationError({"start": "Escolha uma data e um horário de saída futuros."})
        stop_ids = [stop["id"] for stop in attrs["stops"]]
        if len(stop_ids) != len(set(stop_ids)):
            raise serializers.ValidationError({"stops": "Selecione cada parada uma única vez."})
        attrs["starts_at"] = starts
        return attrs


class RoutePlanViewSet(GenericViewSet):
    queryset = RoutePlan.objects.select_related("vehicle", "driver")
    permission_classes = [ACLPermission]
    acl_view = "logistics.view"
    acl_manage = "logistics.manage"
    throttle_scope = "route_planning"

    def get_queryset(self):
        queryset = super().get_queryset().filter(cancelled_at__isnull=True)
        if not self.request.user.has_acl("logistics.manage"):
            queryset = queryset.filter(driver=self.request.user)
        return queryset

    def list(self, request):
        date_input = serializers.DateField()
        day = date_input.run_validation(request.query_params["date"]) if "date" in request.query_params else timezone.localdate()
        routes = self.get_queryset().filter(starts_at__date=day).prefetch_related("stops__quote__customer")
        return Response({"routes": [_route_detail(route) for route in routes]})

    def retrieve(self, request, pk=None):
        route = self.get_object()
        return Response(_route_detail(route, locate=settings.GEOCODING_ENABLED))

    @action(detail=False, methods=["get"], acl_view="logistics.manage")
    def drivers(self, request):
        return Response({"drivers": [{"id": user.pk, "name": user.full_name or user.email} for user in available_drivers()]})

    @action(detail=False, methods=["get"], acl_view="logistics.manage")
    def queue(self, request):
        day = serializers.DateField().run_validation(request.query_params.get("date"))
        return Response({"max_stops": MAX_STOPS, "stops": _queue_stops(day)})

    @action(detail=False, methods=["post"], throttle_classes=[ScopedRateThrottle])
    def compose(self, request):
        form = ComposeRouteSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        vehicle = Vehicle.objects.filter(pk=values["vehicle"], status=Vehicle.Status.AVAILABLE).first()
        if vehicle is None or not vehicle.capacity_kg:
            raise RouteConflict("Escolha um veículo disponível com capacidade cadastrada.")
        driver = next((driver for driver in available_drivers() if driver.pk == values["driver"]), None)
        if driver is None:
            raise RouteConflict("Escolha um motorista ativo com acesso à Logística.")

        day = values["date"]
        chosen = values["stops"]
        stop_ids = [stop["id"] for stop in chosen]
        tasks = {task.pk: task for task in schedulable(day).filter(pk__in=stop_ids)}
        if set(tasks) != set(stop_ids):
            raise RouteConflict("Uma parada já foi planejada ou mudou de data. Atualize a lista.")
        item_ids = {str(stop["id"]): stop["item_ids"] for stop in chosen}
        stops = _validate_load([tasks[pk] for pk in stop_ids], vehicle, item_ids)
        starts = values["starts_at"]
        appointments, ends, problem = schedule_selected_stops(stops, starts)
        if problem:
            raise RouteConflict(problem)
        if timezone.localdate(ends) != day:
            raise RouteConflict("O roteiro ultrapassa o fim do dia. Antecipe a saída ou reduza o número de paradas.")
        schedule = ResourceSchedule(day, starts, ends)
        if schedule.first_slot(vehicle.pk, driver.pk, starts, ends, ends - starts) is None:
            raise RouteConflict("O veículo ou motorista já está ocupado nesse intervalo.")
        return Response({"proposal": _sign_proposal(
            request.user, driver.pk, vehicle.pk, starts, ends, RoutePlan.Source.RULES, stop_ids, item_ids,
            appointments={key: [start.isoformat(), end.isoformat()] for key, (start, end) in appointments.items()},
        )})

    @action(detail=False, methods=["post"], throttle_classes=[ScopedRateThrottle])
    def suggest(self, request):
        form = SuggestRoutesSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        if not set(values["drivers"]).issubset({user.pk for user in available_drivers()}):
            raise serializers.ValidationError({"drivers": "Selecione motoristas ativos com acesso à Logística."})
        result = suggest_routes(values["date"], values["start"], values["end"], set(values["drivers"]), values["use_ai"])
        for route in result["routes"]:
            route["proposal"] = _sign_proposal(
                request.user, route["driver"], route["vehicle"], datetime.fromisoformat(route["starts_at"]),
                datetime.fromisoformat(route["ends_at"]), route["source"], [stop["id"] for stop in route["stops"]],
                {str(stop["id"]): stop["item_ids"] for stop in route["stops"]},
            )
        return Response(result)

    @transaction.atomic
    def create(self, request):
        token = request.data.get("proposal")
        if not isinstance(token, str):
            raise serializers.ValidationError({"proposal": "Selecione um roteiro sugerido."})
        try:
            proposal = signing.loads(token, salt=PROPOSAL_SALT, max_age=1800)
        except signing.BadSignature as error:
            raise RouteConflict("A sugestão expirou ou é inválida. Gere outro roteiro.") from error
        if proposal["manager"] != request.user.pk:
            raise PermissionDenied("Use uma sugestão gerada na sua sessão.")
        starts, ends = map(datetime.fromisoformat, (proposal["starts_at"], proposal["ends_at"]))
        day = timezone.localdate(starts)
        stop_ids = proposal["stops"]
        item_ids = proposal.get("items")
        if item_ids is None:
            raise RouteConflict("Gere uma nova sugestão para confirmar os equipamentos liberados.")
        quote_ids = TransportTask.objects.filter(pk__in=stop_ids).values_list("quote_id", flat=True)
        list(RentalQuote.objects.filter(pk__in=quote_ids).select_for_update().order_by("pk"))
        by_id = {task.pk: task for task in schedulable(day).filter(pk__in=stop_ids).select_for_update(of=("self",))}
        if set(by_id) != set(stop_ids):
            raise RouteConflict()
        tasks = [by_id[pk] for pk in stop_ids]
        vehicle = Vehicle.objects.select_for_update().filter(pk=proposal["vehicle"], status=Vehicle.Status.AVAILABLE).first()
        driver = User.objects.select_for_update().filter(pk=proposal["driver"], is_active=True).first()
        if vehicle is None or driver is None or not driver.has_acl("logistics.view"):
            raise RouteConflict("O veículo ou motorista deixou de estar disponível.")
        appointments = {
            key: tuple(map(datetime.fromisoformat, slot)) for key, slot in proposal.get("appointments", {}).items()
        }
        for task in tasks:
            planned_start, planned_end = appointments.get(str(task.pk), (starts, ends))
            if task.scheduled_at and task.scheduled_at != planned_start or task.scheduled_end_at and task.scheduled_end_at != planned_end:
                raise RouteConflict()
        _validate_load(tasks, vehicle, item_ids)
        schedule = ResourceSchedule(day, starts, ends)
        if not schedule.first_slot(vehicle.pk, driver.pk, starts, ends, ends - starts):
            raise RouteConflict("O veículo ou motorista já está ocupado nesse intervalo.")
        route = RoutePlan.objects.create(
            vehicle=vehicle, driver=driver, created_by=request.user, starts_at=starts, ends_at=ends,
            source=proposal["source"], original_schedule={
                str(task.pk): [
                    task.scheduled_at.isoformat() if task.scheduled_at else None,
                    task.scheduled_end_at.isoformat() if task.scheduled_end_at else None,
                ] for task in tasks
            },
        )
        for sequence, task in enumerate(tasks, 1):
            split_task_items(task, set(item_ids[str(task.pk)]), request.user, exclude_merge_ids=stop_ids)
            task.route_plan = route
            task.vehicle = vehicle
            task.driver = driver
            task.scheduled_at, task.scheduled_end_at = appointments.get(str(task.pk), (starts, ends))
            task.trip_reference = f"R-{route.pk:04d}"
            task.load_sequence = sequence
        TransportTask.objects.bulk_update(tasks, (
            "route_plan", "vehicle", "driver", "scheduled_at", "scheduled_end_at", "trip_reference", "load_sequence",
        ))
        _audit(request.user, route, "ROUTE_PUBLISHED", {"stops": stop_ids, "driver": driver.pk, "vehicle": vehicle.pk})
        return Response(_route_detail(route), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], acl_manage="logistics.view")
    @transaction.atomic
    def accept(self, request, pk=None):
        route = RoutePlan.objects.select_for_update().get(pk=self.get_object().pk)
        if route.driver_id != request.user.pk:
            raise PermissionDenied("Somente o motorista designado pode aceitar este roteiro.")
        if route.cancelled_at:
            raise RouteConflict("Este roteiro foi cancelado.")
        if not route.accepted_at:
            tasks = list(route.stops.all())
            if not tasks or any(task.status != TransportTask.Status.PLANNED for task in tasks) or route.vehicle.status != Vehicle.Status.AVAILABLE:
                raise RouteConflict("A operação mudou. A logística precisa replanejar o roteiro.")
            _validate_load(tasks, route.vehicle)
            route.accepted_at = timezone.now()
            route.save(update_fields=("accepted_at",))
            _audit(request.user, route, "ROUTE_ACCEPTED")
        return Response(_route_detail(route))

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def cancel(self, request, pk=None):
        route = RoutePlan.objects.select_for_update().get(pk=self.get_object().pk)
        tasks = list(route.stops.select_for_update().order_by("pk"))
        if route.cancelled_at or any(task.status not in {TransportTask.Status.PLANNED, TransportTask.Status.CANCELLED} for task in tasks):
            raise RouteConflict("O roteiro já foi cancelado ou possui paradas iniciadas.")
        for task in tasks:
            original_start, original_end = route.original_schedule[str(task.pk)]
            task.scheduled_at = original_start
            task.scheduled_end_at = original_end
            task.route_plan = task.driver = task.vehicle = None
            task.trip_reference = ""
            task.load_sequence = 1
        TransportTask.objects.bulk_update(tasks, (
            "route_plan", "driver", "vehicle", "scheduled_at", "scheduled_end_at", "trip_reference", "load_sequence",
        ))
        route.cancelled_at = timezone.now()
        route.save(update_fields=("cancelled_at",))
        _audit(request.user, route, "ROUTE_CANCELLED")
        return Response(status=status.HTTP_204_NO_CONTENT)


def _queue_stops(day):
    result = []
    for task in planning_candidates(day).select_related("quote__customer"):
        delivery = task.leg == TransportTask.Leg.DELIVERY
        stage = "PENDING" if delivery else "DELIVERED"
        quote_statuses = ("APPROVED", "ACTIVE") if delivery else ("ACTIVE",)
        if task.quote.status not in quote_statuses:
            continue
        items = [
            {"id": line.pk, "code": line.equipment.internal_code, "name": line.equipment.name,
             "weight_kg": float(line.equipment.estimated_weight_kg) if line.equipment.estimated_weight_kg is not None else None}
            for line in planning_items(task) if line.stage == stage
        ]
        if items:
            result.append({
                "id": task.pk, "leg": task.leg, "address": task.address, "complement": task.complement,
                "scheduled_at": task.scheduled_at, "quote_number": task.quote.number, "customer_name": task.quote.customer.name,
                "items": items,
            })
    return result


def _sign_proposal(manager, driver_id, vehicle_id, starts, ends, source, stop_ids, item_ids, *, appointments=None):
    return signing.dumps({
        "manager": manager.pk, "driver": driver_id, "vehicle": vehicle_id, "starts_at": starts.isoformat(),
        "ends_at": ends.isoformat(), "source": source, "stops": stop_ids, "items": item_ids,
        "appointments": appointments or {},
    }, salt=PROPOSAL_SALT)


def _validate_load(tasks, vehicle, item_ids=None):
    stops, used = [], set()
    for task in tasks:
        stop, problem = stop_load(task, item_ids[str(task.pk)] if item_ids is not None else None)
        if problem:
            raise RouteConflict(problem)
        if used & stop.items:
            raise RouteConflict("Um equipamento foi incluído em mais de uma parada.")
        used.update(stop.items)
        stops.append(stop)
    _, peak, _ = cargo_profile([(stop.task.leg, stop.weight) for stop in stops])
    if not vehicle.capacity_kg or peak > vehicle.capacity_kg:
        raise RouteConflict(f"O pico de carga de {peak} kg ultrapassa a capacidade cadastrada do veículo.")
    return stops


def _audit(user, route, action_name, data=None):
    AuditLog.objects.create(user=user, action=action_name, entity="RoutePlan", record_id=str(route.pk), data=data or {})


def _route_detail(route, *, locate=False):
    tasks = sorted(route.stops.all(), key=lambda task: (task.load_sequence, task.pk))
    deadline = monotonic() + 12
    stops = []
    for task in tasks:
        point = ensure_task_coordinates(task, allow_network=locate and monotonic() < deadline)
        stops.append({
            "id": task.pk, "n": task.load_sequence, "leg": task.leg, "status": task.status,
            "scheduled_at": task.scheduled_at,
            "title": f"{task.get_leg_display()} · {task.quote.customer.name}",
            "address": task.address, "complement": task.complement,
            "latitude": point[0] if point else None, "longitude": point[1] if point else None,
        })
    return {
        "id": route.pk, "reference": f"R-{route.pk:04d}", "driver": route.driver_id,
        "driver_name": route.driver.full_name, "vehicle_label": str(route.vehicle), "capacity_kg": route.vehicle.capacity_kg,
        "starts_at": route.starts_at, "ends_at": route.ends_at, "accepted_at": route.accepted_at,
        "source": route.source, "origin": origin_point(), "stops": stops,
    }
