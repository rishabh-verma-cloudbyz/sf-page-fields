#!/usr/bin/env python3
"""
sf_page_fields.py - list every field placed on a Salesforce Lightning record page
(or classic page layout), with tab, section, page behaviour, visibility rules,
data type, picklist values, formulas and lookup targets.

Guided steps:
  1. Authenticate with an org (pick a connected one or log in)
  2. Pick the object
  3. Pick the record page (or a page layout)
  4. Read where each field is placed on it
  5. Describe each field and print the result

Read-only: it only runs queries, describes and `sf org login`. Nothing in the org
is changed. Needs Python 3.8+ and the Salesforce CLI (`sf`) on PATH.

  python3 sf_page_fields.py         opens the tool in your browser (local only)
  python3 sf_page_fields.py --cli   runs the same steps in the terminal
"""
import base64
import http.server
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import webbrowser
import zipfile
from xml.sax.saxutils import escape as xml_escape

SF = shutil.which("sf")
ENV = dict(os.environ, SF_DISABLE_AUTOUPDATE="true", SF_AUTOUPDATE_DISABLE="true")


class SfError(Exception):
    pass


def sf(*args):
    """Run an sf command with --json and return its 'result'."""
    p = subprocess.run([SF, *args, "--json"], capture_output=True, env=ENV,
                       encoding="utf-8", errors="replace")
    try:
        out = json.loads(p.stdout)
    except ValueError:
        raise SfError((p.stderr or p.stdout).strip() or "sf returned no output")
    if out.get("status", 0) != 0:
        raise SfError(out.get("message") or out.get("name") or "sf command failed")
    return out["result"]


def query(org, soql, tooling=False):
    args = ["data", "query", "-o", org, "-q", soql]
    if tooling:
        args.append("--use-tooling-api")
    return sf(*args)["records"]


def step(n, title):
    print(f"\n=== Step {n}: {title} ===")


def ask(prompt):
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        sys.exit(0)


def choose(items, prompt, extra=None):
    """Print a numbered list and return the chosen item, or the extra key typed."""
    for i, label in enumerate(items, 1):
        print(f"  {i:>3}. {label}")
    while True:
        a = ask(prompt)
        if extra and a.lower() in extra:
            return a.lower()
        if a.isdigit() and 1 <= int(a) <= len(items):
            return int(a) - 1
        print("  Please type one of the numbers shown" + (f" or {'/'.join(extra)}" if extra else "") + ".")


# ---------------------------------------------------------------- step 1: org

def login():
    print("\nWhere do you log in?")
    kinds = ["Production / Developer Edition (login.salesforce.com)",
             "Sandbox (test.salesforce.com)",
             "My Domain URL (e.g. https://mycompany--dev.sandbox.my.salesforce.com)"]
    k = choose(kinds, "Choose: ")
    url = ["https://login.salesforce.com", "https://test.salesforce.com", None][k]
    if url is None:
        url = ask("My Domain URL: ").rstrip("/")
        if not url.startswith("http"):
            url = "https://" + url
    alias = ask("Alias to save this org under (e.g. mydev): ") or "pagefields"
    print("A browser window will open. Log in there, then come back here.")
    rc = subprocess.run([SF, "org", "login", "web", "--alias", alias, "--instance-url", url], env=ENV).returncode
    if rc != 0:
        print("Login did not finish.")
        return None
    return alias


def connected_orgs():
    orgs, seen = [], set()
    for group in sf("org", "list").values():
        for o in group if isinstance(group, list) else []:
            if o.get("username") not in seen:
                seen.add(o.get("username"))
                orgs.append(o)
    return orgs


def pick_org():
    step(1, "Authenticate with the org")
    while True:
        orgs = connected_orgs()
        if orgs:
            print("Orgs this computer is already connected to:")
            labels = [f"{o.get('alias') or '-':<16} {o['username']:<45} {o.get('connectedStatus', '')}" for o in orgs]
            a = choose(labels, "Pick a number, or type n to log in to a new org: ", extra=["n"])
        else:
            print("No orgs connected on this computer yet.")
            a = "n"
        org = login() if a == "n" else (orgs[a].get("alias") or orgs[a]["username"])
        if not org:
            continue
        try:
            info = sf("org", "display", "-o", org)
            print(f"Connected: {info.get('username')} at {info.get('instanceUrl')}")
            return org
        except SfError as e:
            print(f"Could not connect to {org}: {e}\nThe session may have expired: log in again.")


# ------------------------------------------------------------- step 2: object

def pick_object(org):
    step(2, "Pick the object")
    names = sf("sobject", "list", "-o", org, "--sobject", "all")
    lower = {n.lower(): n for n in names}
    while True:
        a = ask("Object API name, or part of it to search (e.g. Account, Contact): ")
        if not a:
            continue
        if a.lower() in lower:
            return lower[a.lower()]
        hits = [n for n in names if a.lower() in n.lower()
                and not n.endswith(("__Share", "__History", "__Feed", "ChangeEvent", "__mdt", "__e", "Share", "History"))]
        if not hits:
            print("  No object matches that. Try another word.")
            continue
        if len(hits) > 40:
            print(f"  {len(hits)} matches; showing the first 40. Type more of the name to narrow it.")
            hits = hits[:40]
        a = choose(hits, "Pick a number, or type s to search again: ", extra=["s"])
        if a != "s":
            return hits[a]


