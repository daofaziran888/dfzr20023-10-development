# 海洋牧场监测管理平台

养殖企业登记养殖区、记录水质检测与投喂数据，追踪鱼苗投放到收获的全周期。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 养殖区登记 | `aquafarm` | 养殖区 | 海域编号、养殖品种、投放密度 |
| 水质检测 | `water_test` | 水质记录 | 监测点位、pH值、溶解氧 |
| 投喂记录 | `feed_log` | 投喂批次 | 饲料类型、投喂量、投喂时间 |
| 鱼苗投放 | `fry_batch` | 鱼苗批次 | 鱼苗品种、投放数量、来源苗场 |
| 收获批次 | `harvest` | 收获批次 | 收获日期、养殖区、出塘规格 |
| 设备维护 | `equip_maint` | 养殖设备 | 设备名称、安装位置、型号 |
| 疫病防治 | `disease_ctrl` | 防治记录 | 养殖区、病症描述、用药名称 |
| 环境观测 | `env_observe` | 环境数据 | 观测日期、气温、海风等级 |
| 人员排班 | `schedule` | 值班记录 | 值班日期、值班人员、负责区域 |
| 销售合同 | `sale_contract` | 销售合同 | 合同编号、收购商、品种 |
| 船只调度 | `ship_schedule` | 作业船只 | 船名、船号、作业类型 |
| 环境评估 | `env_assess` | 评估报告 | 评估日期、评估区域、评估指标 |
| 溯源链 | `trace_link` | 溯源码 | 产品批次、溯源码、养殖区 |
| 巡塘记录 | `patrol` | 巡塘日志 | 巡塘日期、巡塘区域、异常现象 |
| 饲料采购 | `feed_purchase` | 采购记录 | 采购日期、供应商、饲料类型 |
| 质量检测 | `quality` | 质检报告 | 检测日期、检测批次、检测项目 |
| 证照管理 | `certificate` | 资质证照 | 证照名称、发证机关、有效期 |
| 亲本管理 | `parent_fish` | 亲本档案 | 亲本编号、品种、来源 |
| 成本核算 | `cost_calc` | 成本科目 | 科目名称、费用类型、金额 |
| 合规检查 | `audit_check` | 检查记录 | 检查日期、检查部门、检查内容 |

## 整改代办签收核验链路（A19 / A20 演练场景）

合规检查记录保留「责任人」字段，另增跨模块的**代办签收**链路：核验签收代理 → 按整改通知产出
**整改代办回执**（记录证照持有人授权的代理人实际办了哪一步）→ 证照管理读取回执办理转交与接管。

- 前端入口：左侧导航「代办签收核验」（`/agent_sign`，`frontend/src/views/AgentSignView.vue`）；
  「合规检查」「证照管理」工作台顶部也有跳转横幅。
- 后端领域服务：`backend/app/services/agent_sign.py`，场景种子：`backend/app/agent_scenario.py`，
  接口路由：`backend/app/routers/agent.py`（前缀 `/api/agent`）。
- 跨模块核验：代理范围必须**同时**匹配 `audit_check.责任范围`（检查部门确认）与
  `certificate.持有人` + 生效转交单；回执与授权快照只增不改，转交/换发不替换历史经办人。

脚本化场景（种子即初始态，可 `POST /api/agent/reset` 反复演练）：

| 角色/编号 | 事实 |
| --- | --- |
| 甲 | 原责任人、北区/南区证照持有人，已离岗；出具北区委托 `WT-JIA-YI-BEI-2026` 与南区委托 `WT-JIA-YI-NAN-2025` |
| 乙 | 甲的代办代理人；A19 已在北区现场接到纸单 `ZP-A19-20261204-01`（实际经办 `2026-12-04 09:40`），电子签收在途（令牌 `SIGN-A19-YI-20261204-01`，回执 `HZ-A19-20261204-001`）；A20 仅在乙电脑 `DEV-YI-PC-01` 打开过 |
| 丙 | 证照管理员登记 `ZZ-CERT-20261205-01` 将北区证 `CERT-YZ-B-2024-019` 由甲转交丙，已生效、待丙接管 |
| A19 | 北区尾水设施整改通知：乙凭纸单补交成功 → 核销纸单 → 丙凭回执启动后续整改 |
| A20 | 北区用电安全通知：乙持南区委托尝试签 → 越权拒绝；交接后甲旧委托新签亦因持有人变更被拒；最终由丙本人签收 |

关键接口（均返回 `{ ok, message, ... }`，业务拒绝 HTTP 仍为 200，`ok=false` 并附逐项核验 `checks`）：

```text
GET  /api/agent/scenario                     全景看板（通知/授权/回执/打开/拒绝/转交/任务/权限说明）
GET  /api/agent/notices/{A19}               单通知聚合视图与可办动作提示
GET  /api/agent/authority?notice_no=A20&agent=乙&grant_no=...   只核验不落库
GET  /api/agent/receipts/{回执号或令牌}       原经办断线重开查结果
POST /api/agent/open                         记录签收页打开（打开≠签收）
POST /api/agent/prepare                     幂等发起/重开在途会话（不另起一笔）
POST /api/agent/sign/submit                 核验并提交签收（纸单补交/本人签收/重复与越权拦截）
POST /api/agent/paper/write-off              纸单与回执核对后核销
POST /api/agent/transfer/register            证照管理员登记转交（跨模块读回执摘要、同步持有人）
POST /api/agent/transfer/{id}/takeover      丙办理接管：读回执、出事实、建后续整改任务
POST /api/agent/followup/{id}/start         启动后续整改
POST /api/agent/reset                        恢复甲乙丙/A19/A20 初始场景
```

端到端演练（先启动后端）：

```bash
cd backend && ./run.sh            # 另开终端
python3 scripts/agent_scenario_demo.py http://127.0.0.1:8000
```

自动化测试：`cd backend && .venv/bin/python -m unittest tests.test_agent_sign -v`
（14 个用例覆盖重开幂等、南区越权拒绝、交接后持有人不匹配、A19 补交与纸单核销、
换设备重复拦截、丙接管事实、A20 本人签收、历史签字不可变与场景重置；与原 22 个用例可同进程 discover 运行）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
