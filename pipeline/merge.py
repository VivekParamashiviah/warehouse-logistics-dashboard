"""Combine form trucks with what the emails say. Writes loads.json and weeks.json (docs keyed by ISO week)."""
import json, re, sys, datetime as dt, os

D = sys.argv[1] if len(sys.argv) > 1 else "."
START = "2026-11-23"
load = lambda f: json.load(open(os.path.join(D, f))) if os.path.exists(os.path.join(D, f)) else []
form, cant, blue, carr = load("form_loads.json"), load("cantrina.json"), load("bluedot.json"), load("carriers.json")
changes = []

SITE = {"nashua": "Nashua", "cantrina": "Cantrina", "bluedot": "Blue Dot"}
DIRS = {"cantrina_to_nashua": ("cantrina", "nashua"), "nashua_to_cantrina": ("nashua", "cantrina"),
        "supplier_to_cantrina": ("supplier", "cantrina"), "cantrina_to_other": ("cantrina", "supplier"),
        "nashua_to_bluedot": ("nashua", "bluedot"), "bluedot_in": ("nashua", "bluedot"), "bluedot_out": ("bluedot", "customer")}


def tnorm(t):
    t = (t or "").strip()
    if not t or t.lower() in ("tbc", "tbd"):
        return ""
    if "window" in t.lower() or re.search(r"\d\s*-\s*\d", t) or "(" in t:
        return re.sub(r"\s*\(.*?\)", "", t).strip()
    m = re.match(r"(?i)(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?", t)
    if not m:
        return t
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower().replace(".", "")
    if not ap:
        ap = "pm" if (h <= 6 or h >= 12) else "am"
    if h > 12:
        h -= 12
    return f"{h}:{mi:02d} {ap.upper()}"


def trs(x):
    return {("TR-" + re.sub(r"\D", "", t)) for t in (x or []) if re.sub(r"\D", "", t)}


def rels(x):
    out = set()
    for r in x or []:
        n = r["n"] if isinstance(r, dict) else r
        out.add(re.sub(r"\D", "", str(n)))
    return out - {""}


def find(rec, date_keys=("pickup_date", "delivery_date")):
    """Best matching form truck: shared release first, then same TR on the same day, then same TR within 2 days."""
    r_rel, r_tr = rels(rec.get("releases")), trs(rec.get("tr"))
    if r_rel:
        hit = [l for l in loads if rels(l["releases"]) & r_rel]
        if hit:
            return hit
    dates = {rec.get(k) for k in date_keys if rec.get(k)}
    if r_tr:
        same = [l for l in loads if set(l["tr"]) & r_tr]
        exact = [l for l in same if {l["pickup_date"], l["delivery_date"]} & dates]
        if exact:
            return exact
        if same and not dates:
            return same
    for key in ("ghpo", "ghso"):
        vals = set(rec.get(key) or [])
        if vals:
            hit = [l for l in loads if set(l.get(key) or []) & vals]
            if hit:
                return hit
    return []


def note(l, text, at=None):
    ref = ", ".join(l["tr"] + l["ghpo"] + l["ghso"]) or l["id"]
    changes.append({"ref": ref, "text": text, "at": at or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})


loads = [l for l in form]
for l in loads:
    l.setdefault("pu_number", ""), l.setdefault("customer", "")

# ---- Cantrina emails: releases, appointments, item lists
def per_release_time(txt, n):
    m = re.search(r"([\d:]+\s*(?:[ap]\.?m\.?)?)\s*\(" + n + r"\)", txt or "", re.I)
    return m.group(1) if m else None


