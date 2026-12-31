from django.conf import settings
from django.db.models import F

from billing.models import Bill, Customer
from billing.services import (
    BillingError,
    calculate_line_total_paise,
    create_bill,
    format_paise,
    get_dashboard_summary,
    get_overdue_customers,
    record_payment,
)
from inventory.models import Product
from inventory.services import StockReceiptError, create_stock_receipt
from reminders.services import create_reminder

from .models import ConversationMessage, PendingAction
from .parser import (
    detect_intent,
    find_customer,
    find_product,
    normalize_text,
    parse_amount_paise,
    parse_invoice_text,
    parse_quantity,
)


def active_ai_mode():
    return 'gemini_configured' if getattr(settings, 'GEMINI_API_KEY', '') else 'local_parser'


def process_message(*, shop, user, text):
    clean_text = (text or '').strip()
    if not clean_text:
        raise ValueError('Message cannot be empty.')

    ConversationMessage.objects.create(
        shop=shop, user=user, role=ConversationMessage.Role.USER, text=clean_text
    )

    norm = normalize_text(clean_text)
    intent = detect_intent(norm)
    customers = list(Customer.objects.filter(shop=shop))
    products = list(Product.objects.filter(shop=shop))

    reply = ''
    data_card = None
    pending_action = None

    if intent == 'today_sales':
        summary = get_dashboard_summary(shop)
        reply = (
            f"Aaj {summary['today_bills_count']} bill bane. Total sale {format_paise(summary['today_sales_paise'])} "
            f"aur aaj ki kul vasooli {format_paise(summary['today_collected_paise'])} hai."
        )
        data_card = {'type': 'sales_summary', 'data': summary}

    elif intent == 'overdue':
        overdue = get_overdue_customers(shop)
        if not overdue:
            reply = 'Abhi kisi customer ka payment overdue nahi hai.'
        else:
            top = ', '.join(
                f"{item['customer_name']} ({format_paise(item['outstanding_paise'])})"
                for item in overdue[:5]
            )
            reply = f'{len(overdue)} customer ka payment overdue hai: {top}.'
        data_card = {
            'type': 'overdue_list',
            'data': [
                {
                    **item,
                    'oldest_due_date': item['oldest_due_date'].isoformat(),
                    'formatted_outstanding': format_paise(item['outstanding_paise']),
                }
                for item in overdue
            ],
        }

    elif intent == 'low_stock':
        low = list(
            Product.objects.filter(shop=shop, stock__lte=F('low_stock_threshold')).order_by('stock', 'name')
        )
        if not low:
            reply = 'Sabhi products ka stock theek hai. Koi low-stock item nahi hai.'
        else:
            names = ', '.join(f'{p.name} ({p.stock})' for p in low[:5])
            reply = f'{len(low)} items low stock mein hain: {names}.'
        data_card = {
            'type': 'low_stock',
            'data': [
                {
                    'id': p.id,
                    'name': p.name,
                    'sku': p.sku,
                    'unit': p.unit,
                    'stock': p.stock,
                    'low_stock_threshold': p.low_stock_threshold,
                }
                for p in low
            ],
        }

    elif intent == 'customer_balance':
        customer = find_customer(norm, customers)
        if customer is None:
            reply = 'Customer ka naam nahi mila. Kripya jaise "Rahul ki kitni udhari baki hai?" puchhein.'
        else:
            reply = f'{customer.name} ki kul udhari {format_paise(customer.outstanding_paise)} baki hai.'
            data_card = {
                'type': 'customer_balance',
                'data': {
                    'customer_id': customer.id,
                    'customer_name': customer.name,
                    'outstanding_paise': customer.outstanding_paise,
                    'formatted_outstanding': format_paise(customer.outstanding_paise),
                },
            }

    elif intent == 'price_lookup':
        product = find_product(norm, products)
        if product is None:
            reply = 'Product nahi mila. Kripya naam ya SKU likhein, jaise "chawal ka rate kya hai?".'
        else:
            reply = (
                f'{product.name} ({product.sku}) ka rate {format_paise(product.price_paise)}/{product.unit} hai. '
                f'Stock: {product.stock}.'
            )
            data_card = {
                'type': 'product_price',
                'data': {
                    'id': product.id,
                    'name': product.name,
                    'sku': product.sku,
                    'unit': product.unit,
                    'price_paise': product.price_paise,
                    'formatted_price': format_paise(product.price_paise),
                    'stock': product.stock,
                },
            }

    elif intent == 'repayment':
        customer = find_customer(norm, customers)
        amount_paise = parse_amount_paise(norm)
        if customer is None or amount_paise is None:
            reply = 'Payment draft karne ke liye customer aur amount dono batayein, jaise "Rahul se 500 rupaye mile".'
        elif amount_paise > customer.outstanding_paise:
            reply = (
                f'{customer.name} ki pending udhari sirf {format_paise(customer.outstanding_paise)} hai, '
                f'isliye {format_paise(amount_paise)} record nahi ho sakta.'
            )
        else:
            balance_after = customer.outstanding_paise - amount_paise
            summary_text = (
                f'Record {format_paise(amount_paise)} repayment from {customer.name} '
                f'(balance {format_paise(customer.outstanding_paise)} → {format_paise(balance_after)})'
            )
            pending_action = PendingAction.objects.create(
                shop=shop,
                created_by=user,
                action_type=PendingAction.ActionType.RECORD_PAYMENT,
                summary=summary_text,
                payload={
                    'customer_id': customer.id,
                    'customer_name': customer.name,
                    'amount_paise': amount_paise,
                    'method': 'cash',
                    'current_balance_paise': customer.outstanding_paise,
                    'balance_after_paise': balance_after,
                },
            )
            reply = 'Maine Paisa Mila card taiyar kar diya hai. Kripya verify karke Confirm dabayein.'

    elif intent == 'create_bill':
        product = find_product(norm, products)
        if product is None:
            reply = 'Bill ke liye product nahi mila. Udaharan: "2 kilo chawal ka bill banao".'
        else:
            qty, qty_label = parse_quantity(norm, product)
            if not qty:
                reply = f'{product.name} ki quantity batayein, jaise "2 kilo {product.name} ka bill banao".'
            elif product.stock < qty:
                reply = f'{product.name} ka sufficient stock nahi hai. Available: {product.stock}.'
            else:
                customer = find_customer(norm, customers)
                payment_mode = Bill.PaymentMode.CREDIT if ('udhari' in norm or 'credit' in norm) and customer else Bill.PaymentMode.CASH
                total_paise = calculate_line_total_paise(product.unit, product.price_paise, qty)
                who = f' for {customer.name}' if customer else ''
                summary_text = (
                    f'{payment_mode.title()} bill{who}: {qty_label} {product.name} = {format_paise(total_paise)}'
                )
                pending_action = PendingAction.objects.create(
                    shop=shop,
                    created_by=user,
                    action_type=PendingAction.ActionType.CREATE_BILL,
                    summary=summary_text,
                    payload={
                        'product_id': product.id,
                        'product_name': product.name,
                        'quantity': qty,
                        'quantity_label': qty_label,
                        'customer_id': customer.id if customer else None,
                        'customer_name': customer.name if customer else None,
                        'payment_mode': payment_mode,
                        'estimated_total_paise': total_paise,
                    },
                )
                reply = 'Maine bill card bana diya hai. Save karne se pehle Confirm dabayein.'

    elif intent == 'add_stock':
        product = find_product(norm, products)
        if product is None:
            reply = 'Stock add karne ke liye product batayein, jaise "5 kg rice stock add karo".'
        else:
            qty, qty_label = parse_quantity(norm, product)
            if not qty:
                reply = f'{product.name} ki quantity batayein.'
            else:
                summary_text = f'Add stock: +{qty_label} {product.name}'
                pending_action = PendingAction.objects.create(
                    shop=shop,
                    created_by=user,
                    action_type=PendingAction.ActionType.ADD_STOCK,
                    summary=summary_text,
                    payload={
                        'items': [
                            {
                                'product_id': product.id,
                                'product_name': product.name,
                                'quantity': qty,
                                'quantity_label': qty_label,
                                'unit_cost_paise': 0,
                            }
                        ],
                        'notes': 'Added via AI Assistant',
                    },
                )
                reply = 'Stock receipt draft ready hai. Confirm karte hi stock update ho jayega.'

    elif intent == 'reminder_draft':
        customer = find_customer(norm, customers)
        if customer is None:
            reply = 'Reminder ke liye customer ka naam batayein, jaise "Rahul ko reminder bhejo".'
        else:
            reminder = create_reminder(shop=shop, customer=customer)
            reply = f'{customer.name} ke liye reminder draft taiyar hai.'
            data_card = {
                'type': 'reminder_draft',
                'data': {
                    'id': reminder.id,
                    'customer_name': customer.name,
                    'message': reminder.message,
                    'whatsapp_url': reminder.whatsapp_url,
                },
            }

    else:
        reply = (
            'Main aapki madad kar sakta hoon! Aap pooch sakte hain: '
            '"Rahul ki kitni udhari baki hai?", "2 kilo chawal ka bill banao.", '
            '"Rahul se 500 rupaye mile.", "Aaj kitni sale hui?", ya "Kiska payment overdue hai?"'
        )

    metadata = {
        'mode': active_ai_mode(),
        'data_card': data_card,
        'pending_action_id': pending_action.id if pending_action else None,
    }
    assistant_msg = ConversationMessage.objects.create(
        shop=shop,
        user=user,
        role=ConversationMessage.Role.ASSISTANT,
        text=reply,
        intent=intent,
        metadata=metadata,
    )
    return {
        'mode': active_ai_mode(),
        'intent': intent,
        'reply': reply,
        'message_id': assistant_msg.id,
        'data_card': data_card,
        'pending_action': pending_action,
    }


