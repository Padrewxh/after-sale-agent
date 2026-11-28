"""生成模拟订单数据（50 单 / 明细 / 物流），写入 data/after_sale.db。

用法：
    .venv/Scripts/python scripts/gen_orders.py

会清空 orders / order_items / shipments 三张表后重新灌入（只用于 seed，别在生产库上跑）。
random.seed 固定，所以每次生成的数据完全一样——评测和回归测试需要可复现的数据。

数据设计（不是随便随机的，每条都有用途）：
- 5 种状态各 10 单：paid 待发货 / shipped 已发货 / in_transit 运输中 / delivered 已签收 / closed 已关闭
- 20 个手机号重复使用 → 一个手机号可能对应多单，用来测"手机号查单返回多条"
- amount 严格等于明细合计（谁都能对得上账）
- 2 单金额 > 5000，用来测"超 500 元必须转人工"
- 2 单物流 3 天没更新，用来测"催单/异常件"
- 已关闭的单没有物流记录（取消发生在发货前）
"""

from __future__ import annotations

import json
import random
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402

random.seed(42)

# sku, 名称, 最低价, 最高价
PRODUCTS = [
    ("SKU-EAR-001", "无线蓝牙耳机 Pro", 199, 899),
    ("SKU-PWR-002", "20000mAh 充电宝", 89, 249),
    ("SKU-KBD-003", "机械键盘 87 键", 299, 699),
    ("SKU-CSE-004", "手机保护壳", 19, 69),
    ("SKU-CBL-005", "Type-C 快充线 1.5m", 19, 49),
    ("SKU-HDD-006", "移动固态硬盘 1TB", 459, 899),
    ("SKU-WCH-007", "智能手表 S2", 599, 1599),
    ("SKU-CAM-008", "1080P 网络摄像头", 129, 399),
    ("SKU-MON-009", "27 英寸 4K 显示器", 1299, 2999),
    ("SKU-PAD-010", "平板电脑 11 英寸", 1899, 4999),
]

CARRIERS = [
    ("SF", "顺丰速运"),
    ("YT", "圆通速递"),
    ("ZTO", "中通快递"),
    ("JD", "京东物流"),
]

EVENTS = {
    "shipped": ["商家已发货，等待揽收", "已揽收，杭州分拨中心"],
    "in_transit": ["运输中，杭州转运中心", "运输中，郑州转运中心", "派送中，快递员王师傅 138****5678"],
    "delivered": ["已签收，签收人：本人", "已签收，代收点：菜鸟驿站"],
}

# 5 种状态各 10 单
STATUS_PLAN = ["paid"] * 10 + ["shipped"] * 10 + ["in_transit"] * 10 + ["delivered"] * 10 + ["closed"] * 10

# 20 个手机号，故意重复使用；后四位必须互不相同，
# 否则"按尾号查单"会匹配到整张表（这是第一版数据真实踩到的坑）
_PREFIXES = ["138", "139", "150", "151", "152", "157", "158", "159", "182", "183"]
PHONES = [f"{_PREFIXES[i % 10]}{4000 + i:04d}{1000 + i:04d}" for i in range(20)]

NOW = datetime(2026, 11, 28, 10, 0, 0)   # 固定"现在"，保证可复现


def make_phone_for(idx: int) -> str:
    return PHONES[idx % len(PHONES)]


def build_items(n_items: int, expensive: bool) -> list[dict]:
    items = []
    for _ in range(n_items):
        sku, title, low, high = random.choice(PRODUCTS)
        price = round(random.uniform(low, high), 2)
        qty = random.choice([1, 1, 1, 2])      # 多数买 1 件
        items.append({"sku": sku, "title": title, "qty": qty, "price": price})

    if expensive:
        # 硬塞一件高价商品，把总额顶到 5000 以上
        items = [{"sku": "SKU-MON-009", "title": "27 英寸 4K 显示器", "qty": 2, "price": 2999.0}]
    return items


