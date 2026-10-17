"""
DSA User Database Manager for BondUnity
========================================
Implements Data Structures & Algorithms for O(1) user lookup and fast auth.

DSA Used:
---------
1. Custom Hash Table (Separate Chaining) - O(1) avg for email/username/id lookup
   - Hash function: polynomial rolling + modulo prime
   - Collision handling: separate chaining (linked list per bucket)
   - Dynamic resizing at load factor > 0.75

2. Bloom Filter - O(k) probabilistic check to avoid DB hit for non-existent users
   - k hash functions, bit array, 1% false positive rate
   - Saves DB query for invalid login attempts

3. Trie (Prefix Tree) - O(p) username prefix search, O(L) insert where L = len(username)
   - Used for /api/users/search autocomplete

4. LRU Cache (Doubly Linked List + Hash Map) - O(1) get/put for hot users
   - Caches 500 most recently accessed user records

5. B-Tree Concept via SQLite Indexes - O(log n) fallback on disk
   - CREATE INDEX on email, username, id for persistent storage

Architecture:
-------------
                    ┌─────────────┐
     Register/Login → │ Bloom Filter│ → if definitely not exists → reject fast (no DB)
                    └──────┬──────┘
                           │ maybe exists
                    ┌──────▼──────┐
                    │ LRU Cache   │ → O(1) hot user
                    └──────┬──────┘
                           │ miss
                    ┌──────▼──────┐
                    │ Hash Table  │ → O(1) avg in-memory (email, username, id maps)
                    └──────┬──────┘
                           │ miss (cold start)
                    ┌──────▼──────┐
                    │ SQLite +    │ → O(log n) indexed disk fallback + repopulate caches
                    │ B-Tree Idx  │
                    └─────────────┘

Complexity:
-----------
- Register: O(1) avg (hash check) + O(k) bloom insert + O(L) trie insert + O(log n) DB insert
- Login:    O(1) avg (hash lookup) + O(1) bcrypt verify - no DB hit for cached users
- Search prefix: O(p + k) where p=prefix len, k=results

Thread-safe via RLock.
"""

import sqlite3
import hashlib
import threading
import time
from collections import OrderedDict, deque
from typing import Optional, Dict, List, Any


# ──────────────────────────────────────────────────────────────────────────────
# 1. BLOOM FILTER - probabilistic O(k) negative lookup
# ──────────────────────────────────────────────────────────────────────────────
class BloomFilter:
    """Bloom Filter with k hash functions. No delete support (fits user DB)."""

    def __init__(self, capacity: int = 10000, error_rate: float = 0.01):
        import math
        # m = -(n * ln(p)) / (ln2^2)
        self.capacity = capacity
        self.error_rate = error_rate
        self.m = int(-(capacity * math.log(error_rate)) / (math.log(2) ** 2))
        # k = (m/n) * ln2
        self.k = max(1, int((self.m / capacity) * math.log(2)))
        self.bit_array = [0] * self.m
        self.n_inserted = 0

    def _hashes(self, key: str):
        """Generate k hash positions using double hashing technique."""
        h1 = int(hashlib.md5(key.encode()).hexdigest(), 16)
        h2 = int(hashlib.sha256(key.encode()).hexdigest(), 16)
        for i in range(self.k):
            yield (h1 + i * h2) % self.m

    def add(self, key: str):
        key = key.lower().strip()
        for pos in self._hashes(key):
            self.bit_array[pos] = 1
        self.n_inserted += 1

    def might_contain(self, key: str) -> bool:
        """O(k) - returns False if definitely NOT present, True if maybe present."""
        key = key.lower().strip()
        return all(self.bit_array[pos] == 1 for pos in self._hashes(key))

    def __len__(self):
        return self.n_inserted


