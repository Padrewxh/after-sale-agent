# SQL 速查（本项目版）

> 面向：在 `sqlite3` 里读写本项目 `data/after_sale.db` 的场景。
> 用法：写查询时照着抄，改表名和字段名就行。全部已在本项目验证过。

---

## 0. 连接与提交（每次都一样）

```python
import sqlite3
from app.config import settings

conn = sqlite3.connect(settings.db_path)
conn.row_factory = sqlite3.Row        # 让查询结果能按列名取值：row["order_id"]
try:
    ...                               # 干活
    conn.commit()                     # ← 写操作必须提交，否则不落库
finally:
    conn.close()                      # 必须关，否则 Windows 上文件会被锁住
```

**三条铁律**：

1. **写操作必须 `commit()`**。忘了它，数据在事务里，你以为插了其实没有——项目里最常见的“代码没生效”。
2. **`row_factory = sqlite3.Row`**。没有它，结果只能 `row[0] / row[1]`，字段一多就看不懂。
3. **`try/finally` 包住**。异常时也要 `close()`。

---

## 1. 参数绑定（防注入，永远用这个）

```python
# ✅ 正确：? 占位符 + 元组
conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,))
conn.execute(
    "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
    (session_id, "user", content),
)

# ❌ 错误：f-string 拼字符串
conn.execute(f"SELECT * FROM orders WHERE order_id = '{order_id}'")
```

**为什么必须用 `?`**：用户输入里只要有单引号，f-string 拼出来的 SQL 就语法错误；更糟的是可以注入
（`'; DROP TABLE orders; --`）。`?` 会做转义，这是所有数据库的通用写法。

**注意单参数也要写成元组**：`(order_id,)` 后面那个逗号不能省，否则会被当成“括号里的表达式”而不是元组。

---

## 2. 查询

### 精确匹配

```python
rows = conn.execute("SELECT * FROM orders WHERE order_id = ?", (oid,)).fetchall()
row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (oid,)).fetchone()
```

`fetchall()` → 列表（可能为空）；`fetchone()` → 第一条或 `None`。

### 多条件 / 范围

```python
conn.execute(
    "SELECT * FROM orders WHERE status = ? AND amount > ?",
    ("paid", 500),
)
```

### 模糊匹配（手机号后四位）

```python
conn.execute("SELECT * FROM orders WHERE phone LIKE ?", (f"%{suffix}",))
```

`%` 是通配符。**坑**：如果数据里所有号码都以 `5678` 结尾，这一句会把整张表捞出来——
本项目第一版数据就踩过，所以代码里加了“命中超过 5 条就提示用户提供更精确信息”。

### 集合

```python
conn.execute("SELECT * FROM messages WHERE role IN ('user', 'assistant')")
```

### 排序 + 分页

```python
# 最近 6 条（倒序取，再在内存里 reverse 成正序）
conn.execute(
    "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
    (sid, 6),
).fetchall()

# 分页
conn.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT ? OFFSET ?", (20, 40))
```

**常见错误**：想“最近 N 条”却写成 `ORDER BY id ASC LIMIT n`，取到的是**最老的** N 条。

### NULL 判断

```python
conn.execute("SELECT * FROM orders WHERE delivered_at IS NULL")
```

**不能写 `= NULL`**，永远不成立（NULL 和任何值比较都是 NULL）。要用 `IS NULL` / `IS NOT NULL`。

---

## 3. 插入

### 单条

```python
conn.execute(
    "INSERT INTO order_items (order_id, sku, title, qty, price) VALUES (?, ?, ?, ?, ?)",
    (order_id, sku, title, qty, price),
)
```

### 批量（造数据用）

```python
rows = [(oid, sku, title, qty, price) for ...]
conn.executemany(
    "INSERT INTO order_items (order_id, sku, title, qty, price) VALUES (?, ?, ?, ?, ?)",
    rows,
)
conn.commit()
```

`executemany` 比循环 `execute` 快一个数量级。

### 取回刚插入的自增 id

```python
cur = conn.execute("INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)", (...))
new_id = cur.lastrowid
```

---

## 4. UPSERT（存在就更新，不存在就插入）

```python
conn.execute(
    "INSERT INTO sessions (session_id, turn_count, created_at, updated_at) "
    "VALUES (?, 1, ?, ?) "
    "ON CONFLICT(session_id) DO UPDATE SET "
    "    turn_count = turn_count + 1, "
    "    updated_at = excluded.updated_at",
    (session_id, now, now),
)
```

| 关键字 | 含义 |
|---|---|
| `ON CONFLICT(列)` | 撞了哪个唯一约束（主键或 UNIQUE） |
| `DO UPDATE SET` | 撞了之后怎么改 |
| `excluded.列名` | “这次想插入的那行”的值（被拒绝的那份） |

**为什么不用“先 SELECT 再决定”**：两个请求同时到达时都会查到“不存在”，然后都去 INSERT，
第二个报主键冲突。**一条语句才是原子的。**

其他方言对照（以后换 MySQL/Postgres 时）：

| 数据库 | 写法 |
|---|---|
| SQLite / Postgres | `ON CONFLICT(col) DO UPDATE SET ...` |
| MySQL | `ON DUPLICATE KEY UPDATE ...` |
| 通用降级 | `UPDATE ... ` 影响行数为 0 时再 `INSERT` |

---

## 5. 更新与删除

```python
conn.execute("UPDATE orders SET status = ? WHERE order_id = ?", ("closed", oid))
conn.execute("DELETE FROM order_items WHERE order_id = ?", (oid,))
conn.commit()
```