# --------------------------------------------------------------- step 3: page

def list_pages(org, obj):
    """Return (object's DurableId, its Lightning record pages newest first)."""
    ent = query(org, f"SELECT DurableId FROM EntityDefinition WHERE QualifiedApiName = '{obj}'")
    if not ent:
        raise SfError(f"Object {obj} not found.")
    durable = ent[0]["DurableId"]
    pages = query(org, "SELECT Id, DeveloperName, MasterLabel, LastModifiedDate FROM FlexiPage "
                       f"WHERE EntityDefinitionId = '{durable}' AND Type = 'RecordPage' "
                       "ORDER BY LastModifiedDate DESC", tooling=True)
    return durable, pages


def list_layouts(org, durable):
    """Page layouts, each with 'profiles': the profile names it is assigned to."""
    layouts = query(org, f"SELECT Id, Name FROM Layout WHERE TableEnumOrId = '{durable}' ORDER BY Name", tooling=True)
    used = {}
    for r in query(org, f"SELECT LayoutId, Profile.Name FROM ProfileLayout WHERE TableEnumOrId = '{durable}'", tooling=True):
        if r.get("Profile"):
            used.setdefault(r["LayoutId"], set()).add(r["Profile"]["Name"])
    return [{"Id": l["Id"], "Name": l["Name"], "profiles": sorted(used.get(l["Id"], []))} for l in layouts]


def profiles_text(profs):
    return ", ".join(profs[:4]) + (f" +{len(profs) - 4} more" if len(profs) > 4 else "") or "no profiles"


def pick_source(org, obj):
    """Return ('page', id, name) or ('layout', id, name)."""
    step(3, "Pick the record page")
    durable, pages = list_pages(org, obj)
    if pages:
        print(f"Lightning record pages on {obj} (newest first).")
        print("Not sure which one users see? In Setup > Lightning App Builder, open the page and check Activation.")
        labels = [f"{p['MasterLabel']}  [{p['DeveloperName']}]  modified {p['LastModifiedDate'][:10]}" for p in pages]
        a = choose(labels, "Pick a number, or type l to use a page layout instead: ", extra=["l"])
        if a != "l":
            p = pages[a]
            return "page", p["Id"], p["DeveloperName"], durable
    else:
        print(f"{obj} has no Lightning record pages, so its page layouts are used.")
    return pick_layout(org, durable)


def pick_layout(org, durable):
    layouts = list_layouts(org, durable)
    if not layouts:
        raise SfError("This object has no page layouts either.")
    print("Page layouts (with the profiles they are assigned to):")
    labels = [f"{l['Name']}  ({profiles_text(l['profiles'])})" for l in layouts]
    l = layouts[choose(labels, "Pick a number: ")]
    return "layout", l["Id"], l["Name"], durable


# ---------------------------------------------------- step 4: field placement

def rule_text(rule):
    if not rule:
        return ""
    crit = [f"{c.get('leftValue')} {c.get('operator')} {c.get('rightValue')}" for c in rule.get("criteria") or []]
    joiner = f" [{rule['booleanFilter']}] " if rule.get("booleanFilter") else " AND "
    return joiner.join(crit)


def page_fields(org, page_id):
    """Fields placed on a Dynamic Forms page: (location, field, behaviour, visibility)."""
    m = query(org, f"SELECT Metadata FROM FlexiPage WHERE Id = '{page_id}'", tooling=True)[0]["Metadata"]
    regions = {r["name"]: r for r in m["flexiPageRegions"]}
    parent = {}       # region (facet) name -> (component item that holds it, region the component sits in)
    uses_layout = False
    for r in m["flexiPageRegions"]:
        for it in r.get("itemInstances") or []:
            ci = it.get("componentInstance")
            if not ci:
                continue
            if ci["componentName"] in ("force:recordDetail", "force:detailPanel", "force:recordDetailPanelMobile"):
                uses_layout = True
            for p in ci.get("componentInstanceProperties") or []:
                if p.get("value") in regions:
                    parent[p["value"]] = (it, r["name"])

    rows = []
    for r in m["flexiPageRegions"]:
        for it in r.get("itemInstances") or []:
            fi = it.get("fieldInstance")
            if not fi:
                continue
            tab = section = ""
            rules = [rule_text(it.get("visibilityRule") or fi.get("visibilityRule"))]
            region = r["name"]
            while region in parent:           # walk up to find the section and tab
                holder, region = parent[region]
                ci = holder["componentInstance"]
                props = {p["name"]: p.get("value") for p in ci.get("componentInstanceProperties") or []}
                if ci["componentName"] == "flexipage:fieldSection" and not section:
                    section = props.get("label") or ""
                elif ci["componentName"] == "flexipage:tab" and not tab:
                    tab = props.get("title") or ""
                rules.append(rule_text(holder.get("visibilityRule") or ci.get("visibilityRule")))
            tab = {"Standard.Tab.detail": "Details", "Standard.Tab.relatedLists": "Related"}.get(tab, tab)
            behaviour = {p["name"]: p.get("value") for p in fi.get("fieldInstanceProperties") or []}.get("uiBehavior", "none")
            location = " > ".join(x for x in (tab, section) if x) or "(page)"
            rows.append((location, fi["fieldItem"].replace("Record.", "", 1), behaviour,
                         " AND ".join(x for x in rules if x)))
    return rows, uses_layout


