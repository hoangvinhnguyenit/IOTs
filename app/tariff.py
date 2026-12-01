"""Tiền điện sinh hoạt bậc thang (QĐ 2892/QĐ-BCT), một biểu giá cho mọi tháng.

Giá đổi thì chỉ cần sửa TIERS / VAT_PERCENT."""

# (số kWh tối đa của bậc, đồng/kWh chưa VAT); None = không giới hạn
TIERS = [(100, 1901), (100, 2289), (200, 2894), (300, 3456), (None, 3844)]
VAT_PERCENT = 10


def bill(kwh):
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
    pre_tax = round(subtotal)
    vat = round(pre_tax * VAT_PERCENT / 100)
    return {"kwh": kwh, "lines": lines, "pre_tax": pre_tax, "vat_rate": VAT_PERCENT,
            "vat": vat, "total": pre_tax + vat}
