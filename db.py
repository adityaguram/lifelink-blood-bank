import os
import mysql.connector
from mysql.connector import Error
from dotenv import load_dotenv

load_dotenv()


def get_db_connection():
    """Return a new MySQL connection using settings from .env."""
    try:
        conn = mysql.connector.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", 3306)),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASSWORD", ""),
            database=os.getenv("DB_NAME", "lifelink_db"),
            autocommit=False,
        )
        return conn
    except Error as err:
        print(f"[DB ERROR] Could not connect to MySQL: {err}")
        raise