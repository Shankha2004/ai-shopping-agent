import argparse
import csv
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from config import BASE_DIR, DB_PATH


CREATE_IMPORTS_TABLE = """
CREATE TABLE IF NOT EXISTS catalog_imports (
    source TEXT NOT NULL,
    source_key TEXT NOT NULL,
    product_id INTEGER NOT NULL UNIQUE REFERENCES products(id),
    owns_product INTEGER NOT NULL CHECK (owns_product IN (0, 1)),
    specs TEXT NOT NULL,
    rating REAL,
    rating_count INTEGER,
    PRIMARY KEY (source, source_key)
)
"""

LAPTOP_TEXT_SPECS = (
    "brand", "device_category", "cpu_brand", "cpu_family", "cpu_series",
    "cpu_model", "cpu_suffix", "gpu_brand", "gpu_series", "gpu_model",
    "gpu_type", "os_name",
)
LAPTOP_NUMERIC_SPECS = (
    "cpu_core_count", "cpu_thread_count", "cpu_p_cores", "cpu_e_cores",
    "cpu_lp_e_cores", "ram_gb", "storage_gb", "display_width_px",
    "display_height_px", "display_size_inch", "gpu_vram_gb", "warranty_years",
)

AMAZON_CATEGORIES = {
    "Smartphones": "smartphone",
    "Mice": "mouse",
    "GamingMice": "mouse",
    "Keyboards": "keyboard",
    "GamingKeyboards": "keyboard",
    "Keyboard&MouseSets": "keyboard and mouse",
    "Headsets": "headphones",
    "PCHeadsets": "headphones",
}

# These ASINs match models already in the project's starter catalog.
AMAZON_EXISTING_NAMES = {
    "B07PR1CL3S": "boAt Rockerz 450",
    "B01MQ2A86A": "Logitech M331",
    "B08LT9BMPP": "Logitech G102",
}


@dataclass
class Product:
    source_key: str
    name: str
    category: str
    price: float
    specs: dict = field(default_factory=dict)
    description: str | None = None
    rating: float | None = None
    rating_count: int | None = None


def number(value):
    value = value.strip().replace(",", "")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        return None
    result = float(value) if "." in value else int(value)
    return result if math.isfinite(result) else None


def inr_price(value):
    value = re.sub(r"^(?:₹|INR|Rs\.?)\s*", "", value.strip(), flags=re.IGNORECASE)
    return number(value)


def laptop_product(row):
    name = " ".join(row["model"].split())
    brand = row["brand"].strip()
    price = inr_price(row["price"])
    if not (name and brand) or price is None:
        return None

    values = {key: row[key].strip() for key in LAPTOP_TEXT_SPECS}
    values.update({key: number(row[key]) for key in LAPTOP_NUMERIC_SPECS})
    specs = {}
    for key, value in values.items():
        if value is None or value == "":
            continue
        group, _, label = key.partition("_")
        if group in ("cpu", "gpu"):
            specs.setdefault(group, {})[label] = value
        else:
            specs[key] = value

    # The file has no product ID. Brand and full model distinguish its variants.
    source_key = json.dumps([brand.casefold(), name.casefold()])
    return Product(source_key, name, "laptop", price, specs, rating=number(row["rating"]))


def amazon_product(row):
    source_key = row["product_id"].strip().upper()
    name = " ".join(row["product_name"].split())
    path = row["category"].strip().split("|")
    leaf = path[-1]
    specs = {}
    if "Headphones" in path:
        category = "headphones"
    elif path[:2] == ["Computers&Accessories", "Components"]:
        category = "pc part"
        part_type = {
            "InternalSolidStateDrives": "Internal SSD",
            "InternalHardDrives": "Internal HDD",
            "Memory": "RAM",
        }.get(leaf, leaf)
        # One listing in the internal hard drive category is an empty drive caddy.
        if leaf == "InternalHardDrives" and re.search(r"\bcaddy\b", name, re.IGNORECASE):
            return None
        specs["part_type"] = part_type
    else:
        category = AMAZON_CATEGORIES.get(leaf)

    if not (source_key and name and category):
        return None
    price = inr_price(row["discounted_price"])
    if price is None:
        price = inr_price(row["actual_price"])
    if price is None:
        return None

    rating = number(row["rating"])
    rating_count = number(row["rating_count"])
    return Product(
        source_key, name, category, price, specs,
        description=row["about_product"].strip() or None,
        rating=rating if rating is not None and 1 <= rating <= 5 else None,
        rating_count=rating_count if isinstance(rating_count, int) else None,
    )