# ──────────────────────────────────────────────────────────────────────────────
# 2. CUSTOM HASH TABLE - Separate Chaining
# ──────────────────────────────────────────────────────────────────────────────
class CustomHashTable:
    """
    DSA: Hash Table with Separate Chaining + Dynamic Resizing.
    - Buckets: List[List[ (key, value) ]]
    - Hash: polynomial rolling (base 31) % prime bucket count
    - Load factor threshold 0.75 triggers 2x resize + rehash
    """

    def __init__(self, initial_capacity: int = 2048):
        self._capacity = initial_capacity
        self._buckets: List[List[tuple]] = [[] for _ in range(self._capacity)]
        self._size = 0
        self._load_factor_threshold = 0.75

    def _hash(self, key: str) -> int:
        """Polynomial rolling hash - O(L) where L = len(key)"""
        key = key.lower().strip()
        h = 0
        prime = 31
        for ch in key:
            h = (h * prime + ord(ch)) & 0x7FFFFFFF  # keep positive 31-bit
        return h % self._capacity

    def _resize(self):
        """Rehash all entries into 2x capacity - O(n) amortized"""
        old_buckets = self._buckets
        self._capacity *= 2
        self._buckets = [[] for _ in range(self._capacity)]
        old_size = self._size
        self._size = 0
        for bucket in old_buckets:
            for k, v in bucket:
                self.put(k, v, _is_rehash=True)
        self._size = old_size  # put increments, but we reset; keep accurate
        # fix double count from put during rehash
        # Actually put with _is_rehash shouldn't trigger another resize
        # Recalculate size correctly
        self._size = sum(len(b) for b in self._buckets)

    def put(self, key: str, value: Any, _is_rehash: bool = False):
        """O(1) avg, O(n) worst if all collide (rare with good hash)."""
        if not _is_rehash and (self._size / self._capacity) > self._load_factor_threshold:
            self._resize()

        idx = self._hash(key)
        bucket = self._buckets[idx]
        norm_key = key.lower().strip()

        for i, (k, v) in enumerate(bucket):
            if k.lower().strip() == norm_key:
                bucket[i] = (k, value)  # update
                return

        bucket.append((key, value))
        if not _is_rehash:
            self._size += 1
        else:
            self._size += 1

    def get(self, key: str) -> Optional[Any]:
        """O(1) avg lookup"""
        idx = self._hash(key)
        bucket = self._buckets[idx]
        norm_key = key.lower().strip()
        for k, v in bucket:
            if k.lower().strip() == norm_key:
                return v
        return None

    def contains(self, key: str) -> bool:
        return self.get(key) is not None

    def remove(self, key: str) -> bool:
        idx = self._hash(key)
        bucket = self._buckets[idx]
        norm_key = key.lower().strip()
        for i, (k, v) in enumerate(bucket):
            if k.lower().strip() == norm_key:
                bucket.pop(i)
                self._size -= 1
                return True
        return False

    def __len__(self):
        return self._size

    def keys(self):
        for bucket in self._buckets:
            for k, _ in bucket:
                yield k

    def values(self):
        for bucket in self._buckets:
            for _, v in bucket:
                yield v

    def stats(self) -> dict:
        """For debugging / monitoring hash distribution"""
        non_empty = sum(1 for b in self._buckets if b)
        max_chain = max(len(b) for b in self._buckets) if self._buckets else 0
        avg_chain = self._size / non_empty if non_empty else 0
        return {
            "capacity": self._capacity,
            "size": self._size,
            "load_factor": round(self._size / self._capacity, 4),
            "non_empty_buckets": non_empty,
            "max_chain_length": max_chain,
            "avg_chain_length": round(avg_chain, 2),
        }


# ──────────────────────────────────────────────────────────────────────────────
# 3. TRIE - Prefix Tree for username autocomplete
# ──────────────────────────────────────────────────────────────────────────────
class TrieNode:
    __slots__ = ("children", "is_end", "user_ids")

    def __init__(self):
        self.children: Dict[str, "TrieNode"] = {}
        self.is_end: bool = False
        self.user_ids: List[str] = []  # user ids ending at this node (handles collisions)


