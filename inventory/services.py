from django.db import transaction
from django.db.models import F

from .models import Product, StockReceipt, StockReceiptItem


class StockReceiptError(ValueError):
    """Raised when a stock receipt cannot be applied."""


def create_stock_receipt(*, shop, items, created_by=None, reference='', supplier_name='', notes='', client_request_id=''):
    if not items:
        raise StockReceiptError('Add at least one stock item.')

    client_request_id = (client_request_id or '').strip()
    if client_request_id and StockReceipt.objects.filter(
        shop=shop, client_request_id=client_request_id
    ).exists():
        raise StockReceiptError('This stock receipt has already been recorded.')

    product_ids = [item['product'].id if isinstance(item['product'], Product) else item['product'] for item in items]

    with transaction.atomic():
        products = {
            product.id: product
            for product in Product.objects.select_for_update().filter(shop=shop, id__in=product_ids)
        }
        if len(products) != len(set(product_ids)):
            raise StockReceiptError('All products must belong to your shop.')

        total_cost = 0
        normalized = []
        for item in items:
            pid = item['product'].id if isinstance(item['product'], Product) else item['product']
            qty = int(item['quantity'])
            unit_cost = int(item.get('unit_cost_paise', 0) or 0)
            if qty <= 0:
                raise StockReceiptError('Quantity must be greater than zero.')
            if unit_cost < 0:
                raise StockReceiptError('Unit cost cannot be negative.')
            product = products[pid]
            if product.unit == Product.Unit.PIECE:
                line_cost = unit_cost * qty
            else:
                line_cost = (unit_cost * qty + 500) // 1000
            total_cost += line_cost
            normalized.append((product, qty, unit_cost))

        receipt = StockReceipt.objects.create(
            shop=shop,
            reference=(reference or '').strip(),
            supplier_name=(supplier_name or '').strip(),
            notes=(notes or '').strip(),
            total_cost_paise=total_cost,
            client_request_id=client_request_id,
            created_by=created_by,
        )

        for product, qty, unit_cost in normalized:
            StockReceiptItem.objects.create(
                receipt=receipt,
                product=product,
                quantity=qty,
                unit_cost_paise=unit_cost,
            )
            Product.objects.filter(pk=product.pk).update(stock=F('stock') + qty)

    return receipt
