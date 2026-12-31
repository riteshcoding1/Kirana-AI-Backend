from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.serializers import RegisterSerializer
from assistant.models import ConversationMessage, PendingAction
from assistant.services import active_ai_mode
from billing.models import Bill, Customer, KhataEntry, Payment
from billing.services import format_paise, get_dashboard_summary, get_overdue_customers
from inventory.models import Product, Shop
from reminders.models import PaymentReminder


def _shop_for(user):
    return Shop.objects.filter(owner=user).first()


def _greeting(user):
    hour = timezone.localtime().hour
    if hour < 12:
        salutation = 'सुप्रभात'
    elif hour < 17:
        salutation = 'नमस्कार'
    else:
        salutation = 'शुभ संध्या'
    name = (user.first_name or user.username).strip()
    return f'{salutation}, {name} जी!'


def login_view(request):
    if request.user.is_authenticated:
        return redirect('web-home')
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        login(request, form.get_user())
        return redirect(request.GET.get('next') or 'web-home')
    return render(request, 'web/login.html', {'form': form})


def register_view(request):
    if request.user.is_authenticated:
        return redirect('web-home')
    errors = None
    values = {
        'username': request.POST.get('username', '').strip(),
        'first_name': request.POST.get('first_name', '').strip(),
        'email': request.POST.get('email', '').strip(),
        'shop_name': request.POST.get('shop_name', '').strip(),
    }
    if request.method == 'POST':
        serializer = RegisterSerializer(
            data={**values, 'password': request.POST.get('password', '')}
        )
        if serializer.is_valid():
            with transaction.atomic():
                user = serializer.save()
            login(request, user)
            return redirect('web-home')
        errors = serializer.errors
    return render(request, 'web/register.html', {'values': values, 'errors': errors})


def logout_view(request):
    logout(request)
    return redirect('web-login')


@login_required
def home_view(request):
    shop = _shop_for(request.user)
    summary = get_dashboard_summary(shop) if shop else None
    history = (
        list(ConversationMessage.objects.filter(shop=shop).order_by('-created_at', '-id')[:20])[::-1]
        if shop
        else []
    )
    pending_actions = (
        PendingAction.objects.filter(shop=shop, status=PendingAction.Status.PENDING)[:5]
        if shop
        else []
    )
    return render(
        request,
        'web/home.html',
        {
            'nav': 'home',
            'shop': shop,
            'greeting': _greeting(request.user),
            'summary': summary,
            'formatted_sales': format_paise(summary['today_sales_paise']) if summary else '₹0',
            'formatted_udhari': format_paise(summary['pending_udhari_paise']) if summary else '₹0',
            'history': history,
            'pending_actions': pending_actions,
            'ai_mode': active_ai_mode(),
        },
    )


@login_required
def billing_view(request):
    shop = _shop_for(request.user)
    products = list(Product.objects.filter(shop=shop)) if shop else []
    customers = list(Customer.objects.filter(shop=shop)) if shop else []
    bills = (
        Bill.objects.filter(shop=shop).select_related('customer').prefetch_related('items')[:20]
        if shop
        else []
    )
    return render(
        request,
        'web/billing.html',
        {
            'nav': 'billing',
            'shop': shop,
            'products': [
                {
                    'id': p.id,
                    'name': p.name,
                    'sku': p.sku,
                    'unit': p.unit,
                    'price_paise': p.price_paise,
                    'formatted_price': format_paise(p.price_paise),
                    'stock': p.stock,
                }
                for p in products
            ],
            'customers': customers,
            'bills': [
                {
                    'id': b.id,
                    'bill_number': b.bill_number,
                    'customer_name': b.customer.name if b.customer else 'Walk-in',
                    'payment_mode': b.get_payment_mode_display(),
                    'formatted_total': format_paise(b.total_paise),
                    'formatted_due': format_paise(b.due_paise),
                    'created_at': b.created_at,
                }
                for b in bills
            ],
        },
    )


