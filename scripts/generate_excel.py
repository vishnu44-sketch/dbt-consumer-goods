"""Generate sample FMCG manufacturing data as 5 Excel files in input_data/.

Company makes consumer goods: soap, shampoo, detergent, biscuits, drinks.
The data is random but repeatable (fixed seed). A few bad rows are planted on
purpose so the dbt tests have something real to catch; every one of them is
listed in input_data/planted_issues.csv (row_number = Excel row, header = row 1).
"""

import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

SEED = 42
OUT_DIR = Path(__file__).resolve().parent.parent / "input_data"
YEAR_START, YEAR_END = date(2025, 1, 1), date(2025, 12, 31)

random.seed(SEED)

# Every row gets a hidden id (_rid) so planted issues can be found again after
# duplicates are added and rows are sorted. Excel row numbers are worked out at the end.
_next_rid = 0
planted = []  # (file, rid, column, rule, issue)


def new_rid():
    global _next_rid
    _next_rid += 1
    return _next_rid


def plant(file, rid, column, rule, issue):
    planted.append((file, rid, column, rule, issue))


def rand_date(start=YEAR_START, end=YEAR_END):
    return start + timedelta(days=random.randint(0, (end - start).days))


# ---------------------------------------------------------------- sizes
N_PRODUCTS = 500        # products.xlsx (before the planted duplicate)
N_DISTRIBUTORS = 100
N_BATCHES = 1500
INV_PER_WAREHOUSE = 50  # batches in stock per warehouse per month-end -> 12 x 5 x 50 = 3,000 rows
N_SALES_LINES = 4995    # + 5 planted duplicate lines = 5,000 rows in sales_orders.xlsx

# ---------------------------------------------------------------- products
# Products = brand x product type x pack size. Brand names are made up.
# product type: (name, [(pack_size, base mrp INR)], shelf_life_days)
catalogue = {
    "Personal Care": {
        "brands": ["Neem Fresh", "Sandal Glow", "Silk Smooth", "Aloe Care", "Herbal Touch",
                   "Pure Glow", "Rose Garden", "Mint Cool", "Lotus Bloom"],
        "types": [
            ("Bath Soap", [("75 g", 28), ("100 g", 38), ("125 g", 55), ("4 x 100 g", 140)], 1095),
            ("Shampoo", [("6 ml", 2), ("180 ml", 145), ("340 ml", 245), ("650 ml", 399)], 730),
            ("Hair Oil", [("100 ml", 60), ("200 ml", 110), ("500 ml", 250)], 730),
            ("Toothpaste", [("100 g", 65), ("150 g", 95), ("200 g", 120)], 730),
            ("Hand Wash", [("200 ml", 99), ("750 ml", 179)], 730),
            ("Face Wash", [("50 ml", 85), ("100 ml", 149)], 730),
            ("Talcum Powder", [("100 g", 75), ("300 g", 185)], 1095),
            ("Body Lotion", [("200 ml", 199), ("400 ml", 349)], 730),
        ],
    },
    "Home Care": {
        "brands": ["Bright Wash", "Matic", "Sparkle", "Fresh Home", "Shine Pro", "Clean Max",
                   "Blue Wave", "Pine Fresh"],
        "types": [
            ("Detergent Powder", [("500 g", 65), ("1 kg", 125), ("4 kg", 460)], 1095),
            ("Liquid Detergent", [("500 ml", 135), ("1 l", 245), ("2 l", 469)], 730),
            ("Detergent Bar", [("150 g", 20), ("250 g", 30)], 1095),
            ("Dishwash Bar", [("200 g", 25), ("500 g", 55)], 1095),
            ("Dishwash Gel", [("250 ml", 65), ("500 ml", 115)], 730),
            ("Floor Cleaner", [("500 ml", 110), ("1 l", 199)], 730),
            ("Toilet Cleaner", [("500 ml", 99), ("1 l", 179)], 730),
            ("Glass Cleaner", [("500 ml", 105)], 730),
            ("Fabric Conditioner", [("400 ml", 120), ("860 ml", 230)], 730),
        ],
    },
    "Food & Beverages": {
        "brands": ["Golden Bake", "Morning Star", "Happy Crunch", "Royal Bake", "Fresh Valley",
                   "Desi Treat", "Cool Sip"],
        "types": [
            ("Glucose Biscuits", [("100 g", 10), ("250 g", 25)], 180),
            ("Cream Biscuits", [("60 g", 10), ("120 g", 30)], 180),
            ("Marie Biscuits", [("150 g", 20), ("300 g", 40)], 270),
            ("Butter Cookies", [("100 g", 35), ("200 g", 60)], 180),
            ("Salted Crackers", [("75 g", 10), ("150 g", 30)], 180),
            ("Digestive Biscuits", [("250 g", 60), ("400 g", 95)], 240),
            ("Mango Drink", [("200 ml", 15), ("600 ml", 40), ("1.2 l", 75)], 270),
            ("Lemon Soda", [("250 ml", 20), ("750 ml", 40)], 180),
            ("Energy Drink", [("250 ml", 125)], 365),
            ("Masala Lassi", [("200 ml", 25)], 90),
            ("Drinking Water", [("500 ml", 10), ("1 l", 20)], 365),
            ("Namkeen Mix", [("150 g", 35), ("400 g", 85)], 120),
        ],
    },
}
# Which plant makes which category.
plants_for = {"Personal Care": ["PL01"], "Home Care": ["PL02"], "Food & Beverages": ["PL03", "PL04"]}