def split_records(c):
    """One record per active release; cancelled releases ride along on the record that replaced them."""
    rs = c.get("releases") or []
    act = [r for r in rs if (r.get("status") or "active") != "cancelled"]
    if len(act) <= 1:
        return [c]
    # Several releases but one time and no "TruckN" notes: add-on releases riding on the same truck.
    times = {per_release_time(c.get(k), re.sub(r"\D", "", str(r.get("n")))) for r in act for k in ("pickup_time", "delivery_time")} - {None}
    if not times and not any(re.search(r"truck\s*\d", r.get("note") or "", re.I) for r in act):
        return [c]
    out = []
    for i, r in enumerate(act):
        n = re.sub(r"\D", "", str(r.get("n")))
        x = dict(c)
        x["releases"] = [r] + [q for q in rs if q.get("status") == "cancelled" and n in (q.get("note") or "")]
        x["pickup_time"] = per_release_time(c.get("pickup_time"), n) or ("" if "(" in (c.get("pickup_time") or "") else c.get("pickup_time"))
        x["delivery_time"] = per_release_time(c.get("delivery_time"), n) or ("" if "(" in (c.get("delivery_time") or "") else c.get("delivery_time"))
        if i:
            x["items"], x["issues"] = [], []
        elif c.get("items"):
            x["issues"] = list(c.get("issues") or []) + ["Item list covers releases " + ", ".join(re.sub(r"\D", "", str(q.get("n"))) for q in act) + " together"]
        out.append(x)
    return out


def new_load(c, d):
    f, t = DIRS.get(c.get("direction"), ("cantrina", "nashua"))
    nid = c.get("id_pin") or "E-" + "-".join(sorted(trs(c.get("tr"))) or c.get("ghpo") or ["X"]) + "-" + "-".join(sorted(rels(c.get("releases")))) + "-" + d
    l = {"id": nid, "source": "email", "truck": "", "from": SITE.get(f, c.get("carrier_from") or "Supplier"), "to": SITE.get(t, "Other"),
         "from_full": "", "to_full": "", "from_site": f, "to_site": t,
         "pickup_date": c.get("pickup_date") or d, "pickup_time": "TBC", "delivery_date": c.get("delivery_date") or c.get("pickup_date") or d,
         "delivery_time": "", "tr": sorted(trs(c.get("tr"))), "ghpo": c.get("ghpo") or [], "ghso": [], "releases": [],
         "appt_number": "", "other_ref": [], "pallets": str(c.get("pallets") or ""), "temp": "", "reefer": "",
         "carrier": "", "notes": "", "requested_by": "", "submitted": "", "items": [],
         "flags": ["Found in email only; not on the request form"], "changes": [], "pu_number": "", "customer": ""}
    loads.append(l)
    return l


def apply(l, c, at, quiet=False):
    have = {r["n"]: r for r in l["releases"]}
    for r in c.get("releases") or []:
        n = re.sub(r"\D", "", str(r.get("n", "")))
        st = r.get("status") or "active"
        if not n:
            continue
        if n not in have:
            l["releases"].append({"n": n, "status": st, "note": r.get("note", "")})
            if not quiet:
                note(l, f"Release {n} {'added' if st == 'active' else 'cancelled'}" + (f" ({r['note']})" if r.get("note") else ""), at)
        elif st == "cancelled" and have[n]["status"] != "cancelled":
            have[n].update(status="cancelled", note=r.get("note", ""))
            note(l, f"Release {n} cancelled" + (f" ({r['note']})" if r.get("note") else ""), at)
    if c.get("appt_number") and not l["appt_number"]:
        l["appt_number"] = c["appt_number"]
    for k in ("pickup_time", "delivery_time"):
        et = tnorm(c.get(k))
        if not et:
            continue
        if not l[k] or l[k] == "TBC":
            l[k] = et
        elif et != l[k]:
            note(l, f"{'Pickup' if k == 'pickup_time' else 'Delivery'} time {l[k]} → {et} (email)", at)
            l[k] = et
    if c.get("carrier") and not l["carrier"]:
        l["carrier"] = c["carrier"]
    if c.get("items") and not l["items"]:
        l["items"] = c["items"]
    for iss in c.get("issues") or []:
        if iss not in l["flags"] and not iss.lower().startswith("truck "):
            l["flags"].append(iss)


