import json
import re
import sqlite3
import unicodedata
from contextlib import closing

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_groq import ChatGroq

from config import DB_PATH
from reviews_api import get_ratings_for_products


CATEGORY_ALIASES = {
    "keyboard and mouse": ("keyboard and mouse", "keyboard mouse combo", "keyboard and mouse combos"),
    "pc part": ("pc part", "pc parts", "pc component", "pc components", "computer parts", "computer components"),
    "laptop": ("laptop", "laptops", "notebook", "notebooks"),
    "smartphone": ("smartphone", "smartphones", "phone", "phones", "mobile phone", "mobile phones"),
    "headphones": ("headphone", "headphones", "earbud", "earbuds", "earphone", "earphones", "headset", "headsets"),
    "mouse": ("mouse", "mice"),
    "keyboard": ("keyboard", "keyboards"),
    "monitor": ("monitor", "monitors"),
    "storage": ("storage",),
}
CATEGORY_TERMS = sorted(
    ((alias, category) for category, aliases in CATEGORY_ALIASES.items() for alias in aliases),
    key=lambda entry: len(entry[0]),
    reverse=True,
)
COUNT_QUESTION = re.compile(
    r"(?:how many (?:total )?|count (?:all |the )?)"
    r"(?P<category>.+?)(?: are there| do you have)?"
    r"(?: (?:are )?in (?:the |your |my )?catalog)?(?: in total| total)?"
)
COMPARISON_FIELDS = {
    "price": "Price",
    "cpu": "CPU",
    "gpu": "GPU",
    "ram_gb": "RAM",
    "storage_gb": "Storage",
    "os_name": "Operating system",
    "display_size_inch": "Display size",
    "gpu.vram_gb": "GPU memory",
    "cpu.core_count": "CPU cores",
    "cpu.thread_count": "CPU threads",
}
DEFAULT_COMPARISON_FIELDS = ("price", "cpu", "gpu", "ram_gb", "storage_gb")


def normalize_search(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def _catalog_count_answer(category):
    term = normalize_search(category or "")
    if term in ("", "product", "products", "item", "items", "catalog products", "catalog items"):
        where, parameters, label = "", (), ""
    else:
        canonical = next((name for alias, name in CATEGORY_TERMS if alias == term), None)
        if canonical is None:
            return None
        where, parameters, label = " WHERE category = ?", (canonical,), f"{canonical} "

    with closing(sqlite3.connect(DB_PATH)) as conn:
        total, = conn.execute("SELECT COUNT(*) FROM products" + where, parameters).fetchone()
    noun = "listing" if total == 1 else "listings"
    return f"There {'is' if total == 1 else 'are'} **{total:,}** {label}{noun} in the catalog."


def answer_catalog_count(question):
    match = COUNT_QUESTION.fullmatch(normalize_search(question))
    if match:
        return _catalog_count_answer(match["category"])
    return None


@tool(return_direct=True)
def count_catalog(category: str | None = None) -> str:
    """Count all catalog listings, or all listings in one category such as laptops."""
    answer = _catalog_count_answer(category)
    return answer or f"I couldn't match '{category}' to a catalog category."


def _catalog_rows(where, parameters, order_by="price, id", limit=None):
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.row_factory = sqlite3.Row
        conn.create_function("normalize_search", 1, normalize_search, deterministic=True)
        has_imports = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'catalog_imports'"
        ).fetchone()
        if has_imports:
            imported_fields = "i.source, i.specs, i.rating, i.rating_count"
            import_join = "LEFT JOIN catalog_imports AS i ON i.product_id = p.id"
        else:
            imported_fields = "NULL AS source, NULL AS specs, NULL AS rating, NULL AS rating_count"
            import_join = ""
        rows = conn.execute(
            f"""
            WITH catalog AS (
                SELECT p.id, p.name, p.category, p.price, {imported_fields}
                FROM products AS p {import_join}
            )
            SELECT * FROM catalog
            WHERE {where}
            ORDER BY {order_by}
            LIMIT ?
            """,
            (*parameters, -1 if limit is None else limit),
        ).fetchall()

    products = []
    for row in rows:
        product = {key: row[key] for key in ("id", "name", "category", "price")}
        product["specs"] = json.loads(row["specs"]) if row["specs"] else {}
        if row["source"]:
            product["source"] = "amazon.csv" if row["source"] == "amazon" else "laptops_cleaned.csv"
        if row["rating"] is not None or row["rating_count"] is not None:
            product["imported_rating"] = {
                "value": row["rating"],
                "count": row["rating_count"],
                "scale_max": 5 if row["source"] == "amazon" else None,
            }
        products.append(product)
    return products