class Trie:
    """
    DSA: Trie (Prefix Tree)
    - Insert: O(L) where L = len(word)
    - Search exact: O(L)
    - Prefix search: O(P + K) where P=prefix len, K=number of results traversed
    """

    def __init__(self):
        self.root = TrieNode()

    def insert(self, word: str, user_id: str):
        node = self.root
        for ch in word.lower().strip():
            if ch not in node.children:
                node.children[ch] = TrieNode()
            node = node.children[ch]
        node.is_end = True
        if user_id not in node.user_ids:
            node.user_ids.append(user_id)

    def search_exact(self, word: str) -> bool:
        node = self.root
        for ch in word.lower().strip():
            if ch not in node.children:
                return False
            node = node.children[ch]
        return node.is_end

    def starts_with(self, prefix: str, limit: int = 20) -> List[str]:
        """Return up to `limit` user_ids whose username starts with prefix - BFS."""
        node = self.root
        for ch in prefix.lower().strip():
            if ch not in node.children:
                return []
            node = node.children[ch]

        # BFS collect all user_ids under this prefix
        result = []
        queue = deque([node])
        while queue and len(result) < limit:
            cur = queue.popleft()
            if cur.is_end:
                result.extend(cur.user_ids)
                if len(result) >= limit:
                    return result[:limit]
            for child in cur.children.values():
                queue.append(child)
        return result[:limit]

    def remove(self, word: str, user_id: str):
        """Lazy remove: clear user_id from node; full node deletion not needed for this use-case."""
        node = self.root
        for ch in word.lower().strip():
            if ch not in node.children:
                return
            node = node.children[ch]
        if user_id in node.user_ids:
            node.user_ids.remove(user_id)
            if not node.user_ids:
                node.is_end = False


# ──────────────────────────────────────────────────────────────────────────────
# 4. LRU CACHE - O(1) get/put via OrderedDict (HashMap + Doubly Linked List)
# ──────────────────────────────────────────────────────────────────────────────
class LRUCache:
    """
    DSA: LRU Cache using Hash Map + Doubly Linked List (OrderedDict in Python)
    - get: O(1)
    - put: O(1)
    Evicts least recently used when capacity exceeded.
    """

    def __init__(self, capacity: int = 500):
        self.capacity = capacity
        self.cache: OrderedDict[str, Any] = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        key = key.lower().strip() if isinstance(key, str) else key
        if key not in self.cache:
            return None
        self.cache.move_to_end(key)  # mark as recently used
        return self.cache[key]

    def put(self, key: str, value: Any):
        key = key.lower().strip() if isinstance(key, str) else key
        if key in self.cache:
            self.cache.move_to_end(key)
        self.cache[key] = value
        if len(self.cache) > self.capacity:
            self.cache.popitem(last=False)  # evict LRU

    def remove(self, key: str):
        key = key.lower().strip() if isinstance(key, str) else key
        self.cache.pop(key, None)

    def __len__(self):
        return len(self.cache)


