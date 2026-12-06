import re

from rest_framework import serializers
from django.db import models, transaction
from datetime import timedelta

from .models import RoutePlan, TransportTask, Vehicle
from .services import planning_items, split_task_items, task_items


class VehicleSerializer(serializers.ModelSerializer):
    vehicle_type_label = serializers.CharField(source="get_vehicle_type_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    in_transit = serializers.SerializerMethodField()

    class Meta:
        model = Vehicle
        fields = "__all__"
        read_only_fields = ("created_at",)

    def get_in_transit(self, obj):
        return obj.transport_tasks.filter(status=TransportTask.Status.IN_TRANSIT).exists()

    def validate_plate(self, value):
        plate = value.replace("-", "").replace(" ", "").upper()
        if not re.fullmatch(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}", plate):
            raise serializers.ValidationError("Informe uma placa brasileira válida, como ABC1234 ou ABC1D23.")
        return plate

    def validate(self, attrs):
        status = attrs.get("status", getattr(self.instance, "status", Vehicle.Status.AVAILABLE))
        if self.instance and status != Vehicle.Status.AVAILABLE and self.instance.transport_tasks.filter(
            status=TransportTask.Status.IN_TRANSIT
        ).exists():
            raise serializers.ValidationError({"status": "Finalize a viagem em andamento antes de indisponibilizar o veículo."})
        return attrs


class TransportTaskSerializer(serializers.ModelSerializer):
    address_cep = serializers.RegexField(r"^\d{8}$", required=False, allow_blank=True, max_length=8)
    items = serializers.SerializerMethodField()
    planning_item_ids = serializers.SerializerMethodField()
    rental_item_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), write_only=True, required=False, allow_empty=False)

    def get_items(self, obj):
        return [{"id": line.pk, "equipment": line.equipment_id, "equipment_name": line.equipment.name, "internal_code": line.equipment.internal_code, "start_date": line.start_date, "end_date": line.end_date, "stage": line.stage} for line in task_items(obj)]

    def get_planning_item_ids(self, obj):
        return [line.pk for line in planning_items(obj)] if obj.status == TransportTask.Status.PLANNED else []

    def validate_rental_item_ids(self, ids):
        allowed = {line.pk for line in task_items(self.instance)} if self.instance else set()
        if len(ids) != len(set(ids)) or not set(ids).issubset(allowed):
            raise serializers.ValidationError("Selecione apenas equipamentos desta viagem, sem repetições.")
        return ids

    @transaction.atomic
    def update(self, instance, validated_data):
        from rentals.models import RentalQuote
        RentalQuote.objects.select_for_update().get(pk=instance.quote_id)
        instance = TransportTask.objects.select_for_update().get(pk=instance.pk)
        self.instance = instance
        from accounts.models import User
        vehicle = validated_data.get("vehicle", instance.vehicle)
        driver = validated_data.get("driver", instance.driver)
        if vehicle:
            Vehicle.objects.select_for_update().get(pk=vehicle.pk)
        if driver:
            User.objects.select_for_update().get(pk=driver.pk)
        validated_data = self.validate(validated_data)
        if "rental_item_ids" in validated_data:
            self.validate_rental_item_ids(validated_data["rental_item_ids"])
        ids = validated_data.pop("rental_item_ids", None)
        task = super().update(instance, validated_data)
        if ids is not None:
            split_task_items(task, set(ids), self.context["request"].user)
        return task

    quote_number = serializers.CharField(source="quote.number", read_only=True)
    quote_status = serializers.CharField(source="quote.status", read_only=True)
    customer_id = serializers.IntegerField(source="quote.customer_id", read_only=True)
    route_accepted_at = serializers.DateTimeField(source="route_plan.accepted_at", read_only=True, default=None)
    customer_name = serializers.CharField(source="quote.customer.name", read_only=True)
    vehicle_plate = serializers.CharField(source="vehicle.plate", read_only=True)
    driver_name = serializers.CharField(source="driver.full_name", read_only=True)
    leg_label = serializers.CharField(source="get_leg_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = TransportTask
        fields = "__all__"
        read_only_fields = (
            "quote", "leg", "status", "departed_at", "completed_at", "created_by", "created_at",
            "latitude", "longitude", "geocoded_address", "route_plan", "rental_items", "items_scoped", "batch_date", "batch_key",
        )

    def validate(self, attrs):
        if self.instance and self.instance.route_plan_id:
            raise serializers.ValidationError("Cancele o roteiro publicado antes de editar esta parada.")
        if self.instance and self.instance.status != TransportTask.Status.PLANNED:
            raise serializers.ValidationError("Apenas viagens planejadas podem ser alteradas.")
        if self.instance and self.instance.leg == TransportTask.Leg.DELIVERY:
            fields = ("vehicle", "driver", "scheduled_at", "scheduled_end_at", "trip_reference")
            if "rental_item_ids" in attrs or any(attrs.get(field) for field in fields):
                available_ids = {line.pk for line in planning_items(self.instance)}
                selected_ids = attrs.get("rental_item_ids", [line.pk for line in task_items(self.instance)])
                if not selected_ids or not available_ids.issuperset(selected_ids):
                    raise serializers.ValidationError({
                        "rental_item_ids": "Selecione somente equipamentos liberados na inspeção pré-locação.",
                    })
        vehicle = attrs.get("vehicle", getattr(self.instance, "vehicle", None))
        driver = attrs.get("driver", getattr(self.instance, "driver", None))
        if vehicle and vehicle.status != Vehicle.Status.AVAILABLE:
            raise serializers.ValidationError({"vehicle": "O veículo não está disponível."})
        scheduled_at = attrs.get("scheduled_at", getattr(self.instance, "scheduled_at", None))
        scheduled_end_at = attrs.get("scheduled_end_at", getattr(self.instance, "scheduled_end_at", None))
        if scheduled_end_at and scheduled_at and scheduled_end_at <= scheduled_at:
            raise serializers.ValidationError({"scheduled_end_at": "O término deve ser posterior ao início da viagem."})
        if scheduled_at and not vehicle:
            raise serializers.ValidationError({"vehicle": "Selecione um veículo para uma viagem agendada."})
        if scheduled_at and not driver:
            raise serializers.ValidationError({"driver": "Selecione um motorista para uma viagem agendada."})
        if scheduled_at and vehicle and driver:
            if RoutePlan.objects.filter(
                models.Q(vehicle=vehicle) | models.Q(driver=driver), cancelled_at__isnull=True,
                starts_at__lt=scheduled_end_at or scheduled_at + timedelta(hours=2), ends_at__gt=scheduled_at,
            ).exists():
                raise serializers.ValidationError({"schedule": "O veículo ou motorista já está reservado por um roteiro neste intervalo."})
        if vehicle and scheduled_at:
            conflicts = vehicle.transport_tasks.filter(status__in=(TransportTask.Status.PLANNED, TransportTask.Status.IN_TRANSIT)).exclude(pk=getattr(self.instance, "pk", None)).filter(scheduled_at__isnull=False).filter(
                scheduled_at__lt=scheduled_end_at or scheduled_at + timedelta(hours=2)
            ).filter(models.Q(scheduled_end_at__gt=scheduled_at) | models.Q(scheduled_end_at__isnull=True, scheduled_at__gt=scheduled_at - timedelta(hours=2)))
            if attrs.get("trip_reference", getattr(self.instance, "trip_reference", "")):
                conflicts = conflicts.exclude(trip_reference=attrs.get("trip_reference", getattr(self.instance, "trip_reference", "")), driver=driver, scheduled_at=scheduled_at, leg=getattr(self.instance, "leg", None))
            if conflicts.exists():
                raise serializers.ValidationError({"vehicle": "Este veículo já possui viagem planejada ou em andamento nesse intervalo."})
        if driver and scheduled_at:
            conflicts = driver.driving_tasks.filter(status__in=(TransportTask.Status.PLANNED, TransportTask.Status.IN_TRANSIT)).exclude(pk=getattr(self.instance, "pk", None)).filter(scheduled_at__isnull=False).filter(
                scheduled_at__lt=scheduled_end_at or scheduled_at + timedelta(hours=2)
            ).filter(models.Q(scheduled_end_at__gt=scheduled_at) | models.Q(scheduled_end_at__isnull=True, scheduled_at__gt=scheduled_at - timedelta(hours=2)))
            if attrs.get("trip_reference", getattr(self.instance, "trip_reference", "")):
                conflicts = conflicts.exclude(trip_reference=attrs.get("trip_reference", getattr(self.instance, "trip_reference", "")), vehicle=vehicle, scheduled_at=scheduled_at, leg=getattr(self.instance, "leg", None))
            if conflicts.exists():
                raise serializers.ValidationError({"driver": "Este motorista já possui viagem planejada ou em andamento nesse intervalo."})
        if driver and not driver.is_active:
            raise serializers.ValidationError({"driver": "Selecione um funcionário ativo."})
        if not attrs.get("address", getattr(self.instance, "address", "")).strip():
            raise serializers.ValidationError({"address": "Informe o endereço da entrega ou coleta."})
        manifest = attrs.get("load_manifest", getattr(self.instance, "load_manifest", [])) or []
        if not isinstance(manifest, list) or any(not isinstance(code, str) for code in manifest):
            raise serializers.ValidationError({"load_manifest": "Informe uma lista de códigos de equipamentos."})
        manifest = [code.strip().upper() for code in manifest if code.strip()]
        if self.instance and "rental_item_ids" in attrs and "load_manifest" not in attrs:
            removed = {line.equipment.internal_code.upper() for line in task_items(self.instance) if line.pk not in attrs["rental_item_ids"]}
            manifest = [code for code in manifest if code not in removed]
        if len(manifest) != len(set(manifest)):
            raise serializers.ValidationError({"load_manifest": "Não repita códigos na ordem de carregamento."})
        if manifest and self.instance:
            trip_reference = attrs.get("trip_reference", self.instance.trip_reference)
            if trip_reference:
                group = TransportTask.objects.filter(
                    trip_reference=trip_reference,
                    vehicle=vehicle,
                    driver=driver,
                    scheduled_at=scheduled_at,
                    leg=self.instance.leg,
                ).exclude(pk=self.instance.pk)
            current_lines = list(task_items(self.instance))
            if "rental_item_ids" in attrs:
                current_lines = [line for line in current_lines if line.pk in attrs["rental_item_ids"]]
            allowed = {line.equipment.internal_code.upper() for line in current_lines}
            if trip_reference:
                allowed.update(line.equipment.internal_code.upper() for stop in group.prefetch_related("rental_items__equipment", "quote__items__equipment") for line in task_items(stop))
            unknown = sorted(set(manifest) - allowed)
            if unknown:
                raise serializers.ValidationError({"load_manifest": f"Código(s) não pertencem às locações desta viagem: {', '.join(unknown)}."})
        attrs["load_manifest"] = manifest
        return attrs


class RouteGeometrySerializer(serializers.Serializer):
    points = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=2,
        max_length=60,
    )

    def validate_points(self, points):
        from .routing import valid_coordinates

        if any(not valid_coordinates(latitude, longitude) for latitude, longitude in points):
            raise serializers.ValidationError("Informe latitude e longitude válidas para cada parada.")
        return points
