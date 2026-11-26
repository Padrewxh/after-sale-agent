"""建库脚本：执行 db/schema.sql，建出 7 张表。

用法：
    python scripts/init_db.py

成功输出：
    共 7 张表: eval_runs, messages, order_items, orders, sessions, shipments, tickets
    OK
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

# 允许直接 python scripts/init_db.py 运行（无需先安装成包）
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import BASE_DIR, settings  # noqa: E402


def main() -> int:
    db_path = Path(settings.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    schema_file = BASE_DIR / "db" / "schema.sql"
    if not schema_file.exists():
        print(f"[x] 找不到 {schema_file}")
        return 1

    sql = schema_file.read_text(encoding="utf-8")
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(sql)
        conn.commit()
        rows = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    finally:
        conn.close()

    tables = [r[0] for r in rows]
    print(f"共 {len(tables)} 张表: {', '.join(tables)}")
    print(f"数据库位置: {db_path}")
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