def layout_fields(org, layout_id):
    m = query(org, f"SELECT Metadata FROM Layout WHERE Id = '{layout_id}'", tooling=True)[0]["Metadata"]
    rows = []
    for s in m.get("layoutSections") or []:
        for col in s.get("layoutColumns") or []:
            for item in col.get("layoutItems") or []:
                if item.get("field"):
                    beh = {"Required": "required", "Readonly": "readonly"}.get(item.get("behavior"), "none")
                    rows.append((s.get("label") or "(no label)", item["field"], beh, ""))
    return rows


# --------------------------------------------------------- step 5: describe

class Describer:
    def __init__(self, org):
        self.org, self.cache = org, {}

    def fields(self, obj):
        if obj not in self.cache:
            self.cache[obj] = {f["name"]: f for f in sf("sobject", "describe", "-o", self.org, "-s", obj)["fields"]}
        return self.cache[obj]

    def resolve(self, obj, path):
        """'Owner.Name' -> ('User', describe of Name). Field is None if not visible."""
        *rels, name = path.split(".")
        for rel in rels:
            f = next((f for f in self.fields(obj).values() if (f.get("relationshipName") or "").lower() == rel.lower()), None)
            if not f:
                return obj, None
            targets = f["referenceTo"]
            obj = "User" if "User" in targets else targets[0]
        return obj, self.fields(obj).get(name)


TYPE_NAMES = {"string": "Text", "textarea": "Text Area", "boolean": "Checkbox", "reference": "Lookup",
              "double": "Number", "int": "Number", "currency": "Currency", "percent": "Percent",
              "date": "Date", "datetime": "Date/Time", "time": "Time", "picklist": "Picklist",
              "multipicklist": "Multi-Picklist", "email": "Email", "phone": "Phone", "url": "URL",
              "id": "Id", "address": "Address", "location": "Geolocation"}


def type_text(f):
    t = TYPE_NAMES.get(f["type"], f["type"])
    if f["type"] in ("string", "textarea", "email", "phone", "url") and f.get("length"):
        t += f"({f['length']})"
    if f.get("calculated"):
        t = f"Formula ({t})"
    return t


def describe_rows(org, obj, rows):
    """Turn placement rows into dicts with everything the describe adds."""
    d, out = Describer(org), []
    for n, (location, path, behaviour, rule) in enumerate(rows, 1):
        fobj, f = d.resolve(obj, path)
        info = {"n": n, "location": location, "api": path, "on_object": fobj if "." in path else "",
                "page": behaviour, "rule": rule, "missing": f is None, "label": path, "type": "",
                "db_required": False, "lookup": "", "values": "", "formula": "", "help": ""}
        if f:
            info.update(
                label=f["label"], type=type_text(f),
                db_required=not f["nillable"] and f["createable"] and not f["defaultedOnCreate"] and f["type"] != "boolean",
                lookup=", ".join(f["referenceTo"]) if f["type"] == "reference" else "",
                values=", ".join(v["value"] for v in f["picklistValues"] if v["active"])
                if f["type"] in ("picklist", "multipicklist") else "",
                formula=" ".join((f.get("calculatedFormula") or "").split()),
                help=f.get("inlineHelpText") or "")
        out.append(info)
    return out


def summary_text(fields):
    return (f"{len(fields)} fields, {sum(f['page'] == 'required' for f in fields)} required on the page, "
            f"{sum(bool(f['rule']) for f in fields)} with visibility rules, "
            f"{sum(bool(f['on_object']) for f in fields)} from related records.")


def report(org, obj, source_name, rows):
    step(5, "Describe each field")
    fields = describe_rows(org, obj, rows)
    print(f"\nObject: {obj}    Source: {source_name}    Fields placed: {len(rows)}")
    current = None
    for i in fields:
        if i["location"] != current:
            current = i["location"]
            count = sum(1 for r in fields if r["location"] == current)
            print(f"\n--- {current} ({count}) " + "-" * max(0, 60 - len(current)))
        if i["missing"]:
            print(f"{i['n']:>3}. {i['api']}  ** not found: deleted, or your user cannot see it **")
            continue
        flags = {"required": ["REQUIRED on page"], "readonly": ["READ-ONLY on page"]}.get(i["page"], [])
        if i["db_required"]:
            flags.append("required in database")
        print(f"{i['n']:>3}. {i['label']}" + (f"   [{'; '.join(flags)}]" if flags else ""))
        print(f"       API:  {i['api']}" + (f"   (field on {i['on_object']})" if i["on_object"] else ""))
        print(f"       Type: {i['type']}")
        for key, title in (("rule", "Shown only when"), ("lookup", "Looks up"), ("values", "Values"),
                           ("formula", "Formula"), ("help", "Help")):
            if i[key]:
                print(f"       {title}: {i[key]}")
    print(f"\nSummary: {summary_text(fields)}")


