import csv
import json
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


def _data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "./data"))


def load_donors() -> list[dict]:
    path = _data_dir() / "donors.json"
    with open(path) as f:
        return json.load(f)


def load_orders() -> list[dict]:
    path = _data_dir() / "orders.json"
    if not path.exists():
        return []
    with open(path) as f:
        return json.load(f)


def save_order(record: dict) -> None:
    """append one completed order record to orders.json"""
    path = _data_dir() / "orders.json"
    orders = load_orders()
    orders.append(record)
    with open(path, "w") as f:
        json.dump(orders, f, indent=2, ensure_ascii=False)


def next_row_no() -> int:
    return len(load_orders()) + 1


def export_csv(output_path: str) -> None:
    """dump everything from orders.json into a csv — handy for reports"""
    orders = load_orders()
    if not orders:
        print("no orders to export")
        return

    #column order matches the original table layout
    columns = [
        "no", "order_code", "order_date", "donor_code", "donor_name",
        "cluster_name", "product_name", "weight_est_kg", "quantity", "status",
    ]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(orders)

    print(f"exported {len(orders)} records to {output_path}")
