"""Consultas usadas pelas ferramentas do assistente de IA (MCP).

Regras:
- toda função recebe o usuário autenticado pelo token e filtra **só** os dados dele;
- ids recebidos da IA (banco, categoria, cartão) são procurados dentro do usuário:
  id de outro usuário se comporta como id inexistente;
- retorno é sempre JSON simples (valores em reais como número com 2 casas, datas ISO);
- erros de entrada levantam ``QueryError`` com mensagem para o usuário.

Nada aqui escreve no banco.
"""
from datetime import date, datetime
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone

from app.metrics import get_goal_spent
from banks.models import Bank
from categories.models import Category
from goals.models import MONTHS_PT_BR, MonthlyGoal
from inflows.models import Inflow
from investments.models import InvestmentAsset
from outflows.models import Outflow
from payment.models import CreditCard, Invoice, Payment
from signatures.models import Signature

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
GOAL_WARNING_RATIO = Decimal('0.70')
NO_CATEGORY = 'Sem categoria'


class QueryError(ValueError):
    """Entrada inválida vinda da IA; a mensagem é mostrada ao usuário."""


# --------------------------------------------------------------------------- helpers

def money(value) -> float:
    return float(Decimal(value or 0).quantize(Decimal('0.01')))


def _local_iso(dt: datetime) -> str:
    return timezone.localtime(dt).isoformat(timespec='seconds')


def resolve_period(mes: int | None, ano: int | None) -> tuple[int, int]:
    today = timezone.localdate()
    month = today.month if mes is None else mes
    year = today.year if ano is None else ano
    if not 1 <= month <= 12:
        raise QueryError('Mês inválido: use um número de 1 a 12.')
    if not 2000 <= year <= 2100:
        raise QueryError('Ano inválido: use um ano entre 2000 e 2100.')
    return month, year


def _period_label(month: int, year: int) -> str:
    return f'{MONTHS_PT_BR[month]}/{year}'


def _parse_date(value: str | None, field: str) -> date | None:
    if value in (None, ''):
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise QueryError(f'Data inválida em "{field}": use o formato AAAA-MM-DD.')


def _limit(value: int | None) -> int:
    if value is None:
        return DEFAULT_LIMIT
    if value < 1:
        raise QueryError('O limite precisa ser pelo menos 1.')
    return min(value, MAX_LIMIT)


def _get_bank(user, bank_id):
    bank = Bank.objects.filter(user=user, pk=bank_id).first()
    if bank is None:
        raise QueryError(f'Banco {bank_id} não encontrado. Use listar_bancos_e_categorias para ver os ids.')
    return bank


def _get_category(user, category_id):
    category = Category.objects.filter(user=user, pk=category_id).first()
    if category is None:
        raise QueryError(
            f'Categoria {category_id} não encontrada. Use listar_bancos_e_categorias para ver os ids.'
        )
    return category


def _sum(qs, field='value') -> Decimal:
    return qs.aggregate(total=Sum(field))['total'] or Decimal('0')


# --------------------------------------------------------------------------- consultas

def financial_summary(user, mes=None, ano=None) -> dict:
    month, year = resolve_period(mes, ano)
    inflows = _sum(Inflow.objects.filter(user=user, created_at__month=month, created_at__year=year))
    outflows = _sum(Outflow.objects.filter(user=user, created_at__month=month, created_at__year=year))
    total_balance = sum((bank.current_balance for bank in Bank.objects.filter(user=user)), Decimal('0'))
    investments = _sum(InvestmentAsset.objects.filter(user=user, is_active=True), 'current_value')
    signatures = _sum(Signature.objects.filter(user=user, is_active=True))
    return {
        'periodo': _period_label(month, year),
        'saldo_total_bancos': money(total_balance),
        'entradas_mes': money(inflows),
        'saidas_mes': money(outflows),
        'saldo_mes': money(inflows - outflows),
        'total_investido': money(investments),
        'assinaturas_ativas_por_mes': money(signatures),
    }


def bank_balances(user) -> dict:
    banks = []
    total = Decimal('0')
    for bank in Bank.objects.filter(user=user):
        balance = bank.current_balance
        total += balance
        banks.append({
            'id': bank.pk,
            'nome': bank.name,
            'tipo_conta': bank.account_type,
            'principal': bank.is_main,
            'saldo': money(balance),
        })
    return {'bancos': banks, 'saldo_total': money(total)}


