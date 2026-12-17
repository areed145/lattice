"""The customer 360 use case: one golden record per customer (person or organization) across six systems.

This is the most common job for a tool like Lattice: master data management of customers. Each system knows part of
the picture and keys it its own way:

  crm        accounts (organizations, a few entered twice by different reps) and contacts, with who works where
  billing    legal customers (tax id, customer number), billing accounts and billing contacts
  support    help desk users (by email, some with a personal address) and organizations (by domain)
  shop       online shop customers: consumers, and some business contacts buying for themselves
  marketing  newsletter subscribers: an email address and a name
  dnb        a company data provider: DUNS, tax id, legal name and the corporate family

Orders, invoices and tickets stay in their systems; they hold references that Lattice resolves (data/external/).

Over four syncs:
  01-first          the first load. Duplicate CRM accounts join on their domain; a subsidiary entered with its
                    parent's website is kept apart by its tax id; two people share the ap@ mailbox; namesakes and
                    shoppers wait for review by name.
  02-next-week      a contact changes her surname (same email), new contacts and shoppers.
  03-next-month     a contact changes jobs: her old CRM contact is closed and a new one opened at her new company;
                    a consumer asks to be forgotten and is erased from the shop and marketing.
  04-fixes          after review: the connector sends shared mailboxes as a lookup-only scheme.

    python examples/usecases/customers/generate.py
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from dataset import Dataset  # noqa: E402

SYNCS = ["01-first", "02-next-week", "03-next-month", "04-fixes"]
R = random.Random(360)

FIRST = ["Ana", "Thomas", "Maria", "John", "Dana", "Priya", "Wei", "Olu", "Sofia", "Liam", "Noah", "Emma", "Ava", "Mateo",
         "Yuki", "Hana", "Omar", "Leila", "Ivan", "Greta", "Carlos", "Nina", "Raj", "Chloe", "Ben", "Zoe", "Sam", "Ines",
         "Felix", "Mia", "Lucas", "Aisha", "Kofi", "Elena", "Jonas", "Sara", "Diego", "Ruth", "Hugo", "Tara"]
LAST = ["Trujillo", "Hardy", "Lopez", "Smith", "Whitfield", "Patel", "Chen", "Adeyemi", "Rossi", "Murphy", "Novak", "Berg",
        "Kim", "Okafor", "Silva", "Tanaka", "Haddad", "Ivanova", "Moreau", "Schmidt", "Garcia", "Kowalski", "Nair",
        "Dubois", "Fischer", "Costa", "Larsen", "Mendes", "Sato", "Walsh"]
WORDS = ["Northwind", "Contoso", "Fabrikam", "Tailspin", "Wingtip", "Litware", "Proseware", "Adatum", "Woodgrove", "Lucerne",
         "Margie", "Trey", "Alpine", "Blue Yonder", "Coho", "Datum", "Fourth Coffee", "Graphic", "Humongous", "Lamna",
         "Relecloud", "Southridge", "VanArsdel", "Wide World", "Bellows", "Cascade", "Fernwood", "Granite", "Harbor",
         "Ironwood", "Juniper", "Keystone", "Lakeshore", "Meridian", "Nimbus", "Oakridge", "Pinnacle", "Quarry", "Redwood",
         "Summit"]
TRADES = ["Traders", "Logistics", "Foods", "Robotics", "Health", "Energy", "Analytics", "Outfitters", "Labs", "Holdings"]
SUFFIX = ["Inc.", "LLC", "Corp.", "Ltd", "Co."]
FREE = ["gmail.example", "outlook.example", "proton.example"]


def slug(s):
    return "".join(c for c in s.lower() if c.isalnum())


def main():
    ds = Dataset(SYNCS)
    orgs, people = [], []
    seen = {"Northwind Trading", "Northwind Traders"}      # the namesakes below
    for i in range(70):
        while True:
            name = f"{WORDS[R.randrange(len(WORDS))]} {TRADES[R.randrange(len(TRADES))]}"
            if name not in seen:
                seen.add(name)
                break
        orgs.append({"id": f"org/{slug(name)}", "name": name, "legal": f"{name} {SUFFIX[i % len(SUFFIX)]}",
                     "domain": f"{slug(name)}.example", "tax": f"{R.randrange(10, 99)}-{R.randrange(1000000, 9999999)}",
                     "duns": f"{R.randrange(100000000, 999999999)}", "cust": f"C{100000 + i * 37}", "crm": f"ACC-{3000 + i}",
                     "industry": TRADES[R.randrange(len(TRADES))], "billing": i % 7 != 0, "support": i % 3 != 2, "dnb": i % 5 != 4,
                     "crm_cust": i % 5 < 3, "crm_domain": i % 10 != 9, "parent": None})
    # a few corporate families: the subsidiary often shares the parent's brand and, in the CRM, its website
    for p in orgs[:6]:
        p["dnb"] = True                                       # the provider knows every parent it names
        sub = {**p, "id": p["id"] + "-uk", "name": p["name"] + " UK", "legal": p["name"] + " UK Ltd", "parent": p,
               "tax": f"GB{R.randrange(100000000, 999999999)}", "duns": f"{R.randrange(100000000, 999999999)}",
               "cust": f"C{200000 + len(orgs)}", "crm": f"ACC-{3500 + len(orgs)}", "billing": True, "support": False, "dnb": True,
               "crm_cust": False, "crm_domain": True, "domain": p["domain"], "shares_domain": True}
        orgs.append(sub)
    # two CRM accounts for one company, entered by different reps
    dup_crm = {o["id"]: f"ACC-{4000 + i}" for i, o in enumerate(orgs[10:16])}
    # namesakes: different companies whose names are close
    orgs.append({"id": "org/northwindtrading", "name": "Northwind Trading", "legal": "Northwind Trading Co.", "domain": "nwtrading.example",
                 "tax": "77-1234567", "duns": "123450001", "cust": "C900001", "crm": "ACC-5001", "industry": "Traders", "billing": True,
                 "support": False, "dnb": True, "crm_cust": True, "crm_domain": True, "parent": None})
    orgs.append({"id": "org/northwindtraders", "name": "Northwind Traders", "legal": "Northwind Traders Inc.", "domain": "northwind.example",
                 "tax": "12-3456789", "duns": "123450002", "cust": "C900002", "crm": "ACC-5002", "industry": "Traders", "billing": True,
                 "support": True, "dnb": True, "crm_cust": False, "crm_domain": False, "parent": None})   # CRM has neither: name only

    used = set()

    def person_name():
        while True:
            n = f"{FIRST[R.randrange(len(FIRST))]} {LAST[R.randrange(len(LAST))]}"
            if n not in used:
                used.add(n)
                return n

    for o in orgs:
        for k in range(R.randrange(2, 6)):
            n = person_name()
            first, last = n.split()
            people.append({"id": f"person/{slug(n)}", "name": n, "org": o, "email": f"{first.lower()}.{last.lower()}@{o['domain'].replace('.example', '') + ('-uk' if o.get('shares_domain') else '')}.example",
                           "personal": f"{first.lower()}{last[0].lower()}{R.randrange(10, 99)}@{FREE[R.randrange(3)]}" if R.random() < 0.35 else None,
                           "phone": f"+1 555 {R.randrange(1000, 9999)}", "title": R.choice(["Buyer", "CFO", "Engineer", "Office manager", "Director"]),
                           "crm": f"CON-{10000 + len(people)}", "billing": k == 0 and o["billing"], "support": R.random() < 0.5,
                           "shop": R.random() < 0.2, "marketing": R.random() < 0.4, "syncs": set(SYNCS)})
    for k in range(90):                                       # consumers: the shop and the newsletter only
        n = person_name()
        first, last = n.split()
        people.append({"id": f"person/{slug(n)}", "name": n, "org": None, "email": None,
                       "personal": f"{first.lower()}.{last.lower()}{R.randrange(1, 9)}@{FREE[R.randrange(3)]}", "phone": f"+1 555 {R.randrange(1000, 9999)}",
                       "crm": None, "billing": False, "support": R.random() < 0.15, "shop": True, "marketing": R.random() < 0.6,
                       "syncs": set(SYNCS)})
    # namesakes: two different John Smiths, at different companies
    for n, o in ((1, orgs[20]), (2, orgs[30])):
        people.append({"id": f"person/johnsmith-{n}", "name": "John Smith", "org": o, "email": f"john.smith@{o['domain']}",
                       "personal": None, "phone": f"+1 555 {R.randrange(1000, 9999)}", "title": "Buyer", "crm": f"CON-{10000 + len(people)}",
                       "billing": False, "support": True, "shop": False, "marketing": False, "syncs": set(SYNCS)})
    # stories
    married = people[3]
    married["new_name"] = f"{married['name']}-Garcia"                     # from 02 in the CRM; same email
    mover = next(p for p in people if p["org"] and p["personal"] and p["shop"]) if any(p["org"] and p["personal"] and p["shop"] for p in people) else people[8]
    mover["personal"] = mover["personal"] or f"{slug(mover['name'])}@{FREE[0]}"
    mover["shop"] = True
    new_org = orgs[40] if mover["org"] is not orgs[40] else orgs[41]
    first, last = mover["name"].split()
    mover["move"] = {"sync": "03-next-month", "date": "2026-10-01", "org": new_org, "crm": "CON-19999",
                     "email": f"{first.lower()}.{last.lower()}@{new_org['domain']}"}
    erased = next(p for p in people if p["org"] is None and p["marketing"])
    erased["syncs"] = {"01-first", "02-next-week"}
    late = [p for p in people if p["org"] is None][-10:]                  # new shoppers after the first load
    for p in late:
        p["syncs"] = {"02-next-week", "03-next-month", "04-fixes"}
    # two people at one company share the ap@ mailbox in billing
    shared_org = orgs[12]
    ap = [{"id": f"person/ap-{n}", "name": f"{n} (Accounts Payable)", "bname": n, "org": shared_org} for n in ("Rita Okafor", "Tom Berg")]

    for si, sync in enumerate(SYNCS):
        fixed = sync == "04-fixes"
        for src in ("crm", "billing", "support", "shop", "marketing", "dnb"):
            ds.touch(sync, src)
        for o in orgs:
            ids = {"name": o["name"]}
            if o["crm_domain"]:
                ids["domain"] = f"www.{o['domain']}" if len(o["name"]) % 2 else o["domain"]
            if o["crm_cust"]:
                ids["customer_no"] = o["cust"]
            ds.record(sync, "crm", o["id"], {"key": o["crm"], "kind": "organization", "name": o["name"], "identifiers": ids,
                                             "attributes": {"industry": o["industry"], "owner": random.Random(o["crm"]).choice(["jlee", "mpatel", "ksato"]),
                                                            "segment": "Enterprise" if o["parent"] is None and o["billing"] else "Mid-market"}})
            if o["id"] in dup_crm:
                ds.record(sync, "crm", o["id"], {"key": dup_crm[o["id"]], "kind": "organization", "name": o["name"].upper(),
                                                 "identifiers": {"domain": o["domain"]}, "attributes": {"owner": "rgomez", "industry": o["industry"]}})
            if o["billing"]:
                ds.record(sync, "billing", o["id"], {"key": f"CUST-{o['cust']}", "kind": "organization", "name": o["legal"],
                                                     "identifiers": {"tax_id": o["tax"], "customer_no": o["cust"], "name": o["legal"]},
                                                     "attributes": {"legal_name": o["legal"], "billing_address": f"{random.Random(o['tax']).randrange(10, 999)} Main St",
                                                                    "currency": "GBP" if o["parent"] else "USD"}})
                ds.record(sync, "billing", f"acct/{o['id']}", {"key": f"BA-{o['cust']}", "kind": "account", "name": f"{o['name']} main account",
                                                              "attributes": {"terms": "net 30", "currency": "GBP" if o["parent"] else "USD"}})
                ds.relation(sync, "billing", {"type": "owns", "from": f"billing:CUST-{o['cust']}", "to": f"billing:BA-{o['cust']}"}, o["id"], f"acct/{o['id']}")
            if o["support"]:
                ds.record(sync, "support", o["id"], {"key": f"org/{o['cust'][1:]}", "kind": "organization", "name": o["name"],
                                                     "identifiers": {"domain": o["domain"], "name": o["name"]}})
            if o["dnb"]:
                ds.record(sync, "dnb", o["id"], {"key": o["duns"], "kind": "organization", "name": o["legal"].upper(),
                                                 "identifiers": {"duns": o["duns"], "tax_id": o["tax"], "name": o["legal"]},
                                                 "attributes": {"legal_name": o["legal"], "employees": random.Random(o["duns"]).randrange(20, 5000),
                                                                "country": "GB" if o["parent"] else "US"}})
                if o["parent"]:
                    ds.relation(sync, "dnb", {"type": "subsidiary_of", "from": f"dnb:{o['duns']}", "to": f"duns={o['parent']['duns']}"},
                                o["id"], o["parent"]["id"])
        for p in people:
            if sync not in p["syncs"]:
                continue
            o = p["org"]
            mv = p.get("move")
            moved = mv and si >= SYNCS.index(mv["sync"])
            name = p.get("new_name") if p.get("new_name") and si >= 1 else p["name"]
            if p["crm"]:
                ids = {"email": [p["email"]] + ([p["personal"]] if p["personal"] and random.Random(p["crm"]).random() < 0.5 else []), "name": name}
                ds.record(sync, "crm", p["id"], {"key": p["crm"], "kind": "person", "name": name, "identifiers": ids,
                                                 "attributes": {"title": p["title"], "phone": p["phone"], "status": "former" if moved else "active"}})
                ds.relation(sync, "crm", {"type": "works_at", "from": f"crm:{p['crm']}", "to": f"crm:{o['crm']}",
                                          "valid_from": "2021-04-01", "valid_to": mv["date"] if moved else None}, p["id"], o["id"])
                if moved:
                    no = mv["org"]
                    ds.record(sync, "crm", p["id"], {"key": mv["crm"], "kind": "person", "name": name,
                                                     "identifiers": {"email": mv["email"], "name": name},
                                                     "attributes": {"title": "Head of purchasing", "phone": p["phone"], "status": "active"}})
                    ds.relation(sync, "crm", {"type": "works_at", "from": f"crm:{mv['crm']}", "to": f"crm:{no['crm']}", "valid_from": mv["date"]},
                                p["id"], no["id"])
            if p["billing"]:
                ds.record(sync, "billing", p["id"], {"key": f"BC-{p['crm'][4:]}", "kind": "person", "name": p["name"].upper(),
                                                     "identifiers": {"email": p["email"]}})
                ds.relation(sync, "billing", {"type": "contact_for", "from": f"billing:BC-{p['crm'][4:]}", "to": f"billing:BA-{o['cust']}"},
                            p["id"], f"acct/{o['id']}")
            if p["support"]:
                em = p["email"] if p["email"] and not (p["personal"] and len(p["name"]) % 3 == 0) else p["personal"]
                ds.record(sync, "support", p["id"], {"key": f"u/{slug(p['id'])}",
                                                     "kind": "person", "name": p["name"].split()[0] + " " + p["name"].split()[1][0] + ".",
                                                     "identifiers": {"email": em, "name": p["name"]}, "attributes": {"language": "en"}})
                if o and o["support"]:
                    ds.relation(sync, "support", {"type": "works_at", "from": f"support:u/{slug(p['id'])}", "to": f"support:org/{o['cust'][1:]}"},
                                p["id"], o["id"])
            if p["shop"] and p["personal"]:
                ds.record(sync, "shop", p["id"], {"key": f"SH{70000 + people.index(p)}", "kind": "person", "name": p["name"],
                                                  "identifiers": {"email": p["personal"], "name": p["name"], "phone": p["phone"]},
                                                  "attributes": {"shipping_city": random.Random(p["id"]).choice(["Austin", "Denver", "Leeds", "Boise"])}})
            if p["marketing"]:
                em = p["personal"] or p["email"]
                ds.record(sync, "marketing", p["id"], {"key": em.lower(), "kind": "person", "name": p["name"],
                                                       "identifiers": {"email": em, "name": p["name"]}, "attributes": {"consent": "opt-in"}})
        for a in ap:
            scheme = "shared_email" if fixed else "email"
            ds.record(sync, "billing", a["id"], {"key": f"BC-AP-{slug(a['bname'])}", "kind": "person", "name": a["name"],
                                                 "identifiers": {scheme: f"ap@{shared_org['domain']}"}})
            ds.relation(sync, "billing", {"type": "contact_for", "from": f"billing:BC-AP-{slug(a['bname'])}", "to": f"billing:BA-{shared_org['cust']}"},
                        a["id"], f"acct/{shared_org['id']}")

    # what stays outside: orders, invoices and tickets, each with a reference to its customer
    for p in people:
        if SYNCS[-1] in p["syncs"] and p["shop"] and p["personal"]:
            ds.external("shop_orders", f"email={p['personal'].upper()}", p["id"], order=f"SO-{len(ds.outside.get('shop_orders', [])) + 5000}")
    for o in orgs:
        if o["billing"]:
            ds.external("invoices", f"customer_no={o['cust']}", o["id"])
            ds.external("invoices", f"tax_id={o['tax'].replace('-', '')}", o["id"])
    for p in people:
        if SYNCS[-1] in p["syncs"] and p["support"]:
            ds.external("support_tickets", f"support:u/{slug(p['id'])}", p["id"])
    ds.write(os.path.join(HERE, "data"))


if __name__ == "__main__":
    main()