# ----------------------------------------------------------------------- GUI
# A small web server on 127.0.0.1 serves one page; the page calls /api/<action>.

ORG_RE = re.compile(r"^[\w.@+-]+$")
NAME_RE = re.compile(r"^\w+$")
ID_RE = re.compile(r"^[A-Za-z0-9]{15,18}$")


def checked(value, pattern, what):
    if not isinstance(value, str) or not pattern.match(value):
        raise SfError(f"Invalid {what}.")
    return value


def gui_api(action, a):
    if action == "orgs":
        return [{"value": o.get("alias") or o["username"], "alias": o.get("alias") or "",
                 "username": o["username"], "status": o.get("connectedStatus") or ""} for o in connected_orgs()]
    if action == "login":
        url, alias = a.get("url", "").strip().rstrip("/"), checked(a.get("alias"), ORG_RE, "alias")
        if not url.startswith("http"):
            url = "https://" + url
        p = subprocess.run([SF, "org", "login", "web", "--alias", alias, "--instance-url", url],
                           env=ENV, capture_output=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            raise SfError("Login did not finish. " + (p.stderr or p.stdout).strip()[-300:])
        a = {"org": alias}
        action = "connect"
    if action == "xlsx":
        header = [str(h) for h in a.get("header") or []]
        sheets = [(str(s.get("name") or "Sheet"), header, [[str(v) for v in row] for row in s.get("rows") or []])
                  for s in a.get("sheets") or []]
        return base64.b64encode(xlsx_bytes(sheets)).decode("ascii")
    org = checked(a.get("org"), ORG_RE, "org")
    if action == "connect":
        info = sf("org", "display", "-o", org)
        return {"org": org, "username": info.get("username"), "instanceUrl": info.get("instanceUrl")}
    if action == "objects":
        return sf("sobject", "list", "-o", org, "--sobject", "all")
    obj = checked(a.get("obj"), NAME_RE, "object")
    if action == "sources":
        durable, pages = list_pages(org, obj)
        return {"pages": [{"id": p["Id"], "label": f"{p['MasterLabel']}  [{p['DeveloperName']}]  modified "
                           f"{p['LastModifiedDate'][:10]}", "name": p["DeveloperName"]} for p in pages],
                "layouts": [{"id": l["Id"], "label": f"{l['Name']}  ({profiles_text(l['profiles'])})",
                             "name": l["Name"], "profiles": l["profiles"]} for l in list_layouts(org, durable)]}
    if action == "fields":
        sid = checked(a.get("id"), ID_RE, "page id")
        if a.get("kind") == "page":
            rows, uses_layout = page_fields(org, sid)
        else:
            rows, uses_layout = layout_fields(org, sid), False
        fields = describe_rows(org, obj, rows)
        return {"fields": fields, "summary": summary_text(fields), "usesLayout": uses_layout}
    raise SfError("Unknown action.")


def xlsx_bytes(sheets):
    """An .xlsx with one sheet per (name, header, rows), each with a bold, frozen header row,
    built with the standard library only."""
    bad = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

    def col(i):
        name = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            name = chr(65 + r) + name
        return name

    def cell(r, c, v):
        v = xml_escape(bad.sub("", str(v))[:32767])
        style = ' s="1"' if r == 1 else ""
        return f'<c r="{col(c)}{r}" t="inlineStr"{style}><is><t xml:space="preserve">{v}</t></is></c>'

    def sheet_xml(header, rows):
        data = [header] + rows
        widths = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{min(60, max(8, max(len(str(r[i])) for r in data) + 2))}" '
                         'customWidth="1"/>' for i in range(len(header)))
        body = "".join(f'<row r="{r}">' + "".join(cell(r, c, v) for c, v in enumerate(row)) + "</row>"
                       for r, row in enumerate(data, 1))
        return (head + f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0">'
                '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                f'<cols>{widths}</cols><sheetData>{body}</sheetData></worksheet>')

    names, used = [], set()   # Excel sheet names: max 31 chars, no []:*?/\, unique ignoring case
    for name, _, _ in sheets:
        base = re.sub(r"[\[\]:*?/\\]", "_", name)[:31] or "Sheet"
        clean, k = base, 1
        while clean.lower() in used:
            k += 1
            clean = base[:31 - len(f" ({k})")] + f" ({k})"
        used.add(clean.lower())
        names.append(clean)

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    n = len(sheets)
    parts = {
        "[Content_Types].xml": head + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                      for i in range(1, n + 1)) +
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": head + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": head + f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
            + "".join(f'<sheet name="{xml_escape(nm, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>'
                      for i, nm in enumerate(names, 1)) + '</sheets></workbook>',
        "xl/_rels/workbook.xml.rels": head + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                      for i in range(1, n + 1)) +
            f'<Relationship Id="rId{n + 1}" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": head + f'<styleSheet xmlns="{main}">'
            '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
    }
    for i, (_, header, rows) in enumerate(sheets, 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = sheet_xml(header, rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            z.writestr(name, xml)
    return buf.getvalue()


def run_gui():
    token = secrets.token_urlsafe(16)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, ctype):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def local(self):  # refuse other hostnames (DNS rebinding)
            return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

        def do_GET(self):
            if self.local() and self.path == "/":
                self.send(200, PAGE.replace("__TOKEN__", token), "text/html; charset=utf-8")
            else:
                self.send(404, "Not found", "text/plain")

        def do_POST(self):
            if not (self.local() and self.headers.get("X-Token") == token and self.path.startswith("/api/")):
                return self.send(403, "Forbidden", "text/plain")
            action = self.path[5:]
            if action == "quit":
                self.send(200, json.dumps({"ok": True}), "application/json")
                threading.Thread(target=server.shutdown).start()
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                result = gui_api(action, json.loads(self.rfile.read(length) or b"{}"))
                body = {"ok": True, "result": result}
            except SfError as e:
                body = {"ok": False, "error": str(e)}
            except Exception as e:  # show anything unexpected in the page, keep the server up
                body = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            self.send(200, json.dumps(body), "application/json")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Record page field inspector is open at {url}\nKeep this window open. Press Ctrl+C (or Quit in the page) to stop.", flush=True)
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    print("Stopped.")


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Record page field inspector</title>
<style>
  body { font: 14px/1.45 system-ui, sans-serif; margin: 0; background: #f4f6f9; color: #1f2933; }
  header { background: #0b5cab; color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; }
  header h1 { font-size: 18px; margin: 0; } header small { opacity: .8; }
  main { max-width: 1400px; margin: 0 auto; padding: 16px 24px 40px; }
  .step { background: #fff; border: 1px solid #d8dde6; border-radius: 8px; padding: 14px 18px; margin-bottom: 12px; }
  .step.off { opacity: .45; pointer-events: none; }
  .step h2 { font-size: 15px; margin: 0 0 10px; }
  .step h2 span { display: inline-block; width: 22px; height: 22px; border-radius: 50%; background: #0b5cab; color: #fff; text-align: center; font-size: 13px; line-height: 22px; margin-right: 8px; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 6px 0; }
  select, input[type=text] { padding: 6px 8px; border: 1px solid #b9c1cc; border-radius: 4px; font: inherit; min-width: 260px; }
  #sources { min-width: 600px; }
  button { padding: 6px 14px; border: 1px solid #0b5cab; background: #0b5cab; color: #fff; border-radius: 4px; font: inherit; cursor: pointer; }
  button.alt { background: #fff; color: #0b5cab; }
  button:disabled { opacity: .5; cursor: wait; }
  .spin { display: inline-block; width: 12px; height: 12px; border: 2px solid #c9d1db; border-top-color: #0b5cab; border-radius: 50%; animation: rot .7s linear infinite; vertical-align: -2px; margin-right: 7px; }
  @keyframes rot { to { transform: rotate(360deg); } }
  .status { color: #52606d; margin-top: 6px; min-height: 1.2em; } .status.err { color: #c23934; } .status.ok { color: #2e844a; }
  details { margin-top: 8px; } summary { cursor: pointer; color: #0b5cab; }
  .note { background: #fff8e1; border: 1px solid #f2d27c; padding: 8px 12px; border-radius: 4px; margin: 8px 0; }
  table { border-collapse: collapse; width: 100%; margin-top: 10px; font-size: 13px; }
  th { position: sticky; top: 0; background: #eef1f6; text-align: left; padding: 6px 8px; border-bottom: 2px solid #d8dde6; }
  td { padding: 6px 8px; border-bottom: 1px solid #eceff3; vertical-align: top; }
  td:nth-child(3) { min-width: 240px; } td:nth-child(6) { min-width: 220px; }
  tr.group td { background: #e3ecf7; font-weight: 600; color: #0b5cab; }
  code { font-size: 12px; background: #f1f3f6; padding: 1px 4px; border-radius: 3px; word-break: break-all; }
  .badge { display: inline-block; font-size: 11px; padding: 1px 6px; border-radius: 10px; margin: 1px 2px 1px 0; white-space: nowrap; }
  .req { background: #fde2e1; color: #a61a14; } .ro { background: #e8e8e8; color: #444; } .db { background: #fff0d6; color: #8c4b02; }
  .muted { color: #7b8794; font-size: 12px; } .d div { margin-bottom: 2px; }
  @media print {
    @page { size: landscape; margin: 10mm; }
    body { background: #fff; font-size: 11px; }
    header, #s1, #s2, #s3, #s4 h2, #s4 .row, #st4, .note { display: none !important; }
    main { padding: 0; max-width: none; } .step { border: none; padding: 0; margin: 0; }
    th { position: static; } tr { break-inside: avoid; } code { background: none; }
  }
</style></head><body>
<header><div><h1>Record page field inspector</h1><small>Read-only: only queries and describes run against the org</small></div>
<button class="alt" onclick="quitApp()">Quit</button></header>
<main>
<section class="step" id="s1"><h2><span>1</span>Authenticate with the org</h2>
  <div class="row"><select id="orgs"></select>
    <button onclick="useOrg()">Use this org</button><button class="alt" onclick="loadOrgs()">Refresh list</button></div>
  <details id="loginBox"><summary>Log in to a new org</summary>
    <div class="row">
      <label><input type="radio" name="kind" value="https://login.salesforce.com" checked> Production / Developer</label>
      <label><input type="radio" name="kind" value="https://test.salesforce.com"> Sandbox</label>
      <label><input type="radio" name="kind" value="custom"> My Domain URL</label>
      <input type="text" id="customUrl" placeholder="https://mycompany--dev.sandbox.my.salesforce.com">
    </div>
    <div class="row"><input type="text" id="alias" placeholder="Alias to save it under, e.g. mydev">
      <button onclick="login()">Log in (opens a browser tab)</button></div>
  </details>
  <div class="status" id="st1"></div></section>

<section class="step off" id="s2"><h2><span>2</span>Pick the object</h2>
  <div class="row"><input type="text" id="obj" list="objList" placeholder="Type to search, e.g. Account or Contact">
    <datalist id="objList"></datalist><button onclick="loadSources()">Find its pages</button></div>
  <div class="status" id="st2"></div></section>

<section class="step off" id="s3"><h2><span>3</span>Pick the record page or page layout</h2>
  <div class="row"><select id="sources"></select><button onclick="loadFields()">Show fields</button>
    <button class="alt" onclick="exportAllXlsx()">Export all (Excel)</button><span class="muted">One Excel file: a tab for each Lightning record page and each page layout of this object.</span></div>
  <div class="muted">Not sure which page users see? In Setup &gt; Lightning App Builder, open the page and check Activation.</div>
  <div class="status" id="st3"></div></section>

<section class="step off" id="s4"><h2><span>4</span>Fields on the page</h2>
  <div id="summary"></div>
  <div class="row"><input type="text" id="filter" placeholder="Filter: label, API name, type, section..." oninput="render()">
    <button class="alt" onclick="exportCsv()">Export CSV</button><button class="alt" onclick="exportXlsx()">Export Excel</button>
    <button class="alt" onclick="exportPdf()">Export PDF</button><span class="muted">Exports the rows shown (filter applies).</span></div>
  <div class="status" id="st4"></div>
  <table><thead><tr><th>#</th><th>Label</th><th>API name</th><th>Type</th><th>On page</th><th>Shown only when</th><th>Details</th></tr></thead>
  <tbody id="rows"></tbody></table></section>
</main>
<script>
const T = "__TOKEN__";
let org = null, objects = [], pages = [], layouts = [], fields = [], shown = [], fileBase = "fields";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

async function api(action, body = {}) {
  const r = await fetch("/api/" + action, {method: "POST", headers: {"X-Token": T, "Content-Type": "application/json"}, body: JSON.stringify(body)});
  const j = await r.json();
  if (!j.ok) throw new Error(j.error);
  return j.result;
}
function status(n, msg, cls = "", spin = false) { const e = $("st" + n); e.innerHTML = (spin ? '<span class="spin"></span>' : "") + esc(msg); e.className = "status " + cls; }
function enable(upTo) { for (let i = 2; i <= 4; i++) $("s" + i).classList.toggle("off", i > upTo); }
async function work(n, msg, fn) {
  const btns = document.querySelectorAll("button"); btns.forEach(b => b.disabled = true);
  status(n, msg, "", true);
  try { await fn(); } catch (e) { status(n, e.message, "err"); }
  finally { btns.forEach(b => b.disabled = false); }
}

function loadOrgs(select) {
  return work(1, "Reading the orgs this computer is connected to...", async () => {
    const orgs = await api("orgs");
    $("orgs").innerHTML = orgs.map(o => `<option value="${esc(o.value)}">${esc(o.alias || "-")} | ${esc(o.username)} | ${esc(o.status)}</option>`).join("");
    if (select) $("orgs").value = select;
    $("loginBox").open = !orgs.length;
    status(1, orgs.length ? "Pick an org, or log in to a new one." : "No orgs connected yet: log in below.");
  });
}
function connected(info) {
  org = info.org;
  status(1, `Connected: ${info.username} at ${info.instanceUrl}`, "ok");
  enable(2); $("obj").value = ""; status(2, "Loading the object list...", "", true);
  api("objects", {org}).then(list => {
    objects = list;
    $("objList").innerHTML = list.map(n => `<option value="${esc(n)}">`).join("");
    status(2, `${list.length} objects. Start typing a name.`);
    $("obj").focus();
  }).catch(e => status(2, e.message, "err"));
}
function useOrg() {
  if (!$("orgs").value) return status(1, "No org selected.", "err");
  enable(1);
  work(1, "Checking the connection...", async () => connected(await api("connect", {org: $("orgs").value})));
}
function login() {
  let url = document.querySelector("input[name=kind]:checked").value;
  if (url === "custom") url = $("customUrl").value.trim();
  const alias = $("alias").value.trim();
  if (!url) return status(1, "Enter the My Domain URL.", "err");
  if (!alias) return status(1, "Enter an alias, e.g. mydev.", "err");
  enable(1);
  work(1, "A Salesforce login tab has opened. Log in there, then come back here...", async () => {
    const info = await api("login", {url, alias});
    await loadOrgs(alias);
    connected(info);
  });
}

function loadSources() {
  const typed = $("obj").value.trim().toLowerCase();
  const obj = objects.find(n => n.toLowerCase() === typed);
  if (!obj) {
    const hits = objects.filter(n => n.toLowerCase().includes(typed)).slice(0, 8);
    return status(2, hits.length ? "Pick one of the suggestions, e.g. " + hits.join(", ") : "No object matches that.", "err");
  }
  $("obj").value = obj; enable(2);
  work(2, "Finding record pages and layouts...", async () => {
    const r = await api("sources", {org, obj});
    pages = r.pages; layouts = r.layouts;
    const opt = (kind, x) => `<option value="${kind}|${esc(x.id)}" data-name="${esc(x.name)}">${esc(x.label)}</option>`;
    $("sources").innerHTML =
      (r.pages.length ? `<optgroup label="Lightning record pages (newest first)">${r.pages.map(p => opt("page", p)).join("")}</optgroup>` : "") +
      (r.layouts.length ? `<optgroup label="Page layouts (assigned profiles)">${r.layouts.map(l => opt("layout", l)).join("")}</optgroup>` : "");
    status(2, `${obj}: ${r.pages.length} record pages, ${r.layouts.length} page layouts.`, "ok");
    if (!r.pages.length && !r.layouts.length) return status(3, "This object has no record pages or layouts.", "err");
    enable(3); status(3, r.pages.length ? "" : "No Lightning record pages: pick a page layout.");
  });
}
function loadFields() {
  const [kind, id] = $("sources").value.split("|");
  const obj = $("obj").value, sel = $("sources").selectedOptions[0], name = sel.textContent;
  fileBase = (obj + "_" + sel.dataset.name + "_fields").replace(/[^\w.-]+/g, "_");
  enable(3);
  work(3, "Reading the page and describing its fields...", async () => {
    const r = await api("fields", {org, obj, kind, id});
    fields = r.fields;
    $("summary").innerHTML = `<b>${esc(obj)}</b> &middot; ${esc(name)}<br>${esc(r.summary)}` +
      (r.usesLayout ? `<div class="note">This page also has a Record Detail component (desktop or mobile), which shows the fields of a page layout. Pick that layout in step 3 to see those fields too.</div>` : "");
    $("filter").value = ""; render(); enable(4);
    status(3, `Found ${fields.length} fields.`, "ok");
  });
}
function render() {
  const q = $("filter").value.trim().toLowerCase();
  let html = "", current = null;
  shown = [];
  for (const f of fields) {
    const text = [f.label, f.api, f.type, f.location, f.rule, f.values, f.formula, f.help, f.lookup].join(" ").toLowerCase();
    if (q && !text.includes(q)) continue;
    shown.push(f);
    if (f.location !== current) {
      current = f.location;
      html += `<tr class="group"><td colspan="7">${esc(current)} (${fields.filter(x => x.location === current).length})</td></tr>`;
    }
    const badges = (f.page === "required" ? `<span class="badge req">Required</span>` : f.page === "readonly" ? `<span class="badge ro">Read-only</span>` : "") +
                   (f.db_required ? `<span class="badge db">Required in database</span>` : "");
    const det = [["Looks up", f.lookup], ["Values", f.values], ["Formula", f.formula], ["Help", f.help]]
      .filter(x => x[1]).map(x => `<div><span class="muted">${x[0]}:</span> ${esc(x[1])}</div>`).join("");
    html += `<tr><td>${f.n}</td><td>${f.missing ? `<span class="req badge">not found or no access</span>` : esc(f.label)}</td>
      <td><code>${esc(f.api)}</code>${f.on_object ? `<div class="muted">field on ${esc(f.on_object)}</div>` : ""}</td>
      <td>${esc(f.type)}</td><td>${badges}</td><td>${f.rule ? `<code>${esc(f.rule)}</code>` : ""}</td><td class="d">${det}</td></tr>`;
  }
  $("rows").innerHTML = html || `<tr><td colspan="7" class="muted">No fields match the filter.</td></tr>`;
}
const COLS = ["Tab / Section", "#", "Label", "API name", "Field on object", "Type", "On page", "Required in database",
              "Shown only when", "Looks up", "Values", "Formula", "Help"];
const rowOf = f => [f.location, f.n, f.missing ? "(not found or no access)" : f.label, f.api, f.on_object, f.type,
                    {required: "Required", readonly: "Read-only"}[f.page] || "", f.db_required ? "Yes" : "",
                    f.rule, f.lookup, f.values, f.formula, f.help].map(v => String(v ?? ""));
function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
function exportCsv() {
  if (!shown.length) return status(4, "Nothing to export.", "err");
  const q = v => '"' + v.replace(/"/g, '""') + '"';
  const csv = [COLS, ...shown.map(rowOf)].map(r => r.map(q).join(",")).join("\r\n");
  download(new Blob(["\ufeff" + csv], {type: "text/csv;charset=utf-8"}), fileBase + ".csv");
  status(4, `Saved ${fileBase}.csv (${shown.length} rows).`, "ok");
}
function exportXlsx() {
  if (!shown.length) return status(4, "Nothing to export.", "err");
  work(4, "Building the Excel file...", async () => {
    const b64 = await api("xlsx", {header: COLS, sheets: [{name: "Fields", rows: shown.map(rowOf)}]});
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    download(new Blob([bytes], {type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}), fileBase + ".xlsx");
    status(4, `Saved ${fileBase}.xlsx (${shown.length} rows).`, "ok");
  });
}
function exportAllXlsx() {
  const obj = $("obj").value;
  const todo = [...pages.map(p => ({kind: "page", ...p})), ...layouts.map(l => ({kind: "layout", ...l}))];
  if (!todo.length) return status(3, "This object has no record pages or layouts to export.", "err");
  const note = text => [text, ...Array(COLS.length - 1).fill("")];
  work(3, "Reading the pages and layouts...", async () => {
    const sheets = [];
    let total = 0;
    for (const [i, x] of todo.entries()) {
      status(3, `Reading ${i + 1} of ${todo.length}: ${x.name}...`, "", true);
      const r = await api("fields", {org, obj, kind: x.kind, id: x.id});
      const rows = r.fields.map(rowOf);
      if (x.kind === "layout")
        rows.unshift(note(`(Page layout: ${x.name}. Assigned to profiles: ${x.profiles.join(", ") || "none"})`));
      else if (r.usesLayout)
        rows.unshift(note("(This page also has a Record Detail component, which shows the fields of a page layout. See the Layout tabs.)"));
      sheets.push({name: x.kind === "layout" ? "Layout - " + x.name : x.name, rows});
      total += r.fields.length;
    }
    status(3, "Building the Excel file...", "", true);
    const b64 = await api("xlsx", {header: COLS, sheets});
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    const name = (obj + "_all_pages_fields").replace(/[^\w.-]+/g, "_") + ".xlsx";
    download(new Blob([bytes], {type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}), name);
    status(3, `Saved ${name} (${pages.length} page tabs, ${layouts.length} layout tabs, ${total} fields).`, "ok");
  });
}
function exportPdf() {
  if (!shown.length) return status(4, "Nothing to export.", "err");
  status(4, 'In the print window, choose "Save as PDF" as the destination.');
  const old = document.title; document.title = fileBase;
  window.print();
  document.title = old;
}
async function quitApp() {
  await api("quit").catch(() => {});
  document.body.innerHTML = "<main><h2>Stopped. You can close this tab.</h2></main>";
}
loadOrgs();
</script></body></html>
"""


# ---------------------------------------------------------------------- main

def main():
    if not SF:
        sys.exit("Salesforce CLI (sf) not found on PATH. Install it from https://developer.salesforce.com/tools/salesforcecli")
    if "--cli" not in sys.argv:
        return run_gui()
    print("Record page field inspector (read-only)")
    org = pick_org()
    obj = None
    while True:
        try:
            obj = obj or pick_object(org)
            kind, sid, name, durable = pick_source(org, obj)
            step(4, "Read where each field is placed")
            if kind == "page":
                rows, uses_layout = page_fields(org, sid)
                if uses_layout:
                    print("This page also has a Record Detail component (desktop or mobile), which shows the fields of a page layout.")
                    if rows:
                        report(org, obj, name, rows)
                    print("Pick the layout behind the Record Detail component:")
                    kind, sid, name, _ = pick_layout(org, durable)
            if kind == "layout":
                rows = layout_fields(org, sid)
            print(f"Found {len(rows)} fields on {name}.")
            if rows:
                report(org, obj, name, rows)
        except SfError as e:
            print(f"\nError: {e}")
        print("\nWhat next?")
        a = choose(["Another page on the same object", "Another object", "Switch org", "Quit"], "Choose: ")
        if a == 1:
            obj = None
        elif a == 2:
            org, obj = pick_org(), None
        elif a == 3:
            return


if __name__ == "__main__":
    main()
