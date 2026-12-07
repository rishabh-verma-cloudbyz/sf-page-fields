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
"""
import json
import os
import shutil
import subprocess
import sys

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


def pick_org():
    step(1, "Authenticate with the org")
    while True:
        res = sf("org", "list")
        orgs, seen = [], set()
        for group in res.values():
            for o in group if isinstance(group, list) else []:
                if o.get("username") not in seen:
                    seen.add(o.get("username"))
                    orgs.append(o)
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

def pick_source(org, obj):
    """Return ('page', id, name) or ('layout', id, name)."""
    step(3, "Pick the record page")
    ent = query(org, f"SELECT DurableId FROM EntityDefinition WHERE QualifiedApiName = '{obj}'")
    durable = ent[0]["DurableId"]
    pages = query(org, "SELECT Id, DeveloperName, MasterLabel, LastModifiedDate FROM FlexiPage "
                       f"WHERE EntityDefinitionId = '{durable}' AND Type = 'RecordPage' "
                       "ORDER BY LastModifiedDate DESC", tooling=True)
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
    layouts = query(org, f"SELECT Id, Name FROM Layout WHERE TableEnumOrId = '{durable}' ORDER BY Name", tooling=True)
    if not layouts:
        raise SfError("This object has no page layouts either.")
    used = {}
    for r in query(org, f"SELECT LayoutId, Profile.Name FROM ProfileLayout WHERE TableEnumOrId = '{durable}'", tooling=True):
        if r.get("Profile"):
            used.setdefault(r["LayoutId"], set()).add(r["Profile"]["Name"])
    print("Page layouts (with the profiles they are assigned to):")
    labels = []
    for l in layouts:
        profs = sorted(used.get(l["Id"], []))
        shown = ", ".join(profs[:4]) + (f" +{len(profs) - 4} more" if len(profs) > 4 else "")
        labels.append(f"{l['Name']}  ({shown or 'no profiles'})")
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


def report(org, obj, source_name, rows):
    step(5, "Describe each field")
    d = Describer(org)
    print(f"\nObject: {obj}    Source: {source_name}    Fields placed: {len(rows)}")
    current, n = None, 0
    page_req = has_rule = related = 0
    for location, path, behaviour, rule in rows:
        if location != current:
            current = location
            count = sum(1 for r in rows if r[0] == location)
            print(f"\n--- {location} ({count}) " + "-" * max(0, 60 - len(location)))
        n += 1
        fobj, f = d.resolve(obj, path)
        flags = []
        if behaviour == "required":
            flags.append("REQUIRED on page")
            page_req += 1
        elif behaviour == "readonly":
            flags.append("READ-ONLY on page")
        if "." in path:
            related += 1
        if f is None:
            print(f"{n:>3}. {path}  ** not found: deleted, or your user cannot see it **")
            continue
        if not f["nillable"] and f["createable"] and not f["defaultedOnCreate"] and f["type"] != "boolean":
            flags.append("required in database")
        print(f"{n:>3}. {f['label']}" + (f"   [{'; '.join(flags)}]" if flags else ""))
        print(f"       API:  {path}" + (f"   (field on {fobj})" if "." in path else ""))
        print(f"       Type: {type_text(f)}")
        if rule:
            has_rule += 1
            print(f"       Shown only when: {rule}")
        if f["type"] == "reference":
            print(f"       Looks up: {', '.join(f['referenceTo'])}")
        if f["type"] in ("picklist", "multipicklist"):
            print(f"       Values: {', '.join(v['value'] for v in f['picklistValues'] if v['active'])}")
        if f.get("calculatedFormula"):
            print(f"       Formula: {' '.join(f['calculatedFormula'].split())}")
        if f.get("inlineHelpText"):
            print(f"       Help: {f['inlineHelpText']}")
    print(f"\nSummary: {len(rows)} fields, {page_req} required on the page, "
          f"{has_rule} with visibility rules, {related} from related records.")


# ---------------------------------------------------------------------- main

def main():
    if not SF:
        sys.exit("Salesforce CLI (sf) not found on PATH. Install it from https://developer.salesforce.com/tools/salesforcecli")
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