def search_products(keyword, max_price=None, *, limit=None):
    query = normalize_search(keyword)
    terms = query
    conditions = []
    parameters = []
    for alias, category in CATEGORY_TERMS:
        if terms == alias:
            terms = ""
        elif terms.startswith(alias + " "):
            terms = terms[len(alias):].strip()
        elif terms.endswith(" " + alias):
            terms = terms[:-len(alias)].strip()
        else:
            continue
        if category in ("mouse", "keyboard"):
            conditions.append("category IN (?, ?)")
            parameters.extend((category, "keyboard and mouse"))
        else:
            conditions.append("category = ?")
            parameters.append(category)
        break

    searchable = """
        normalize_search(name || ' ' || category || ' ' ||
            coalesce(json_extract(specs, '$.brand'), '') || ' ' ||
            coalesce(json_extract(specs, '$.device_category'), '') || ' ' ||
            coalesce(json_extract(specs, '$.part_type'), ''))
    """
    for term in terms.split():
        conditions.append(f"instr({searchable}, ?) > 0")
        parameters.append(term)
    if max_price is not None:
        conditions.append("price <= ?")
        parameters.append(max_price)

    order_by = "price, id"
    if terms:
        order_by = f"(normalize_search(name) = ?) DESC, (instr(normalize_search(name), ?) > 0) DESC, {order_by}"
        parameters.extend((query, terms))
    return _catalog_rows(" AND ".join(conditions) or "1", parameters, order_by, limit)


def _add_local_ratings(products):
    if not products:
        return products

    product_ids = [product["id"] for product in products]
    ratings = get_ratings_for_products(product_ids)

    for product in products:
        rating = ratings.get(product["id"], {})
        product["average_rating"] = rating.get("average_rating")
        product["total_reviews"] = rating.get("total_reviews", 0)

    return products


def find_products(keyword: str, max_price: float | None = None, *, limit=None) -> list[dict]:
    return _add_local_ratings(search_products(keyword, max_price, limit=limit))


def compare_products(product_ids):
    ids = list(dict.fromkeys(product_ids))
    if not ids:
        return {"products": [], "missing_product_ids": []}

    placeholders = ", ".join("?" for _ in ids)
    rows = _add_local_ratings(_catalog_rows(f"id IN ({placeholders})", ids))
    by_id = {product["id"]: product for product in rows}
    products = [by_id[product_id] for product_id in ids if product_id in by_id]
    for product in products:
        specs = product["specs"]
        product["missing_specs"] = [
            label for label, value in (
                ("CPU model", specs.get("cpu", {}).get("model")),
                ("GPU model", specs.get("gpu", {}).get("model")),
                ("RAM", specs.get("ram_gb")),
                ("storage", specs.get("storage_gb")),
            ) if value is None
        ]
    return {"products": products, "missing_product_ids": [value for value in ids if value not in by_id]}


@tool
def search_catalog(keyword: str, max_price: float | None = None) -> str:
    """Return up to 10 catalog rows by model, brand, or category, with IDs and available specs.

    Use max_price for an inclusive INR budget. Use a full model code to look up a specific variant.
    """
    return json.dumps(find_products(keyword, max_price, limit=10), ensure_ascii=False)


def _comparison_value(product, field):
    if field == "price":
        return f"₹{product['price']:,.2f}".removesuffix(".00")
    spec, _, attribute = field.partition(".")
    value = product["specs"].get(spec)
    if attribute:
        value = value.get(attribute) if isinstance(value, dict) else None
    if field in ("cpu", "gpu") and value:
        model = value.get("model")
        parts = [value.get("brand"), value.get("series") if field == "cpu" else None, model]
        label = " ".join(dict.fromkeys(part for part in parts if part))
        return label if model else f"{label} (model unavailable)"
    if value is None or isinstance(value, dict):
        return "Unavailable in catalog"
    if field.endswith("_gb"):
        return f"{value:g} GB"
    if field.endswith("_inch"):
        return f"{value:g} in"
    return str(value)


