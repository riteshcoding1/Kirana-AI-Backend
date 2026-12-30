import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from inventory.models import Product, Shop

from .models import Bill, BillItem, Customer, KhataEntry, Payment, PaymentIntent


class BillingError(ValueError):
    """Domain error for billing, Khata, or repayment operations."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


def format_paise(paise):
    amount = int(paise or 0)
    rupees, rem = divmod(abs(amount), 100)
    sign = '-' if amount < 0 else ''
    if rem == 0:
        return f'{sign}₹{rupees}'
    return f'{sign}₹{rupees}.{rem:02d}'


def calculate_line_total_paise(unit, price_paise, quantity):
    price = int(price_paise)
    qty = int(quantity)
    if qty <= 0:
        raise BillingError('Quantity must be greater than zero.')
    if unit == Product.Unit.PIECE:
        return price * qty
    return (price * qty + 500) // 1000


def _next_number(model, shop, field_name, prefix):
    last = model.objects.filter(shop=shop).order_by('-id').values_list(field_name, flat=True).first()
    seq = 1
    if last and '-' in last:
        tail = last.rsplit('-', 1)[1]
        if tail.isdigit():
            seq = int(tail) + 1
    return f'{prefix}-{seq:04d}'


def create_bill(
    *,
    shop,
    items,
    payment_mode=Bill.PaymentMode.CASH,
    customer=None,
    paid_paise=None,
    due_date=None,
    notes='',
    client_request_id='',
    created_by=None,
):
    if not items:
        raise BillingError('Add at least one item to the bill.')

    client_request_id = (client_request_id or '').strip()
    if payment_mode not in Bill.PaymentMode.values:
        raise BillingError('Invalid payment mode.')

    with transaction.atomic():
        locked_shop = Shop.objects.select_for_update().get(pk=shop.pk)

        if client_request_id and Bill.objects.filter(
            shop=locked_shop, client_request_id=client_request_id
        ).exists():
            raise BillingError('Duplicate bill submission detected.', status_code=409)

        # Merge repeated product IDs cleanly when checking stock.
        product_ids = []
        for item in items:
            pid = item['product'].id if isinstance(item['product'], Product) else int(item['product'])
            product_ids.append(pid)

        products = {
            product.id: product
            for product in Product.objects.select_for_update().filter(
                shop=locked_shop, id__in=set(product_ids)
            )
        }
        if len(products) != len(set(product_ids)):
            raise BillingError('All billed products must belong to your shop.')

        required_by_product = {}
        line_specs = []
        total_paise = 0

        for item in items:
            pid = item['product'].id if isinstance(item['product'], Product) else int(item['product'])
            qty = int(item['quantity'])
            product = products[pid]
            line_total = calculate_line_total_paise(product.unit, product.price_paise, qty)
            if line_total <= 0:
                raise BillingError(f'Quantity for {product.name} is too small to bill.')
            required_by_product[pid] = required_by_product.get(pid, 0) + qty
            total_paise += line_total
            line_specs.append((product, qty, line_total))

        for pid, req_qty in required_by_product.items():
            product = products[pid]
            if product.stock < req_qty:
                raise BillingError(
                    f'Insufficient stock for {product.name}. Available: {product.stock}, required: {req_qty}.'
                )

        if payment_mode == Bill.PaymentMode.CASH:
            paid = total_paise
        elif payment_mode == Bill.PaymentMode.CREDIT:
            paid = 0
        else:
            if paid_paise is None:
                raise BillingError('Paid amount is required for partial payment bills.')
            paid = int(paid_paise)
            if paid <= 0 or paid >= total_paise:
                raise BillingError(
                    'For partial payment, paid amount must be greater than 0 and less than the bill total.'
                )

        due_paise = total_paise - paid
        locked_customer = None
        if customer is not None:
            cid = customer.id if isinstance(customer, Customer) else int(customer)
            locked_customer = Customer.objects.select_for_update().filter(
                shop=locked_shop, pk=cid
            ).first()
            if locked_customer is None:
                raise BillingError('Customer must belong to your shop.')

        if due_paise > 0:
            if locked_customer is None:
                raise BillingError('Select a customer for credit or partial bills.')
            if (
                locked_customer.credit_limit_paise > 0
                and locked_customer.outstanding_paise + due_paise > locked_customer.credit_limit_paise
            ):
                raise BillingError(
                    f'Credit limit exceeded for {locked_customer.name} '
                    f'(limit {format_paise(locked_customer.credit_limit_paise)}).'
                )
            if due_date is None:
                due_date = timezone.localdate() + timedelta(days=7)

        bill_number = _next_number(Bill, locked_shop, 'bill_number', 'INV')
        bill = Bill.objects.create(
            shop=locked_shop,
            bill_number=bill_number,
            customer=locked_customer,
            payment_mode=payment_mode,
            total_paise=total_paise,
            paid_paise=paid,
            due_paise=due_paise,
            due_date=due_date if due_paise > 0 else None,
            notes=(notes or '').strip(),
            client_request_id=client_request_id,
            created_by=created_by,
        )

        for product, qty, line_total in line_specs:
            BillItem.objects.create(
                bill=bill,
                product=product,
                product_name=product.name,
                sku=product.sku,
                unit=product.unit,
                unit_price_paise=product.price_paise,
                quantity=qty,
                line_total_paise=line_total,
            )

        for pid, req_qty in required_by_product.items():
            Product.objects.filter(pk=pid).update(stock=F('stock') - req_qty)

        if due_paise > 0 and locked_customer is not None:
            new_balance = locked_customer.outstanding_paise + due_paise
            locked_customer.outstanding_paise = new_balance
            locked_customer.save(update_fields=['outstanding_paise'])
            KhataEntry.objects.create(
                shop=locked_shop,
                customer=locked_customer,
                entry_type=KhataEntry.EntryType.DEBIT,
                amount_paise=due_paise,
                balance_after_paise=new_balance,
                bill=bill,
                description=f'Bill {bill.bill_number} ({bill.get_payment_mode_display()})',
            )

    return bill


def preview_payment(*, shop, customer, amount_paise, idempotency_key=''):
    amount = int(amount_paise)
    if amount <= 0:
        raise BillingError('Payment amount must be greater than zero.')

    cid = customer.id if isinstance(customer, Customer) else int(customer)
    cust = Customer.objects.filter(shop=shop, pk=cid).first()
    if cust is None:
        raise BillingError('Customer must belong to your shop.')

    key = (idempotency_key or '').strip()
    if key and Payment.objects.filter(shop=shop, idempotency_key=key).exists():
        raise BillingError('Duplicate payment detected for this idempotency key.', status_code=409)

    if cust.outstanding_paise == 0:
        raise BillingError(f'{cust.name} has no pending udhari.')
    if amount > cust.outstanding_paise:
        raise BillingError(
            f'Overpayment not allowed. Pending balance is {format_paise(cust.outstanding_paise)}.'
        )

    balance_after = cust.outstanding_paise - amount
    return {
        'customer_id': cust.id,
        'customer_name': cust.name,
        'current_balance_paise': cust.outstanding_paise,
        'payment_amount_paise': amount,
        'balance_after_paise': balance_after,
        'is_full_repayment': balance_after == 0,
        'valid': True,
    }


def record_payment(
    *,
    shop,
    customer,
    amount_paise,
    method=Payment.Method.CASH,
    reference='',
    idempotency_key='',
    notes='',
    created_by=None,
):
    amount = int(amount_paise)
    if amount <= 0:
        raise BillingError('Payment amount must be greater than zero.')
    if method not in Payment.Method.values:
        raise BillingError('Invalid payment method.')

    key = (idempotency_key or '').strip()

    with transaction.atomic():
        locked_shop = Shop.objects.select_for_update().get(pk=shop.pk)
        if key and Payment.objects.filter(shop=locked_shop, idempotency_key=key).exists():
            raise BillingError('Duplicate payment detected for this idempotency key.', status_code=409)

        cid = customer.id if isinstance(customer, Customer) else int(customer)
        locked_customer = Customer.objects.select_for_update().filter(
            shop=locked_shop, pk=cid
        ).first()
        if locked_customer is None:
            raise BillingError('Customer must belong to your shop.')

        if locked_customer.outstanding_paise == 0:
            raise BillingError(f'{locked_customer.name} has no pending udhari.')
        if amount > locked_customer.outstanding_paise:
            raise BillingError(
                f'Overpayment not allowed. Pending balance is {format_paise(locked_customer.outstanding_paise)}.'
            )

        balance_before = locked_customer.outstanding_paise
        balance_after = balance_before - amount
        receipt_number = _next_number(Payment, locked_shop, 'receipt_number', 'PAY')

        payment = Payment.objects.create(
            shop=locked_shop,
            customer=locked_customer,
            receipt_number=receipt_number,
            amount_paise=amount,
            method=method,
            reference=(reference or '').strip(),
            idempotency_key=key,
            balance_before_paise=balance_before,
            balance_after_paise=balance_after,
            notes=(notes or '').strip(),
            created_by=created_by,
        )

        locked_customer.outstanding_paise = balance_after
        locked_customer.save(update_fields=['outstanding_paise'])

        KhataEntry.objects.create(
            shop=locked_shop,
            customer=locked_customer,
            entry_type=KhataEntry.EntryType.CREDIT,
            amount_paise=amount,
            balance_after_paise=balance_after,
            payment=payment,
            description=f'Paisa Mila {payment.receipt_number} ({payment.get_method_display()})',
        )

    return payment


def get_overdue_customers(shop):
    today = timezone.localdate()
    overdue_bills = (
        Bill.objects.filter(
            shop=shop,
            customer__isnull=False,
            customer__outstanding_paise__gt=0,
            due_paise__gt=0,
            due_date__lt=today,
        )
        .select_related('customer')
        .order_by('due_date', 'id')
    )
    by_customer = {}
    for bill in overdue_bills:
        entry = by_customer.setdefault(
            bill.customer_id,
            {
                'customer': bill.customer,
                'oldest_due_date': bill.due_date,
                'overdue_bills_count': 0,
            },
        )
        entry['overdue_bills_count'] += 1
        if bill.due_date < entry['oldest_due_date']:
            entry['oldest_due_date'] = bill.due_date

    results = []
    for entry in by_customer.values():
        cust = entry['customer']
        results.append(
            {
                'customer_id': cust.id,
                'customer_name': cust.name,
                'phone': cust.phone,
                'email': cust.email,
                'outstanding_paise': cust.outstanding_paise,
                'oldest_due_date': entry['oldest_due_date'],
                'overdue_bills_count': entry['overdue_bills_count'],
            }
        )
    return results


def verify_webhook_signature(raw_body, signature):
    secret = getattr(settings, 'PAYMENT_WEBHOOK_SECRET', '')
    if not secret:
        raise BillingError('PAYMENT_WEBHOOK_SECRET is not configured.', status_code=503)
    if not signature:
        return False
    expected = hmac.new(secret.encode('utf-8'), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def reconcile_payment_intent(*, external_order_id, external_payment_id, event_status='captured', metadata=None):
    with transaction.atomic():
        intent = (
            PaymentIntent.objects.select_for_update()
            .select_related('shop', 'customer', 'payment')
            .filter(external_order_id=external_order_id)
            .first()
        )
        if intent is None:
            raise BillingError('Payment intent not found.', status_code=404)

        if intent.status == PaymentIntent.Status.RECONCILED and intent.payment is not None:
            return intent

        if event_status == 'failed':
            intent.status = PaymentIntent.Status.FAILED
            intent.external_payment_id = external_payment_id or intent.external_payment_id
            intent.raw_metadata = metadata or intent.raw_metadata
            intent.save(update_fields=['status', 'external_payment_id', 'raw_metadata', 'updated_at'])
            return intent

        payment = record_payment(
            shop=intent.shop,
            customer=intent.customer,
            amount_paise=intent.amount_paise,
            method=Payment.Method.UPI,
            reference=external_payment_id or intent.external_order_id,
            idempotency_key=f'intent:{intent.external_order_id}',
            notes=f'Reconciled from {intent.provider}',
        )
        intent.payment = payment
        intent.external_payment_id = external_payment_id or intent.external_payment_id
        intent.status = PaymentIntent.Status.RECONCILED
        intent.raw_metadata = metadata or intent.raw_metadata
        intent.save(update_fields=['payment', 'external_payment_id', 'status', 'raw_metadata', 'updated_at'])
        return intent


def get_dashboard_summary(shop):
    today = timezone.localdate()
    today_bills = Bill.objects.filter(shop=shop, created_at__date=today)
    bill_totals = today_bills.aggregate(
        sales=Sum('total_paise'),
        paid_on_bills=Sum('paid_paise'),
    )
    repayments_today = (
        Payment.objects.filter(shop=shop, created_at__date=today).aggregate(total=Sum('amount_paise'))['total']
        or 0
    )
    pending_udhari = (
        Customer.objects.filter(shop=shop).aggregate(total=Sum('outstanding_paise'))['total'] or 0
    )
    overdue = get_overdue_customers(shop)
    low_stock_qs = Product.objects.filter(shop=shop, stock__lte=F('low_stock_threshold')).order_by(
        'stock', 'name'
    )
    return {
        'date': today.isoformat(),
        'today_sales_paise': bill_totals['sales'] or 0,
        'today_bills_count': today_bills.count(),
        'today_paid_on_bills_paise': bill_totals['paid_on_bills'] or 0,
        'today_repayments_paise': repayments_today,
        'today_collected_paise': (bill_totals['paid_on_bills'] or 0) + repayments_today,
        'pending_udhari_paise': pending_udhari,
        'overdue_customers_count': len(overdue),
        'overdue_amount_paise': sum(item['outstanding_paise'] for item in overdue),
        'low_stock_count': low_stock_qs.count(),
        'low_stock_products': list(
            low_stock_qs.values('id', 'sku', 'name', 'unit', 'stock', 'low_stock_threshold')[:5]
        ),
        'overdue_customers': [
            {
                **item,
                'oldest_due_date': item['oldest_due_date'].isoformat(),
            }
            for item in overdue[:5]
        ],
    }
