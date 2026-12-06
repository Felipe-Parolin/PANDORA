import json
from decimal import Decimal
from unittest.mock import Mock, patch

from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from ai.models import UnfulfilledDemand
from ai.providers import LLMUnavailable
from assets.models import EquipmentCategory
from customers.models import Customer

from .models import PurchaseRecommendation


class PurchaseAnalysisTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_superuser(
            "compras@example.invalid", "test", full_name="Gerente de teste",
        )
        cls.category = EquipmentCategory.objects.create(name="Compactadores")
        customer = Customer.objects.create(
            name="Nome privado do cliente", person_type="PF", document="12345678909", phone="19999990000",
        )
        UnfulfilledDemand.objects.create(
            category=cls.category,
            customer=customer,
            requested_item="Texto privado da solicitação",
            notes="Observação interna do atendente",
            quantity=2,
            requested_days=3,
            expected_daily_rate=Decimal("17.10"),
            requested_at=timezone.localdate(),
        )

    def setUp(self):
        self.client.force_authenticate(self.manager)

    def analyze(self):
        response = self.client.post("/api/purchase-recommendations/analyze/")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    @patch("commercial.purchases.get_llm_provider")
    def test_analysis_sends_aggregates_and_keeps_business_calculations(self, get_provider):
        provider = get_provider.return_value
        provider.available = True
        provider.complete_json.return_value = {"analyses": [
            {"category_id": self.category.pk, "text": "Verifique se a procura é recorrente."},
            {"category_id": self.category.pk + 1000, "text": "Categoria inexistente."},
        ]}
        self.assertEqual(self.analyze()["created"], 1)
        recommendation = PurchaseRecommendation.objects.get(category=self.category)
        self.assertEqual(recommendation.suggested_quantity, 2)
        self.assertEqual(recommendation.evidence["lost_revenue"], 102.60)
        self.assertEqual(recommendation.evidence["ai_analysis"], "Verifique se a procura é recorrente.")

        payload = provider.complete_json.call_args.args[1]
        self.assertEqual(json.loads(payload)[0]["lost_units"], 2)
        for private_text in ("Nome privado", "Texto privado", "Observação interna"):
            self.assertNotIn(private_text, payload)

    @patch("commercial.purchases.get_llm_provider")
    def test_provider_failure_preserves_evidence_without_stale_ai_observation(self, get_provider):
        provider = Mock(available=True)
        provider.complete_json.side_effect = LLMUnavailable("indisponível")
        get_provider.return_value = provider
        recommendation = PurchaseRecommendation.objects.create(
            category=self.category,
            rationale="Análise anterior.",
            evidence={"ai_analysis": "Observação da análise anterior."},
        )
        self.assertEqual(self.analyze()["created"], 0)
        recommendation.refresh_from_db()
        self.assertEqual(recommendation.evidence["lost_units"], 2)
        self.assertNotIn("ai_analysis", recommendation.evidence)
        self.assertEqual(PurchaseRecommendation.objects.count(), 1)
