import sqlite3 
from pathlib import Path

from config import DB_PATH

def get_product_rating(product_id):

    conn= sqlite3.connect(DB_PATH)
    cursor= conn.cursor()

    cursor.execute(""" 
        select avg(rating),
        count(*)
        from reviews
        where product_id=?
    """,(product_id,))

    result= cursor.fetchone()

    average_rating, total_reviews = result

    return {
        "product_id": product_id,
        "average_rating": round(average_rating, 2) if average_rating is not None else None,
        "total_reviews": total_reviews
    }


def get_ratings_for_products(product_ids):

    if not product_ids:
        return []

    conn=sqlite3.connect(DB_PATH)
    cursor=conn.cursor()

    placeholders= ','.join('?' for _ in product_ids)

    query= f""" 
        SELECT 
            product_id,
            AVG(rating) as average_rating,
            COUNT(*) as total_reviews
            from reviews
            where product_id in ({placeholders})
            GROUP BY product_id
        """

    cursor.execute(query, product_ids)

    results= cursor.fetchall()

    conn.close()

    ratings= {}

    for product_id, average_rating, total_reviews in results:
        ratings[product_id] = {
            "average_rating": round(average_rating, 2) if average_rating is not None else None,
            "total_reviews": total_reviews
        }

    return ratings

if __name__ == "__main__":

    print("Single product rating:")
    print(get_product_rating(1))

    print("\nMultiple product ratings:")
    print(get_ratings_for_products([1, 2, 3, 5]))