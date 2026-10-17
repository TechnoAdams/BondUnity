"""BondUnity Employe engine: SupaMarket, CC Rider, CC Deliver.

Handles product marketplace, delivery rider verification, and delivery completion.
"""

import base64
import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Request, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from typing import Optional


DB_PATH = "bondunity.db"
EMPLOYE_MEDIA_DIR = os.path.join("uploads", "employe_media")
os.makedirs(EMPLOYE_MEDIA_DIR, exist_ok=True)


employe_router = APIRouter(prefix="/api/employe", tags=["employe"])


def get_current_user(token: str):
    # Deferred import: app.py imports this module, so importing app at
    # module load would be circular. At call time app is fully loaded.
    from app import get_current_user as _gcu
    return _gcu(token)


# ── DB Helper ──
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=10000;")
    except Exception:
        pass
    return conn


def init_employe_db():
    conn = _db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS employe_products (
                id TEXT PRIMARY KEY,
                seller_id TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                price INTEGER NOT NULL,
                currency TEXT DEFAULT 'USD',
                category TEXT DEFAULT '',
                image_path TEXT DEFAULT '',
                stock INTEGER DEFAULT 0,
                state TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS employe_deliveries (
                id TEXT PRIMARY KEY,
                buyer_id TEXT NOT NULL,
                seller_id TEXT NOT NULL,
                product_id TEXT NOT NULL,
                destination TEXT DEFAULT '',
                amount INTEGER NOT NULL,
                currency TEXT DEFAULT 'USD',
                status TEXT DEFAULT 'pending',
                rider_assigned TEXT DEFAULT '',
                verification_code TEXT DEFAULT '',
                completed INTEGER DEFAULT 0,
                refunded INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS employe_riders (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                state TEXT DEFAULT '',
                verification_pending INTEGER DEFAULT 1,
                rating REAL DEFAULT 0,
                total_earnings INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS employe_payments (
                id TEXT PRIMARY KEY,
                delivery_id TEXT NOT NULL,
                rider_id TEXT NOT NULL,
                amount INTEGER NOT NULL,
                status TEXT DEFAULT 'pending',
                paid_at TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS employe_reports (
                id TEXT PRIMARY KEY,
                reporter_id TEXT NOT NULL,
                rider_id TEXT NOT NULL,
                reason TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employe_products_seller ON employe_products(seller_id, state)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employe_deliveries_buyer ON employe_deliveries(buyer_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employe_deliveries_product ON employe_deliveries(product_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employe_riders_state ON employe_riders(state)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employe_reports_rider ON employe_reports(rider_id)")
        conn.commit()
        print("[BondUnity] Migrated employe tables: products, deliveries, riders, payments")
    except Exception as e:
        print("[BondUnity] employe migration skipped:", e)
    finally:
        conn.close()


# ── Models ──
class ProductCreate(BaseModel):
    title: str
    description: str = ""
    price: int
    currency: str = "USD"
    category: str = ""
    state: str = ""


class DeliveryCreate(BaseModel):
    buyer_id: str
    seller_id: str
    product_id: str
    destination: str
    amount: int
    currency: str = "USD"


class RiderCreate(BaseModel):
    user_id: str
    name: str
    state: str = ""


class PaymentCreate(BaseModel):
    delivery_id: str
    rider_id: str
    amount: int


# ── Product Routes ──

@employe_router.post("/products")
def create_product(req: ProductCreate, token: str):
    user = get_current_user(token)
    conn = _db()
    cid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    try:
        conn.execute(
            """INSERT INTO employe_products 
               (id, seller_id, title, description, price, currency, category, state, stock, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, user["id"], req.title, req.description, req.price, req.currency, req.category, req.state, 0, now, now),
        )
        conn.commit()
        return {"id": cid, "message": "Product listed successfully"}
    finally:
        conn.close()


@employe_router.get("/products")
def list_products(state: str = "", category: str = "", currency: str = "", token: str = ""):
    if token:
        get_current_user(token)
    conn = _db()
    c = conn.cursor()
    conds, params = [], []
    if state:
        conds.append("state=?")
        params.append(state)
    if category:
        conds.append("category=?")
        params.append(category)
    if currency:
        conds.append("currency=?")
        params.append(currency)
    q = "SELECT * FROM employe_products"
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY created_at DESC"
    c.execute(q, params)
    rows = c.fetchall()
    products = [dict(r) for r in rows]
    conn.close()
    return {"products": products}


@employe_router.get("/products/{product_id}")
def get_product(product_id: str, token: str = ""):
    conn = _db()
    c = conn.cursor()
    c.execute("SELECT * FROM employe_products WHERE id=?", (product_id,))
    row = c.fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Product not found")
    return dict(row)


# ── Delivery Routes ──

@employe_router.post("/deliveries")
def create_delivery(req: DeliveryCreate, token: str):
    import random as _random
    user = get_current_user(token)
    conn = _db()
    did = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    # 3-digit handover code: buyer tells it to the rider, rider verifies it.
    code = f"{_random.randint(100, 999)}"
    try:
        conn.execute(
            """INSERT INTO employe_deliveries
               (id, buyer_id, seller_id, product_id, destination, amount, currency, status, verification_code, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (did, user["id"], req.seller_id, req.product_id, req.destination, req.amount, req.currency, "pending", code, now, now),
        )
        conn.commit()
        return {"id": did, "message": "Delivery created", "status": "pending", "verification_code": code}
    finally:
        conn.close()


@employe_router.get("/deliveries")
def list_deliveries(token: str):
    user = get_current_user(token)
    conn = _db()
    c = conn.cursor()
    c.execute("SELECT * FROM employe_deliveries WHERE buyer_id=? ORDER BY created_at DESC", (user["id"],))
    rows = c.fetchall()
    deliveries = [dict(r) for r in rows]
    conn.close()
    return {"deliveries": deliveries}


@employe_router.get("/deliveries/{delivery_id}")
def get_delivery(delivery_id: str, token: str):
    user = get_current_user(token)
    conn = _db()
    c = conn.cursor()
    c.execute("SELECT * FROM employe_deliveries WHERE id=? AND (buyer_id=? OR seller_id=?)", (delivery_id, user["id"], user["id"]))
    row = c.fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Delivery not found")
    return dict(row)


@employe_router.post("/deliveries/{delivery_id}/verify")
def verify_delivery(delivery_id: str, token: str, code: str = Form(...)):
    user = get_current_user(token)
    conn = _db()
    c = conn.cursor()
    c.execute("SELECT * FROM employe_deliveries WHERE id=?", (delivery_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Delivery not found")
    if row["buyer_id"] != user["id"]:
        conn.close()
        raise HTTPException(403, "Not your delivery")
    # Verify 3-digit code
    if code != row["verification_code"]:
        conn.close()
        raise HTTPException(400, "Invalid verification code")
    # Mark as completed
    now = datetime.utcnow().isoformat()
    conn.execute("UPDATE employe_deliveries SET status='completed', completed=1, updated_at=? WHERE id=?", (now, delivery_id))
    conn.commit()
    conn.close()
    return {"status": "completed", "message": "Delivery verified and completed"}


# ── Rider Routes ──

@employe_router.post("/riders")
def create_rider(req: RiderCreate, token: str):
    user = get_current_user(token)
    conn = _db()
    rid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    try:
        conn.execute(
            """INSERT INTO employe_riders 
               (id, user_id, name, state, verification_pending, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?)""",
            (rid, user["id"], req.name, req.state, 1, now, now),
        )
        conn.commit()
        return {"id": rid, "message": "Rider registered", "verification_pending": True}
    finally:
        conn.close()


@employe_router.get("/riders")
def list_riders(state: str = "", token: str = ""):
    conn = _db()
    c = conn.cursor()
    if state:
        c.execute("SELECT * FROM employe_riders WHERE state=? ORDER BY rating DESC", (state,))
    else:
        c.execute("SELECT * FROM employe_riders ORDER BY rating DESC")
    rows = c.fetchall()
    riders = [dict(r) for r in rows]
    conn.close()
    return {"riders": riders}


@employe_router.post("/riders/{rider_id}/verify")
def verify_rider(delivery_id: str, rider_id: str, token: str, code: str = Form(...)):
    """3-digit verification for rider. User gives code to rider, server verifies and pays."""
    user = get_current_user(token)
    conn = _db()
    c = conn.cursor()
    # Check delivery
    c.execute("SELECT * FROM employe_deliveries WHERE id=?", (delivery_id,))
    delivery = c.fetchone()
    if not delivery:
        conn.close()
        raise HTTPException(404, "Delivery not found")
    if delivery["buyer_id"] != user["id"]:
        conn.close()
        raise HTTPException(403, "Not your delivery")
    # Check rider
    c.execute("SELECT * FROM employe_riders WHERE id=?", (rider_id,))
    rider = c.fetchone()
    if not rider:
        conn.close()
        raise HTTPException(404, "Rider not found")
    # Verify code
    if code != delivery["verification_code"]:
        conn.close()
        raise HTTPException(400, "Invalid verification code")
    # Update delivery with rider assigned
    now = datetime.utcnow().isoformat()
    conn.execute(
        "UPDATE employe_deliveries SET rider_assigned=?, status='verified', verification_code='', updated_at=? WHERE id=?",
        (rider_id, now, delivery_id),
    )
    # Pay server immediately after verification
    # Calculate rider portion: e.g., -30 (40 other +30 profit to bond unity - secret)
    # User paid amount, rider gets 30% as portion, remainder goes to bond unity
    portion = delivery["amount"] * 30 // 100  # 30% portion to rider
    remainder = delivery["amount"] - portion
    # Create payment record
    pid = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO employe_payments 
           (id, delivery_id, rider_id, amount, status, paid_at, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (pid, delivery_id, rider_id, portion, "paid", now, now),
    )
    # Update rider earnings
    c.execute("SELECT total_earnings FROM employe_riders WHERE id=?", (rider_id,))
    row = c.fetchone()
    new_earnings = (row["total_earnings"] or 0) + portion
    conn.execute("UPDATE employe_riders SET total_earnings=?, updated_at=? WHERE id=?", (new_earnings, now, rider_id))
    # Update delivery status
    conn.execute("UPDATE employe_deliveries SET updated_at=? WHERE id=?", (now, delivery_id))
    conn.commit()
    conn.close()
    return {"status": "verified", "rider_portion": portion, "bond_unity_portion": remainder, "message": "Rider verified, payment distributed"}


@employe_router.post("/riders/{rider_id}/report")
def report_rider(rider_id: str, token: str, reason: str = Form(...)):
    user = get_current_user(token)
    conn = _db()
    cid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    try:
        conn.execute(
            """INSERT INTO employe_reports (id, reporter_id, rider_id, reason, created_at)
               VALUES (?,?,?,?,?)""",
            (cid, user["id"], rider_id, reason, now),
        )
        # Check if rider has 3 reports
        c.execute("SELECT COUNT(*) FROM employe_reports WHERE rider_id=?", (rider_id,))
        report_count = c.fetchone()[0]
        conn.close()
        if report_count >= 3:
            # Remove rider from system
            conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
            conn.execute("DELETE FROM employe_riders WHERE id=?", (rider_id,))
            conn.execute("UPDATE employe_deliveries SET status='refunded', refunded=1 WHERE rider_assigned=?", (rider_id,))
            conn.commit()
            conn.close()
            return {"status": "removed", "message": " Rider reported misbehavior - removed and refunds processed"}
        conn.close()
        return {"status": "recorded", "message": "Report recorded. 3 reports needed to remove rider."}
    except Exception as e:
        print(f"Report error: {e}")
        raise HTTPException(500, str(e))


# ── CC Deliver (Delivery Completion) Routes ──

@employe_router.post("/deliveries/{delivery_id}/complete")
def mark_delivery_complete(delivery_id: str, token: str, location_checks: int = Form(...)):
    """Track location verification. 3 checks required. If driver doesn't complete, refund user."""
    user = get_current_user(token)
    conn = _db()
    c = conn.cursor()
    c.execute("SELECT * FROM employe_deliveries WHERE id=?", (delivery_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Delivery not found")
    if row["buyer_id"] != user["id"]:
        conn.close()
        raise HTTPException(403, "Not your delivery")
    now = datetime.utcnow().isoformat()
    # Track location verification checks (employe_deliveries has no
    # location_checks column, so derive it: verified=1, completed=2, refunded=3)
    row = dict(row)
    current_checks = 2 if row.get("completed") else (1 if row.get("status") == "verified" else 0)
    new_checks = current_checks + (location_checks or 1)
    # If 3 checks completed
    if new_checks >= 3:
        # Refund user full amount
        conn.execute("UPDATE employe_deliveries SET status='refunded', refunded=1, updated_at=? WHERE id=?", (now, delivery_id))
        # Take rider money (portion already paid)
        rider_id = row.get("rider_assigned", "")
        if rider_id:
            # Find payment and mark as reversed/refunded
            c.execute("SELECT * FROM employe_payments WHERE delivery_id=? AND status='paid'", (delivery_id,))
            payment = c.fetchone()
            if payment:
                conn.execute("UPDATE employe_payments SET status='refunded', updated_at=? WHERE id=?", (now, payment["id"]))
        # Remove rider assignment
        conn.execute("UPDATE employe_deliveries SET rider_assigned=NULL, status='refunded' WHERE id=?", (delivery_id,))
        conn.commit()
    conn.close()
    return {"status": "tracked", "location_checks": new_checks, "refunded": new_checks >= 3}


@employe_router.get("/dashboard")
def employe_dashboard(token: str):
    user = get_current_user(token)
    conn = _db()
    c = conn.cursor()
    # Summary stats
    c.execute("SELECT COUNT(*) FROM employe_products WHERE seller_id=?", (user["id"],))
    products_count = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM employe_deliveries WHERE buyer_id=?", (user["id"],))
    deliveries_count = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM employe_riders WHERE user_id=?", (user["id"],))
    riders_count = c.fetchone()[0]
    # Recent products
    c.execute("SELECT * FROM employe_products WHERE seller_id=? ORDER BY created_at DESC LIMIT 5", (user["id"],))
    recent_products = [dict(r) for r in c.fetchall()]
    # Recent deliveries
    c.execute("SELECT * FROM employe_deliveries WHERE buyer_id=? ORDER BY created_at DESC LIMIT 5", (user["id"],))
    recent_deliveries = [dict(r) for r in c.fetchall()]
    # Recent riders
    c.execute("SELECT * FROM employe_riders WHERE user_id=? ORDER BY created_at DESC LIMIT 5", (user["id"],))
    recent_riders = [dict(r) for r in c.fetchall()]
    conn.close()
    return {
        "products_count": products_count,
        "deliveries_count": deliveries_count,
        "riders_count": riders_count,
        "recent_products": recent_products,
        "recent_deliveries": recent_deliveries,
        "recent_riders": recent_riders,
    }