for c0 in cant:
    for c in split_records(c0):
        d = c.get("pickup_date") or c.get("delivery_date") or ""
        if (d and d < START) or (not d and not (c.get("tr") or c.get("releases"))):
            continue
        at = c.get("last_email_utc")
        r_rel, r_tr = rels([r for r in c.get("releases") or [] if (r.get("status") or "active") != "cancelled"]), trs(c.get("tr"))
        target = next((l for l in loads if l["id"] == c.get("truck_id")), None) if c.get("truck_id") else None
        if r_rel and not target:
            hit = [l for l in loads if rels(l["releases"]) & r_rel]
            target = hit[0] if hit else None
        if not target and r_tr:
            same = [l for l in loads if set(l["tr"]) & r_tr]
            open_ = [l for l in same if not [r for r in l["releases"] if r["status"] != "cancelled"]]
            dated = [l for l in open_ if d in (l["pickup_date"], l["delivery_date"])] if d else open_
            target = (dated or open_ or [None])[0]
            if not target and not r_rel and same:
                # no release on the email: update the matching trucks of that day
                for l in [l for l in same if d in (l["pickup_date"], l["delivery_date"])] or same[:1]:
                    apply(l, c, at)
                continue
        if not target and r_tr and d and tnorm(c.get("pickup_time")) not in ("", "TBC"):
            # extra release, same TR, same day and same pickup time: an add-on on that truck, not a new truck
            pt = tnorm(c.get("pickup_time"))
            hit = [l for l in loads if set(l["tr"]) & r_tr and l["pickup_date"] == d and l["pickup_time"] == pt]
            target = hit[0] if hit else None
        if not target and c.get("ghpo"):
            hit = [l for l in loads if set(l["ghpo"]) & set(c["ghpo"])]
            target = hit[0] if hit else None
        if not target:
            if not d:
                continue
            target = new_load(c, d)
            apply(target, c, at, quiet=True)
            if c.get("carrier") and c.get("direction") == "supplier_to_cantrina":
                target["from"] = c["carrier"]
            continue
        apply(target, c, at)

# ---- Blue Dot movements
# Pickup-location rule from Vivek: Loblaws Cambridge, Ajax, Sharon and Boucherville ship from Nashua;
# only Loblaws West Coast (and XD) orders ship from Blue Dot. Boucherville is always Cargo County.
NASHUA_LOBLAW = re.compile(r"loblaw.*(cambridge|ajax|sharon|boucherville)|(cambridge|ajax|sharon|boucherville).*loblaw", re.I)
for b in blue:
    d = b.get("pickup_date") or b.get("delivery_date") or ""
    if not d or d < START:
        continue
    if b.get("kind") != "bluedot_in" and NASHUA_LOBLAW.search(" ".join(str(b.get(k) or "") for k in ("customer", "to"))):
        continue  # belongs to Nashua; it comes in through outbound.json
    inbound = b.get("kind") == "bluedot_in"
    key = "-".join(sorted(trs(b.get("tr"))) or b.get("ghso") or [b.get("pu_number") or ""])
    nid = ("BI-" if inbound else "BO-") + key + "-" + d
    if any(x["id"] == nid for x in loads):
        continue
    loads.append({"id": nid, "source": "email", "truck": "",
                  "from": "Nashua" if inbound else "Blue Dot", "to": "Blue Dot" if inbound else (b.get("customer") or b.get("to") or "Customer"),
                  "from_full": b.get("from", ""), "to_full": b.get("to", ""),
                  "from_site": "nashua" if inbound else "bluedot", "to_site": "bluedot" if inbound else "customer",
                  "pickup_date": b.get("pickup_date") or d, "pickup_time": tnorm(b.get("pickup_time")) or "TBC",
                  "delivery_date": b.get("delivery_date") or d, "delivery_time": tnorm(b.get("delivery_time")),
                  "tr": sorted(trs(b.get("tr"))), "ghpo": [], "ghso": b.get("ghso") or [], "releases": [],
                  "appt_number": b.get("appt_number") or "", "pu_number": b.get("pu_number") or "", "customer": b.get("customer") or "",
                  "other_ref": ["PO " + p for p in b.get("po") or []], "pallets": str(b.get("pallets") or ""),
                  "temp": "Chilled 1–4 °C" if inbound else "", "reefer": "", "carrier": b.get("carrier") or "",
                  "notes": b.get("status_note") or "", "requested_by": "", "submitted": "", "items": b.get("items") or [],
                  "flags": [], "changes": [], "due_src": "" if inbound or not b.get("delivery_date") else "email"})