combos = []
for category, c in catalogue.items():
    for brand in c["brands"]:
        for ptype, packs, shelf in c["types"]:
            for pack, base_mrp in packs:
                # Each brand prices a little differently.
                mrp = max(1, round(base_mrp * random.choice([0.9, 1.0, 1.0, 1.1, 1.2])))
                combos.append((category, f"{brand} {ptype}", pack, float(mrp), shelf))
combos = sorted(random.sample(combos, N_PRODUCTS), key=lambda x: (x[0], x[1], x[3]))

product_rows = []
for n, (category, name, pack, mrp, shelf) in enumerate(combos, start=1):
    product_rows.append({"_rid": new_rid(), "sku_id": f"SKU{n:03d}", "product_name": name,
                         "category": category, "pack_size": pack, "mrp": mrp,
                         "shelf_life_days": shelf, "is_active": "Y"})
products = pd.DataFrame(product_rows)
# Two discontinued products (valid master data: is_active = N, not sold any more).
products.loc[products["sku_id"].isin(["SKU010", "SKU027"]), "is_active"] = "N"

sku_info = {r["sku_id"]: r for r in product_rows}
for sku in ["SKU010", "SKU027"]:
    sku_info[sku]["is_active"] = "N"
active_skus = [s for s, r in sku_info.items() if r["is_active"] == "Y"]

# Planted: invalid is_active value.
for sku, bad in [("SKU005", "Yes"), ("SKU033", "y")]:
    i = products.index[products["sku_id"] == sku][0]
    products.at[i, "is_active"] = bad
    plant("products.xlsx", products.at[i, "_rid"], "is_active", "R009",
          f"is_active = '{bad}' (allowed: Y/N)")

# Planted: duplicated sku_id (the same product row appears twice).
dup = products[products["sku_id"] == "SKU017"].copy()
dup["_rid"] = new_rid()
plant("products.xlsx", dup["_rid"].iloc[0], "sku_id", "R007", "duplicate sku_id SKU017 (row appears twice)")
products = pd.concat([products, dup], ignore_index=True).sort_values("sku_id", kind="stable", ignore_index=True)

