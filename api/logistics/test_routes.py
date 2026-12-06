from datetime import time, timedelta
from unittest.mock import Mock, patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccessGroup, User
from assets.models import Equipment, EquipmentCategory
from customers.models import Customer
from maintenance.models import ServiceOrder
from rentals.models import RentalInspection, RentalItem, RentalQuote
from .models import RoutePlan, TransportTask, Vehicle
from .planner import local_moment


class RoutePlanningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.day = timezone.localdate() + timedelta(days=1)
        cls.manager = User.objects.create_superuser("planner@example.invalid", "test", full_name="Logística")
        group = AccessGroup.objects.create(name="Motoristas", permissions=["logistics.view"])
        cls.driver = User.objects.create_user("driver@example.invalid", "test", full_name="Motorista", access_group=group)
        cls.other = User.objects.create_user("other-driver@example.invalid", "test", full_name="Outro", access_group=group)
        cls.vehicle = Vehicle.objects.create(plate="XYZ1D23", brand="Fiat", model="Strada", capacity_kg=250)
        cls.category = EquipmentCategory.objects.create(name="Equipamentos de teste de rota")
        cls.customer = Customer.objects.create(name="Cliente privado", person_type="PF", document="12345678909", phone="19999990000")

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.manager)

    def make_item(self, quote, code, weight, *, released=True):
        equipment = Equipment.objects.create(
            category=self.category, name=f"Equipamento {code}", brand="Marca", model="M1",
            internal_code=code, serial_number=code, daily_rate=100, estimated_weight_kg=weight,
        )
        item = RentalItem.objects.create(quote=quote, equipment=equipment, daily_rate=100)
        if released:
            inspection = RentalInspection.objects.create(
                quote=quote, equipment=equipment, inspection_type="PRE_RENTAL", result="APPROVED",
            )
            ServiceOrder.objects.create(
                equipment=equipment, rental_inspection=inspection, maintenance_type="PRE_RENTAL",
                status="COMPLETED", released=True,
            )
        return item

    def make_stop(self, code, weight, start=None, end=None, *, released=True):
        address = f"Rua Privada, {code}"
        quote = RentalQuote.objects.create(
            customer=self.customer, start_date=self.day, end_date=self.day + timedelta(days=1),
            status=RentalQuote.Status.APPROVED, created_by=self.manager,
            delivery_transport_required=True, delivery_address=address,
        )
        line = self.make_item(quote, code, weight, released=released)
        stop = TransportTask.objects.create(
            quote=quote, leg="DELIVERY", created_by=self.manager, address=address, items_scoped=True,
            batch_date=self.day, scheduled_at=start, scheduled_end_at=end,
            latitude=-22.18, longitude=-47.38, geocoded_address=address,
        )
        stop.rental_items.add(line)
        return stop

    def suggest(self, use_ai=False):
        response = self.client.post("/api/route-plans/suggest/", {
            "date": self.day, "start": "08:00", "end": "18:00", "drivers": [self.driver.pk], "use_ai": use_ai,
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def publish(self, proposal, expected=201):
        response = self.client.post("/api/route-plans/", {"proposal": proposal}, format="json")
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def test_ai_sequence_keeps_load_constraints_and_driver_accepts_own_route(self):
        first = self.make_stop("RT-1", 130)
        second = self.make_stop("RT-2", 100)
        overweight = self.make_stop("RT-3", 700)
        unknown = self.make_stop("RT-4", None)
        provider = Mock(available=True)
        provider.complete_json.return_value = {"order": [second.pk, first.pk]}
        with patch("logistics.planner.get_llm_provider", return_value=provider):
            suggestion = self.suggest(use_ai=True)
        self.assertTrue(suggestion["ai_used"])
        self.assertEqual({stop["id"] for stop in suggestion["unplanned"]}, {overweight.pk, unknown.pk})
        candidate = suggestion["routes"][0]
        self.assertEqual([stop["id"] for stop in candidate["stops"]], [second.pk, first.pk])
        self.assertEqual(candidate["load_kg"], 230)
        payload = provider.complete_json.call_args.args[1]
        self.assertNotIn("Cliente privado", payload)
        self.assertNotIn("Rua Privada", payload)

        route = self.publish(candidate["proposal"])
        self.assertEqual(route["source"], "AI")
        self.publish(candidate["proposal"], expected=409)
        accept = f"/api/route-plans/{route['id']}/accept/"
        self.assertEqual(self.client.post(accept).status_code, 403)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post(accept).status_code, 404)
        self.assertEqual(self.client.get("/api/route-plans/", {"date": self.day}).data["routes"], [])
        self.client.force_authenticate(self.driver)
        blocked = self.client.post(f"/api/transport-tasks/{second.pk}/start/")
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("aceitar", blocked.data["detail"])
        accepted = self.client.post(accept)
        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertTrue(accepted.data["accepted_at"])
        self.assertEqual(self.client.post(accept).data["accepted_at"], accepted.data["accepted_at"])
        self.assertEqual(self.client.post(f"/api/transport-tasks/{first.pk}/start/").status_code, 400)
        self.assertEqual(RoutePlan.objects.get(pk=route["id"]).driver, self.driver)
        for stop in (second, first):
            self.assertEqual(self.client.post(f"/api/transport-tasks/{stop.pk}/start/").status_code, 200)
            self.assertEqual(self.client.post(f"/api/transport-tasks/{stop.pk}/complete/").status_code, 200)

    def test_fixed_appointment_is_preserved_after_cancellation_and_invalid_ai_falls_back(self):
        start = local_moment(self.day, time(9))
        fixed = self.make_stop("RT-5", 130, start, start + timedelta(hours=1))
        one = self.make_stop("RT-6", 160)
        self.make_stop("RT-7", 160)
        provider = Mock(available=True)
        provider.complete_json.return_value = {"order": [one.pk, one.pk]}
        with patch("logistics.planner.get_llm_provider", return_value=provider):
            result = self.suggest(use_ai=True)
        self.assertFalse(result["ai_used"])
        self.assertEqual(len(result["routes"]), 3)
        fixed_route = next(route for route in result["routes"] if route["stops"][0]["id"] == fixed.pk)
        route = self.publish(fixed_route["proposal"])
        forbidden = self.client.patch(f"/api/transport-tasks/{fixed.pk}/", {"notes": "Alterar"}, format="json")
        self.assertEqual(forbidden.status_code, 400)
        self.assertEqual(self.client.post(f"/api/route-plans/{route['id']}/cancel/").status_code, 204)
        fixed.refresh_from_db()
        self.assertEqual(fixed.scheduled_at, start)
        self.assertEqual(fixed.scheduled_end_at, start + timedelta(hours=1))
        self.assertIsNone(fixed.route_plan_id)
        self.assertIsNone(fixed.vehicle_id)

    def test_suggestions_split_released_load_and_skip_deliveries_awaiting_inspection(self):
        waiting = self.make_stop("RT-WAIT", 80, released=False)
        stop = self.make_stop("RT-READY", 100)
        released_item = stop.rental_items.get()
        pending_item = self.make_item(stop.quote, "RT-MIXED", 220, released=False)
        stop.rental_items.add(pending_item)

        suggestion = self.suggest()
        self.assertEqual(suggestion["unplanned"], [])
        self.assertEqual(len(suggestion["routes"]), 1)
        route = suggestion["routes"][0]
        self.assertEqual(route["load_kg"], 100)
        self.assertEqual([(entry["id"], entry["item_ids"]) for entry in route["stops"]], [(stop.pk, [released_item.pk])])

        self.publish(route["proposal"])
        self.assertEqual(list(stop.rental_items.all()), [released_item])
        remainder = stop.quote.transport_tasks.exclude(pk=stop.pk).get()
        self.assertEqual(remainder.rental_items.get(), pending_item)
        self.assertIsNone(remainder.route_plan_id)
        waiting.refresh_from_db()
        self.assertIsNone(waiting.route_plan_id)

    def test_publication_rejects_equipment_that_lost_its_release(self):
        stop = self.make_stop("RT-BLOCKED", 100)
        route = self.suggest()["routes"][0]
        stop.quote.inspections.update(result=RentalInspection.Result.BLOCKED, critical_impediment=True)

        response = self.publish(route["proposal"], expected=409)
        self.assertIn("sem liberação", response["detail"])
        self.assertFalse(RoutePlan.objects.exists())
        self.assertEqual(self.suggest()["routes"], [])

    def test_manual_route_uses_peak_load_and_keeps_booked_pickup_time(self):
        delivery = self.make_stop("RT-MANUAL-D", 180)
        pickup_time = local_moment(self.day, time(11))
        pickup = self.make_stop("RT-MANUAL-R", 160, pickup_time, released=False)
        pickup.leg = TransportTask.Leg.RETURN
        pickup.save(update_fields=("leg",))
        pickup.quote.status = RentalQuote.Status.ACTIVE
        pickup.quote.save(update_fields=("status",))
        pickup.rental_items.update(stage=RentalItem.Stage.DELIVERED)
        waiting = self.make_stop("RT-MANUAL-WAIT", 60, released=False)

        queue = self.client.get("/api/route-plans/queue/", {"date": self.day}).data["stops"]
        self.assertEqual({stop["id"] for stop in queue}, {delivery.pk, pickup.pk})
        self.assertNotIn(waiting.pk, {stop["id"] for stop in queue})

        def selection(*tasks):
            return {"date": self.day, "start": "08:00", "vehicle": self.vehicle.pk, "driver": self.driver.pk,
                    "stops": [{"id": task.pk, "item_ids": [task.rental_items.get().pk]} for task in tasks]}

        overloaded = self.client.post("/api/route-plans/compose/", selection(pickup, delivery), format="json")
        self.assertEqual(overloaded.status_code, 409, overloaded.data)
        self.assertIn("pico de carga", overloaded.data["detail"])

        composed = self.client.post("/api/route-plans/compose/", selection(delivery, pickup), format="json")
        self.assertEqual(composed.status_code, 200, composed.data)
        route = self.publish(composed.data["proposal"])
        self.assertEqual([stop["id"] for stop in route["stops"]], [delivery.pk, pickup.pk])
        self.assertEqual(route["stops"][1]["scheduled_at"], pickup_time)

        self.client.force_authenticate(self.driver)
        self.assertEqual(self.client.post(f"/api/route-plans/{route['id']}/accept/").status_code, 200)
        for stop in (delivery, pickup):
            started = self.client.post(f"/api/transport-tasks/{stop.pk}/start/")
            self.assertEqual(started.status_code, 200, started.data)
            self.assertEqual(self.client.post(f"/api/transport-tasks/{stop.pk}/complete/").status_code, 200)

    def test_manual_route_rejects_booked_stops_that_do_not_fit_in_order(self):
        starts = local_moment(self.day, time(9))
        first = self.make_stop("RT-09", 100, starts, starts + timedelta(hours=1))
        second = self.make_stop("RT-09-15", 100, starts + timedelta(minutes=15))
        response = self.client.post("/api/route-plans/compose/", {
            "date": self.day, "start": "08:00", "vehicle": self.vehicle.pk, "driver": self.driver.pk,
            "stops": [{"id": task.pk, "item_ids": [task.rental_items.get().pk]} for task in (first, second)],
        }, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertIn("horário marcado", response.data["detail"])