# ---- Nashua direct-to-customer outbound (e.g. Loblaws Flow), from outbound.json
try:
    nout = load("outbound.json")
except FileNotFoundError:
    nout = []
for o in nout:
    d = o.get("pickup_date") or o.get("delivery_date") or ""
    if not d or d < START:
        continue
    nid = "NO-" + "-".join(o.get("ghso") or o.get("po") or ["X"]) + "-" + d
    if any(x["id"] == nid for x in loads):
        continue
    loads.append({"id": nid, "source": "email", "truck": "", "from": "Nashua", "to": o.get("customer") or "Customer",
                  "from_full": "Greenhouse Nashua", "to_full": o.get("customer") or "",
                  "from_site": "nashua", "to_site": "customer",
                  "pickup_date": d, "pickup_time": tnorm(o.get("pickup_time")) or "",
                  "delivery_date": o.get("delivery_date") or d, "delivery_time": tnorm(o.get("delivery_time")),
                  "tr": [], "ghpo": [], "ghso": o.get("ghso") or [], "releases": [],
                  "appt_number": o.get("appt_number") or "", "pu_number": "", "customer": o.get("customer") or "",
                  "other_ref": ["PO " + p for p in o.get("po") or []], "pallets": str(o.get("pallets") or ""),
                  "temp": "", "reefer": "", "carrier": o.get("carrier") or ("Cargo County" if "boucherville" in (o.get("customer") or "").lower() else ""),
                  "notes": o.get("notes") or "", "requested_by": "", "submitted": "", "items": o.get("items") or [],
                  "flags": list(o.get("flags") or []), "changes": [], "due_src": "email" if o.get("delivery_date") else ""})

# ---- Carrier assignments from Vivek's emails
for c in carr:
    if (c.get("date") or "9") < START or not c.get("carrier"):
        continue
    rec = dict(c, pickup_date=c.get("date"), releases=c.get("releases") or [])
    for l in find(rec):
        if not l["carrier"]:
            l["carrier"] = c["carrier"]
        elif l["carrier"].lower() != c["carrier"].lower():
            note(l, f"Carrier {l['carrier']} → {c['carrier']} (email)", c.get("sent_utc"))
            l["carrier"] = c["carrier"]
        if c.get("pu_number") and not l.get("pu_number") and l["from_site"] == "bluedot":
            l["pu_number"] = c["pu_number"]

# ---- Amazon FBA shipments from Nashua (amazon.json). Transfers, not customer orders: never on the Deliveries tab.
try:
    amz = load("amazon.json")
except FileNotFoundError:
    amz = []
