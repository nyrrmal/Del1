# report_network.py
import json
from datetime import datetime
from pathlib import Path

# Jag sätter sökvägarna här så att det är lätt att ändra filerna om det behövs.
JSON_PATH = Path("network_devices.json")
OUT_PATH  = Path("network_report.txt")

# Dessa värden använder jag för att avgöra vad som räknas som låg uptime,
# hög switch-användning och när en access point är "överbelastad"
THRESHOLD_UPTIME_LOW_DAYS   = 30
THRESHOLD_UPTIME_CRIT_DAYS  = 5
THRESHOLD_SWITCH_USAGE      = 80.0
THRESHOLD_AP_OVERLOAD       = 40

# Helper som räknar procent. Om y = 0 undviker jag fel genom att returnera 0.
def pct(x: int, y: int) -> float:
    return (x / y * 100.0) if y else 0.0

def divider(title: str = "") -> str:
    line = "=" * 80
    return f"\n{line}\n{title.center(80)}\n{line}\n"

# Försöker omvandla tid från ISO-format. Om det inte funkar visar jag bara originalet.
def parse_iso(s: str) -> str:
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(s)

# Försöker omvandla VLAN till ett heltal och kollar om det är inom ett rimligt intervall.
def normalize_vlan(v):
    """Return int VLAN in valid range or None."""
    try:
        n = int(str(v).strip())
        return n if 1 <= n <= 4094 else None
    except Exception:
        return None

# Räknar portanvändning på en switch, även om värden saknas.
def usage_pct_from_dev(dev):
    """Safe usage percent for a switch device dict."""
    p = dev.get("ports", {})
    try:
        used  = int(p.get("used", 0))
        total = int(p.get("total", 0))
    except Exception:
        used, total = 0, 0
    return pct(used, total)

# Läser in JSON-filen.
with open(JSON_PATH, "r", encoding="utf-8") as f:
    data = json.load(f)

# Hämtar huvudvärden från JSON-strukturen.
company      = data.get("company", "Okänt företag")
last_updated = parse_iso(data.get("last_updated", ""))
locations    = data.get("locations", [])

# Här skapar jag listor och räknare för att lagra information medan jag går igenom nätverket.
offline_devices = []         
warning_devices = []          
uptime_low      = []          
type_count      = {}          
all_vlans       = set()

# Variabler för att hålla koll på hur många switch-portar som används i hela nätet.
switch_ports_used_total  = 0
switch_ports_total_total = 0

# Här sparar jag statistik per site så att jag kan skriva ut det senare i rapporten.
site_overview = {}           
site_switch_usage = {}       
router_if_down = []          

# Lista där jag lägger routrar som har gränssnitt som är nere eller i standby.
for loc in locations:
    site    = loc.get("site", "Okänd site")
    devices = loc.get("devices", [])
    contact = loc.get("contact", "-")

 # Jag håller koll på antal online/offline/varning per site.
    online = offline = warning = 0

     # Om siten inte finns i dict ännu, skapa en plats för den.
    if site not in site_switch_usage:
        site_switch_usage[site] = {"switches": 0, "used": 0, "total": 0}

    for dev in devices:
        dtype  = dev.get("type", "unknown")
        status = dev.get("status", "unknown")
        try:
            uptime = int(dev.get("uptime_days", 0))
        except Exception:
            uptime = 0

# Räknar hur många enheter av varje typ det finns.
        type_count[dtype] = type_count.get(dtype, 0) + 1

# Grupperar enheter baserat på status.
        if status == "offline":
            offline += 1
            offline_devices.append((dev, site))
        elif status == "warning":
            warning += 1
            warning_devices.append((dev, site))
        elif status == "online":
            online += 1

   # Lägger till enheter med låg uptime i lista.
        if uptime < THRESHOLD_UPTIME_LOW_DAYS:
            uptime_low.append((dev, site))

       # Om enheten är en switch, hantera portdata och VLAN.
        if dtype == "switch":
            ports = dev.get("ports", {}) or {}
            try:
                used  = int(ports.get("used", 0))
                total = int(ports.get("total", 0))
            except Exception:
                used, total = 0, 0

# Uppdaterar totalsummering på nätverksnivå och per site.
            switch_ports_used_total  += used
            switch_ports_total_total += total

            site_switch_usage[site]["switches"] += 1
            site_switch_usage[site]["used"]     += used
            site_switch_usage[site]["total"]    += total

           # Markerar switchar som överstiger threshold-värdet. (>80)
            dev["high_usage"] = pct(used, total) > THRESHOLD_SWITCH_USAGE

            # Samlar VLAN som switchen är med i.
            for v in dev.get("vlans", []) or []:
                n = normalize_vlan(v)
                if n is not None:
                    all_vlans.add(n)

        # Om enheten inte är en switch men ändå har VLAN, tar jag med dem också.
        elif "vlans" in dev:
            for v in dev.get("vlans", []) or []:
                n = normalize_vlan(v)
                if n is not None:
                    all_vlans.add(n)

        # Kollar routrar för gränssnitt som inte är uppe.
        if dtype == "router":
            for iface in dev.get("interfaces", []) or []:
                if iface.get("status") in {"down", "standby"}:
                    router_if_down.append((dev, site, iface.get("name", "?")))

    site_overview[site] = {
        "total": len(devices),
        "online": online,
        "offline": offline,
        "warning": warning,
        "contact": contact
    }

