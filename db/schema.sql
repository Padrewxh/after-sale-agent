-- 售后 Agent 数据库结构（SQLite 起步，字段与 Postgres 兼容）
-- 执行：python scripts/init_db.py
--
-- ⚠ 改结构后必须删库重建：CREATE TABLE IF NOT EXISTS 不会修改已存在的表
--    rm data/after_sale.db && python scripts/init_db.py

CREATE TABLE IF NOT EXISTS orders (
  order_id     TEXT PRIMARY KEY,
  user_id      TEXT,
  phone        TEXT,          -- ★ 手机号查单的主键路径（D3 验收案例依赖它，别删）
  amount       REAL,
  status       TEXT,          -- paid / shipped / delivered / closed
  created_at   TEXT,
  delivered_at TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id TEXT,
  sku      TEXT,
  title    TEXT,
  qty      INT,
  price    REAL
);

CREATE TABLE IF NOT EXISTS shipments (
  order_id   TEXT PRIMARY KEY,
  carrier    TEXT,
  tracking_no TEXT,
  last_event TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS tickets (
  ticket_id       TEXT PRIMARY KEY,
  order_id        TEXT,
  session_id      TEXT,        -- 转人工时把上下文摘要一起存，客服接手不用重问
  type            TEXT,        -- refund / handoff
  reason          TEXT,
  summary         TEXT,        -- 结构化上下文摘要（诉求/已确认信息/已执行动作）
  amount          REAL,
  status          TEXT,
  created_at      TEXT,
  idempotency_key TEXT UNIQUE  -- ★ 防重复提交，别去掉
);

CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY,
  user_id    TEXT,
  summary    TEXT,             -- 超过上下文预算后压出来的结构化摘要
  turn_count INT DEFAULT 0,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS messages (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT,
  role       TEXT,             -- user / assistant / tool / system
  content    TEXT,
  intent     TEXT,             -- 路由结果，评测要按意图分组统计
  confidence REAL,             -- 低于阈值走转人工，事后能复盘
  tool_name  TEXT,
  tool_args  TEXT,             -- JSON
  citations  TEXT,             -- JSON，引用校验要用
  usage_json TEXT,             -- JSON：prompt/completion tokens、cost_cny、latency_ms
  latency_ms REAL,
  tokens     INT,
  feedback         INTEGER,     -- 1 / -1，用户评价；-1 自动进 badcase 池
  feedback_comment TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS eval_runs (
  run_id       TEXT PRIMARY KEY,
  name         TEXT,           -- 配置名：baseline / +hybrid / +rerank ...
  dataset_size INT,
  config       TEXT,
  metrics_json TEXT,
  started_at   TEXT,
  finished_at  TEXT,
  created_at   TEXT
);

-- 索引：只建会被 WHERE / ORDER BY 用到的，别贪多（写放大）
CREATE INDEX IF NOT EXISTS idx_orders_phone   ON orders(phone);
CREATE INDEX IF NOT EXISTS idx_orders_user    ON orders(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_items_order    ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_ship_tracking  ON shipments(tracking_no);
CREATE INDEX IF NOT EXISTS idx_messages_sess  ON messages(session_id, id);
CREATE INDEX IF NOT EXISTS idx_tickets_order  ON tickets(order_id);