for a in amz:
    tr = a.get("tr")
    if not tr:
        continue
    d = a.get("pickup_date") or ""
    if d and d < START:
        continue
    est = not d and bool(a.get("est_date"))
    if est:
        d = a["est_date"]
    dest = "Amazon " + ("USA" if (a.get("country") or "").upper().startswith("US") else "Canada") + (" " + a["fc"] if a.get("fc") else "")
    hits = [l for l in loads if tr in l["tr"] and l["from_site"] == "nashua"]
    if not hits:
        if not d:
            continue  # planned but no pickup date yet: listed in review instead
        hits = [{"id": "AZ-" + tr + "-" + (a.get("id_date") or d), "source": "email", "truck": "", "from": "Nashua", "to": dest,
                 "from_full": "Greenhouse Nashua", "to_full": a.get("fc_city") or "", "from_site": "nashua", "to_site": "amazon",
                 "pickup_date": d, "pickup_time": tnorm(a.get("pickup_time")) or "TBC",
                 "delivery_date": a.get("delivery_date") or d, "delivery_time": tnorm(a.get("delivery_time")),
                 "tr": [tr], "ghpo": [], "ghso": [], "releases": [], "appt_number": a.get("delivery_appt") or "",
                 "pu_number": "", "customer": "", "other_ref": [], "pallets": str(a.get("pallets") or ""), "temp": "",
                 "reefer": "", "carrier": a.get("carrier") or "", "notes": "", "requested_by": "", "submitted": "",
                 "items": [], "flags": [], "changes": []}]
        loads.append(hits[0])
    for l in hits:
        l["amazon"] = True
        if a.get("delivery_date"):
            l["delivery_date"] = a["delivery_date"]
            l["due_src"] = "email"
            if a.get("delivery_time"):
                l["delivery_time"] = tnorm(a["delivery_time"]) or a["delivery_time"]
        if l["to_site"] not in ("customer",):
            l["to"] = dest
            l["to_site"] = "amazon"
        refs = [x for x in (("FBA " + a["fba_id"]) if a.get("fba_id") else "", ("Amazon ref " + a["amazon_ref"]) if a.get("amazon_ref") else "") if x]
        l["other_ref"] = list(dict.fromkeys((l.get("other_ref") or []) + refs))
        if not l.get("carrier") and a.get("carrier"):
            l["carrier"] = a["carrier"]
        if a.get("status"):
            l["notes"] = ((l.get("notes") or "") + (" · " if l.get("notes") else "") + a["status"]).strip()
        if est:
            l["flags"].append("Pickup date not confirmed in email; showing Amazon production date")
        elif not a.get("pickup_confirmed") and not a.get("picked_up"):
            l["flags"].append("Amazon pickup not confirmed by the carrier yet")
        if re.search(r"fda|hold|customs", a.get("status") or "", re.I) and not re.search(r"may proceed|released|cleared|delivered|POD", a.get("status") or "", re.I):
            l["flags"].append("Amazon USA: " + a["status"])

# ---- Carrier Confirmation PDFs (sent to carriers): real customer name, PO, items, delivery date
PROV = re.compile(r"^(AB|BC|MB|NB|NL|NS|NT|NU|ON|PE|QC|SK|YT|[A-Z]{2}|Ontario|Quebec|Québec|British Columbia|Alberta|Manitoba|Saskatchewan|Nova Scotia|New Brunswick|New Jersey|New York|Illinois|California|Texas|Pennsylvania|Ohio|Georgia)\b", re.I)
CITY_FIX = {"Missisauga": "Mississauga", "Boilingbrook": "Bolingbrook"}
def conf_city(c):
    parts = [p.strip() for p in (c.get("consignee_address") or "").split(",") if p.strip()]
    for i, p in enumerate(parts):
        if i and PROV.match(p) and not re.search(r"\d", parts[i - 1]):
            return parts[i - 1]
    return "" if re.search(r"\d|unit|suite|box", c.get("consignee_city") or "", re.I) else (c.get("consignee_city") or "")
def ctime(x):
    """'APPT 5:30PM // CONF#6189243' -> ('5:30 PM', '6189243')"""
    x = x or ""
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([AaPp])\.?\s*[Mm]", x)
    t = f"{int(m.group(1))}:{m.group(2) or '00'} {m.group(3).upper()}M" if m else (tnorm(x) if re.fullmatch(r"[\d: ]+(AM|PM)?", x.strip(), re.I) else "")
    n = re.search(r"CONF(?:IRMATION)?\s*#?\s*:?\s*([A-Z0-9-]{4,})", x, re.I)
    return t, (n.group(1) if n else "")
def conf_name(c):
    n = re.sub(r"\s+CUSTOMER\b", "", (c.get("consignee") or "").strip()).strip()
    if not n.lower().startswith("air canada"):
        n = re.sub(r"\s+Canada\b", "", n).strip()
    n = re.sub(r"(?i)^unfi\s*-\s*east", "UNFI East", n)
    n = re.sub(r"\s*\((a )?div(ision)? of [^)]*\)", "", n, flags=re.I)
    n = re.sub(r"(?i)^loblaws\s*-\s*", "Loblaws ", n)
    n = re.sub(r"(?i)^pattison food group\b", "Pattison", n)
    addr = c.get("consignee_address") or ""
    if n.lower().startswith("greenhouse juice") and addr.lower().startswith("trademark"):
        n = "Trademark"
    if n.isupper() and len(n) > 4 and not n.startswith("UNFI"):
        n = n.title().replace("Tiktok", "TikTok")
    city = conf_city(c).strip().title()
    city = CITY_FIX.get(city, city)
    return (n + (" " + city if city and city.lower() not in n.lower() else "")).strip()
