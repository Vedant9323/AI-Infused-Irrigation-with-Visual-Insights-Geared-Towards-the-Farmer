import sqlite3
from datetime import datetime

DB_NAME = "irrigation_history.db"

# =========================================================
# INIT
# =========================================================

def init_tables():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()

    # Manual Mode History (duration based)
    c.execute("""
        CREATE TABLE IF NOT EXISTS manual_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_time TEXT,
            end_time TEXT,
            duration_sec INTEGER,
            user TEXT
        )
    """)

    # AI Mode History (decision based)
    c.execute("""
        
        CREATE TABLE IF NOT EXISTS ai_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            time TEXT,
            crop TEXT,
            moisture REAL,
            threshold REAL,
            pump_state TEXT,
            reason TEXT,
            user Text
        )
    """)

    conn.commit()
    conn.close()


# =========================================================
# MANUAL MODE
# =========================================================

_manual_start = {}

def log_manual(pump_state, user):
    """
    Called when pump is manually switched ON / OFF
    Records duration automatically
    """
    global _manual_start
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    now = datetime.now()

    if pump_state == "ON":
        _manual_start[user] = now

    elif pump_state == "OFF" and user in _manual_start:
        start_time = _manual_start[user]
        duration = int((now - start_time).total_seconds())

        c.execute("""
            INSERT INTO manual_history
            (start_time, end_time, duration_sec, user)
            VALUES (?, ?, ?, ?)
        """, (
            start_time.strftime("%d-%m-%Y %H:%M:%S"),
            now.strftime("%d-%m-%Y %H:%M:%S"),
            duration,
            user
        ))

        del _manual_start[user]

    conn.commit()
    conn.close()


def get_manual_history():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()

    c.execute("""
        SELECT start_time, end_time, duration_sec, user
        FROM manual_history
        ORDER BY id DESC
    """)

    rows = c.fetchall()
    conn.close()
    return rows


# =========================================================
# AI MODE
# =========================================================

