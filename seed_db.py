"""
seed_db.py — Generates a realistic demo BigQuery database for ShopKeep AI.
Run once before launching the app:  python seed_db.py
You must properly set up ADC (Application Default Credentials) or service account keys.
"""
import os
import random
from datetime import date, timedelta
from typing import Any, List, Dict

from google.cloud import bigquery
from google.cloud.exceptions import NotFound

# Check if service-account.json exists in root and set it as ADC
_sa_path = os.path.join(os.path.dirname(__file__), "service-account.json")
if os.path.exists(_sa_path) and not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = _sa_path

PROJECT_ID = os.getenv("PROJECT_ID", "shopkeeper-ai")
# If using the provided service account, extract project ID automatically if not strictly set
import json
if os.path.exists(_sa_path):
    with open(_sa_path) as f:
        sa_data = json.load(f)
        if "project_id" in sa_data:
            PROJECT_ID = sa_data["project_id"]

DATASET_ID = f"{PROJECT_ID}.shopkeep_vitals"

PRODUCTS = [
    # (sku, name, category, unit, max_stock, reorder_point, cost_price, sell_price, shelf_life_days)
    ("MED001", "Paracetamol 500mg Strip",    "Medicine",  "strip",  200, 30,  12.0,  18.0,  365),
    ("MED002", "Cough Syrup 100ml",          "Medicine",  "bottle", 80,  15,  45.0,  65.0,  365),
    ("MED003", "Antacid Tablets",            "Medicine",  "strip",  150, 25,  20.0,  30.0,  730),
    ("MED004", "Vitamin C 500mg",            "Medicine",  "strip",  100, 20,  35.0,  50.0,  365),
    ("MED005", "ORS Sachet",                 "Medicine",  "sachet", 300, 50,   8.0,  12.0,  730),
    ("GRO001", "Amul Full Cream Milk 1L",    "Grocery",   "pouch",  120, 40,  28.0,  32.0,    3),
    ("GRO002", "Farm Eggs (Tray of 30)",     "Grocery",   "tray",    50, 10, 180.0, 210.0,   14),
    ("GRO003", "Aashirvaad Atta 5kg",        "Grocery",   "bag",     60, 10, 220.0, 265.0,  180),
    ("GRO004", "Fortune Sunflower Oil 1L",   "Grocery",   "bottle",  80, 15, 140.0, 165.0,  365),
    ("GRO005", "Maggi Noodles 70g",          "Grocery",   "pack",   200, 50,  14.0,  18.0,  365),
    ("BEV001", "Thums Up 2L",               "Beverage",  "bottle", 100, 30,  55.0,  70.0,  180),
    ("BEV002", "Frooti 200ml",              "Beverage",  "pack",   150, 40,  15.0,  20.0,   90),
    ("BEV003", "Red Bull 250ml",            "Beverage",  "can",     60, 15, 100.0, 135.0,  365),
    ("HYG001", "Dettol Soap 75g",           "Hygiene",   "bar",    100, 20,  35.0,  48.0,  730),
    ("HYG002", "Colgate Strong Teeth 200g", "Hygiene",   "tube",    80, 15,  80.0, 105.0,  730),
    ("SNK001", "Lays Classic 26g",          "Snack",     "pack",   200, 60,  10.0,  20.0,  180),
    ("SNK002", "Parle-G 100g",              "Snack",     "pack",   250, 70,  10.0,  15.0,  365),
    ("STN001", "Natraj Pencil (pack of 10)","Stationery","pack",    50, 10,  30.0,  45.0, 3650),
    ("STN002", "Classmate Notebook 200pg",  "Stationery","piece",   40, 10,  55.0,  75.0, 3650),
    ("UMB001", "Foldable Umbrella",         "Seasonal",  "piece",   30,  5, 180.0, 280.0, 3650),
]

PATIENTS = [
    ("P001", "Ramesh Kumar",    "+919876543210", "MED001", 30),
    ("P002", "Sunita Sharma",   "+919876543211", "MED003", 60),
    ("P003", "Abdul Rehman",    "+919876543212", "MED002", 90),
    ("P004", "Priya Iyer",      "+919876543213", "MED004", 30),
    ("P005", "Mohan Das",       "+919876543214", "MED005", 14),
]

DISTRIBUTORS = [
    ("D001", "Raj Pharma Wholesale",   "+919800001111", "Medicine"),
    ("D002", "City Grocery Suppliers", "+919800002222", "Grocery,Beverage,Snack"),
    ("D003", "Metro FMCG Depot",       "+919800003333", "Hygiene,Stationery,Seasonal"),
]

def ensure_dataset(client: bigquery.Client):
    try:
        client.get_dataset(DATASET_ID)
        print(f"Dataset {DATASET_ID} already exists.")
    except NotFound:
        print(f"Creating dataset {DATASET_ID}...")
        dataset = bigquery.Dataset(DATASET_ID)
        dataset.location = "US"
        client.create_dataset(dataset, timeout=30)
        print("Dataset created.")