def save_product(conn, source, product):
    details = (json.dumps(product.specs, sort_keys=True), product.rating, product.rating_count)
    fields = (product.name, product.category, product.price, product.description)
    current = conn.execute(
        """
        SELECT p.id, i.owns_product, i.specs, i.rating, i.rating_count,
               p.name, p.category, p.price, p.description
        FROM catalog_imports AS i JOIN products AS p ON p.id = i.product_id
        WHERE i.source = ? AND i.source_key = ?
        """,
        (source, product.source_key),
    ).fetchone()
    if current:
        product_id, owns_product, *previous = current
        changes = False
        if owns_product and tuple(previous[3:]) != fields:
            conn.execute(
                "UPDATE products SET name = ?, category = ?, price = ?, description = ? WHERE id = ?",
                (*fields, product_id),
            )
            changes = True
        if tuple(previous[:3]) != details:
            conn.execute(
                "UPDATE catalog_imports SET specs = ?, rating = ?, rating_count = ? WHERE product_id = ?",
                (*details, product_id),
            )
            changes = True
        return "updated" if changes else "skipped"

    match_name = product.name
    if source == "amazon":
        # Some ASINs describe the same variant with identical titles and descriptions.
        duplicate = conn.execute(
            """
            SELECT 1 FROM catalog_imports AS i JOIN products AS p ON p.id = i.product_id
            WHERE i.source = ? AND p.name = ? COLLATE NOCASE AND p.category = ?
              AND p.description IS ?
            LIMIT 1
            """,
            (source, product.name, product.category, product.description),
        ).fetchone()
        if duplicate:
            return "skipped"
        match_name = AMAZON_EXISTING_NAMES.get(product.source_key, match_name)
    matches = conn.execute(
        """
        SELECT p.id FROM products AS p
        WHERE p.name = ? COLLATE NOCASE AND p.category = ? COLLATE NOCASE
          AND NOT EXISTS (SELECT 1 FROM catalog_imports AS i WHERE i.product_id = p.id)
        LIMIT 2
        """,
        (match_name, product.category),
    ).fetchall()
    owns_product = len(matches) != 1
    if owns_product:
        product_id = conn.execute(
            "INSERT INTO products (name, category, price, description) VALUES (?, ?, ?, ?)",
            fields,
        ).lastrowid
    else:
        product_id = matches[0][0]
    conn.execute(
        """
        INSERT INTO catalog_imports (source, source_key, product_id, owns_product, specs, rating, rating_count)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (source, product.source_key, product_id, owns_product, *details),
    )
    return "added" if owns_product else "updated"


def import_csv(conn, path, source, parse_product, required_columns):
    counts = Counter()
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as csv_file:
        rows = csv.DictReader(csv_file)
        missing = required_columns.difference(rows.fieldnames or [])
        if missing:
            raise ValueError(f"{path.name} is missing columns: {', '.join(sorted(missing))}")
        for row in rows:
            if any(row[column] is None for column in required_columns):
                counts["skipped", None] += 1
                continue
            product = parse_product(row)
            if product is None:
                counts["skipped", None] += 1
                continue
            if product.source_key in seen:
                counts["skipped", product.category] += 1
                continue
            seen.add(product.source_key)
            status = save_product(conn, source, product)
            counts[status, product.category] += 1
    return counts


def import_products(db_path=DB_PATH, laptops_path=BASE_DIR / "laptops_cleaned.csv",
                    amazon_path=BASE_DIR / "amazon.csv"):
    db_uri = Path(db_path).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(db_uri, uri=True)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(CREATE_IMPORTS_TABLE)
        return {
            "laptops_cleaned.csv": import_csv(
                conn, Path(laptops_path), "laptops", laptop_product,
                {"model", "price", "rating", *LAPTOP_TEXT_SPECS, *LAPTOP_NUMERIC_SPECS},
            ),
            "amazon.csv": import_csv(
                conn, Path(amazon_path), "amazon", amazon_product,
                {"product_id", "product_name", "category", "discounted_price", "actual_price",
                 "rating", "rating_count", "about_product"},
            ),
        }


def main():
    parser = argparse.ArgumentParser(description="Import the laptop and Amazon CSVs into an existing catalog.")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="Path to the existing SQLite database")
    args = parser.parse_args()
    report = import_products(args.db)
    statuses = ("added", "updated", "skipped")
    for source, counts in report.items():
        totals = {status: sum(count for (action, _), count in counts.items() if action == status)
                  for status in statuses}
        print(f"{source}: " + ", ".join(f"{count} {status}" for status, count in totals.items()))
        for category in sorted({category for _, category in counts if category is not None}):
            summary = ", ".join(f"{counts[status, category]} {status}" for status in statuses)
            print(f"  {category}: {summary}")
        if counts["skipped", None]:
            print(f"  Outside selected categories or invalid: {counts['skipped', None]} skipped")


if __name__ == "__main__":
    main()
