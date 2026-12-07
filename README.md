# sf-page-fields

Lists every field placed on a Salesforce Lightning record page (or a classic page layout) in the terminal:
tab, section, label, API name, type, required on the page / in the database, read-only, visibility rules,
picklist values, formulas, lookup targets and help text. Fields from related records (`Account.Name`) are
followed to their own object.

It is read-only: it only runs queries, describes and `sf org login web`.

## Needs

- Python 3.8+ (standard library only, nothing to install)
- Salesforce CLI `sf` on PATH

## Run

```
python3 sf_page_fields.py          # opens the tool in your browser   (Windows: py sf_page_fields.py)
python3 sf_page_fields.py --cli    # same steps in the terminal
```

The browser version is a page served by the script itself on `127.0.0.1` (this computer only); keep the
terminal window open while you use it and press Quit in the page (or Ctrl+C) to stop. No Tkinter or other
GUI library is needed.

The tool walks you through:

1. **Authenticate**: pick an org this computer is already connected to, or log in (Production, Sandbox or My Domain URL) in the browser.
2. **Object**: type the API name or part of it to search.
3. **Record page**: pick one of the object's Lightning record pages, or type `l` to use a page layout. To see which page users get, open it in Lightning App Builder and check Activation.
4. **Placement**: reads where each field sits. Dynamic Forms pages give tab, section, page behaviour and visibility rules. A page with a Record Detail component also asks for the page layout behind it, since those fields live on the layout.
5. **Describe**: shows each field, grouped by section, plus a summary. In the browser the table has a filter box.

In the browser, step 4 also has **Export CSV**, **Export Excel** (.xlsx) and **Export PDF**. They export the rows shown,
so a filter applies. PDF opens the browser's print window: choose "Save as PDF" as the destination.

## The same steps by hand

```
sf data query -o ORG -q "SELECT DurableId FROM EntityDefinition WHERE QualifiedApiName='Object__c'"
sf data query -o ORG --use-tooling-api -q "SELECT Id, DeveloperName FROM FlexiPage WHERE EntityDefinitionId='<DurableId>' AND Type='RecordPage'"
sf data query -o ORG --use-tooling-api -q "SELECT Metadata FROM FlexiPage WHERE Id='<0M0...>'" --json
sf data query -o ORG --use-tooling-api -q "SELECT Id, Name FROM Layout WHERE TableEnumOrId='<DurableId>'"
sf data query -o ORG --use-tooling-api -q "SELECT Metadata FROM Layout WHERE Id='<00h...>'" --json
sf sobject describe -o ORG -s Object__c --json
```