try:
    confs = load("confirmations.json")
except FileNotFoundError:
    confs = []
for c in confs:
    g = c.get("ghso")
    if not g:
        continue
    name = conf_name(c)
    hits = [l for l in loads if g in l["ghso"]]
    if not hits:
        d = c.get("pickup_date") or c.get("delivery_date") or ""
        if not d or d < START:
            continue
        shipper = (c.get("shipper") or "").lower()
        fs = "bluedot" if "blue dot" in shipper or "bluedot" in shipper else "nashua"
        if NASHUA_LOBLAW.search(name):
            fs = "nashua"
        # an email-only truck with no order number, same customer and day, is this order
        brand = (name.split(" ") or [""])[0].lower()
        same = [l for l in loads if l["to_site"] == "customer" and l["from_site"] == fs and not l["tr"]
                and (not l["ghso"] or l.get("_cg")) and d in (l["pickup_date"], l["delivery_date"])
                and brand and (l.get("customer") or l["to"]).lower().startswith(brand)]
        if same:
            same[0]["ghso"].append(g)
            same[0]["_cg"] = same[0]["_cnset"] = True
            hits = same[:1]
    if not hits:
        l = {"id": ("BO-" if fs == "bluedot" else "NO-") + g + "-" + d, "source": "email", "truck": "",
             "from": SITE[fs], "to": name or "Customer", "from_full": c.get("shipper") or "", "to_full": c.get("consignee_address") or "",
             "from_site": fs, "to_site": "customer", "pickup_date": d, "pickup_time": ctime(c.get("pickup_time"))[0],
             "delivery_date": c.get("delivery_date") or d, "delivery_time": ctime(c.get("delivery_time"))[0],
             "tr": [], "ghpo": [], "ghso": [g], "releases": [], "appt_number": "", "pu_number": "", "customer": name,
             "other_ref": [], "pallets": "", "temp": "", "reefer": "", "carrier": "", "notes": "", "requested_by": "",
             "submitted": "", "items": [], "flags": [] if c.get("pickup_date") else ["Pickup date not confirmed in email; showing delivery date"],
             "changes": []}
        loads.append(l)
        hits = [l]
    for l in hits:
        l.setdefault("_cn", [])
        if name and name not in l["_cn"]:
            l["_cn"].append(name)
        if l["_cn"] and (not l.get("customer") or l.get("_cnset") or l["to"] in ("Customer", "Other", "")):
            first = l["_cn"][0].split(" ")[0]
            joined = l["_cn"][0] + "".join(" + " + (n[len(first) + 1:] if n.startswith(first + " ") else n) for n in l["_cn"][1:])
            l["customer"], l["_cnset"] = joined, True
            if l["to_site"] == "customer":
                l["to"] = joined
        if c.get("consignee_address") and not l.get("to_full"):
            l["to_full"] = c["consignee_address"]
        if c.get("po") and ("PO " + c["po"]) not in l["other_ref"]:
            l["other_ref"].append("PO " + c["po"])
        if c.get("items") and (not l["items"] or l.get("_ci")):
            l["items"] = l["items"] + [dict(i, desc=(i.get("desc") or "") + ("  (" + g + ")" if len(l["ghso"]) > 1 else "")) for i in c["items"]]
            l["_ci"] = True
        if not l["temp"] and c.get("temp"):
            l["temp"] = c["temp"]
        if c.get("carrier") and not re.search(r"[A-Za-z]", c["carrier"]):
            c["carrier"] = ""
        c["carrier"] = re.sub(r"(?i)^speedee transport$", "Speedee", c.get("carrier") or "")
        if not l["carrier"] and c.get("carrier"):
            l["carrier"] = c["carrier"]
        if c.get("delivery_date"):
            # the carrier confirmation is the due date sent to the carrier; a later email with an appointment wins
            if l.get("due_src") != "email" or not l.get("delivery_time"):
                if l["delivery_date"] != c["delivery_date"] and l.get("due_src") == "email":
                    l["flags"].append(f"Due date differs: email says {l['delivery_date']}, carrier confirmation says {c['delivery_date']}")
                l["delivery_date"] = c["delivery_date"]
            l["due_src"] = "confirmation"
            dtm, dconf = ctime(c.get("delivery_time"))
            if dtm and not l.get("delivery_time"):
                l["delivery_time"] = dtm
            if dconf and not l.get("appt_number"):
                l["appt_number"] = dconf
        if c.get("check"):
            l["flags"].append("Confirmation: " + c["check"])

