import asyncio
from typing import Any, Optional
import httpx


def is_valid_ean_upc(code: str) -> bool:
    digits = code.strip()
    if not digits.isdigit() or len(digits) not in (8, 12, 13, 14):
        return False
    check = int(digits[-1])
    body = digits[:-1]
    total = 0
    for idx, ch in enumerate(reversed(body)):
        weight = 3 if idx % 2 == 0 else 1
        total += int(ch) * weight
    expected = (10 - (total % 10)) % 10
    return check == expected


async def _fetch_open_facts(client: httpx.AsyncClient, base_url: str, barcode: str, source: str) -> Optional[dict[str, Any]]:
    try:
        resp = await client.get(
            f"{base_url}/api/v2/product/{barcode}.json",
            params={"fields": "product_name,product_name_es,brands,image_front_url,quantity"},
            headers={"User-Agent": "Home-Inventory/1.0 (self-hosted)"},
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if data.get("status") != 1 or not data.get("product"):
            return None
        prod = data["product"]
        name = prod.get("product_name_es") or prod.get("product_name") or ""
        brand = prod.get("brands") or ""
        if not name and not brand:
            return None
        return {
            "source": source,
            "barcode": barcode,
            "name": name.strip(),
            "brand": brand.split(",")[0].strip() if brand else None,
            "quantity_label": prod.get("quantity"),
            "image_url": prod.get("image_front_url"),
        }
    except Exception:
        return None


async def lookup_barcode_external(barcode: str) -> Optional[dict[str, Any]]:
    clean = barcode.strip()
    if not clean:
        return None
    async with httpx.AsyncClient(timeout=5.0) as client:
        results = await asyncio.gather(
            _fetch_open_facts(client, "https://world.openfoodfacts.org", clean, "openfoodfacts"),
            _fetch_open_facts(client, "https://world.openproductsfacts.org", clean, "openproductsfacts"),
        )
    for res in results:
        if res is not None:
            return res
    return None
