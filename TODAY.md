# 今天(Day1)就做这 4 步

> 目标只有一个：让服务在你自己电脑上跑起来，并且数据库里能看到 7 张表。
> 今天不写任何业务代码。跑通就收工，去打游戏也行。

## 第 0 步：确认环境（1 分钟）

打开终端（Windows 用 PowerShell），输入：

```bash
python --version
```

看到 `Python 3.9` 或更高就行。如果提示"不是内部或外部命令"，换成 `py --version` 试试。

## 第 1 步：装依赖（5–10 分钟，可能慢）

在项目根目录（能看到 requirements.txt 的那个文件夹）执行：

```bash
python -m venv .venv
```

Windows:

```powershell
.venv\Scripts\activate
```

Mac / Linux:

```bash
source .venv/bin/activate
```

然后：

```bash
pip install -r requirements.txt
```

成功标志：命令行前面出现 `(.venv)`，最后一行是 `Successfully installed ...`。

## 第 2 步：建数据库（10 秒）

```bash
python scripts/init_db.py
```

成功标志：屏幕上打印

```
共 7 张表: eval_runs, messages, order_items, orders, sessions, shipments, tickets
OK
```

## 第 3 步：启动服务（30 秒）

```bash
uvicorn app.main:app --reload
```

看到 `Uvicorn running on http://127.0.0.1:8000` 就对了。

打开浏览器访问：

```
http://127.0.0.1:8000/healthz
```

成功标志：页面显示 `{"ok":true}`。

按 `Ctrl + C` 停止服务。

## 第 4 步：提交到 GitHub（10 分钟）

```bash
git init
git add -A
git commit -m "chore: Day1 项目骨架与数据库"
```

然后到 GitHub 新建一个空仓库（不要勾选 README），按页面提示执行那两行 `git remote add` 和 `git push`。

成功标志：GitHub 页面上能看到代码。

---

## 报错了看这里

| 报错 | 原因 | 怎么办 |
|---|---|---|
| `No module named fastapi` | 虚拟环境没激活 | 重新执行第 1 步的 activate |
| `uvicorn: command not found` | 同上，或装包失败 | 用 `python -m uvicorn app.main:app --reload` |
| `ModuleNotFoundError: No module named 'app'` | 不在项目根目录执行 | `cd` 到有 `app/` 文件夹的那一层 |
| pip 下载超时 | 网络问题 | 加 `-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| `Port 8000 is already in use` | 端口被占 | 加 `--port 8001` |

---

## 今天到这里就结束了

明天(D2)才开始写第一行业务代码：调用大模型 + 判断用户这句话属于哪类问题。
