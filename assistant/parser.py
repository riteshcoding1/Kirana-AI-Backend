import re
from decimal import Decimal, InvalidOperation

from inventory.models import Product

DEVANAGARI_TERMS = {
    'चावल': 'chawal',
    'चीनी': 'cheeni',
    'शक्कर': 'sugar',
    'तेल': 'tel',
    'आटा': 'atta',
    'साबुन': 'sabun',
    'चाय': 'chai',
    'नमक': 'namak',
    'दूध': 'doodh',
    'दाल': 'dal',
    'रुपये': 'rupaye',
    'रुपया': 'rupaye',
    'उधारी': 'udhari',
    'बिल': 'bill',
    'बनाओ': 'banao',
    'बाकी': 'baki',
    'मिले': 'mile',
    'मिला': 'mila',
    'बिक्री': 'sale',
    'आज': 'aaj',
    'कितनी': 'kitni',
    'कितना': 'kitna',
    'किलो': 'kilo',
    'ग्राम': 'gram',
    'लीटर': 'litre',
    'स्टॉक': 'stock',
    'ओवरड्यू': 'overdue',
    'रिमाइंडर': 'reminder',
    'भेजो': 'bhejo',
    'रेट': 'rate',
    'दाम': 'rate',
    'से': 'se',
    'की': 'ki',
    'का': 'ka',
    'को': 'ko',
}

PRODUCT_ALIASES = {
    'chawal': ['rice'],
    'cheeni': ['sugar'],
    'chini': ['sugar'],
    'tel': ['oil'],
    'atta': ['flour', 'wheat', 'atta'],
    'aata': ['flour', 'wheat', 'atta'],
    'sabun': ['soap'],
    'chai': ['tea'],
    'namak': ['salt'],
    'doodh': ['milk'],
    'dudh': ['milk'],
    'daal': ['dal', 'lentil'],
    'dal': ['dal', 'lentil'],
}


def normalize_text(text):
    value = (text or '').strip()
    for hindi, roman in DEVANAGARI_TERMS.items():
        value = value.replace(hindi, f' {roman} ')
    value = value.lower()
    value = re.sub(r'[^\w\s.@₹/-]+', ' ', value)
    value = re.sub(r'\s+', ' ', value).strip()
    return value


def find_customer(normalized_text, customers):
    matches = []
    for customer in customers:
        cname = customer.name.strip().lower()
        if not cname:
            continue
        if re.search(rf'\b{re.escape(cname)}\b', normalized_text):
            matches.append((len(cname), customer))
            continue
        first_token = cname.split()[0]
        if len(first_token) >= 2 and re.search(rf'\b{re.escape(first_token)}\b', normalized_text):
            matches.append((len(first_token), customer))
    if not matches:
        return None
    matches.sort(key=lambda pair: pair[0], reverse=True)
    return matches[0][1]


def find_product(normalized_text, products):
    candidates = []
    for product in products:
        pname = product.name.strip().lower()
        sku = product.sku.strip().lower()
        if sku and re.search(rf'\b{re.escape(sku)}\b', normalized_text):
            candidates.append((len(sku) + 10, product))
            continue
        if pname and re.search(rf'\b{re.escape(pname)}\b', normalized_text):
            candidates.append((len(pname), product))
            continue
        for token in pname.split():
            if len(token) >= 3 and re.search(rf'\b{re.escape(token)}\b', normalized_text):
                candidates.append((len(token), product))
                break
        for alias, english_terms in PRODUCT_ALIASES.items():
            if re.search(rf'\b{re.escape(alias)}\b', normalized_text):
                if any(term in pname for term in english_terms):
                    candidates.append((len(alias) + 1, product))
                    break
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def _format_decimal(amount):
    text = format(amount, 'f')
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return text