def _list_movements(user, model, *, mes, ano, data_inicio, data_fim, banco_id, busca, limite,
                    categoria_id=None, sem_categoria=False):
    qs = model.objects.filter(user=user).select_related('bank')
    start = _parse_date(data_inicio, 'data_inicio')
    end = _parse_date(data_fim, 'data_fim')

    if start or end:
        if mes is not None or ano is not None:
            raise QueryError('Use mes/ano ou data_inicio/data_fim, não os dois.')
        if start and end and start > end:
            raise QueryError('data_inicio não pode ser depois de data_fim.')
        if start:
            qs = qs.filter(created_at__date__gte=start)
        if end:
            qs = qs.filter(created_at__date__lte=end)
        period = f'{start.isoformat() if start else "início"} a {end.isoformat() if end else "hoje"}'
    else:
        month, year = resolve_period(mes, ano)
        qs = qs.filter(created_at__month=month, created_at__year=year)
        period = _period_label(month, year)

    if banco_id is not None:
        qs = qs.filter(bank=_get_bank(user, banco_id))
    if categoria_id is not None and sem_categoria:
        raise QueryError('Use categoria_id ou sem_categoria, não os dois.')
    if categoria_id is not None:
        qs = qs.filter(category=_get_category(user, categoria_id))
    if sem_categoria:
        qs = qs.filter(category__isnull=True)
    if busca:
        qs = qs.filter(title__icontains=busca.strip())

    totals = qs.aggregate(total=Sum('value'), quantidade=Count('pk'))
    limit = _limit(limite)
    return qs, period, totals, limit


def list_inflows(user, mes=None, ano=None, data_inicio=None, data_fim=None,
                 banco_id=None, busca=None, limite=None) -> dict:
    qs, period, totals, limit = _list_movements(
        user, Inflow, mes=mes, ano=ano, data_inicio=data_inicio, data_fim=data_fim,
        banco_id=banco_id, busca=busca, limite=limite,
    )
    items = [
        {
            'id': inflow.pk,
            'data': _local_iso(inflow.created_at),
            'descricao': inflow.title or '',
            'banco': inflow.bank.name,
            'valor': money(inflow.value),
        }
        for inflow in qs.order_by('-created_at', '-pk')[:limit]
    ]
    return {
        'periodo': period,
        'quantidade': totals['quantidade'],
        'total': money(totals['total']),
        'mostrando': len(items),
        'entradas': items,
    }


def list_outflows(user, mes=None, ano=None, data_inicio=None, data_fim=None, banco_id=None,
                  categoria_id=None, sem_categoria=False, busca=None, limite=None) -> dict:
    qs, period, totals, limit = _list_movements(
        user, Outflow, mes=mes, ano=ano, data_inicio=data_inicio, data_fim=data_fim,
        banco_id=banco_id, busca=busca, limite=limite,
        categoria_id=categoria_id, sem_categoria=sem_categoria,
    )
    items = [
        {
            'id': outflow.pk,
            'data': _local_iso(outflow.created_at),
            'descricao': outflow.title or '',
            'banco': outflow.bank.name,
            'categoria': outflow.category.name if outflow.category else NO_CATEGORY,
            'valor': money(outflow.value),
        }
        for outflow in qs.select_related('category').order_by('-created_at', '-pk')[:limit]
    ]
    return {
        'periodo': period,
        'quantidade': totals['quantidade'],
        'total': money(totals['total']),
        'mostrando': len(items),
        'saidas': items,
    }


def expenses_by_category(user, mes=None, ano=None) -> dict:
    month, year = resolve_period(mes, ano)
    rows = (
        Outflow.objects
        .filter(user=user, created_at__month=month, created_at__year=year)
        .values('category_id', 'category__name')
        .annotate(total=Sum('value'), quantidade=Count('pk'))
        .order_by('-total')
    )
    total = sum((row['total'] for row in rows), Decimal('0'))
    categories = [
        {
            'categoria_id': row['category_id'],
            'categoria': row['category__name'] or NO_CATEGORY,
            'total': money(row['total']),
            'quantidade': row['quantidade'],
            'percentual': float((row['total'] / total * 100).quantize(Decimal('0.1'))) if total else 0.0,
        }
        for row in rows
    ]
    return {'periodo': _period_label(month, year), 'total_saidas': money(total), 'categorias': categories}