# Sorterar listor för stabil och lättläst ordning.
offline_devices = sorted(offline_devices, key=lambda x: (x[1], x[0].get('hostname','')))
warning_devices = sorted(warning_devices, key=lambda x: (x[1], x[0].get('hostname','')))
router_if_down  = sorted(router_if_down,  key=lambda x: (x[1], x[0].get('hostname',''), x[2]))

# Kritiska switchar
critical_switches = []
for loc in locations:
    site = loc.get("site", "Okänd site")
    for dev in loc.get("devices", []):
        if dev.get("type") == "switch" and dev.get("high_usage"):
            critical_switches.append((dev, site))

# Bygger rapporten
lines = []
now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

lines.append(divider(f"NÄTVERKSRAPPORT - {company}"))
lines.append(f"Rapportdatum: {now_str}")
lines.append(f"Datauppdatering: {last_updated}")
lines.append("")

# Executive Summary
total_devices  = sum(type_count.values())
global_online  = sum(info["online"] for info in site_overview.values())
health_pct     = pct(global_online, total_devices)
high_usage_cnt = len(critical_switches)

lines.append("EXECUTIVE SUMMARY")
lines.append("-" * 70)
lines.append(f"KRITISKT: {len(offline_devices)} enheter offline")
lines.append(f"VARNING: {len(warning_devices)} enheter med varningsstatus")
lines.append(f"{len(uptime_low)} enheter med låg uptime (<{THRESHOLD_UPTIME_LOW_DAYS} dagar)")
lines.append(f"{high_usage_cnt} switchar har hög portanvändning (>{THRESHOLD_SWITCH_USAGE:.0f}%)")
if router_if_down:
    lines.append(f"{len(router_if_down)} routrar har gränssnitt i läge down/standby")
lines.append("")

# Nätverkets hälsa
lines.append("NÄTVERKETS HÄLSA")
lines.append("-" * 70)
lines.append(f"Uptime (online): {global_online}/{total_devices} = {health_pct:.1f}%")
lines.append(f"Statusfördelning: Online {global_online}, Warning {len(warning_devices)}, Offline {len(offline_devices)}")
lines.append("")

# Enheter med problem.
lines.append("ENHETER MED PROBLEM")
lines.append("-" * 70)

if offline_devices:
    lines.append("\nStatus: OFFLINE")
    for dev, site in offline_devices:
        lines.append(f"  {dev.get('hostname','?'):15} {dev.get('ip_address','-'):17} {dev.get('type','-'):14} {site}")

if warning_devices:
    lines.append("\nStatus: WARNING")
    for dev, site in warning_devices:
        try:
            up = int(dev.get("uptime_days", 0))
        except Exception:
            up = 0
        lines.append(f"  {dev.get('hostname','?'):15} {dev.get('ip_address','-'):17} {dev.get('type','-'):14} {site} (uptime: {up} dagar)")

if router_if_down:
    lines.append("\nRoutrar med interface down/standby")
    for dev, site, ifn in router_if_down:
        lines.append(f"  {dev.get('hostname','?'):15} {dev.get('ip_address','-'):17} router        {site} (IF: {ifn} down)")

lines.append("")

# Låg uptime
lines.append(f"ENHETER MED LÅG UPTIME (<{THRESHOLD_UPTIME_LOW_DAYS} dagar)")
lines.append("-" * 70)
for dev, site in sorted(uptime_low, key=lambda x: int(x[0].get("uptime_days", 0) or 0)):
    try:
        up = int(dev.get("uptime_days", 0))
    except Exception:
        up = 0
    flag = "KRITISKT" if up < THRESHOLD_UPTIME_CRIT_DAYS else ""
    lines.append(f"  {dev.get('hostname','?'):15} {up:>4} dagar  {flag:9}  {site}")
lines.append("")

# Stats per device type
lines.append("STATISTIK PER ENHETSTYP")
lines.append("-" * 70)
for t in sorted(type_count.keys()):
    c = type_count[t]
    off_c = sum(1 for d, _ in offline_devices if d.get("type") == t)
    lines.append(f"{t.capitalize():15}: {c:3} st ({off_c} offline)")