# ---- pickup dates found by searching the mailbox for each order number (pickups.json, keyed by GHSO)
#      Fills in the real pickup day for orders that only had a delivery date. Ids are kept as they are,
#      so ticks and edits people made stay attached.
try:
    picks = load("pickups.json")
except FileNotFoundError:
    picks = {}
if isinstance(picks, list):
    picks = {p["ghso"]: p for p in picks if p.get("ghso")}
for l in loads:
    hit = next((picks[g] for g in l["ghso"] if g in picks), None)
    if not hit or not hit.get("pickup_date"):
        continue
    old = l["pickup_date"]
    l["pickup_date"] = hit["pickup_date"]
    if hit.get("pickup_time"):
        l["pickup_time"] = tnorm(hit["pickup_time"]) or hit["pickup_time"]
    elif old != hit["pickup_date"]:
        l["pickup_time"] = "TBC"
    if hit.get("pu_number") and not l.get("pu_number"):
        l["pu_number"] = hit["pu_number"]
    if hit.get("carrier") and not l.get("carrier"):
        l["carrier"] = hit["carrier"]
    l["flags"] = [f for f in l["flags"] if not re.search(r"pickup date not confirmed", f, re.I)]
    src = hit.get("source") or "email"
    l["notes"] = ((l.get("notes") or "") + (" · " if l.get("notes") else "") + f"Pickup {hit['pickup_date']} per {src}").strip()

# ---- appointments read from emails (appts.json, one record per order: GHSO, TR, GHPO or Cantrina release)
#      {"key","pu_status":"booked|requested","pu_date","pu_time","pu_appt","del_status":"booked|requested",
#       "del_date","del_time","del_appt","source","email_utc"}. Booked values fill the truck; "requested" shows "APPT requested".
try:
    appts = load("appts.json")
except FileNotFoundError:
    appts = []
akey = {}
for a in appts if isinstance(appts, list) else []:
    if a.get("key"):
        akey[str(a["key"]).strip().upper()] = a
for l in loads:
    keys = [str(x).upper() for x in (l["ghso"] + l["tr"] + l["ghpo"] + [r["n"] for r in l["releases"] if r.get("status") != "cancelled"] + ([l["pu_number"]] if l.get("pu_number") else []))]
    hit = next((akey[k] for k in keys if k in akey), None)
    if not hit:
        continue
    if hit.get("pu_status") == "booked":
        if hit.get("pu_date") and hit["pu_date"] != l["pickup_date"] and not l["id"].startswith("F"):
            l["pickup_date"] = hit["pu_date"]
        if hit.get("pu_time"):
            l["pickup_time"] = tnorm(hit["pu_time"]) or hit["pu_time"]
        if hit.get("pu_appt"):
            l["pu_appt_no"] = hit["pu_appt"]
        l["flags"] = [f for f in l["flags"] if not re.search(r"pickup (date )?not confirmed", f, re.I)]
    elif hit.get("pu_status") == "requested" and not (l.get("pickup_time") and l["pickup_time"] != "TBC"):
        l["pu_appt"] = "requested"
    if hit.get("del_status") == "booked":
        if hit.get("del_date"):
            l["delivery_date"] = hit["del_date"]
        if hit.get("del_time"):
            l["delivery_time"] = tnorm(hit["del_time"]) or hit["del_time"]
        if hit.get("del_appt"):
            l["appt_number"] = hit["del_appt"]
        l["del_appt"] = "booked"
        l["flags"] = [f for f in l["flags"] if not re.search(r"no delivery appointment", f, re.I)]
    elif hit.get("del_status") == "requested" and not l.get("delivery_time"):
        l["del_appt"] = "requested"
        if hit.get("del_date") and not l.get("delivery_date"):
            l["delivery_date"] = hit["del_date"]