def draft_invoice_scan(*, shop, user, text='', supplier_name='', reference=''):
    products = list(Product.objects.filter(shop=shop))
    parsed_items, unmatched = parse_invoice_text(text, products)
    if not parsed_items:
        return None, unmatched
    summary_parts = [f"+{item['quantity_label']} {item['product_name']}" for item in parsed_items]
    pending_action = PendingAction.objects.create(
        shop=shop,
        created_by=user,
        action_type=PendingAction.ActionType.ADD_STOCK,
        summary='Invoice stock receipt: ' + ', '.join(summary_parts)[:180],
        payload={
            'supplier_name': supplier_name.strip(),
            'reference': reference.strip(),
            'notes': 'Drafted from invoice scan',
            'items': parsed_items,
        },
    )
    return pending_action, unmatched


def confirm_pending_action(action, user):
    if action.status != PendingAction.Status.PENDING:
        raise ValueError(f'Action is already {action.status}.')

    payload = action.payload
    if action.action_type == PendingAction.ActionType.CREATE_BILL:
        try:
            bill = create_bill(
                shop=action.shop,
                items=[{'product': payload['product_id'], 'quantity': payload['quantity']}],
                payment_mode=payload.get('payment_mode', Bill.PaymentMode.CASH),
                customer=payload.get('customer_id'),
                client_request_id=f'ai-action-{action.id}',
                notes='Created via AI Assistant',
                created_by=user,
            )
        except BillingError as exc:
            raise ValueError(str(exc))
        result = {
            'bill_id': bill.id,
            'bill_number': bill.bill_number,
            'total_paise': bill.total_paise,
            'formatted_total': format_paise(bill.total_paise),
            'printable_url': f'/bills/{bill.id}/receipt/',
        }

    elif action.action_type == PendingAction.ActionType.RECORD_PAYMENT:
        try:
            payment = record_payment(
                shop=action.shop,
                customer=payload['customer_id'],
                amount_paise=payload['amount_paise'],
                method=payload.get('method', 'cash'),
                idempotency_key=f'ai-action-{action.id}',
                notes='Recorded via AI Assistant',
                created_by=user,
            )
        except BillingError as exc:
            raise ValueError(str(exc))
        result = {
            'payment_id': payment.id,
            'receipt_number': payment.receipt_number,
            'amount_paise': payment.amount_paise,
            'formatted_amount': format_paise(payment.amount_paise),
            'balance_after_paise': payment.balance_after_paise,
            'printable_url': f'/payments/{payment.id}/receipt/',
        }

    elif action.action_type == PendingAction.ActionType.ADD_STOCK:
        try:
            receipt = create_stock_receipt(
                shop=action.shop,
                items=[
                    {
                        'product': item['product_id'],
                        'quantity': item['quantity'],
                        'unit_cost_paise': item.get('unit_cost_paise', 0),
                    }
                    for item in payload.get('items', [])
                ],
                supplier_name=payload.get('supplier_name', ''),
                reference=payload.get('reference', ''),
                notes=payload.get('notes', 'Added via AI Assistant'),
                client_request_id=f'ai-action-{action.id}',
                created_by=user,
            )
        except StockReceiptError as exc:
            raise ValueError(str(exc))
        result = {
            'receipt_id': receipt.id,
            'total_cost_paise': receipt.total_cost_paise,
        }
    else:
        raise ValueError('Unsupported action type.')

    action.status = PendingAction.Status.CONFIRMED
    action.result = result
    action.save(update_fields=['status', 'result', 'updated_at'])
    return action