# ---------------------------------------------------------------- distributors
cities_by_region = {
    "North": ["Delhi", "Lucknow", "Jaipur", "Chandigarh", "Kanpur", "Amritsar", "Dehradun"],
    "South": ["Chennai", "Bengaluru", "Hyderabad", "Kochi", "Coimbatore", "Madurai", "Visakhapatnam"],
    "East": ["Kolkata", "Bhubaneswar", "Patna", "Guwahati", "Ranchi"],
    "West": ["Mumbai", "Pune", "Ahmedabad", "Surat", "Nagpur", "Vadodara"],
}
first = ["Sri Balaji", "Lakshmi", "Ganesh", "Shree Krishna", "Annapurna", "Vinayaka", "Om Sai",
         "Royal", "Metro", "Star", "Prime", "Jai Hind", "Mahalaxmi", "Bharat", "Sunrise",
         "Saraswati", "Durga", "Murugan", "Ashoka", "Kaveri", "Ganga", "Everest", "Nandi",
         "Vijay", "Surya"]
second = ["Distributors", "Traders", "Agencies", "Enterprises", "Marketing", "Sales Corporation",
          "Wholesale", "Supply Co"]
regions = list(cities_by_region)

dist_rows, used = [], set()
for n in range(1, N_DISTRIBUTORS + 1):
    while True:
        name = f"{random.choice(first)} {random.choice(second)}"
        if name not in used:
            used.add(name)
            break
    region = regions[(n - 1) % 4]
    city = random.choice(cities_by_region[region])
    email = name.lower().replace(" ", ".") + "@example.com"
    dist_rows.append({"_rid": new_rid(), "distributor_id": f"DIS{n:03d}", "distributor_name": name,
                      "region": region, "city": city, "email": email, "is_active": "Y"})
distributors = pd.DataFrame(dist_rows)
distributors.loc[distributors["distributor_id"] == "DIS028", "is_active"] = "N"  # valid inactive one
dist_ids = [d for d in distributors["distributor_id"] if d != "DIS028"]

# Planted: blank email.
for did in ["DIS007", "DIS019", "DIS024"]:
    i = distributors.index[distributors["distributor_id"] == did][0]
    distributors.at[i, "email"] = None
    plant("distributors.xlsx", distributors.at[i, "_rid"], "email", "R008", "email is blank")
# Planted: invalid is_active value.
for did, bad in [("DIS012", "Yes"), ("DIS030", "Active")]:
    i = distributors.index[distributors["distributor_id"] == did][0]
    distributors.at[i, "is_active"] = bad
    plant("distributors.xlsx", distributors.at[i, "_rid"], "is_active", "R009",
          f"is_active = '{bad}' (allowed: Y/N)")

# ---------------------------------------------------------------- production batches
batch_rows = []
for n in range(1, N_BATCHES + 1):
    sku = random.choice(active_skus)
    info = sku_info[sku]
    mfg = rand_date()
    produced = random.randint(20, 400) * 100
    rejected = int(produced * random.uniform(0, 0.02))
    batch_rows.append({"_rid": new_rid(), "batch_id": f"BAT{n:05d}",
                       "plant_id": random.choice(plants_for[info["category"]]), "sku_id": sku,
                       "mfg_date": mfg, "expiry_date": mfg + timedelta(days=info["shelf_life_days"]),
                       "qty_produced": produced, "qty_rejected": rejected})
batches = pd.DataFrame(batch_rows).sort_values(["mfg_date", "batch_id"], ignore_index=True)
# Renumber so batch_id follows manufacturing date order.
batches["batch_id"] = [f"BAT{n:05d}" for n in range(1, len(batches) + 1)]

# ---------------------------------------------------------------- inventory
# Month-end stock per warehouse: INV_PER_WAREHOUSE batches in stock (made before, not yet expired).
month_ends = [(date(2025, m + 1, 1) - timedelta(days=1)) if m < 12 else date(2025, 12, 31)
              for m in range(1, 13)]
