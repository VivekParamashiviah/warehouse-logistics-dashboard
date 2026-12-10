"""Turn the Owner Operator Logistics Request Form (sheet 'Current') into one record per truck."""
import json, re, sys, datetime as dt
import openpyxl

START = dt.date(2026, 11, 23)


def to_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if not v:
        return None
    s = str(v).strip()
    for f in ("%Y/%m/%d", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def split_multi(v):
    """'21/ 19/12' or '22 & 25' or '10/12/2PM' -> list of parts."""
    if v is None:
        return []
    s = str(v).strip()
    if not s:
        return []
    return [p.strip() for p in re.split(r"\s*(?:/|&|,)\s*", s) if p.strip()]


def norm_time(t):
    """Free-text time -> '9:30 AM' or 'TBC'. Bare hours 1-6 are afternoon."""
    if t is None:
        return "TBC"
    s = str(t).strip().lower().replace("@", "").replace(".", ":", 1) if t else ""
    s = s.rstrip(".").strip()
    if not s or "tbc" in s or "opens" in s or "after" in s:
        return "TBC" if not s or "tbc" in s else str(t).strip()
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s)
    if not m:
        return str(t).strip()
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap is None:
        ap = "pm" if (h <= 6 or h == 12) else "am"
    if h > 12:
        h -= 12
        ap = "pm"
    return f"{h}:{mi:02d} {ap.upper()}"


def refs(*vals):
    txt = " ".join(str(v) for v in vals if v)
    tr = sorted({"TR-" + n for n in re.findall(r"(?i)(?:tr-?\s*|#|^|\s)(4\d{4})\b", txt)})
    ghpo = sorted({"GHPO-" + n for n in re.findall(r"(?i)GHPO-?\s*(\d{5})", txt)})
    return tr, ghpo


def site_of(loc):
    l = (loc or "").lower()
    if "nashua" in l:
        return "nashua"
    if "blue" in l and "dot" in l:
        return "bluedot"
    if "cantrina" in l:
        return "cantrina"
    return "supplier"


def short_loc(loc):
    l = (loc or "").strip()
    s = site_of(l)
    return {"nashua": "Nashua", "bluedot": "Blue Dot", "cantrina": "Cantrina"}.get(s, re.split(r"[|,]", l)[0].strip()[:60])


def main(path, out):
    ws = openpyxl.load_workbook(path, data_only=True)["Current"]
    rows = list(ws.iter_rows(values_only=True))
    hdr = [str(h).strip() if h else "" for h in rows[0]]
    col = {h: i for i, h in enumerate(hdr)}
    g = lambda r, name: r[col[name]]
    loads, seen = [], {}
    for r in rows[1:]:
        if not r or r[0] is None:
            continue
        pdate, ddate = to_date(g(r, "Pickup Date")), to_date(g(r, "Delivery Date"))
        key_dates = [d for d in (pdate, ddate) if d]
        if not key_dates or max(key_dates) < START:
            continue
        submitted = g(r, "Completion time")
        sub_d = to_date(submitted) if not isinstance(submitted, dt.datetime) else submitted.date()
        frm, to = g(r, "Pickup Location"), g(r, "Delivery Location")
        ext, internal = g(r, "External Appointment Number"), g(r, "Internal Greenhouse Reference Number")
        tr, ghpo = refs(internal, ext)
        releases = sorted(set(re.findall(r"\b(10\d{4})\b", str(ext or ""))), key=str(ext).find)
        appt_nos = re.findall(r"(?i)\bGH\d{7,}\b", str(ext or ""))
        other_ref = [] if (releases or appt_nos or tr or ghpo) else [s for s in [str(ext or "").strip()] if s and s.lower() not in ("tbc", "rush appt")]
        pallets = split_multi(g(r, "Number of Pallets"))
        ptimes = split_multi(g(r, "Time of the Pickup Appointment"))
        dtimes = split_multi(g(r, "Time of the Delivery Appointment"))
        notes = (g(r, "Notes or Other Relevant Information") or "").strip()
        m = re.search(r"x?\s*(\d)\s*(?:x\s*)?trucks?", notes.lower())
        n = max(len(pallets), int(m.group(1)) if m else 1, 1)
        flags = []
        if pdate and ddate and ddate < pdate:
            flags.append(f"Check date: form says delivery {ddate:%b %-d}, before pickup {pdate:%b %-d}; showing it on {pdate:%b %-d}")
            ddate = pdate
        if pdate and sub_d and pdate < sub_d - dt.timedelta(days=1):
            flags.append(f"Check date: pickup {pdate:%b %-d} is before the form was sent ({sub_d:%b %-d})")
        fs, ts = site_of(frm), site_of(to)
        for i in range(n):
            pick = lambda lst: (lst[i] if i < len(lst) else (lst[0] if len(lst) == 1 else ""))
            rel = releases[i] if i < len(releases) else ""
            rec = {
                "id": f"F{r[0]}-{i+1}" if n > 1 else f"F{r[0]}",
                "source": "form",
                "form_id": r[0],
                "truck": f"{i+1} of {n}" if n > 1 else "",
                "from": short_loc(frm), "to": short_loc(to),
                "from_full": str(frm or "").strip(), "to_full": str(to or "").strip(),
                "from_site": fs, "to_site": ts,
                "pickup_date": pdate.isoformat() if pdate else "",
                "pickup_time": norm_time(pick(ptimes)) if ptimes else "TBC",
                "delivery_date": (ddate or pdate).isoformat() if (ddate or pdate) else "",
                "delivery_time": norm_time(pick(dtimes)) if dtimes and "opendock" not in str(dtimes) else ("" if not dtimes else "Book on OpenDock"),
                "tr": tr, "ghpo": ghpo, "ghso": [],
                "releases": [{"n": x, "status": "active"} for x in (releases if n == 1 else ([rel] if rel else []))],
                "appt_number": appt_nos[0] if appt_nos else "",
                "other_ref": other_ref,
                "pallets": pick(pallets),
                "temp": (g(r, "Storage Conditions") or "").strip(),
                "reefer": str(g(r, "Reefer Temperature") or "").strip(),
                "carrier": (g(r, "Carrier") or "").strip(),
                "notes": notes,
                "requested_by": (g(r, "Name") or "").strip().title(),
                "submitted": submitted.isoformat() if isinstance(submitted, dt.datetime) else str(submitted or ""),
                "items": [], "flags": list(flags), "changes": [],
            }
            k = (tuple(tr), tuple(releases), rec["pickup_date"], rec["truck"])
            if k in seen and (tr or releases):
                prev = seen[k]
                rec["flags"].append(f"Form sent twice (row {prev['form_id']} and {r[0]}); using the later one")
                loads.remove(prev)
            seen[k] = rec
            loads.append(rec)
    # Same transfer, same day, one row without a release and a later one with it: likely a resend.
    for a in loads:
        for b in loads:
            if a is not b and a["tr"] and a["tr"] == b["tr"] and a["pickup_date"] == b["pickup_date"] \
                    and not a["truck"] and not b["truck"] and not a["releases"] and b["releases"] and a["form_id"] < b["form_id"]:
                a["flags"].append(f"Possible duplicate of form row {b['form_id']} (same transfer and day)")
    json.dump(loads, open(out, "w"), indent=1, default=str)
    print(len(loads), "trucks from form")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
