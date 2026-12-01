import os
import sqlite3

DB_PASSWORD = os.environ["DB_PASSWORD"]


def find_customer(name):
    conn = sqlite3.connect("shop.db")
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM customers WHERE name = ?", [name])
    return cursor.fetchall()


def compute(a, b):
    return a + b