inv_rows = []
for snap in month_ends:
    in_stock = batches[(batches["mfg_date"] <= snap) & (batches["expiry_date"] > snap)]
    for wh in [f"WH{w:02d}" for w in range(1, 6)]:
        for _, b in in_stock.sample(n=min(INV_PER_WAREHOUSE, len(in_stock)),
                                    random_state=random.randint(0, 10**6)).iterrows():
            inv_rows.append({"_rid": new_rid(), "warehouse_id": wh, "sku_id": b["sku_id"],
                             "batch_id": b["batch_id"], "snapshot_date": snap,
                             "qty_on_hand": random.randint(20, 2500)})
inventory = pd.DataFrame(inv_rows)

inv_idx = random.sample(range(len(inventory)), 15)
# Planted: negative qty_on_hand.
for i in inv_idx[:10]:
    inventory.at[i, "qty_on_hand"] = -random.randint(5, 150)
    plant("inventory.xlsx", inventory.at[i, "_rid"], "qty_on_hand", "R010", "qty_on_hand is negative")
# Planted: unknown sku_id.
for i in inv_idx[10:]:
    inventory.at[i, "sku_id"] = "SKU999"
    plant("inventory.xlsx", inventory.at[i, "_rid"], "sku_id", "R006",
          "sku_id SKU999 is not in products.xlsx")

# Planted (after inventory, so stock rows stay sensible): bad batch dates and rejects.
b_idx = random.sample(range(len(batches)), 20)
for k, i in enumerate(b_idx[:10]):
    mfg = batches.at[i, "mfg_date"]
    batches.at[i, "expiry_date"] = mfg if k == 0 else mfg - timedelta(days=random.randint(1, 60))
    plant("production_batches.xlsx", batches.at[i, "_rid"], "expiry_date", "R002",
          "expiry_date is on or before mfg_date")
for i in b_idx[10:]:
    batches.at[i, "qty_rejected"] = batches.at[i, "qty_produced"] + random.randint(50, 900)
    plant("production_batches.xlsx", batches.at[i, "_rid"], "qty_rejected", "R005",
          "qty_rejected is greater than qty_produced")

# ---------------------------------------------------------------- sales orders (one row per line)
so_rows = []
order_lines = {}  # order_id -> list of row positions
n = 0
while len(so_rows) < N_SALES_LINES:
    n += 1
    oid = f"SO{n:06d}"
    odate = rand_date()
    ship = odate + timedelta(days=random.randint(1, 7))
    if ship > YEAR_END or random.random() < 0.03:
        ship = None  # still pending
    dist = random.choice(dist_ids)
    skus = random.sample(active_skus, min(random.randint(1, 5), N_SALES_LINES - len(so_rows)))
    for line_no, sku in enumerate(skus, start=1):
        mrp = sku_info[sku]["mrp"]
        order_lines.setdefault(oid, []).append(len(so_rows))
        so_rows.append({"_rid": new_rid(), "order_id": oid, "line_no": line_no, "distributor_id": dist,
                        "sku_id": sku, "order_date": odate, "ship_date": ship,
                        "qty": random.randint(1, 40) * 12,
                        "unit_price": round(mrp * random.uniform(0.75, 0.90), 2),
                        "discount_pct": random.choice([0, 0, 0, 2, 5, 5, 7, 10, 12, 15])})
sales = pd.DataFrame(so_rows)

# Order-level problems go on single-line orders, so exactly one row is bad.
single = [v[0] for v in order_lines.values() if len(v) == 1 and pd.notna(sales.at[v[0], "ship_date"])]
order_level = random.sample(single, 15)
for i in order_level[:10]:
    od = sales.at[i, "order_date"]
    sales.at[i, "ship_date"] = od - timedelta(days=random.randint(1, 5))
    plant("sales_orders.xlsx", sales.at[i, "_rid"], "ship_date", "R003", "ship_date is before order_date")
