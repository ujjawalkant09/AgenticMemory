# memory_module.py

import sqlite3
import json
import uuid
from datetime import datetime
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

client = OpenAI()
DB_NAME = "memory.db"


# -------------------------------
# DATABASE
# -------------------------------
def get_conn():
    return sqlite3.connect(DB_NAME)


def now():
    return datetime.utcnow().isoformat()


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS memory (
        id TEXT PRIMARY KEY,
        scope TEXT,
        user_id TEXT,
        tenant_id TEXT,
        namespace TEXT,
        key TEXT,
        value TEXT,
        is_default BOOLEAN,
        created_at TEXT,
        updated_at TEXT,
        UNIQUE(scope, user_id, tenant_id, namespace, key)
    )
    """)

    conn.commit()
    conn.close()


# -------------------------------
# DEFAULT FIELDS
# -------------------------------
DEFAULT_USER_FIELDS = [
    ("preferences", "response_style"),
    ("preferences", "language"),
    ("profile", "name"),
    ("profile", "role"),
]

DEFAULT_TENANT_FIELDS = [
    ("config", "timezone"),
    ("config", "response_style"),
    ("policy", "refund"),
]


# -------------------------------
# INITIALIZATION
# -------------------------------
def initialize_user(user_id, tenant_id):
    for ns, key in DEFAULT_USER_FIELDS:
        upsert_with_check({
            "scope": "user",
            "namespace": ns,
            "key": key,
            "value": None,
            "user_id": user_id,
            "tenant_id": tenant_id,
            "is_default": True
        })


def initialize_tenant(tenant_id):
    for ns, key in DEFAULT_TENANT_FIELDS:
        upsert_with_check({
            "scope": "tenant",
            "namespace": ns,
            "key": key,
            "value": None,
            "tenant_id": tenant_id,
            "is_default": True
        })


# -------------------------------
# LLM EXTRACTION
# -------------------------------
def extract_memory(message):
    prompt = f"""
    Extract structured memory.

    Rules:
    - Prefer known fields
    - Only create useful fields
    - Return JSON array

    Format:
    [
      {{
        "scope": "user" or "tenant",
        "namespace": "...",
        "key": "...",
        "value": "..."
      }}
    ]

    Message:
    "{message}"
    """

    res = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": prompt}],
        temperature=0
    )

    try:
        return json.loads(res.choices[0].message.content)
    except:
        return []


# -------------------------------
# VALIDATION
# -------------------------------
ALLOWED_USER_KEYS = {
    "preferences.response_style",
    "preferences.language",
    "profile.name",
    "profile.role"
}

ALLOWED_TENANT_KEYS = {
    "config.timezone",
    "config.response_style",
    "policy.refund",
    "communication.response_tone",
    # "company.name"
}


def is_safe_dynamic_key(key):
    return len(key) < 50 and "." in key


def validate(memories):
    valid = []

    for m in memories:
        full_key = f"{m['namespace']}.{m['key']}"

        if m["scope"] == "user":
            if full_key in ALLOWED_USER_KEYS:
                m["is_default"] = True
                valid.append(m)
            elif is_safe_dynamic_key(full_key):
                m["is_default"] = False
                valid.append(m)

        elif m["scope"] == "tenant":
            if full_key in ALLOWED_TENANT_KEYS:
                m["is_default"] = True
                valid.append(m)
            elif is_safe_dynamic_key(full_key):
                 m["is_default"] = False
                 valid.append(m)


    return valid


# -------------------------------
# UPSERT WITH CHANGE CHECK
# -------------------------------
def upsert_with_check(mem):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    SELECT value FROM memory
    WHERE scope=? AND user_id IS ? AND tenant_id IS ?
    AND namespace=? AND key=?
    """, (
        mem.get("scope"),
        mem.get("user_id"),
        mem.get("tenant_id"),
        mem.get("namespace"),
        mem.get("key")
    ))

    row = cur.fetchone()
    new_value = json.dumps(mem.get("value"))
    timestamp = now()

    if row:
        if row[0] == new_value:
            conn.close()
            return "no_change"

        cur.execute("""
        UPDATE memory
        SET value=?, updated_at=?
        WHERE scope=? AND user_id IS ? AND tenant_id IS ?
        AND namespace=? AND key=?
        """, (
            new_value,
            timestamp,
            mem.get("scope"),
            mem.get("user_id"),
            mem.get("tenant_id"),
            mem.get("namespace"),
            mem.get("key")
        ))

        conn.commit()
        conn.close()
        return "updated"

    cur.execute("""
    INSERT INTO memory (
        id, scope, user_id, tenant_id,
        namespace, key, value,
        is_default, created_at, updated_at
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        str(uuid.uuid4()),
        mem.get("scope"),
        mem.get("user_id"),
        mem.get("tenant_id"),
        mem.get("namespace"),
        mem.get("key"),
        new_value,
        mem.get("is_default", False),
        timestamp,
        timestamp
    ))

    conn.commit()
    conn.close()
    return "inserted"


# -------------------------------
# MAIN PROCESS FUNCTION
# -------------------------------
def process_message(user_id, tenant_id, message):
    extracted = extract_memory(message)
    valid = validate(extracted)

    results = []

    for m in valid:
        m["user_id"] = user_id if m["scope"] == "user" else None
        m["tenant_id"] = tenant_id

        status = upsert_with_check(m)

        results.append({
            "key": f"{m['namespace']}.{m['key']}",
            "status": status
        })

    return {
        "extracted": extracted,
        "stored": results
    }


# -------------------------------
# GET MEMORY
# -------------------------------
def get_memory(user_id, tenant_id):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    SELECT namespace, key, value
    FROM memory
    WHERE user_id=? OR tenant_id=?
    """, (user_id, tenant_id))

    rows = cur.fetchall()
    conn.close()

    result = {}
    for ns, key, val in rows:
        if ns not in result:
            result[ns] = {}
        result[ns][key] = json.loads(val)

    return result