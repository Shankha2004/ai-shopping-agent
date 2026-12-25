
import sqlite3
from pathlib import Path

from config import DB_PATH
PRODUCTS = [
    (1, "Lenovo IdeaPad Slim 3", "laptop", 45999,
     "Laptop with 16GB RAM and 512GB SSD for college and coding", 0),
    (2, "Acer Aspire 5", "laptop", 52999,
     "Laptop with 16GB RAM and 512GB SSD for work and coding", 0),
    (3, "ASUS TUF Gaming F15", "laptop", 69999,
     "Gaming laptop with dedicated graphics and 16GB RAM", 0),
    (4, "HP Pavilion Laptop", "laptop", 57999,
     "Everyday laptop for study, office work and programming", 0),
    (5, "Samsung Galaxy A55", "smartphone", 27999,
     "Smartphone with AMOLED display and large battery", 0),
    (6, "Google Pixel 8a", "smartphone", 39999,
     "Smartphone with advanced camera and clean Android", 0),
    (7, "OnePlus Nord CE", "smartphone", 24999,
     "Smartphone with fast charging and smooth display", 0),
    (8, "Sony WH-CH720N", "headphones", 7999,
     "Wireless headphones with active noise cancellation", 0),
    (9, "boAt Rockerz 450", "headphones", 1499,
     "Affordable wireless headphones for music", 0),
    (10, "Logitech G102", "mouse", 1299,
     "Wired gaming mouse with adjustable sensitivity", 0),
    (11, "Logitech M331", "mouse", 1199,
     "Quiet wireless mouse for study and office work", 0),
    (12, "Dell 24-inch Monitor", "monitor", 10999,
     "Full HD monitor for work, study and entertainment", 0),
    (13, "LG UltraGear Monitor", "monitor", 17999,
     "Gaming monitor with a high refresh rate", 0),
    (14, "Redragon Mechanical Keyboard", "keyboard", 2499,
     "Mechanical keyboard for gaming and typing", 0),
    (15, "Samsung 1TB SSD", "storage", 6999,
     "External solid-state drive for file storage and backups", 0),
]


def create_database():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA foreign_keys = ON")

        conn.execute(""" 
            create table if not exists products (
                id integer primary key,
                name text not null,
                category text not null,
                price real not null check(price>=0),
                description text,
                isorganic int default 0
            )
        """)

        conn.execute(""" 
            create table if not exists reviews (
                id integer primary key,
                product_id int not null,
                rating real not null check(rating>=1 and rating<=5),
                reviewer_name text,
                review_text text,
                foreign key(product_id) references products(id)
            )
        """)

        conn.execute(""" 
            create table if not exists orders (
                id integer primary key,
                product_id int not null,
                product_name text not null,
                price real not null,
                ordered_at default current_timestamp,
                foreign key(product_id) references products(id)
            )
        """)

        conn.executemany(""" 
            insert or ignore into products
            (id,name,category,price,description,isorganic)
            values(?,?,?,?,?,?)
        """, PRODUCTS)

        sample_reviews = [
            (1, 4.5, "Alex", "Good laptop for college."),
            (1, 4.0, "Riya", "Works well for coding."),
            (2, 4.5, "Sam", "Good performance for the price."),
            (3, 4.0, "Arjun", "Suitable for gaming."),
            (5, 4.5, "Mia", "Good screen and camera."),
            (6, 4.5, "Dev", "Excellent camera quality."),
            (8, 4.0, "Rohit", "Comfortable headphones."),
            (10, 4.5, "Anya", "Good gaming mouse."),
            (12, 4.0, "John", "Clear display."),
            (14, 4.5, "Neha", "Nice typing experience.")
        ]

        for product_id,rating,name,review in sample_reviews:
            exists= conn.execute(
                "select 1 from reviews where product_id= ? limit 1",
                (product_id,)
            ).fetchone()

            if not exists:
                conn.execute("""    
                    INSERT INTO reviews
                    (product_id, rating, reviewer_name, review_text)
                    VALUES (?, ?, ?, ?)
                """, (product_id, rating, name, review))

if __name__ == "__main__":
    create_database()
    print(f"Database Ready: {DB_PATH}")
    print(f"Sample products: {len(PRODUCTS)}")
