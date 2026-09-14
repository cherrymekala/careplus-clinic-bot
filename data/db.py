import sqlite3
import os
import json
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(__file__), "clinic.db")

def get_connection():
    """Get a database connection."""
    return sqlite3.connect(DB_PATH)

def init_db():
    """Initialize the database with tables and sample data."""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Doctors table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS doctors (
            doctor_id TEXT PRIMARY KEY,
            doctor_name TEXT NOT NULL,
            speciality TEXT NOT NULL,
            office_timing TEXT NOT NULL
        )
    """)
    
    # Customers table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            customer_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            phone TEXT NOT NULL
        )
    """)
    
    # Bookings table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bookings (
            booking_id TEXT PRIMARY KEY,
            doctor_id TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            appointment_date TEXT NOT NULL,
            appointment_time TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY (doctor_id) REFERENCES doctors (doctor_id),
            FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        )
    """)

    # Customer preferences for channels and quiet hours
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS customer_preferences (
            customer_id TEXT PRIMARY KEY,
            preferred_channels TEXT NOT NULL DEFAULT 'sms,whatsapp',
            quiet_start TEXT NOT NULL DEFAULT '22:00',
            quiet_end TEXT NOT NULL DEFAULT '07:00',
            timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
            telegram_chat_id TEXT,
            slack_webhook_url TEXT,
            whatsapp_number TEXT,
            FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        )
    """)

    # Webhook sessions for persistent conversation state
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS webhook_sessions (
            session_id TEXT PRIMARY KEY,
            state_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)

    # Reminder logs table (to avoid duplicate reminders)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS reminder_logs (
            booking_id TEXT NOT NULL,
            reminder_type TEXT NOT NULL,
            sent_at TEXT NOT NULL,
            PRIMARY KEY (booking_id, reminder_type),
            FOREIGN KEY (booking_id) REFERENCES bookings (booking_id)
        )
    """)
    
    # Insert sample doctors
    doctors = [
        ("D1", "Dr. Anil Sharma", "General Physician", "10:00-14:00"),
        ("D2", "Dr. Neha Verma", "Dermatologist", "11:00-16:00"),
        ("D3", "Dr. Rohit Mehta", "Orthopedic", "09:00-13:00"),
        ("D4", "Dr. Kavita Rao", "Pediatrician", "10:00-15:00"),
        ("D5", "Dr. Sanjay Iyer", "ENT Specialist", "12:00-17:00"),
    ]
    
    for doctor in doctors:
        cursor.execute(
            "INSERT OR IGNORE INTO doctors (doctor_id, doctor_name, speciality, office_timing) VALUES (?, ?, ?, ?)",
            doctor
        )
    
    conn.commit()
    conn.close()


def get_all_doctors():
    """Return all doctors."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT doctor_id, doctor_name, speciality, office_timing FROM doctors"
    )
    doctors = cursor.fetchall()
    conn.close()
    return doctors


def get_doctor_by_speciality(speciality):
    """Return first doctor matching a speciality."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT doctor_id, doctor_name, speciality, office_timing
        FROM doctors
        WHERE speciality = ?
        ORDER BY doctor_id ASC
        LIMIT 1
        """,
        (speciality,),
    )
    doctor = cursor.fetchone()
    conn.close()
    return doctor


def get_doctor_by_id(doctor_id):
    """Return doctor by ID."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT doctor_id, doctor_name, speciality, office_timing
        FROM doctors
        WHERE doctor_id = ?
        """,
        (doctor_id,),
    )
    doctor = cursor.fetchone()
    conn.close()
    return doctor


def create_customer(customer_id, name, phone):
    """Create a customer record."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO customers (customer_id, name, phone) VALUES (?, ?, ?)",
        (customer_id, name, phone),
    )
    cursor.execute(
        """
        INSERT OR IGNORE INTO customer_preferences
        (customer_id, preferred_channels, quiet_start, quiet_end, timezone, whatsapp_number)
        VALUES (?, 'sms,whatsapp', '22:00', '07:00', 'Asia/Kolkata', ?)
        """,
        (customer_id, phone),
    )
    conn.commit()
    conn.close()


def get_customer_by_phone(phone):
    """Return first customer matching phone number."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT customer_id, name, phone FROM customers WHERE phone = ? LIMIT 1",
        (phone,),
    )
    customer = cursor.fetchone()
    conn.close()
    return customer


