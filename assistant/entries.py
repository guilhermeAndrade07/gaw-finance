"""Lançamentos feitos pelo assistente de IA (MCP).

Regras:
- o banco é sempre informado pela IA (nunca se assume o banco principal);
- banco e categoria são procurados dentro do usuário do token;
- antes de lançar, procura um lançamento igual (mesmo banco, valor, descrição e,
  na saída, categoria) feito há pouco tempo. Se houver, **não lança** e devolve um
  pedido de confirmação; a IA pergunta ao usuário e chama de novo com
  ``confirmar_duplicado=True`` se ele quiser lançar mesmo assim;
- o lançamento passa por ``register_inflow`` / ``register_outflow`` (as mesmas
  regras das telas) e o evento de auditoria identifica a IA.
"""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from inflows.models import Inflow
from inflows.services import register_inflow
from outflows.models import Outflow
from outflows.services import register_outflow

from .queries import NO_CATEGORY, QueryError, _get_bank, _get_category, _local_iso, money

DUPLICATE_WINDOW = timedelta(minutes=10)
TITLE_MAX_LENGTH = Inflow._meta.get_field('title').max_length


@dataclass(frozen=True)
class Origin:
    """Quem está lançando: a IA e a conexão (autorização) usada."""

    client_name: str
    client_id: str
    connection_id: int | None = None

    def audit_metadata(self):
        return {
            'source': 'assistant',
            'assistant_client': self.client_name,
            'assistant_client_id': self.client_id,
            'assistant_connection_id': self.connection_id,
        }


def _normalize_value(valor) -> Decimal:
    if isinstance(valor, bool):
        raise QueryError('Valor inválido.')
    try:
        value = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        raise QueryError('Valor inválido: informe um número, por exemplo 150.90.')
    if not value.is_finite() or value <= 0:
        raise QueryError('O valor precisa ser maior que zero.')
    if value != value.quantize(Decimal('0.01')):
        raise QueryError('O valor pode ter no máximo 2 casas decimais.')
    return value.quantize(Decimal('0.01'))


def _normalize_title(descricao) -> str | None:
    title = (descricao or '').strip()
    if len(title) > TITLE_MAX_LENGTH:
        raise QueryError(f'A descrição pode ter no máximo {TITLE_MAX_LENGTH} caracteres.')
    return title or None


def _find_duplicate(qs, title):
    since = timezone.now() - DUPLICATE_WINDOW
    qs = qs.filter(created_at__gte=since)
    qs = qs.filter(title__iexact=title) if title else qs.filter(Q(title__isnull=True) | Q(title=''))
    return qs.order_by('-created_at').first()


def _minutes_ago(dt) -> str:
    minutes = int((timezone.now() - dt).total_seconds() // 60)
    if minutes < 1:
        return 'há menos de 1 minuto'
    return 'há 1 minuto' if minutes == 1 else f'há {minutes} minutos'


def _validation_message(exc: ValidationError) -> str:
    return ' '.join(exc.messages)


def _describe(entry, bank, kind):
    data = {
        'id': entry.pk,
        'tipo': kind,
        'data': _local_iso(entry.created_at),
        'descricao': entry.title or '',
        'valor': money(entry.value),
        'banco_id': bank.pk,
        'banco': bank.name,
    }
    if isinstance(entry, Outflow):
        data['categoria'] = entry.category.name if entry.category else NO_CATEGORY
    return data


def _confirmation(existing, bank, kind):
    article = 'uma entrada' if kind == 'entrada' else 'uma saída'
    when = _minutes_ago(existing.created_at)
    return {
        'lancado': False,
        'confirmacao_necessaria': True,
        'mensagem': (
            f'Já foi lançada {article} igual a esta {when}. Pergunte ao usuário se quer '
            'lançar novamente; se ele confirmar, chame esta ferramenta de novo com '
            'confirmar_duplicado=true.'
        ),
        'lancamento_existente': _describe(existing, bank, kind),
    }


def create_inflow(user, origin: Origin, *, banco_id, valor, descricao=None, confirmar_duplicado=False) -> dict:
    value = _normalize_value(valor)
    title = _normalize_title(descricao)
    bank = _get_bank(user, banco_id)

    if not confirmar_duplicado:
        existing = _find_duplicate(Inflow.objects.filter(user=user, bank=bank, value=value), title)
        if existing is not None:
            return _confirmation(existing, bank, 'entrada')

    try:
        inflow = register_inflow(
            user=user, bank=bank, value=value, title=title,
            audit_description=f'Entrada registrada pelo assistente de IA ({origin.client_name}).',
            audit_metadata=origin.audit_metadata(),
        )
    except ValidationError as exc:
        raise QueryError(_validation_message(exc)) from exc

    bank.refresh_from_db()
    return {
        'lancado': True,
        'mensagem': f'Entrada lançada no banco {bank.name}.',
        'lancamento': _describe(inflow, bank, 'entrada'),
        'saldo_atual_banco': money(bank.current_balance),
    }


def create_outflow(user, origin: Origin, *, banco_id, valor, descricao=None, categoria_id=None,
                   confirmar_duplicado=False) -> dict:
    value = _normalize_value(valor)
    title = _normalize_title(descricao)
    bank = _get_bank(user, banco_id)
    category = _get_category(user, categoria_id) if categoria_id is not None else None

    if not confirmar_duplicado:
        existing = _find_duplicate(
            Outflow.objects.filter(user=user, bank=bank, value=value, category=category), title,
        )
        if existing is not None:
            return _confirmation(existing, bank, 'saida')

    try:
        outflow = register_outflow(
            user=user, bank=bank, value=value, title=title, category=category,
            audit_description=f'Saída registrada pelo assistente de IA ({origin.client_name}).',
            audit_metadata=origin.audit_metadata(),
        )
    except ValidationError as exc:
        raise QueryError(_validation_message(exc)) from exc

    bank.refresh_from_db()
    return {
        'lancado': True,
        'mensagem': f'Saída lançada no banco {bank.name}.',
        'lancamento': _describe(outflow, bank, 'saida'),
        'saldo_atual_banco': money(bank.current_balance),
    }
