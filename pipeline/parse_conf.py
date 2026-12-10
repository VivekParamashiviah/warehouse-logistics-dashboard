"""Read Greenhouse "Carrier Confirmation" PDFs (one per GHSO) into confirmations.json.

Usage: python3 -I parse_conf.py <folder with PDFs> <out.json>
Each record: ghso, po, ship_date, carrier, shipper, shipper_city, consignee, consignee_city,
consignee_address, delivery_date, delivery_time, pickup_date, pickup_time, total_cases, temp, items[].
"""
import json, os, re, subprocess, sys


def text(pdf):
    return subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True, check=True).stdout


def field(block, name):
    m = re.search(r"^\s*" + re.escape(name) + r"[ \t]+(\S.*)$", block, re.M)
    return m.group(1).strip() if m else ""


def city(addr):
    # "100 Nordeagle Avenue, Whitby, ON L1N 9S1, Canada" -> "Whitby"
    parts = [p.strip() for p in addr.split(",")]
    return parts[1] if len(parts) >= 3 else ""


def parse(t):
    g = re.search(r"Internal Reference #:\s*(GHSO-\d+)", t)
    if not g:
        return None
    pick = t.split("PICKUP / SHIPPER", 1)[-1].split("DELIVERY / CONSIGNEE", 1)[0]
    dele = t.split("DELIVERY / CONSIGNEE", 1)[-1].split("FREIGHT DETAILS", 1)[0]
    items = []
    tail = t.split("ITEMIZED SHIPMENT CONTENTS", 1)[-1].split("FREIGHT RATE", 1)[0]
    lines = tail.splitlines()
    sku_re = re.compile(r"\s*[A-Z]{2}\d{5}-\d{2}\b")
    for k, line in enumerate(lines):
        m = re.match(r"\s*([A-Z]{2}\d{5}-\d{2})\s+(.*?)\s{2,}([\d,]+)\s+(\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})?", line)
        if m:
            it = {"sku": m.group(1), "desc": m.group(2).strip(), "qty": int(m.group(3).replace(",", "")), "uom": "Cases"}
            if m.group(4):
                it["expiry"] = m.group(4)
            if not it["desc"]:  # description wrapped onto the lines above and below
                prev = lines[k - 1].strip() if k and not sku_re.match(lines[k - 1]) else ""
                nxt = lines[k + 1].strip() if k + 1 < len(lines) and not sku_re.match(lines[k + 1]) and not lines[k + 1].strip().startswith("Total") else ""
                it["desc"] = " ".join(x for x in (prev, nxt) if x)
            items.append(it)
    tc = re.search(r"Total Cases\s+([\d,]+)", t)
    temp = field(t, "Temperature Requirements")
    m = re.search(r"(\d+)\s*[–-]\s*(\d+)\s*°C", temp)
    return {
        "ghso": g.group(1),
        "po": (re.search(r"PO Number:\s*(\S+)", t) or [None, ""])[1],
        "ship_date": (re.search(r"Ship Date:\s*(\S+)", t) or [None, ""])[1],
        "carrier": (re.search(r"Carrier Name:\s*(.+?)\s{2,}", t) or [None, ""])[1].strip(),
        "shipper": field(pick, "Company Name"),
        "shipper_city": city(field(pick, "Address")),
        "pickup_date": field(pick, "Pickup Date"),
        "pickup_time": field(pick, "Pickup Time / Appt#"),
        "consignee": field(dele, "Company Name"),
        "consignee_address": field(dele, "Address"),
        "consignee_city": city(field(dele, "Address")),
        "delivery_date": field(dele, "Delivery Date"),
        "delivery_time": field(dele, "Delivery Time / Appt#"),
        "total_cases": int(tc.group(1).replace(",", "")) if tc else None,
        "temp": f"Chilled {m.group(1)}–{m.group(2)} °C" if m else "",
        "items": items,
        "check": "" if not tc or sum(i["qty"] for i in items) == int(tc.group(1).replace(",", "")) else
                 f"Item lines add up to {sum(i['qty'] for i in items)} cases, the confirmation says {tc.group(1)}",
    }


if __name__ == "__main__":
    src, out = sys.argv[1], sys.argv[2]
    recs = {}
    for f in sorted(os.listdir(src)):
        if f.lower().endswith(".pdf"):
            r = parse(text(os.path.join(src, f)))
            if r:
                recs[r["ghso"]] = r
    json.dump(sorted(recs.values(), key=lambda r: r["ghso"]), open(out, "w"), indent=1, ensure_ascii=False)
    print(len(recs), "carrier confirmations")
