"""Tiền điện sinh hoạt bậc thang (QĐ 2892/QĐ-BCT, áp dụng từ 01/11/2026).

Giá đổi thì chỉ cần sửa TIERS / vat_rate."""
from datetime import date

# (số kWh tối đa của bậc, đồng/kWh chưa VAT); None = không giới hạn
TIERS = [(100, 1901), (100, 2289), (200, 2894), (300, 3456), (None, 3844)]
EFFECTIVE = date(2026, 11, 1)


def vat_rate(month):
    """8% đến hết 31/12/2026 (NQ 204/2025/QH15), sau đó 10%."""
    return 0.08 if month <= date(2026, 12, 31) else 0.10


def bill(kwh, month):
    """Tiền điện của MỘT tháng. Mỗi phần sản lượng tính theo giá bậc của nó."""
    left, lines, subtotal = max(kwh, 0), [], 0.0
    for number, (size, price) in enumerate(TIERS, 1):
        used = left if size is None else min(left, size)
        if used <= 0:
            break
        amount = used * price
        lines.append({"tier": number, "kwh": used, "price": price, "amount": amount})
        subtotal += amount
        left -= used
    rate = vat_rate(month)
    pre_tax = round(subtotal)
    vat = round(pre_tax * rate)
    return {"kwh": kwh, "lines": lines, "pre_tax": pre_tax, "vat_rate": round(rate * 100),
            "vat": vat, "total": pre_tax + vat, "estimated": month < EFFECTIVE}