def main() -> int:
    db_path = Path(settings.db_path)
    if not db_path.exists():
        print(f"[x] {db_path} 不存在，先跑 python scripts/init_db.py")
        return 1

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("DELETE FROM order_items")
    conn.execute("DELETE FROM shipments")
    conn.execute("DELETE FROM orders")

    orders: list[dict] = []
    stale_left = 2          # 要做 2 条"3 天没更新"的滞留件
    expensive_left = 2      # 要做 2 单金额 > 5000

    for idx, status in enumerate(STATUS_PLAN, start=1):
        created = NOW - timedelta(days=random.randint(1, 60), hours=random.randint(0, 23))
        order_id = f"SO{created:%Y%m%d}{idx:03d}"

        expensive = expensive_left > 0 and random.random() < 0.5
        if expensive:
            expensive_left -= 1

        items = build_items(random.randint(1, 3), expensive)
        amount = round(sum(i["qty"] * i["price"] for i in items), 2)

        delivered_at = None
        if status == "delivered":
            delivered_at = (created + timedelta(days=random.randint(1, 5))).strftime("%Y-%m-%d %H:%M:%S")

        orders.append(
            {
                "order_id": order_id,
                "user_id": f"u_{1000 + (idx % 20)}",
                "phone": make_phone_for(idx),
                "amount": amount,
                "status": status,
                "created_at": created.strftime("%Y-%m-%d %H:%M:%S"),
                "delivered_at": delivered_at,
                "items": items,
            }
        )

    # 写 orders + order_items
    for o in orders:
        conn.execute(
            "INSERT INTO orders (order_id, user_id, phone, amount, status, created_at, delivered_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (o["order_id"], o["user_id"], o["phone"], o["amount"], o["status"], o["created_at"], o["delivered_at"]),
        )
        for it in o["items"]:
            conn.execute(
                "INSERT INTO order_items (order_id, sku, title, qty, price) VALUES (?, ?, ?, ?, ?)",
                (o["order_id"], it["sku"], it["title"], it["qty"], it["price"]),
            )

    # 写 shipments：已发货/运输中/已签收 才有物流
    for o in orders:
        if o["status"] not in ("shipped", "in_transit", "delivered"):
            continue

        code, name = random.choice(CARRIERS)
        tracking_no = f"{code}{random.randint(10**10, 10**11 - 1)}"

        if o["status"] == "delivered":
            last_event = random.choice(EVENTS["delivered"])
            updated = o["delivered_at"] or o["created_at"]
        elif stale_left > 0 and o["status"] == "in_transit":
            # 滞留件：3 天没更新，摘要里写清楚，用来测"催单/异常"
            stale_left -= 1
            last_event = "运输中，郑州转运中心（已停留 3 天）"
            updated = (NOW - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
        else:
            last_event = random.choice(EVENTS[o["status"]])
            updated = (NOW - timedelta(hours=random.randint(2, 48))).strftime("%Y-%m-%d %H:%M:%S")

        conn.execute(
            "INSERT INTO shipments (order_id, carrier, tracking_no, last_event, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (o["order_id"], name, tracking_no, last_event, updated),
        )

    conn.commit()

    # 汇总 & 校验
    counts = {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("orders", "order_items", "shipments")
    }
    by_status = dict(
        conn.execute("SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status").fetchall()
    )
    mismatch = conn.execute(
        "SELECT o.order_id, o.amount, ROUND(SUM(i.qty*i.price), 2) AS calc "
        "FROM orders o JOIN order_items i ON i.order_id = o.order_id "
        "GROUP BY o.order_id HAVING ABS(o.amount - calc) > 0.01"
    ).fetchall()
    conn.close()

    # 另存一份 JSON，方便以后做评测集时核对
    out = ROOT / "data" / "seed" / "orders.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(orders, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"orders={counts['orders']} order_items={counts['order_items']} shipments={counts['shipments']}")
    print(f"状态分布: {by_status}")
    print(f"金额与明细合计不一致的订单: {mismatch or '无（全部对得上）'}")
    print(f"JSON 已存: {out}")

    print("\n--- 挑 3 单做人工核对（记进 NOTES）---")
    for o in orders[:1] + orders[10:11] + orders[45:46]:
        print(f"{o['order_id']} | {o['status']:11} | {o['amount']:>8.2f} 元 | 手机 {o['phone']} | {o['items'][0]['title']}")

    print("\n--- 异常件（3 天没更新）---")
    conn = sqlite3.connect(db_path)
    for row in conn.execute(
        "SELECT order_id, carrier, last_event, updated_at FROM shipments WHERE last_event LIKE '%3 天%'"
    ):
        print(" | ".join(str(x) for x in row))
    conn.close()

    print("\n--- 金额 > 5000 的订单（测转人工阈值）---")
    conn = sqlite3.connect(db_path)
    for row in conn.execute("SELECT order_id, amount FROM orders WHERE amount > 5000 ORDER BY amount DESC"):
        print(f"{row[0]} | {row[1]:.2f} 元")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