@login_required
def inventory_view(request):
    shop = _shop_for(request.user)
    products = Product.objects.filter(shop=shop) if shop else Product.objects.none()
    search = request.GET.get('search', '').strip()
    if search and shop:
        products = products.search(search)
    low_only = request.GET.get('low_stock') == '1'
    if low_only and shop:
        products = products.filter(stock__lte=F('low_stock_threshold'))
    product_list = [
        {
            'id': p.id,
            'name': p.name,
            'sku': p.sku,
            'unit': p.unit,
            'price_paise': p.price_paise,
            'formatted_price': format_paise(p.price_paise),
            'stock': p.stock,
            'low_stock_threshold': p.low_stock_threshold,
            'is_low_stock': p.is_low_stock,
        }
        for p in products
    ]
    return render(
        request,
        'web/inventory.html',
        {
            'nav': 'inventory',
            'shop': shop,
            'search': search,
            'low_only': low_only,
            'products': product_list,
        },
    )


@login_required
def khata_view(request):
    shop = _shop_for(request.user)
    customers = list(Customer.objects.filter(shop=shop)) if shop else []
    overdue_ids = {item['customer_id'] for item in get_overdue_customers(shop)} if shop else set()
    selected_id = request.GET.get('customer', '')
    selected = None
    entries = []
    if shop and selected_id.isdigit():
        selected = Customer.objects.filter(shop=shop, pk=int(selected_id)).first()
        if selected:
            entries = [
                {
                    'entry_type': e.get_entry_type_display(),
                    'is_credit': e.entry_type == KhataEntry.EntryType.CREDIT,
                    'formatted_amount': format_paise(e.amount_paise),
                    'formatted_balance': format_paise(e.balance_after_paise),
                    'description': e.description,
                    'created_at': e.created_at,
                    'bill_id': e.bill_id,
                    'payment_id': e.payment_id,
                }
                for e in KhataEntry.objects.filter(shop=shop, customer=selected)[:30]
            ]
    return render(
        request,
        'web/khata.html',
        {
            'nav': 'khata',
            'shop': shop,
            'customers': [
                {
                    'id': c.id,
                    'name': c.name,
                    'phone': c.phone,
                    'outstanding_paise': c.outstanding_paise,
                    'formatted_outstanding': format_paise(c.outstanding_paise),
                    'is_overdue': c.id in overdue_ids,
                }
                for c in customers
            ],
            'selected': selected,
            'selected_outstanding': format_paise(selected.outstanding_paise) if selected else '',
            'entries': entries,
        },
    )


@login_required
def more_view(request):
    shop = _shop_for(request.user)
    summary = get_dashboard_summary(shop) if shop else None
    reminders = (
        PaymentReminder.objects.filter(shop=shop).select_related('customer')[:20] if shop else []
    )
    customers = list(Customer.objects.filter(shop=shop, outstanding_paise__gt=0)) if shop else []
    return render(
        request,
        'web/more.html',
        {
            'nav': 'more',
            'shop': shop,
            'summary': summary,
            'formatted_sales': format_paise(summary['today_sales_paise']) if summary else '₹0',
            'formatted_collected': format_paise(summary['today_collected_paise']) if summary else '₹0',
            'formatted_udhari': format_paise(summary['pending_udhari_paise']) if summary else '₹0',
            'formatted_overdue': format_paise(summary['overdue_amount_paise']) if summary else '₹0',
            'reminders': reminders,
            'customers': customers,
            'ai_mode': active_ai_mode(),
        },
    )


@login_required
def bill_receipt_view(request, pk):
    bill = get_object_or_404(
        Bill.objects.select_related('shop', 'customer').prefetch_related('items'),
        pk=pk,
        shop__owner=request.user,
    )
    return render(
        request,
        'web/bill_receipt.html',
        {
            'bill': bill,
            'formatted_total': format_paise(bill.total_paise),
            'formatted_paid': format_paise(bill.paid_paise),
            'formatted_due': format_paise(bill.due_paise),
            'items': [
                {
                    **{
                        'name': item.product_name,
                        'sku': item.sku,
                        'unit': item.unit,
                        'quantity': item.quantity,
                    },
                    'formatted_price': format_paise(item.unit_price_paise),
                    'formatted_total': format_paise(item.line_total_paise),
                }
                for item in bill.items.all()
            ],
        },
    )


@login_required
def payment_receipt_view(request, pk):
    payment = get_object_or_404(
        Payment.objects.select_related('shop', 'customer'),
        pk=pk,
        shop__owner=request.user,
    )
    return render(
        request,
        'web/payment_receipt.html',
        {
            'payment': payment,
            'formatted_amount': format_paise(payment.amount_paise),
            'formatted_before': format_paise(payment.balance_before_paise),
            'formatted_after': format_paise(payment.balance_after_paise),
        },
    )
