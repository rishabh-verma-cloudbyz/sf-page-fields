# sf-page-fields

Lists every field placed on a Salesforce Lightning record page (or a classic page layout): tab, section,
label, API name, type, required on the page / in the database, read-only, visibility rules, picklist values,
formulas, lookup targets and help text. Fields from related records (`Account.Name`) are followed to their
own object. Results show in your browser (or the terminal) and can be exported to CSV, Excel or PDF.

It is **read-only**: it only runs queries, describes and the Salesforce login. Nothing in the org is changed.

---

## Install on Windows (step by step)

You need three things: **Python**, the **Salesforce CLI**, and the tool itself (one file). This takes about
10 minutes. You do not need admin knowledge or any coding.

### Step 1: Install Python

1. Go to <https://www.python.org/downloads/windows/> and click the **Download Python 3.x** button at the top.
2. Run the downloaded installer.
3. On the first screen, **tick "Add python.exe to PATH"** at the bottom. This is important.
4. Click **Install Now** and wait for it to finish, then click **Close**.

> Prefer the command line? In PowerShell: `winget install Python.Python.3.12`

### Step 2: Install the Salesforce CLI

1. Go to <https://developer.salesforce.com/tools/salesforcecli> and download the **Windows** installer (`.exe`).
2. Run it and accept the defaults until it finishes.

> If you already use Salesforce in VS Code, you may have it already: Step 4 will tell you.

### Step 3: Get the tool

No GitHub account is needed.

1. Open <https://github.com/rishabh-verma-cloudbyz/sf-page-fields>.
2. Click the green **Code** button > **Download ZIP**.
3. Right-click the downloaded ZIP > **Extract All...** and extract it to a folder you will remember,
   for example `C:\Tools\sf-page-fields`.

The only file that matters is `sf_page_fields.py`. If someone sent you that file directly, just put it in a
folder, for example `C:\Tools\sf-page-fields`, and skip the GitHub part.

> With Git installed you can instead run: `git clone https://github.com/rishabh-verma-cloudbyz/sf-page-fields.git C:\Tools\sf-page-fields`

### Step 4: Check that everything is installed

1. **Close any PowerShell or Command Prompt windows that were already open** (they don't see the new installs).
2. Open the tool's folder in File Explorer (e.g. `C:\Tools\sf-page-fields`).
3. Click in the address bar at the top, type `powershell` and press **Enter**. A PowerShell window opens in that folder.
4. Run these two commands, one at a time:

   ```
   py --version
   sf --version
   ```

   Each should print a version number (for example `Python 3.12.7` and `@salesforce/cli/2.x.x ...`).
   If either says *"not recognized"*, see [Troubleshooting](#troubleshooting).

### Step 5: Start the tool

In the same PowerShell window (opened in the tool's folder):

```
py sf_page_fields.py
```

Your browser opens the tool. **Leave the PowerShell window open while you use it**: closing it stops the tool.
If the browser doesn't open by itself, copy the `http://127.0.0.1:...` address shown in PowerShell into your browser.

Next time you only need Step 5 (open PowerShell in the folder, run `py sf_page_fields.py`).

---

## Using the tool

The page walks you through four steps; each unlocks when the one before is done.

1. **Authenticate with the org**
   - If this PC has logged in to Salesforce with the CLI (or VS Code) before, those orgs are in the list:
     pick one and click **Use this org**.
   - Otherwise open **Log in to a new org**, choose **Production / Developer**, **Sandbox**, or
     **My Domain URL** (paste your org's login URL, e.g. `https://yourcompany--dev.sandbox.my.salesforce.com`),
     type a short alias (e.g. `mydev`) and click **Log in**. A Salesforce login tab opens: log in there and
     click **Allow** if asked, then come back to the tool. You only do this once per org; the CLI remembers it.
2. **Pick the object**: start typing its API name (e.g. `Account`) and choose it from the suggestions,
   then click **Find its pages**.
3. **Pick the record page or page layout**, then click **Show fields**.
   Not sure which page users see? In Salesforce Setup > Lightning App Builder, open the page and check **Activation**.
   - **Export all (Excel)** saves one Excel file with a tab for each Lightning record page of the object and
     a tab for each page layout (named `Layout - ...`), listing their fields (the same columns as **Export Excel**).
     A layout tab's first row lists the profiles it is assigned to. Pages that show a page layout through a
     *Record Detail* component get their fields from those layout tabs: which layout a user sees depends on
     their profile and the record type, not on the page.
4. **Fields on the page**: a table grouped by tab and section. Use the filter box to narrow it down.
   - **Export CSV** / **Export Excel** save the rows shown to your Downloads folder.
   - **Export PDF** opens the print window: choose **Save as PDF** as the printer/destination.
   - If a note says the page also has a *Record Detail* component, pick that page's layout in step 3 to see
     the rest of its fields.

Click **Quit** (top right) when you are done, or close the PowerShell window.

Prefer the terminal? `py sf_page_fields.py --cli` runs the same steps as text prompts.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `py` is not recognized | Try `python sf_page_fields.py` instead. If that also fails, re-run the Python installer, choose **Modify** / reinstall, and tick **Add python.exe to PATH**. Then open a new PowerShell window. |
| `sf` is not recognized, or the tool says *Salesforce CLI (sf) not found* | Install the CLI (Step 2), then **close and reopen** PowerShell. Restart the PC if it still isn't found. |
| *can't open file ... sf_page_fields.py* | PowerShell is not in the tool's folder. Open it from the folder's address bar (Step 4), or run it with the full path: `py C:\Tools\sf-page-fields\sf_page_fields.py` |
| The browser didn't open | Copy the `http://127.0.0.1:...` address printed in PowerShell into any browser. |
| **Use this org** shows an error (e.g. expired or invalid token) | Log in to that org again with **Log in to a new org** (same alias is fine). |
| Login tab never finishes | Make sure you picked the right type: **Sandbox** for sandboxes, or use **My Domain URL** with your org's exact login URL. |
| A Windows security prompt appears the first time | Python is starting a server that is reachable **only from this PC** (`127.0.0.1`). It is safe to allow. |

---

## Requirements (any OS)

- Python 3.8+ (standard library only, nothing else to install)
- Salesforce CLI `sf` on PATH

macOS / Linux: `python3 sf_page_fields.py` (or `--cli` for the terminal version).

## The same steps by hand

What the tool does under the hood, if you want to reproduce it with the CLI:

```
sf data query -o ORG -q "SELECT DurableId FROM EntityDefinition WHERE QualifiedApiName='Object__c'"
sf data query -o ORG --use-tooling-api -q "SELECT Id, DeveloperName FROM FlexiPage WHERE EntityDefinitionId='<DurableId>' AND Type='RecordPage'"
sf data query -o ORG --use-tooling-api -q "SELECT Metadata FROM FlexiPage WHERE Id='<0M0...>'" --json
sf data query -o ORG --use-tooling-api -q "SELECT Id, Name FROM Layout WHERE TableEnumOrId='<DurableId>'"
sf data query -o ORG --use-tooling-api -q "SELECT Metadata FROM Layout WHERE Id='<00h...>'" --json
sf sobject describe -o ORG -s Object__c --json
```