def create_booking(
    booking_id,
    doctor_id,
    customer_id,
    appointment_date,
    appointment_time,
    status="CONFIRMED",
):
    """Create a booking record."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO bookings
        (booking_id, doctor_id, customer_id, appointment_date, appointment_time, status)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (booking_id, doctor_id, customer_id, appointment_date, appointment_time, status),
    )
    conn.commit()
    conn.close()


def get_bookings_by_doctor_and_date(doctor_id, appointment_date):
    """Return booked appointment times for a doctor on a date."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT appointment_time
        FROM bookings
        WHERE doctor_id = ? AND appointment_date = ?
        """,
        (doctor_id, appointment_date),
    )
    rows = cursor.fetchall()
    conn.close()
    return [row[0] for row in rows]


def get_booking_by_id(booking_id):
    """Return booking by ID."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT booking_id, doctor_id, customer_id, appointment_date, appointment_time, status
        FROM bookings
        WHERE booking_id = ?
        """,
        (booking_id,),
    )
    booking = cursor.fetchone()
    conn.close()
    return booking


def get_upcoming_bookings_between(start_dt, end_dt):
    """Return confirmed bookings scheduled between start and end datetimes.

    Args:
        start_dt: datetime start boundary (inclusive)
        end_dt: datetime end boundary (exclusive)
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            b.booking_id,
            b.appointment_date,
            b.appointment_time,
            c.name,
            c.phone,
            d.doctor_name,
            d.speciality
        FROM bookings b
        JOIN customers c ON b.customer_id = c.customer_id
        JOIN doctors d ON b.doctor_id = d.doctor_id
        WHERE b.status = 'CONFIRMED'
          AND datetime(b.appointment_date || ' ' || b.appointment_time)
              >= datetime(?)
          AND datetime(b.appointment_date || ' ' || b.appointment_time)
              < datetime(?)
        ORDER BY b.appointment_date, b.appointment_time
        """,
        (start_dt.strftime("%Y-%m-%d %H:%M:%S"), end_dt.strftime("%Y-%m-%d %H:%M:%S")),
    )
    rows = cursor.fetchall()
    conn.close()
    return rows


def has_reminder_been_sent(booking_id, reminder_type):
    """Check whether reminder for booking and type already exists."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT 1
        FROM reminder_logs
        WHERE booking_id = ? AND reminder_type = ?
        LIMIT 1
        """,
        (booking_id, reminder_type),
    )
    result = cursor.fetchone() is not None
    conn.close()
    return result


def mark_reminder_sent(booking_id, reminder_type):
    """Mark reminder as sent for de-duplication."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT OR IGNORE INTO reminder_logs (booking_id, reminder_type, sent_at)
        VALUES (?, ?, ?)
        """,
        (booking_id, reminder_type, datetime.utcnow().isoformat()),
    )
    conn.commit()
    conn.close()


def get_customer_preferences(customer_id):
    """Return customer reminder and provider preferences."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT preferred_channels, quiet_start, quiet_end, timezone,
               telegram_chat_id, slack_webhook_url, whatsapp_number
        FROM customer_preferences
        WHERE customer_id = ?
        """,
        (customer_id,),
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return {
            "preferred_channels": ["sms", "whatsapp"],
            "quiet_start": "22:00",
            "quiet_end": "07:00",
            "timezone": "Asia/Kolkata",
            "telegram_chat_id": None,
            "slack_webhook_url": None,
            "whatsapp_number": None,
        }

    channels = [c.strip() for c in (row[0] or "").split(",") if c.strip()]
    return {
        "preferred_channels": channels or ["sms", "whatsapp"],
        "quiet_start": row[1] or "22:00",
        "quiet_end": row[2] or "07:00",
        "timezone": row[3] or "Asia/Kolkata",
        "telegram_chat_id": row[4],
        "slack_webhook_url": row[5],
        "whatsapp_number": row[6],
    }


def upsert_customer_preferences(
    customer_id,
    preferred_channels,
    quiet_start="22:00",
    quiet_end="07:00",
    timezone="Asia/Kolkata",
    telegram_chat_id=None,
    slack_webhook_url=None,
    whatsapp_number=None,
):
    """Insert or update customer communication preferences."""
    channels = ",".join(preferred_channels) if isinstance(preferred_channels, list) else str(preferred_channels)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO customer_preferences
        (customer_id, preferred_channels, quiet_start, quiet_end, timezone,
         telegram_chat_id, slack_webhook_url, whatsapp_number)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(customer_id) DO UPDATE SET
            preferred_channels = excluded.preferred_channels,
            quiet_start = excluded.quiet_start,
            quiet_end = excluded.quiet_end,
            timezone = excluded.timezone,
            telegram_chat_id = excluded.telegram_chat_id,
            slack_webhook_url = excluded.slack_webhook_url,
            whatsapp_number = excluded.whatsapp_number
        """,
        (
            customer_id,
            channels,
            quiet_start,
            quiet_end,
            timezone,
            telegram_chat_id,
            slack_webhook_url,
            whatsapp_number,
        ),
    )
    conn.commit()
    conn.close()


def get_upcoming_bookings_with_customer_between(start_dt, end_dt):
    """Return upcoming confirmed bookings with customer_id for preference lookup."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            b.booking_id,
            b.customer_id,
            b.appointment_date,
            b.appointment_time,
            c.name,
            c.phone,
            d.doctor_name,
            d.speciality
        FROM bookings b
        JOIN customers c ON b.customer_id = c.customer_id
        JOIN doctors d ON b.doctor_id = d.doctor_id
        WHERE b.status = 'CONFIRMED'
          AND datetime(b.appointment_date || ' ' || b.appointment_time)
              >= datetime(?)
          AND datetime(b.appointment_date || ' ' || b.appointment_time)
              < datetime(?)
        ORDER BY b.appointment_date, b.appointment_time
        """,
        (start_dt.strftime("%Y-%m-%d %H:%M:%S"), end_dt.strftime("%Y-%m-%d %H:%M:%S")),
    )
    rows = cursor.fetchall()
    conn.close()
    return rows


def load_webhook_session_state(session_id):
    """Load persisted webhook session state by session id."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT state_json FROM webhook_sessions WHERE session_id = ?",
        (session_id,),
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None


def save_webhook_session_state(session_id, state):
    """Persist webhook session state as JSON."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO webhook_sessions (session_id, state_json, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            state_json = excluded.state_json,
            updated_at = excluded.updated_at
        """,
        (session_id, json.dumps(state), datetime.utcnow().isoformat()),
    )
    conn.commit()
    conn.close()

if __name__ == "__main__":
    print("Initializing database...")
    init_db()
    print("Database initialized successfully.")