def _table_cell(value):
    return " ".join(value.split()).replace("|", r"\|")


@tool(return_direct=True)
def compare_catalog(model_queries: list[str], fields: list[str] | None = None) -> str:
    """Look up each requested model or model code and display a catalog comparison.

    Pass one model name or code per entry. The comparison is shown directly to the user
    and identifies models that are missing or ambiguous. Use fields for a focused comparison,
    e.g. ["cpu", "cpu.core_count"] or ["gpu", "ram_gb", "storage_gb"]. Use the exact catalog
    spec keys (including dotted keys). Include requested fields that may be unavailable.
    Defaults to price, CPU, GPU, RAM, and storage.
    """
    product_ids = []
    notes = []
    for query in dict.fromkeys(model_queries):
        term = normalize_search(query)
        if not term:
            continue
        candidates = search_products(query)
        exact = [row for row in candidates if normalize_search(row["name"]) == term]
        matches = exact or [
            row for row in candidates if f" {term} " in f" {normalize_search(row['name'])} "
        ]
        if len(matches) == 1:
            product_ids.append(matches[0]["id"])
        elif matches:
            names = ", ".join(row["name"] for row in matches[:3])
            notes.append(f"Multiple catalog products match **{query}**. Specify a model, such as {names}.")
        else:
            notes.append(f"**{query}** is missing from the catalog.")
            if candidates:
                alternatives = ", ".join(row["name"] for row in candidates[:3])
                notes.append(f"Related catalog matches include {alternatives}.")

    products = compare_products(product_ids)["products"]
    lines = []
    if products:
        fields = list(dict.fromkeys(fields or DEFAULT_COMPARISON_FIELDS))
        headers = [_table_cell(p["name"]) for p in products]
        lines.append("| Spec | " + " | ".join(headers) + " |")
        lines.append("| --- |" + " --- |" * len(products))
        for field in fields:
            label = _table_cell(COMPARISON_FIELDS.get(field, field.replace("_", " ")))
            values = [_table_cell(_comparison_value(product, field)) for product in products]
            lines.append(f"| {label} | " + " | ".join(values) + " |")
    sections = ["\n".join(lines)] if lines else []
    sections.extend(notes)
    return "\n\n".join(sections) or "No catalog products were selected for comparison."


def build_agent():
    load_dotenv()

    model = ChatGroq(model="openai/gpt-oss-20b", temperature=0)

    agent = create_agent(
        model=model,
        tools=[search_catalog, compare_catalog, count_catalog],
        system_prompt=(
            "You are a shopping assistant for an electronics store. "
            "Use count_catalog for the total number of listings in the catalog or a category. "
            "Search results are capped at ten and are for browsing. "
            "Use search_catalog for recommendations and lookups. Pass a category, brand, or model as the keyword "
            "and pass the INR budget separately as max_price. Display prices in ₹. "
            "If the user gives a dollar budget, ask for their budget in rupees. "
            "Use catalog rows for all product names, prices, specs, ratings, and recommendations. "
            "For comparisons, call compare_catalog with the requested model names or their most specific model codes. "
            "The tool checks the catalog for each model, handles missing and ambiguous matches, and displays the comparison. "
            "For a comparison focused on specific specs, pass the requested fields to compare_catalog. "
            "If a spec is missing, say which spec and which model. Use the recorded CPU or GPU model and series. "
            "Treat average_rating and total_reviews as store reviews. Label imported_rating with its CSV source. "
            "Report Amazon ratings out of 5 and laptop ratings as dataset scores with an unspecified scale."
        ),
    )
    return agent


if __name__ == "__main__":
    agent = build_agent()
    question = input("What are you shopping for? ")
    result = agent.invoke({
        "messages": [{"role": "user", "content": question}]
    })
    print(result["messages"][-1].content)
