from django.core.management.base import BaseCommand, CommandError

from ai.providers import LLMError, get_llm_provider


class Command(BaseCommand):
    help = "Valida a configuração da Groq com uma chamada que não usa dados do Pandora."

    def handle(self, *args, **options):
        provider = get_llm_provider()
        if not provider.available:
            raise CommandError("Preencha GROQ_API_KEY e defina AI_ENABLED=true na configuração da API.")

        try:
            result = provider.complete_json(
                'Responda somente com o JSON {"ok":true}.',
                "Teste de conexão do Pandora.",
                max_tokens=80,
                temperature=0,
            )
        except LLMError as error:
            raise CommandError("A Groq não completou o teste. Confira a chave, o acesso ao modelo e a rede.") from error

        if result.get("ok") is not True:
            raise CommandError("A Groq respondeu com um formato inesperado.")
        self.stdout.write(self.style.SUCCESS("Groq respondeu ao teste de conexão."))