def log_ai(crop, moisture, threshold, pump_state, reason, user="AI Engine"):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()

    now = datetime.now().strftime("%d-%m-%Y %H:%M:%S")
    

    c.execute("""
        INSERT INTO ai_history
        (time, crop, moisture, threshold, pump_state, reason, user)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (now, crop, moisture, threshold, pump_state, reason, user))

    conn.commit()
    conn.close()


def get_ai_history():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()

    c.execute("""
        SELECT time, crop, moisture, threshold, pump_state, reason, user
        FROM ai_history
        ORDER BY id DESC
    """)

    rows = c.fetchall()
    conn.close()
    return rows


# =========================================================
# COMBINED HISTORY (FOR SINGLE PAGE)
# =========================================================

def get_combined_history(limit=100):

    manual = get_manual_history()
    ai = get_ai_history()

    combined = []

    # Manual entries (ON + OFF as separate events)
    for r in manual:
        # Pump ON
        combined.append({
            "time": r[0],
            "mode": "MANUAL",
            "pump": "ON",
            "duration": r[2],
            "user": r[3],
            "extra": None
        })

        # Pump OFF
        combined.append({
            "time": r[1],
            "mode": "MANUAL",
            "pump": "OFF",
            "duration": None,
            "user": r[3],
            "extra": None
        })
    # AI entries
        # AI entries
    for r in ai:
        combined.append({
            "time": r[0],
            "mode": "AI",
            "pump": r[4],
            "duration": None,
            "user": r[6],
            "crop": r[1],
            "extra": r[5]
        })

    # Sort newest first
    from datetime import datetime

    from datetime import datetime

    combined.sort(
        key=lambda x: datetime.strptime(x["time"], "%d-%m-%Y %H:%M:%S"),
        reverse=True
    )

    return combined[:limit] 


# =========================================================
# OPTIONAL BACKWARD COMPATIBILITY
# (Safe if old code still calls these)
# =========================================================

def init_history_table():
    init_tables()


def log_history(mode, pump_state):
    """
    Legacy wrapper (optional)
    """
    if mode == "MANUAL":
        log_manual(pump_state, "SYSTEM")
    elif mode == "AI":
        log_ai("unknown", 0, 0, pump_state)


def get_history():
    """
    Legacy wrapper returning tuple format
    (time, mode, pump)
    """
    records = get_combined_history()

    return [
        (r["time"], r["mode"], r["pump"])
        for r in records
    ]


# =========================================================
# DICT-FRIENDLY HELPERS (FOR UI)
# =========================================================

def get_manual_history_dict(limit=50):
    rows = get_manual_history()
    records = []

    for r in rows[:limit]:
        records.append({
            "start_time": r[0],
            "end_time": r[1],
            "duration": format_duration(r[2]),
            "user": r[3]
        })

    return records


def get_ai_history_dict(limit=50):
    rows = get_ai_history()
    records = []

    for r in rows[:limit]:
        records.append({
            "time": r[0],
            "crop": r[1],
            "moisture": r[2],
            "threshold": r[3],
            "pump_state": r[4],
            "reason": r[5],
            "user": r[6]
        })

    return records


def format_duration(seconds):
    if seconds is None:
        return "-"

    seconds = int(seconds)

    hrs = seconds // 3600
    mins = (seconds % 3600) // 60
    secs = seconds % 60

    parts = []
    if hrs > 0:
        parts.append(f"{hrs}h")
    if mins > 0:
        parts.append(f"{mins}m")
    if secs > 0 or not parts:
        parts.append(f"{secs}s")

    return " ".join(parts)



# =========================================================
# ACTIVITY OVERVIEW HELPERS
# =========================================================

def get_last_irrigation_event():
    """
    Returns (time, mode) of the most recent irrigation event
    """
    manual = get_manual_history()
    ai = get_ai_history()

    last_manual_time = manual[0][1] if manual else None  # end_time
    last_ai_time = ai[0][0] if ai else None              # time

    if last_manual_time and (not last_ai_time or last_manual_time > last_ai_time):
        return last_manual_time, "MANUAL"

    if last_ai_time:
        return last_ai_time, "AI"

    return None, None

def get_manual_runtime_today():
    """
    Returns total runtime today in seconds
    """
    today = datetime.now().strftime("%d-%m-%Y")
    rows = get_manual_history()

    total_sec = 0
    for r in rows:
        if r[0].startswith(today):  # start_time
            total_sec += r[2] or 0  # duration_sec

    return total_sec


def get_ai_decisions_today():
    """
    Returns count of AI decisions today
    """
    today = datetime.now().strftime("%d-%m-%Y")
    rows = get_ai_history()

    return sum(1 for r in rows if r[0].startswith(today))


def get_activity_summary():
    """
    Unified summary for Activity Overview panel
    """
    last_time, last_mode = get_last_irrigation_event()
    runtime_sec = get_manual_runtime_today()
    ai_today = get_ai_decisions_today()

    return {
        "last_irrigation": last_time,
        "last_mode": last_mode,
        "runtime_today": format_duration(runtime_sec),
        "ai_today": ai_today
    }

def get_crop_irrigation_stats():
    """
    Returns crop-wise irrigation stats for stacked bar chart
    (includes all crops, even with 0 activity)
    """
    from main import CROP_THRESHOLDS   # ensures all crops are included

    rows = get_ai_history()

    # Initialize all crops with zero counts
    stats = {
        crop: {"on": 0, "off": 0}
        for crop in CROP_THRESHOLDS.keys()
    }

    # Count actual AI decisions
    for time, crop, moisture, threshold, pump_state, reason, user in rows:
        if not crop or crop not in stats:
            continue

        if pump_state == "ON":
            stats[crop]["on"] += 1
        else:
            stats[crop]["off"] += 1

    return stats


def get_crop_selection_stats():
    """
    Returns number of times each crop was selected in AI mode
    """
    rows = get_ai_history()

    stats = {}

    for time, crop, moisture, threshold, pump_state, reason, user in rows:
        if not crop:
            continue

        stats[crop] = stats.get(crop, 0) + 1

    return stats