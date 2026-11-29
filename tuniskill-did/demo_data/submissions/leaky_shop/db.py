import sqlite3

DB_PASSWORD = "admin123"


def find_customer(name):
    conn = sqlite3.connect("shop.db")
    cursor = conn.cursor()
    cursor.execute(f"SELECT * FROM customers WHERE name = '{name}'")
    return cursor.fetchall()


def compute(expression):
    return eval(expression)