# ---- flags that need a person
for l in loads:
    if l["to_site"] == "customer" and re.search(r"greenhouse|nashua", l.get("to") or "", re.I) and not re.search(r"trademark|usa", l.get("to") or "", re.I):
        l["to_site"], l["to"] = "nashua", "Nashua"  # returns to our own warehouse are transfers, not customer deliveries
    if l.get("delivery_date") and l["pickup_date"] and l["delivery_date"] < l["pickup_date"]:
        l["flags"].append(f"Check date: due {l['delivery_date']} is before pickup {l['pickup_date']}")
    for k in ("_cn", "_cnset", "_ci", "_cg"):
        l.pop(k, None)
    l["releases"] = [r for r in l["releases"] if r.get("n")]
    if l["to_site"] == "nashua" and l["from_site"] == "cantrina" and not [r for r in l["releases"] if r["status"] != "cancelled"] \
            and l["pickup_date"] >= dt.date.today().isoformat():
        l["flags"].append("No Cantrina release number yet")
    if any(r["status"] != "cancelled" for r in l["releases"]):
        l["flags"] = [f for f in l["flags"] if not f.startswith("Possible duplicate")]
    l["flags"] = list(dict.fromkeys(l["flags"]))


# ---- one line per truck: number trucks that share a TR (same route) as "1 of 2", "2 of 2"
def _mins(t):
    m = re.search(r"(\d+):(\d+)\s*(AM|PM)", t or "")
    return 9999 if not m else (int(m.group(1)) % 12 + (12 if m.group(3) == "PM" else 0)) * 60 + int(m.group(2))
groups = {}
for l in loads:
    if len(l["tr"]) == 1:
        groups.setdefault((l["tr"][0], l["from_site"], l["to_site"]), []).append(l)
for g in groups.values():
    if len(g) == 1:
        g[0]["truck"] = ""
        continue
    g.sort(key=lambda l: (l["pickup_date"], _mins(l["pickup_time"]), l["id"]))
    for i, l in enumerate(g, 1):
        l["truck"] = f"{i} of {len(g)}"

seen_ids = {}
for l in loads:
    k = l["id"]
    seen_ids[k] = seen_ids.get(k, 0) + 1
    if seen_ids[k] > 1:
        l["id"] = f"{k}-{seen_ids[k]}"


def wk(l):
    d = min(x for x in (l["pickup_date"], l["delivery_date"]) if x)
    y, w, _ = dt.date.fromisoformat(d).isocalendar()
    return f"{y}-W{w:02d}"


weeks = {}
for l in sorted(loads, key=lambda x: (x["pickup_date"], x["id"])):
    weeks.setdefault(wk(l), []).append(l)
json.dump(loads, open(os.path.join(D, "loads.json"), "w"), indent=1)
json.dump(weeks, open(os.path.join(D, "weeks.json"), "w"))
json.dump(changes, open(os.path.join(D, "changes.json"), "w"), indent=1)
print(len(loads), "trucks;", {k: len(v) for k, v in weeks.items()}, ";", len(changes), "changes")


def compact(o):
    if isinstance(o, dict):
        return {k: compact(v) for k, v in o.items() if v not in ("", [], {}, None) and k not in ("from_full", "to_full", "submitted", "form_id", "changes", "source")}
    if isinstance(o, list):
        return [compact(x) for x in o]
    return o


json.dump({k: {"loads": compact(v)} for k, v in weeks.items()}, open(os.path.join(D, "weeks_compact.json"), "w"), separators=(",", ":"), ensure_ascii=False)
# the page reads this file: one truck per line, sorted by date
allc = [compact(l) for k in sorted(weeks) for l in weeks[k]]
os.makedirs(os.path.join(D, "data"), exist_ok=True)
with open(os.path.join(D, "data", "loads.json"), "w") as fh:
    fh.write("[\n" + ",\n".join(json.dumps(l, ensure_ascii=False, separators=(",", ":")) for l in allc) + "\n]\n")
