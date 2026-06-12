from fastapi import FastAPI, Query, HTTPException
from fastapi.staticfiles import StaticFiles
import sqlite3
from datetime import datetime

app = FastAPI(title="Music Shop API")

app.mount("/images", StaticFiles(directory="images"), name="images")

def get_db_connection():
    conn = sqlite3.connect("music_shop.db")
    conn.row_factory = sqlite3.Row
    return conn

@app.get("/api/categories")
def get_categories():
    conn = get_db_connection()
    categories = conn.execute("SELECT * FROM Categories;").fetchall()
    conn.close()
    return [dict(cat) for cat in categories]

@app.get("/api/products")
def get_products(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    search: str = None,
    category_id: int = None,
    min_price: float = None,
    max_price: float = None,
    is_available: int = None,
    sort_by: str = Query("id"),
    order: str = Query("asc")
):
    conn = get_db_connection()
    
    base_query = "SELECT * FROM Products WHERE 1=1"
    count_query = "SELECT COUNT(*) FROM Products WHERE 1=1"
    params = []

    if search:
        base_query += " AND name LIKE ?"
        count_query += " AND name LIKE ?"
        params.append(f"%{search}%")

    if category_id:
        base_query += " AND category_id = ?"
        count_query += " AND category_id = ?"
        params.append(category_id)

    if min_price is not None:
        base_query += " AND price >= ?"
        count_query += " AND price >= ?"
        params.append(min_price)

    if max_price is not None:
        base_query += " AND price <= ?"
        count_query += " AND price <= ?"
        params.append(max_price)

    if is_available is not None:
        base_query += " AND is_available = ?"
        count_query += " AND is_available = ?"
        params.append(is_available)

    allowed_sort_fields = ["id", "price", "name", "rating"]
    if sort_by not in allowed_sort_fields:
        sort_by = "id"
    
    allowed_order = ["asc", "desc"]
    if order.lower() not in allowed_order:
        order = "asc"

    base_query += f" ORDER BY {sort_by} {order}"

    offset = (page - 1) * size
    base_query += " LIMIT ? OFFSET ?"
    
    total_found = conn.execute(count_query, params).fetchone()[0]
    extended_params = params + [size, offset]
    
    products = conn.execute(base_query, extended_params).fetchall()
    conn.close()

    has_next = (offset + size) < total_found

    return {
        "page": page,
        "size": size,
        "total_items": total_found,
        "has_next": has_next,
        "items": [dict(p) for p in products]
    }

@app.get("/api/products/{product_id}")
def get_product_by_id(product_id: int):
    conn = get_db_connection()
    product = conn.execute("SELECT * FROM Products WHERE id = ?;", (product_id,)).fetchone()
    conn.close()
    
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    return dict(product)

@app.post("/api/orders")
def create_order(order_data: dict):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    try:
        total_price = 0.0
        validated_items = []

        for item in order_data["items"]:
            p_id = item["product_id"]
            qty = item["quantity"]

            product = cursor.execute("SELECT price, stock_quantity, name FROM Products WHERE id = ?;", (p_id,)).fetchone()
            if not product:
                raise HTTPException(status_code=400, detail=f"Товар с ID {p_id} не существует.")
            
            if product["stock_quantity"] < qty:
                raise HTTPException(
                    status_code=400, 
                    detail=f"Недостаточно товара '{product['name']}' на складе. Осталось: {product['stock_quantity']}"
                )
            
            item_total = product["price"] * qty
            total_price += item_total
            validated_items.append((p_id, qty, product["price"], product["stock_quantity"]))

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        cursor.execute("""
            INSERT INTO Orders (customer_name, customer_phone, total_price, order_date)
            VALUES (?, ?, ?, ?);
        """, (order_data["customer_name"], order_data["customer_phone"], round(total_price, 2), now_str))
        
        order_id = cursor.lastrowid

        for p_id, qty, price, current_stock in validated_items:
            cursor.execute("""
                INSERT INTO OrderItems (order_id, product_id, quantity, price_at_purchase)
                VALUES (?, ?, ?, ?);
            """, (order_id, p_id, qty, price))

            new_stock = current_stock - qty
            is_avail = 1 if new_stock > 0 else 0
            cursor.execute("""
                UPDATE Products SET stock_quantity = ?, is_available = ? WHERE id = ?;
            """, (new_stock, is_avail, p_id))

        conn.commit()
        return {"status": "success", "message": "Заказ успешно оформлен", "order_id": order_id}

    except Exception as e:
        conn.rollback()
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"Внутренняя ошибка сервера: {str(e)}")
    finally:
        conn.close()