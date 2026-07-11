"""
reset_db.py - wipes all leads from the database.

Run manually whenever you want a clean slate (e.g. after testing with fake
data). NOT called automatically by graph.py or app.py, since the CRM is
meant to accumulate leads over time, not reset on every run.

Usage:
    python reset_db.py
"""

from database import get_connection, init_db


def reset_leads():
    init_db()  # make sure the table exists first
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM leads")
    conn.commit()
    deleted = cur.rowcount
    conn.close()
    print(f"Cleared {deleted} lead(s) from the database.")


if __name__ == "__main__":
    confirm = input("This will delete ALL leads from data/leads.db. Type 'yes' to confirm: ")
    if confirm.strip().lower() == "yes":
        reset_leads()
    else:
        print("Cancelled - no changes made.")