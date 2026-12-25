# AI Shopping Agent

**Project website screenshot**

![AI Shopping Agent showing headphone recommendations under ₹5,000](project-website.png)

Search an electronics catalog by brand, model, or category, set a budget in rupees, and compare products by price, specifications, and ratings. The Streamlit chat interface uses LangChain and Groq to query a local SQLite catalog.

## Run locally

With Python 3.13, run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe setup_db.py
```

Create a local `.env` file with `GROQ_API_KEY=your_key_here` and replace the placeholder with your Groq API key. Start the app with

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Try asking “How many laptops are in the catalog?” or “Show me headphones under ₹5,000.”

## Expand the catalog

The setup script adds 15 sample products and their reviews. To import more listings, place your own `laptops_cleaned.csv` and `amazon.csv` in the project directory and run `.\.venv\Scripts\python.exe import_products.py`. The importer uses both files and updates existing listings on subsequent runs.