# ──────────────────────────────────────────────────────────────────────────────
# 5. MAIN DSA USER DATABASE MANAGER
# ──────────────────────────────────────────────────────────────────────────────
class DSAUserDatabase:
    """
    High-performance User Database Manager using DSA for BondUnity.

    Features:
    - On startup: loads all users from SQLite into in-memory DSA structures
    - Write-through: every write updates both SQLite and in-memory structures
    - Thread-safe with RLock
    - SQLite optimized with WAL + indexes + busy_timeout
    """

    def __init__(self, db_path: str = "bondunity.db", lru_capacity: int = 500):
        self.db_path = db_path
        self.lock = threading.RLock()

        # DSA Structures
        self.email_table = CustomHashTable(initial_capacity=2048)      # email -> user dict
        self.username_table = CustomHashTable(initial_capacity=2048)   # username -> user dict
        self.id_table = CustomHashTable(initial_capacity=2048)         # id -> user dict
        self.bloom = BloomFilter(capacity=10000, error_rate=0.01)
        self.trie = Trie()
        self.lru = LRUCache(capacity=lru_capacity)

        # Stats for monitoring
        self.stats_hits = {"lru": 0, "hash": 0, "bloom_negative": 0, "db_fallback": 0}

        # Initialize SQLite optimizations
        self._init_sqlite_optimizations()
        # Load data into DSA structures
        self._load_to_memory()

    # ── SQLite Optimizations (B-Tree indexes + WAL) ──────────────────────────
    def _get_conn(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_sqlite_optimizations(self):
        """Enable WAL, busy_timeout, and create B-Tree indexes for O(log n) disk fallback."""
        conn = self._get_conn()
        c = conn.cursor()
        try:
            # WAL mode for concurrent readers + single writer (fixes 4-worker lock issue)
            c.execute("PRAGMA journal_mode=WAL;")
            c.execute("PRAGMA busy_timeout=5000;")  # 5s retry on locked
            c.execute("PRAGMA synchronous=NORMAL;")
            c.execute("PRAGMA cache_size=-64000;")  # 64MB cache
            c.execute("PRAGMA temp_store=MEMORY;")

            # B-Tree indexes for O(log n) disk lookup (fallback if memory miss)
            c.execute("CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_users_id ON users(id);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_users_email_verified ON users(email_verified);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(token);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_otp_email ON otp_codes(email);")
            conn.commit()
            print("[DSA DB] SQLite optimized: WAL enabled, 7 B-Tree indexes created")
        except Exception as e:
            print(f"[DSA DB] SQLite optimization warning: {e}")
        finally:
            conn.close()

    def _load_to_memory(self):
        """Load all users into DSA structures - O(n * (L + k)) where n=users, L=username len, k=bloom hashes"""
        conn = self._get_conn()
        c = conn.cursor()
        try:
            c.execute("SELECT * FROM users")
            rows = c.fetchall()
            count = 0
            for row in rows:
                user = dict(row)
                uid = user.get("id", "")
                email = (user.get("email") or "").lower().strip()
                username = (user.get("username") or "").lower().strip()

                if uid:
                    self.id_table.put(uid, user)
                if email:
                    self.email_table.put(email, user)
                    self.bloom.add(email)
                    self.bloom.add(email.lower())  # ensure lower
                if username:
                    self.username_table.put(username, user)
                    self.bloom.add(username)
                    self.trie.insert(username, uid)
                    if email:
                        # also bloom username for quick check
                        pass
                count += 1
            print(f"[DSA DB] Loaded {count} users into DSA structures")
            print(f"         Hash stats email: {self.email_table.stats()}")
            print(f"         Hash stats username: {self.username_table.stats()}")
            print(f"         Bloom: m={self.bloom.m} bits, k={self.bloom.k} hashes")
        except Exception as e:
            print(f"[DSA DB] Load warning: {e}")
        finally:
            conn.close()

    # ── Core Operations ───────────────────────────────────────────────────────
    def create_user(self, user_id: str, username: str, email: str, password_hash: str, created_at: str, is_guest: bool = False) -> dict:
        """
        Register new user - O(1) avg duplicate check via hash table.
        Returns user dict or raises ValueError if duplicate.
        """
        with self.lock:
            email_norm = email.lower().strip() if email else ""
            username_norm = username.lower().strip()

            # DSA: O(1) duplicate check via hash table (no DB query needed)
            if email_norm and self.email_table.get(email_norm):
                raise ValueError("Email already taken")
            if username_norm and self.username_table.get(username_norm):
                raise ValueError("Username already taken")

            # Also check bloom for fast negative (if bloom says not present, definitely not duplicate)
            # But hash table is authoritative for positive, bloom just speeds negative

            # Write-through to SQLite (persistent B-Tree storage)
            conn = self._get_conn()
            try:
                c = conn.cursor()
                c.execute(
                    "INSERT INTO users (id, username, email, password_hash, created_at, email_verified, is_guest) VALUES (?,?,?,?,?,?,?)",
                    (user_id, username, email, password_hash, created_at, 0, 1 if is_guest else 0),
                )
                conn.commit()
            except sqlite3.IntegrityError as e:
                conn.close()
                # Race condition: DB constraint caught duplicate
                raise ValueError(f"Email or username already taken ({e})")
            finally:
                if conn:
                    try:
                        conn.close()
                    except:
                        pass

            # Update DSA structures (write-through to memory)
            user = {
                "id": user_id,
                "username": username,
                "email": email,
                "password_hash": password_hash,
                "created_at": created_at,
                "email_verified": 0,
                "is_guest": 1 if is_guest else 0,
            }
            self.id_table.put(user_id, user)
            if email_norm:
                self.email_table.put(email_norm, user)
                self.bloom.add(email_norm)
            if username_norm:
                self.username_table.put(username_norm, user)
                self.bloom.add(username_norm)
                self.trie.insert(username_norm, user_id)
            self.lru.put(user_id, user)
            if email_norm:
                self.lru.put(email_norm, user)

            return user

    def get_by_email(self, email: str) -> Optional[dict]:
        """O(1) avg - LRU -> Hash Table -> Bloom negative check -> DB fallback"""
        if not email:
            return None
        email_norm = email.lower().strip()

        # 1. LRU cache O(1)
        cached = self.lru.get(email_norm)
        if cached:
            self.stats_hits["lru"] += 1
            return cached

        # 2. Bloom filter O(k) - if definitely not present, skip DB
        if not self.bloom.might_contain(email_norm):
            self.stats_hits["bloom_negative"] += 1
            return None

        # 3. Hash table O(1) avg
        user = self.email_table.get(email_norm)
        if user:
            self.stats_hits["hash"] += 1
            self.lru.put(email_norm, user)
            self.lru.put(user["id"], user)
            return user

        # 4. DB fallback O(log n) - cold / newly inserted by another process
        self.stats_hits["db_fallback"] += 1
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT * FROM users WHERE email=?", (email,))
            row = c.fetchone()
            if row:
                user = dict(row)
                # Repopulate DSA
                self.email_table.put(email_norm, user)
                self.id_table.put(user["id"], user)
                self.bloom.add(email_norm)
                self.lru.put(email_norm, user)
                return user
        finally:
            conn.close()
        return None

    def get_by_username(self, username: str) -> Optional[dict]:
        """O(1) avg"""
        if not username:
            return None
        norm = username.lower().strip()
        cached = self.lru.get(norm)
        if cached and cached.get("username", "").lower() == norm:
            self.stats_hits["lru"] += 1
            return cached
        user = self.username_table.get(norm)
        if user:
            self.stats_hits["hash"] += 1
            self.lru.put(norm, user)
            return user
        self.stats_hits["db_fallback"] += 1
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT * FROM users WHERE username=?", (username,))
            row = c.fetchone()
            if row:
                user = dict(row)
                self.username_table.put(norm, user)
                self.lru.put(norm, user)
                return user
        finally:
            conn.close()
        return None

    def get_by_id(self, user_id: str) -> Optional[dict]:
        """O(1) avg"""
        if not user_id:
            return None
        cached = self.lru.get(user_id)
        if cached:
            self.stats_hits["lru"] += 1
            return cached
        user = self.id_table.get(user_id)
        if user:
            self.stats_hits["hash"] += 1
            self.lru.put(user_id, user)
            return user
        self.stats_hits["db_fallback"] += 1
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT * FROM users WHERE id=?", (user_id,))
            row = c.fetchone()
            if row:
                user = dict(row)
                self.id_table.put(user_id, user)
                self.lru.put(user_id, user)
                return user
        finally:
            conn.close()
        return None

    def authenticate(self, email: str, password: str, verify_fn) -> Optional[dict]:
        """
        Fast authentication - O(1) lookup + O(1) bcrypt verify.
        verify_fn: function to verify password (bcrypt)
        Returns user dict if success, None if fail.
        """
        user = self.get_by_email(email)
        if not user:
            return None
        pw_hash = user.get("password_hash") or ""
        if not pw_hash:
            return None
        if verify_fn(password, pw_hash):
            # Update LRU on successful auth (hot user)
            self.lru.put(email.lower().strip(), user)
            self.lru.put(user["id"], user)
            return user
        return None

    def update_user(self, user_id: str, **fields):
        """Update user fields in DB and DSA structures - O(1) + O(log n) DB"""
        with self.lock:
            user = self.get_by_id(user_id)
            if not user:
                return False

            old_email = (user.get("email") or "").lower().strip()
            old_username = (user.get("username") or "").lower().strip()

            # Update DB
            conn = self._get_conn()
            try:
                c = conn.cursor()
                sets = ", ".join(f"{k}=?" for k in fields.keys())
                vals = list(fields.values()) + [user_id]
                c.execute(f"UPDATE users SET {sets} WHERE id=?", vals)
                conn.commit()
            finally:
                conn.close()

            # Update in-memory (merge)
            new_user = {**user, **fields}
            # Handle email/username change: remove old keys
            new_email = (new_user.get("email") or "").lower().strip()
            new_username = (new_user.get("username") or "").lower().strip()

            if old_email and old_email != new_email:
                self.email_table.remove(old_email)
                self.lru.remove(old_email)
            if old_username and old_username != new_username:
                self.username_table.remove(old_username)
                self.trie.remove(old_username, user_id)
                self.lru.remove(old_username)

            self.id_table.put(user_id, new_user)
            if new_email:
                self.email_table.put(new_email, new_user)
                self.bloom.add(new_email)
                self.lru.put(new_email, new_user)
            if new_username:
                self.username_table.put(new_username, new_user)
                self.trie.insert(new_username, user_id)
                self.lru.put(new_username, new_user)
            self.lru.put(user_id, new_user)
            return True

    def search_usernames(self, prefix: str, limit: int = 20) -> List[dict]:
        """Trie prefix search O(p + k) -> then hash lookup O(1) per result"""
        user_ids = self.trie.starts_with(prefix, limit=limit)
        results = []
        for uid in user_ids:
            u = self.get_by_id(uid)
            if u:
                results.append({k: v for k, v in u.items() if k != "password_hash"})
        # Fallback to LIKE if trie empty (e.g., after restart before load)
        if not results and prefix:
            conn = self._get_conn()
            try:
                c = conn.cursor()
                c.execute("SELECT * FROM users WHERE username LIKE ? LIMIT ?", (f"{prefix}%", limit))
                for row in c.fetchall():
                    user = dict(row)
                    user.pop("password_hash", None)
                    results.append(user)
            finally:
                conn.close()
        return results

    def exists(self, email: str = None, username: str = None) -> bool:
        """O(1) existence check via hash tables"""
        if email and self.email_table.contains(email.lower().strip()):
            return True
        if username and self.username_table.contains(username.lower().strip()):
            return True
        # Bloom quick negative
        if email and not self.bloom.might_contain(email.lower().strip()):
            if not username:
                return False
        if username and not self.bloom.might_contain(username.lower().strip()):
            if not email:
                return False
        # DB fallback for certainty
        conn = self._get_conn()
        try:
            c = conn.cursor()
            if email and username:
                c.execute("SELECT id FROM users WHERE email=? OR username=?", (email, username))
            elif email:
                c.execute("SELECT id FROM users WHERE email=?", (email,))
            elif username:
                c.execute("SELECT id FROM users WHERE username=?", (username,))
            else:
                return False
            return c.fetchone() is not None
        finally:
            conn.close()

    def get_stats(self) -> dict:
        """Monitoring stats"""
        return {
            "users_in_memory": len(self.id_table),
            "email_hash": self.email_table.stats(),
            "username_hash": self.username_table.stats(),
            "id_hash": self.id_table.stats(),
            "bloom_inserted": len(self.bloom),
            "bloom_m": self.bloom.m,
            "bloom_k": self.bloom.k,
            "lru_size": len(self.lru),
            "lru_capacity": self.lru.capacity,
            "hits": self.stats_hits,
        }

    def refresh(self):
        """Reload from DB (admin use after bulk import)"""
        with self.lock:
            self.email_table = CustomHashTable(initial_capacity=2048)
            self.username_table = CustomHashTable(initial_capacity=2048)
            self.id_table = CustomHashTable(initial_capacity=2048)
            self.bloom = BloomFilter(capacity=10000, error_rate=0.01)
            self.trie = Trie()
            self.lru = LRUCache(capacity=self.lru.capacity)
            self._load_to_memory()


# Singleton instance (lazy)
_instance: Optional[DSAUserDatabase] = None
_lock = threading.Lock()

def get_dsa_db(db_path: str = "bondunity.db") -> DSAUserDatabase:
    global _instance
    if _instance is None:
        with _lock:
            if _instance is None:
                _instance = DSAUserDatabase(db_path=db_path)
    return _instance