for i in order_level[10:]:
    sales.at[i, "distributor_id"] = "DIS999"
    plant("sales_orders.xlsx", sales.at[i, "_rid"], "distributor_id", "R011",
          "distributor_id DIS999 is not in distributors.xlsx")

free = [i for i in range(len(sales)) if i not in set(order_level)]
line_level = random.sample(free, 35)
for i in line_level[:10]:
    sales.at[i, "qty"] = random.choice([0, -6, -12, -24])
    plant("sales_orders.xlsx", sales.at[i, "_rid"], "qty", "R001", "qty is zero or negative")
for i in line_level[10:20]:
    mrp = sku_info[sales.at[i, "sku_id"]]["mrp"]
    sales.at[i, "unit_price"] = round(mrp * random.uniform(1.10, 1.40), 2)
    plant("sales_orders.xlsx", sales.at[i, "_rid"], "unit_price", "R004",
          f"unit_price is above product mrp ({mrp:g})")
for i in line_level[20:30]:
    sales.at[i, "sku_id"] = "SKU999"
    plant("sales_orders.xlsx", sales.at[i, "_rid"], "sku_id", "R006", "sku_id SKU999 is not in products.xlsx")
# Planted: exact duplicate rows (same line loaded twice).
dups = sales.loc[line_level[30:35]].copy()
dups["_rid"] = [new_rid() for _ in range(len(dups))]
for _, d in dups.iterrows():
    plant("sales_orders.xlsx", d["_rid"], "(all)", "R007",
          f"exact duplicate of order {d['order_id']} line {d['line_no']}")
sales = pd.concat([sales, dups], ignore_index=True).sort_values(
    ["order_id", "line_no"], kind="stable", ignore_index=True)

# ---------------------------------------------------------------- write files
COLUMNS = {
    "products": ["sku_id", "product_name", "category", "pack_size", "mrp", "shelf_life_days", "is_active"],
    "distributors": ["distributor_id", "distributor_name", "region", "city", "email", "is_active"],
    "production_batches": ["batch_id", "plant_id", "sku_id", "mfg_date", "expiry_date",
                           "qty_produced", "qty_rejected"],
    "inventory": ["warehouse_id", "sku_id", "batch_id", "snapshot_date", "qty_on_hand"],
    "sales_orders": ["order_id", "line_no", "distributor_id", "sku_id", "order_date", "ship_date",
                     "qty", "unit_price", "discount_pct"],
}
tables = {"products": products, "distributors": distributors, "production_batches": batches,
          "inventory": inventory, "sales_orders": sales}

OUT_DIR.mkdir(exist_ok=True)
print(f"Writing Excel files to {OUT_DIR}\n")
row_of = {}  # (file, rid) -> Excel row number
for name, df in tables.items():
    file = f"{name}.xlsx"
    for pos, rid in enumerate(df["_rid"]):
        row_of[(file, rid)] = pos + 2  # row 1 is the header
    out = df[COLUMNS[name]].copy()
    for col in out.columns:
        if col.endswith("_date"):
            out[col] = pd.to_datetime(out[col])
    with pd.ExcelWriter(OUT_DIR / file, engine="openpyxl", date_format="YYYY-MM-DD",
                        datetime_format="YYYY-MM-DD") as writer:
        out.to_excel(writer, index=False, sheet_name=name)
    print(f"  {file:<26} {len(out):>6,} rows")

issues = pd.DataFrame(
    [{"file": f, "row_number": row_of[(f, rid)], "column": c, "rule": r, "issue": t}
     for f, rid, c, r, t in planted]
).sort_values(["file", "row_number"], ignore_index=True)
issues.to_csv(OUT_DIR / "planted_issues.csv", index=False)

print(f"\nPlanted {len(issues)} bad rows on purpose (see input_data/planted_issues.csv):\n")
print(issues.groupby(["rule", "file"]).size().rename("rows").to_string())