**改/删之前先跑一次同样的 `WHERE` 做 SELECT**，确认影响范围再动手：

```python
n = conn.execute("SELECT COUNT(*) FROM orders WHERE status = ?", ("paid",)).fetchone()[0]
print("将要影响", n, "行")
```

---

## 6. 聚合与分组

```python
# 各状态多少单
conn.execute("SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status").fetchall()

# 每单的明细合计
conn.execute(
    "SELECT order_id, ROUND(SUM(qty * price), 2) AS total "
    "FROM order_items GROUP BY order_id"
).fetchall()

# 找出“金额与明细对不上”的订单（HAVING 过滤分组后的结果）
conn.execute(
    "SELECT o.order_id, o.amount, ROUND(SUM(i.qty * i.price), 2) AS calc "
    "FROM orders o JOIN order_items i ON i.order_id = o.order_id "
    "GROUP BY o.order_id "
    "HAVING ABS(o.amount - calc) > 0.01"
).fetchall()
```

`WHERE` 过滤**行**，`HAVING` 过滤**分组**。这是面试常问的区别。

---

## 7. JOIN（订单 + 明细 + 物流）

```python
# 一次查出订单和它的明细数
conn.execute(
    "SELECT o.order_id, o.status, o.amount, COUNT(i.id) AS item_count "
    "FROM orders o LEFT JOIN order_items i ON i.order_id = o.order_id "
    "GROUP BY o.order_id"
).fetchall()
```

| 类型 | 含义 |
|---|---|
| `INNER JOIN` | 两边都有匹配才出现（`JOIN` 默认是它） |
| `LEFT JOIN` | 左表全保留，右表没有就填 NULL |

**查“没有物流记录的订单”就用 LEFT JOIN + `IS NULL`**：

```python
conn.execute(
    "SELECT o.order_id FROM orders o "
    "LEFT JOIN shipments s ON s.order_id = o.order_id "
    "WHERE s.order_id IS NULL"
).fetchall()
```

---

## 8. 事务（多条写要一起成功或一起失败）

```python
conn = sqlite3.connect(settings.db_path)
try:
    with conn:                      # with 块正常结束自动 commit，异常自动 rollback
        conn.execute("INSERT INTO orders (...) VALUES (...)", (...))
        conn.execute("INSERT INTO order_items (...) VALUES (...)", (...))
finally:
    conn.close()
```

造订单数据时必须用这个：如果订单插入成功、明细失败，库里就有个“没有商品”的订单，后面所有查询都会困惑。

---

## 9. 本项目常用的 5 个查询（直接抄）

```python
# ① 按订单号查全貌
conn.execute("SELECT * FROM orders WHERE order_id = ?", (oid,)).fetchone()

# ② 手机号后四位查单（多单场景）
conn.execute("SELECT * FROM orders WHERE phone LIKE ? ORDER BY created_at DESC", (f"%{suffix}",)).fetchall()

# ③ 取最近 N 条对话（记忆模块）
conn.execute(
    "SELECT role, content FROM messages WHERE session_id = ? AND role IN ('user','assistant') "
    "ORDER BY id DESC LIMIT ?", (sid, 6)
).fetchall()

# ④ 某单的物流
conn.execute("SELECT * FROM shipments WHERE order_id = ?", (oid,)).fetchone()

# ⑤ 各表行数（开工前自检）
{ t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
  for t in ("orders", "order_items", "shipments", "messages") }
```

> ⑤ 里 `f"SELECT COUNT(*) FROM {t}"` 用了 f-string——**这是安全的**，因为 `t` 来自代码里的白名单，不是用户输入。
> 判断标准：**值来自用户就必须用 `?`，表名/列名来自代码才可以拼接。**

---

## 10. 调试技巧

```python
# 表结构（字段名、类型、是否主键）
conn.execute("PRAGMA table_info(orders)").fetchall()

# 所有表
conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()

# 所有索引
conn.execute("SELECT name, tbl_name FROM sqlite_master WHERE type='index'").fetchall()

# 这条查询走了索引吗（看 detail 列有没有 USING INDEX）
conn.execute("EXPLAIN QUERY PLAN SELECT * FROM orders WHERE phone LIKE '%1001'").fetchall()
```

**注意最后一条**：`LIKE '%xxx'` 前面有 `%` 时**用不上索引**（必须全表扫）。
这是“模糊查询慢”的根本原因——数据量上万时，要么建全文索引，要么换成精确匹配。

---

## 11. 常见错误对照表

| 症状 | 原因 | 修法 |
|---|---|---|
| 插入成功但查不到 | 忘了 `conn.commit()` | 写操作后提交 |
| `ProgrammingError: ... supplied` | 参数个数和 `?` 数量不一致 | 数一遍 `?` |
| `InterfaceError` / 元组报错 | 单参数写成 `(x)` 而不是 `(x,)` | 补逗号 |
| 查“最近 N 条”拿到最老的 | `ORDER BY id ASC` | 改 `DESC` |
| 模糊查询把全表捞出来 | 后四位重复度高 / `%` 位置 | 收窄后缀、加结果上限 |
| `WHERE x = NULL` 查不到 | NULL 不能用 `=` 比较 | 改 `IS NULL` |
| 换行符/中文乱码 | 编码问题，不是 SQL | 见 README 的 charset 说明 |
| Windows 删不掉 db 文件 | 连接没关 | `finally: conn.close()` |

---

## 12. 一句话总结

> **写操作用 `with conn:`（或手动 commit），读操作用 `?` 占位符，改删之前先 SELECT 数行数。**
> 记住这三条，剩下的都是查这一页的语法。