def parse_quantity(normalized_text, product):
    match = re.search(
        r'(\d+(?:\.\d+)?)\s*(kilo|kg|kilogram|gram|grams|gm|g|litre|liters|liter|litres|ml|l|pc|pcs|piece|pieces|packet|packets|pkt)?\b',
        normalized_text,
    )
    if not match:
        return None, ''
    try:
        amount = Decimal(match.group(1))
    except InvalidOperation:
        return None, ''
    if amount <= 0:
        return None, ''
    unit_word = (match.group(2) or '').lower()

    if product.unit == Product.Unit.KG:
        if unit_word in ('gram', 'grams', 'gm', 'g'):
            qty = int(amount)
            label = f'{qty} g'
        else:
            qty = int((amount * 1000).to_integral_value())
            label = f'{_format_decimal(amount)} kg'
    elif product.unit == Product.Unit.LITRE:
        if unit_word == 'ml':
            qty = int(amount)
            label = f'{qty} ml'
        else:
            qty = int((amount * 1000).to_integral_value())
            label = f'{_format_decimal(amount)} L'
    else:
        qty = int(amount)
        label = f'{qty} pc'
    return (qty if qty > 0 else None), label


def parse_amount_paise(normalized_text):
    match = re.search(r'(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d{1,2})?)\s*(?:rupaye|rupees|rupee|rs\.?|inr)?', normalized_text)
    if not match:
        return None
    try:
        rupees = Decimal(match.group(1))
    except InvalidOperation:
        return None
    if rupees <= 0:
        return None
    return int((rupees * 100).to_integral_value())


def detect_intent(normalized_text):
    if any(word in normalized_text for word in ('overdue', 'late payment', 'defaulter')):
        return 'overdue'
    if any(word in normalized_text for word in ('aaj', 'today')) and any(
        word in normalized_text for word in ('sale', 'bikri', 'sales', 'kamaai', 'kamai')
    ):
        return 'today_sales'
    if any(word in normalized_text for word in ('low stock', 'khatam', 'out of stock', 'kam stock')):
        return 'low_stock'
    if any(word in normalized_text for word in ('reminder', 'remind', 'yaad')):
        return 'reminder_draft'
    if any(word in normalized_text for word in ('mile', 'mila', 'paid', 'received', 'jama', 'payment mila')):
        return 'repayment'
    if any(word in normalized_text for word in ('stock add', 'add stock', 'stock update', 'restock', 'purchase')):
        return 'add_stock'
    if any(word in normalized_text for word in ('bill', 'invoice', 'banao', 'becho')):
        return 'create_bill'
    if any(word in normalized_text for word in ('udhari', 'baki', 'baaki', 'balance', 'due', 'khata')):
        return 'customer_balance'
    if any(word in normalized_text for word in ('rate', 'price', 'kitne ka', 'bhav', 'daam', 'cost')):
        return 'price_lookup'
    return 'help'


def parse_invoice_text(text, products):
    """Extract structured stock receipt items from pasted OCR/invoice text."""
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    parsed_items = []
    unmatched_lines = []

    for line in lines:
        norm = normalize_text(line)
        product = find_product(norm, products)
        if product is None:
            unmatched_lines.append(line)
            continue

        unit_cost_paise = 0
        rate_match = re.search(r'@\s*(?:₹|rs\.?)?\s*(\d+(?:\.\d{1,2})?)', line, re.IGNORECASE)
        if rate_match:
            try:
                unit_cost_paise = int((Decimal(rate_match.group(1)) * 100).to_integral_value())
            except InvalidOperation:
                unit_cost_paise = 0

        qty_part = normalize_text(line.split('@', 1)[0])
        # Avoid picking digits from the product SKU when parsing quantity.
        sku_lower = product.sku.lower()
        qty_part = qty_part.replace(sku_lower, ' ')
        qty, label = parse_quantity(qty_part, product)
        if not qty:
            unmatched_lines.append(line)
            continue

        parsed_items.append(
            {
                'product_id': product.id,
                'product_name': product.name,
                'sku': product.sku,
                'unit': product.unit,
                'quantity': qty,
                'quantity_label': label,
                'unit_cost_paise': unit_cost_paise,
            }
        )

    return parsed_items, unmatched_lines