def create_schema(client: bigquery.Client):
    schema_queries = [
        f"""
        CREATE TABLE IF NOT EXISTS `{DATASET_ID}.products` (
            sku STRING, name STRING, category STRING, unit STRING,
            max_stock INT64, reorder_point INT64, cost_price FLOAT64,
            sell_price FLOAT64, shelf_life_days INT64
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS `{DATASET_ID}.inventory` (
            sku STRING, batch_no STRING, quantity INT64,
            mfg_date DATE, expiry_date DATE, purchase_date DATE
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS `{DATASET_ID}.sales` (
            sku STRING, quantity INT64, sale_price FLOAT64,
            sale_date DATE, sale_time TIME
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS `{DATASET_ID}.patients` (
            patient_id STRING, name STRING, phone STRING,
            medicine_sku STRING, refill_days INT64, last_purchase DATE
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS `{DATASET_ID}.distributors` (
            distributor_id STRING, name STRING, phone STRING, categories STRING
        )
        """
    ]
    for q in schema_queries:
        client.query(q).result()

def insert_rows(client: bigquery.Client, table_name: str, records: List[Dict[str, Any]]):
    if not records:
        return
    table_id = f"{DATASET_ID}.{table_name}"
    
    # Simple truncate and load for seed data
    client.query(f"TRUNCATE TABLE `{table_id}`").result()
    
    errors = client.insert_rows_json(table_id, records)
    if errors:
        print(f"Errors occurred while inserting into {table_name}: {errors}")
    else:
        print(f"Inserted {len(records)} rows into {table_name}.")

def seed_db():
    client = bigquery.Client(project=PROJECT_ID)
    ensure_dataset(client)
    create_schema(client)

    # Prepare Products
    products_data = [
        {"sku": r[0], "name": r[1], "category": r[2], "unit": r[3], "max_stock": r[4], 
         "reorder_point": r[5], "cost_price": r[6], "sell_price": r[7], "shelf_life_days": r[8]}
        for r in PRODUCTS
    ]
    insert_rows(client, "products", products_data)

    # Prepare Inventory
    today = date.today()
    inventory_data = []
    
    for sku, *_, max_stock, _, _, _, shelf_life in PRODUCTS:
        n_batches = random.randint(1, 3)
        remaining = random.randint(int(max_stock * 0.1), max_stock)
        for b in range(n_batches):
            batch_qty = remaining // n_batches + (1 if b == 0 else 0)

            if shelf_life <= 14:
                days_to_expiry = random.randint(1, shelf_life)
            elif random.random() < 0.15:
                days_to_expiry = random.randint(5, 30)
            else:
                days_to_expiry = random.randint(60, shelf_life)
            
            expiry = today + timedelta(days=days_to_expiry)
            mfg    = expiry - timedelta(days=shelf_life)
            purchase = today - timedelta(days=random.randint(1, 30))
            
            inventory_data.append({
                "sku": sku, "batch_no": f"BATCH-{sku}-{b+1:02d}", "quantity": batch_qty,
                "mfg_date": str(mfg), "expiry_date": str(expiry), "purchase_date": str(purchase)
            })
    insert_rows(client, "inventory", inventory_data)

    # Prepare Sales
    sales_data = []
    for sku, name, category, _, max_stock, *_, sell_price, _ in PRODUCTS:
        base = max(1, max_stock // 20)
        for days_ago in range(365):
            sale_date = today - timedelta(days=days_ago)
            multiplier = 1.0

            if sale_date.weekday() == 4 and category == "Grocery":
                multiplier = 1.5
            if sale_date.weekday() in (5, 6) and category in ("Beverage", "Snack"):
                multiplier = 1.8
            if sku in ("GRO003", "GRO004") and days_ago < 10:
                continue
                
            qty = max(0, int(random.gauss(base * multiplier, base * 0.3)))
            if qty == 0:
                continue
            
            n_transactions = random.randint(1, max(1, qty // 3))
            for _ in range(n_transactions):
                t_qty = max(1, qty // n_transactions)
                sales_data.append({
                    "sku": sku, "quantity": t_qty, "sale_price": sell_price,
                    "sale_date": str(sale_date),
                    "sale_time": f"{random.randint(8,20):02d}:{random.randint(0,59):02d}:00"
                })
    insert_rows(client, "sales", sales_data)

    # Prepare Patients
    patients_data = []
    for pid, name, phone, sku, refill_days in PATIENTS:
        last = (today - timedelta(days=random.randint(refill_days - 5, refill_days + 5)))
        patients_data.append({
            "patient_id": pid, "name": name, "phone": phone,
            "medicine_sku": sku, "refill_days": refill_days, "last_purchase": str(last)
        })
    insert_rows(client, "patients", patients_data)

    # Prepare Distributors
    dist_data = [
        {"distributor_id": r[0], "name": r[1], "phone": r[2], "categories": r[3]}
        for r in DISTRIBUTORS
    ]
    insert_rows(client, "distributors", dist_data)

    print("BigQuery database seeded successfully.")

if __name__ == "__main__":
    seed_db()