def goals_progress(user, mes=None, ano=None) -> dict:
    month, year = resolve_period(mes, ano)
    goals = MonthlyGoal.objects.filter(user=user, month=month, year=year).select_related('category')
    items = []
    for goal in goals:
        spent = get_goal_spent(user, goal)
        ratio = spent / goal.value if goal.value > 0 else Decimal('0')
        if ratio > 1:
            status = 'estourada'
        elif ratio >= GOAL_WARNING_RATIO:
            status = 'atencao'
        else:
            status = 'ok'
        items.append({
            'categoria': goal.category_display,
            'meta': money(goal.value),
            'gasto': money(spent),
            'restante': money(goal.value - spent),
            'percentual': float((ratio * 100).quantize(Decimal('0.1'))),
            'status': status,
        })
    items.sort(key=lambda item: item['percentual'], reverse=True)
    return {
        'periodo': _period_label(month, year),
        'legenda_status': 'ok: abaixo de 70%; atencao: de 70% a 100%; estourada: acima de 100%',
        'metas': items,
    }


def credit_cards(user, incluir_inativos=False) -> dict:
    cards = CreditCard.objects.filter(user=user).select_related('bank')
    if not incluir_inativos:
        cards = cards.filter(active=True)

    result = []
    for card in cards:
        used = _sum(Payment.objects.filter(user=user, card=card, paid=False))
        invoices = (
            Invoice.objects
            .filter(user=user, card=card)
            .exclude(status=Invoice.PAID)
            .order_by('due_date')
        )
        result.append({
            'id': card.pk,
            'nome': card.name,
            'banco': card.bank.name,
            'ativo': card.active,
            'dia_fechamento': card.closing_day,
            'dia_vencimento': card.due_day,
            'limite': money(card.credit_limit),
            'utilizado': money(used),
            'disponivel': money(max(card.credit_limit - used, Decimal('0'))),
            'faturas_em_aberto': [
                {
                    'fechamento': invoice.closing_date.isoformat(),
                    'vencimento': invoice.due_date.isoformat(),
                    'status': invoice.get_status_display(),
                    'total': money(invoice.total),
                    'a_pagar': money(invoice.remaining),
                }
                for invoice in invoices
            ],
        })
    return {'cartoes': result}


def signatures(user, incluir_inativas=False) -> dict:
    qs = Signature.objects.filter(user=user).select_related('credit_card', 'category')
    if not incluir_inativas:
        qs = qs.filter(is_active=True)
    items = [
        {
            'nome': signature.name,
            'valor': money(signature.value),
            'dia_cobranca': signature.billing_day,
            'ativa': signature.is_active,
            'cartao': signature.credit_card.name if signature.credit_card else None,
            'categoria': signature.category.name if signature.category else NO_CATEGORY,
        }
        for signature in qs
    ]
    active_total = _sum(Signature.objects.filter(user=user, is_active=True))
    return {'total_mensal_ativas': money(active_total), 'assinaturas': items}


def investments(user, incluir_inativos=False) -> dict:
    qs = InvestmentAsset.objects.filter(user=user).select_related('bank')
    if not incluir_inativos:
        qs = qs.filter(is_active=True)

    by_type = {}
    items = []
    for asset in qs:
        label = asset.get_asset_type_display()
        by_type[label] = by_type.get(label, Decimal('0')) + asset.current_value
        items.append({
            'nome': asset.name,
            'tipo': label,
            'subtipo': asset.subtype or None,
            'banco': asset.bank.name,
            'instituicao': asset.institution or None,
            'valor_atual': money(asset.current_value),
            'vencimento': asset.maturity_date.isoformat() if asset.maturity_date else None,
            'rentabilidade_esperada': asset.expected_rate or None,
            'liquidez': asset.get_liquidity_type_display() if asset.liquidity_type else None,
            'ativo': asset.is_active,
        })
    total = sum(by_type.values(), Decimal('0'))
    return {
        'total': money(total),
        'por_tipo': [
            {'tipo': label, 'total': money(value)}
            for label, value in sorted(by_type.items(), key=lambda item: item[1], reverse=True)
        ],
        'investimentos': items,
    }


def banks_and_categories(user) -> dict:
    return {
        'bancos': [
            {'id': bank.pk, 'nome': bank.name, 'tipo_conta': bank.account_type, 'principal': bank.is_main}
            for bank in Bank.objects.filter(user=user)
        ],
        'categorias': [
            {'id': category.pk, 'nome': category.name, 'descricao': category.description or None}
            for category in Category.objects.filter(user=user)
        ],
    }