lines.append(f"TOTALT: {total_devices} enheter ({len(offline_devices)} offline)")
lines.append("")

# Portanvändning totalt
port_pct_total = pct(switch_ports_used_total, switch_ports_total_total)
lines.append("PORTANVÄNDNING SWITCHAR (TOTALT)")
lines.append("-" * 70)
lines.append(f"Totalt: {switch_ports_used_total}/{switch_ports_total_total} portar används ({port_pct_total:.1f}%)")
lines.append("")

# Per-site switch användning
if site_switch_usage:
    lines.append("PORTANVÄNDNING SWITCHAR (PER SITE)")
    lines.append("-" * 70)
    lines.append(f"{'Site':18} {'Switchar':>8}  {'Använt/Totalt':>15}  {'Användning':>11}")
    for site in sorted(site_switch_usage.keys()):
        b = site_switch_usage[site]
        s_cnt  = int(b["switches"])
        used   = int(b["used"])
        total  = int(b["total"])
        pp     = pct(used, total)
        warn   = "  ⚠" if pp > THRESHOLD_SWITCH_USAGE else ""
        lines.append(f"{site:18} {s_cnt:8d}  {used:4d}/{total:<8d}   {pp:6.1f}%{warn}")
    lines.append("")

# High-usage switches
if critical_switches:
    lines.append(f"SWITCHAR MED HÖG PORTANVÄNDNING (>{THRESHOLD_SWITCH_USAGE:.0f}%)")
    lines.append("-" * 70)
    for dev, site in sorted(critical_switches, key=lambda x: -usage_pct_from_dev(x[0])):
        ports   = dev.get("ports", {}) or {}
        used    = int(ports.get("used", 0))
        total   = int(ports.get("total", 0))
        percent = pct(used, total)
        lines.append(f"  {dev.get('hostname','?'):15} {used:2d}/{total:<3d}  {percent:5.1f}%   {site}")
    lines.append("")

# VLAN overview
lines.append("VLAN-ÖVERSIKT")
lines.append("-" * 70)
vlans_sorted = sorted(all_vlans)
lines.append(f"Totalt antal unika VLANs i nätverket: {len(vlans_sorted)} st")
if vlans_sorted:
    lines.append("VLANs: " + ", ".join(map(str, vlans_sorted)))
lines.append("")

# Site statistisk översikt
lines.append("STATISTIK PER SITE")
lines.append("-" * 70)
for site in sorted(site_overview.keys()):
    info = site_overview[site]
    lines.append(f"{site}:")
    lines.append(f"  Enheter: {info['total']} (Online: {info['online']}, Offline: {info['offline']}, Warning: {info['warning']})")
    lines.append(f"  Kontakt: {info['contact']}")
    lines.append("")
lines.append("")

# Här kollar jag hur många klienter (t.ex. laptops/mobiler) som är anslutna till varje access point.
# Sorterar dem efter flest klienter för att snabbt se om någon är överbelastad (> 40%).
aps = []
for loc in locations:
    for dev in loc.get("devices", []):
        if dev.get("type") == "access_point":
            try:
                aps.append((dev.get("hostname","?"), int(dev.get("connected_clients", 0))))
            except Exception:
                aps.append((dev.get("hostname","?"), 0))
aps_sorted = sorted(aps, key=lambda x: x[1], reverse=True)

lines.append("ACCESS POINTS - KLIENTÖVERSIKT (TOP 5)")
lines.append("-" * 70)
for name, clients in aps_sorted[:5]:
    mark = "Överbelastad" if clients > THRESHOLD_AP_OVERLOAD else ""
    lines.append(f"  {name:15} {clients:3} klienter  {mark}")
lines.append("")
lines.append("")

# Rekommendationer
lines.append("REKOMMENDATIONER")
lines.append("-" * 70)
if offline_devices:
    lines.append("AKUT: Undersök offline-enheter omgående")
if critical_switches:
    lines.append("KRITISKT: Switchar över hög belastning – planera port-/kapacitetsutökning")
if uptime_low:
    lines.append(f"Bevaka enheter med låg uptime (<{THRESHOLD_UPTIME_LOW_DAYS} d), särskilt <{THRESHOLD_UPTIME_CRIT_DAYS} d")
if router_if_down:
    lines.append("Verifiera routergränssnitt i down/standby – redundans eller fel?")
lines.append("Säkerställ balansering av AP-klienter (mål ≤ 35–40/Radio)")
lines.append("Överväg vendorstandardisering per site för enklare drift")
lines.append("")
lines.append(divider("RAPPORT SLUT"))

# Save (exakt filnamn per brief)
text = "\n".join(lines).replace("\n\n\n", "\n\n")
OUT_PATH.write_text(text, encoding="utf-8")
print(f"Rapport skapad: {OUT_PATH}")
