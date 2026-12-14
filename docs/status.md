# 功能完成度与验收状态

## 2026-12-14 子进程终止测试的心跳落盘

`3c9af4f` 的 [Ubuntu 3.12](https://github.com/Diraw/Research-Compute-Fabric/actions/runs/49320351354/job/151761571756) 与 [macOS 3.12](https://github.com/Diraw/Research-Compute-Fabric/actions/runs/49320351354/job/151761572588) 都在超时杀掉子进程后未读到非空心跳。Windows CPython 3.12.10 上，在第二次写入打开文件后暂停 8 秒，让 5 秒看门狗在写入中途终止进程，原测试复现空文件。测试子进程改用同目录临时文件和原子替换后，相同中断下上一次心跳完整，只有临时文件为空。退出码、后代终止与心跳停止仍须验证。未改生产执行器。

`python -B -m pytest -p no:cacheprovider tests/e2e/test_pilot_workflow.py tests/unit/test_local_executor_shell.py --tb=short -ra` 本机 13 项通过。

## 2026-12-14 进度测试的启动与观测时序

`f468d41` 的两组 Windows CI 都通过。[macOS / Python 3.12](https://github.com/Diraw/Research-Compute-Fabric/actions/runs/49319166181/job/151757312699) 的 50 步小任务在 4.88 秒时仅到第 49 步，触发 5 秒试跑上限。Windows CPython 3.12.10 上给模拟工作负载的每次休眠增加 55 毫秒，复现退出码 124。将模拟等待合并为每 5 步一次，保留每步 50 毫秒的总工作量、实测进度、试跑时限、正式任务和结果断言。同一注入下通过，正常执行 `python -B -m pytest -p no:cacheprovider tests/e2e/test_progress_workflow.py --tb=short -ra` 8 项通过。

在 `cd2a4c1` 的 [Windows / Python 3.12 作业](https://github.com/Diraw/Research-Compute-Fabric/actions/runs/49317205294/job/151750361865) 中，原严格哈希用例通过，两个进度用例失败。Windows CPython 3.12.10 本地分别在首次进度读取前等待 0.7 秒、在测试 worker 建立 reporter 前等待 1.15 秒，复现同样的两条断言失败。第二项是可复现的触发条件，远端日志未记录实际采样跨度，不能据此断定远端耗时。

在相同延迟下复测两项均通过。进度异常用例等待运行状态与进度同时满足条件。校准用例使用 5 秒试跑并检查采样达到一半时长。保留进程存活、退出码、超时、校准和预算断言，未修改生产校准规则。CI 将 `test_progress_workflow.py` 移入已有串行组，见[开发规范](development.md)。

本地执行 `python -B -m pytest -p no:cacheprovider tests/e2e/test_pilot_workflow.py tests/e2e/test_progress_workflow.py tests/unit/test_runner.py --tb=short -ra`，30 项通过（82.12 秒）。用 `pytest --collect-only -m "not integration"` 比较用例 ID，主组 1247 项与串行组 30 项的并集等于全部 1277 项，交集为空。

## 2026-12-14 Windows 严格输入校验修复

合并提交 `c630dba` 的 [CI 失败日志](https://github.com/Diraw/Research-Compute-Fabric/actions/runs/49311789385/job/151731018765) 中，仅 Windows / Python 3.12 的严格复现端到端用例失败。Windows 本机 CPython 3.12.10 上复现了同类误报。初测 300 个新文件中，64 个文件的路径和句柄在原校验字段中仅 `st_ctime_ns` 不一致。跨接口比对在 Windows 有 `st_birthtime_ns` 时使用该字段，仍检查设备号、文件编号、大小和修改时间。读前读后分别用同一接口复查变更时间。

```powershell
python -B -m pytest -p no:cacheprovider tests/e2e/test_progress_workflow.py::test_strict_plan_to_manifest_and_dirty_rejection tests/unit/test_submission_preflight.py -k strict --tb=short -ra
```

新增的六个可重复反例与对照在修复前 3 失败、3 通过。修复后以上用例在 Windows CPython 3.12.10 和 3.11.14 各 12 通过。另在 3.12.10、3.11.14、3.14.2 各新建 300 个文件，对照独立计算的 SHA-256 全部匹配。以上为本机复测，跨平台结论见修复提交对应的 Actions 记录。

## 2026-12-14 main 合并验收

在 `032da58` 上合并 `codex/gpu1-guard` 的 `1f5014a`。候选证据改变时保存新收据，状态和证据都不变时沿用主线的观测时间更新，避免重复写入旧句柄。

- Windows / CPython 3.11.14，`RCF_IT=0`，`PYTHONPATH` 指向当前工作树的 `src`。沿用下方 P0–P4 离线验收命令，两组 pytest 分别指定独立的 `--basetemp`。主套件 1229 通过、20 项平台跳过（208.88 秒），串行计时组 22 通过（43.88 秒）。合计 **1251 通过、20 跳过、0 失败**。
- Ruff、`git diff --cached --check origin/main`、公开材料扫描通过。`python -B -X utf8 examples/quickstart.py` 验证本机示例结果。离线构建和隔离安装通过，导入 76 个运行模块，列出 33 个 MCP 工具。
- 这轮只做本地验收。gpu1 真实空作业的证据和限制见第 2.1 节。未重新提交集群任务，未部署或启用生产开关，未验证远端 CI。

## 2026-12-13 P0–P4 可靠性与严格复现

基于 `5408927` 的本地工作树。Windows / CPython 3.11.14，临时 RCF home、本机测试子进程和模拟执行器。
未触碰生产配置、存量 MCP 和真实节点。下方较早的记录按各自日期和代码版本理解。

### 新增证据

- **P0**。修改前对 P0 和 P1 的 11 个反例和对照做定向测试，10 失败、1 通过。修改后覆盖旧 PID、已结束任务、错误实例请求、
  监督进程重连、子进程心跳停止和退出。GPU 模拟覆盖乱序、缺号、重复身份、显存门槛、租约和 CUDA 可见设备。
- **P1**。持续 running 的任务刷新后立即回读不再陈旧，`reconcile(limit=1)` 可以依次处理两条旧记录。
  无效退出标记保持 unknown，校正后才落终态并释放租约。Slurm 的 COMPLETED 也需要有效退出证据。
  后台安装使用合成计划和真实本机 Python 子进程。测试在 CLI 退出后才放行步骤，分别核对返回码 0、7 和最终状态，
  并验证错误凭据、配置漂移和重复认领被拒。没有安装实际项目依赖。
- **P2**。标准模式保留旧输入清单和校准口径。严格模式覆盖项目根和数据根的同尺寸替换、遍历越界、扫描期间变更、
  Git 脏工作区、真实本机试跑到 manifest，以及 Git Bash 下复算远端扫描脚本。见[配置方法](agent-guide.md#严格复现模式)。
- **P3**。两个独立 stdio MCP 服务和一个 CLI 进程并发提交同一隔离计划，三方拿到相同 run ID，
  脚本只执行一次。三个 SQLite 连接争用同一模拟 GPU 20 轮，逐轮验证唯一持有者、冲突回滚及释放。
  以时间回拨的合成记录模拟三天失联，重开控制端后恢复到运行中再到成功，未重复提交。
- **P4**。移除两处无效的 Slurm 断言，实际检查日志头和排队原因。Windows 使用 xdist 分组调度 Git Bash 夹具。
  超时用例继续单独串行执行。上次审阅时沙箱内存在链接权限与解释器限制，本次完整套件在沙箱外的隔离目录执行。

### 离线验收

在仓库根目录用项目虚拟环境运行，`RCF_IT=0`，`PYTHONPATH` 指向本工作树的 `src`。
以下命令中的 `python` 与 `ruff` 均来自 `.venv/Scripts`。

```powershell
python -B -m pytest -p no:cacheprovider -m "not integration" -n 2 --dist loadgroup --ignore=tests/integration --ignore=tests/e2e/test_pilot_workflow.py --ignore=tests/unit/test_runner.py --tb=short -ra
python -B -m pytest tests/e2e/test_pilot_workflow.py tests/unit/test_runner.py -m "not integration" -p no:cacheprovider --tb=short -ra
ruff check --no-cache --no-respect-gitignore src tests tools examples
git diff --check
python -B -X utf8 tools/publication_check.py --source . --include-code --json
python -B -X utf8 tools/release_check.py --source .
```

- 最终主套件 **1203 passed / 20 skipped**（201.44 秒），独立计时套件 **22 passed**（48.76 秒）。合计 **1225 通过、20 跳过、0 失败**。
- 前两轮主套件随新增用例分别为 1193 和 1198 通过，均有 20 项平台跳过。计时套件两轮各 22 通过。
- Ruff、Git 空白检查、公开材料扫描通过。离线构建和临时环境安装通过，核对 wheel、sdist 的运行时代码，
  导入 74 个模块、列出 33 个 MCP 工具，空 home 的 CLI 返回空节点列表。没有发布。
- **限制**。没有进行三天墙钟实跑、真实 GPU/调度器验证、原生 Linux/macOS 全套或远端 CI。
  老任务缺少本机实例标识时不能自动取消。严格复查只覆盖声明文件，提交后变更仍需只读版本保护。
  后续设备和持续并发验收见[路线图](roadmap.md)。

## 2026-12-13 POSIX 磁盘探测与客户端节点列表

- Windows / Python 3.11.14，在 `abb9689` 上先运行补丁中的解析与探测用例，两个新增用例均失败。
  中文表头被识别为挂载点，可用量缺失时触发了零空间告警。
- 修复后以下离线回归 **54 passed**，`ruff check --no-cache src tests tools` 通过。
  覆盖中文表头、损坏或缺失的字段、带空格的挂载点、旧快照中的未知值，以及多个挂载点中确有一个剩余量为零的情况。

```powershell
python -B -X utf8 -m pytest tests/unit/test_parsers.py tests/unit/test_disk_probe.py tests/unit/test_gpu_scheduling.py tests/unit/test_ssh_and_scripts.py tests/e2e/test_mcp_stdio.py tests/e2e/test_ssh_slurm_workflow.py::test_node_inspection_over_ssh -m "not integration" -p no:cacheprovider -ra
```

- CLI 磁盘 **PASS**。在一台中文环境的 SSH 工作站上只读执行 `rcf node inspect NODE --refresh`，
  修复前报告 0.0 GiB，修复后与远端 `df -Pk` 按 GiB 换算到一位小数一致。
  `df -hP` 确认工作目录与探测路径同盘，独立数据盘不参与该最小值计算。
- Codex MCP 节点识别 **PASS**。当前客户端两次调用 `compute_list_nodes` 都返回唯一的目标节点，
  SSH 别名和工作目录匹配。未重启服务，未验证长驻进程加载新代码，也未增加配置热重载。

## 2026-11-26 托管运行报告与工作树整理

### 静态报告

- Windows / Python 3.11.14：在隔离 RCF home 写入 7 条合成的本机、SSH 和 Slurm 托管运行。
  用 `rcf report --out report.html` 及带 `--project managed-fixture`、`--since 2d`、`--limit 2` 的组合
  生成并检查 5 份静态 HTML。项目与创建时间筛选先于条数上限生效。
- 组合筛选汇总 5 条运行，其中 1 成功、2 失败、1 取消、1 活跃。核对了两类失败及其日期分桶、
  项目成功率 33%、成功运行耗时、过期观测标记和诊断摘要。设置旧快照环境变量时，页面仍按托管记录汇总。

### CLI 与 MCP 契约

- Windows / Python 3.11.14：以 `324f888384c02e1366e43aa52ee64ac916acdcb4` 为基线。分别在设置与清除
  旧快照环境变量时，对比 `rcf --help`、`rcf report --help`、`rcf mcp tools --help`、
  `rcf --json mcp tools` 和 `rcf --json node list`，输出一致。已移出的命令和报告选项均被 CLI 拒绝。
- 用 `rcf mcp serve` 启动隔离 stdio 子进程，完成握手、列工具和调用 `compute_list_nodes`。
  两种环境下的 33 个工具名、描述、schema、注解及节点查询响应均与基线一致。

### Windows 离线回归

- Python 3.11.14：`python -B -X utf8 -m pytest -m "not integration" -n 2 --ignore=tests/integration --ignore=tests/e2e/test_pilot_workflow.py --ignore=tests/unit/test_runner.py -p no:cacheprovider -ra`
  → **1158 passed / 20 skipped**。4 个 junction 夹具在强制 UTF-8 时产生控制台输出解码警告。
  用系统默认编码运行 `python -B -m pytest tests/unit/test_storage_execution_lock.py -k junction_directory_components_are_rejected -m "not integration" -p no:cacheprovider -ra`
  → **4 passed / 20 deselected**。
- 串行运行 `python -B -X utf8 -m pytest tests/e2e/test_pilot_workflow.py tests/unit/test_runner.py -m "not integration" -p no:cacheprovider -ra`
  → **22 passed**。

### Linux 环境路径

- 本机 WSL Ubuntu 24.04.4 / Python 3.12.3 / 非 root：在 Linux 临时目录运行
  `PYTHONPATH=src python -B -m pytest tests/unit/test_environment_path_guard.py -m "not integration" -p no:cacheprovider -ra`
  → **31 passed / 14 skipped**。执行了 6 个真实目录权限用例，跳过项均为 Windows 专属夹具。

### Git 与静态检查

- `git diff --check`、`git diff --cached --check` 和
  `ruff check --no-cache --no-respect-gitignore src tests tools examples` 均通过。
- 本轮验收使用隔离目录、本机测试子进程和模拟执行器。两份原型的补丁和原验收记录随本机备份保存。

## 2026-11-24：环境前缀兼容仅可穿行的 Linux 目录（工作树）

- Linux 环境路径守卫在有 `O_PATH` 时用它固定目录句柄，不再要求列目录权限。
  逐层检查仍不跟随链接并比对设备号与 inode；已有末级目录也必须可穿行。
  环境所有权检查、落地前复查、Windows 和无 `O_PATH` 平台的行为不变。
- WSL Ubuntu 24.04 / Python 3.12.3 / 非 root：`python -m pytest tests/unit/test_environment_path_guard.py`
  → **31 passed / 14 skipped**。旧实现的 3 个仅可穿行用例均复现 `EACCES`；修复后通过，
  无穿行权限、符号链接和目录身份变化仍被拒绝（符号链接和身份变化含模拟用例）。
- Windows / Python 3.11.14：`python -m pytest tests/unit -m "not integration" -n 2`
  → **1130 passed / 17 skipped**；`python -m ruff check src tests tools` 通过。
- 在一台 Slurm 节点用工作树 CLI 只读执行 `rcf env plan <env-id> --node <node-id>`，
  结果 `action=create`、`blockers=[]`，列出创建 venv、安装固定版本依赖和验证三步。
  未执行 `env apply`、提交作业或更新已安装的 CLI/MCP。

## 2026-11-20：push 临时归档自清理 + 家目录只读审计（工作树）

- `project push` 的远端 staging 归档不再依赖成功路径删除：上传或提取失败时
  `finally` 会 best-effort 执行 `rm -f`，下一次 push 还会按 24 小时年龄清扫
  `~/.rcf-tmp/.rcf-push-*.tar.gz`。只匹配 RCF 自己的文件名前缀，24 小时内的
  并发 push 不受影响。
  验证：新增 `tests/unit/test_push_temp_cleanup.py` 6 个用例（清扫命令、清扫失败
  不致命、提取失败仍删除、传输失败仍尝试删除）；`test_project_push.py`、
  `test_push_integrity.py`、`test_push_search_only_ancestors.py` 全部通过。
- 新增 CLI-only 只读命令 `rcf node audit-home NODE`：跳过 work root、managed
  env roots、已登记项目/环境路径和 `miniforge3`/`miniconda3`/`anaconda3`，只遍历
  约束面外，报告松散一级文件、可再生缓存、`__pycache__`/`*.pyc`、未登记 env 树、
  RCF 临时文件和最大的未登记目录；`--max-entries` / `--max-seconds` 限制开销。
  不删除、不写台账、不暴露为 MCP 工具。
  验证：`tests/unit/test_home_audit.py` 3 个用例通过（同一内嵌脚本在临时目录树
  上实际执行）；`test_cli_and_mcp.py` 通过。真实只读运行：一台 SSH 工作站 109,518 个
  约束面外文件 / 63.5 GB，1.13 秒；一台 Slurm 登录节点 128,120 个 / 100.9 GB，29.35 秒；
  两台均 `complete=true`、`errors=0`。后者的 `~/.rcf-tmp` 中 6 个过期
  `.rcf-push-*.tar.gz`（41 MB）被识别，前者为 0；未删除任何文件。
- P2：`environment.apply` 的 mutating 步骤注入 `PIP_CACHE_DIR` / `UV_CACHE_DIR` /
  `CONDA_PKGS_DIRS`，指向 `~/.rcf-tmp/cache`（远端）或 `<RCF_HOME>/cache`（本机）；
  只影响 RCF 拉起的安装命令。新增 CLI-only `rcf cache prune --node NODE`：默认 dry-run，
  `--older-than` / `--max-size` 选文件，`--yes` 才删，只清 RCF 缓存根；删除前复核
  size/mtime，symlink 根直接拒绝，节点有运行中的 env apply 时拒绝删除。
  验证：`tests/unit/test_cache_maintenance.py` 8 个用例、环境与 CLI/MCP 回归通过；
  两台真实节点 dry-run 均返回空/不存在的缓存根，未删除任何文件；另在一台 SSH
  工作站的 RCF 缓存根放入 14 B / 40 天临时文件，dry-run `selected=1`、`deleted=0`，
  `--yes` 后 `deleted=1`。真实安装探针：临时 venv 通过 RCF 安装 `packaging`
  成功，RCF 缓存根出现 9 个文件 / 193,698 B，`~/.cache/pip` 与 `~/.cache/uv`
  均不存在；`cache prune --max-size 1 --yes` 删除 9 个 / 193,698 B；探针环境、
  缓存和临时配置已删除并恢复。
- P3（按清单执行的真实清理）：工作站删除 pip 缓存 8,820,697,114 B、`mf.sh`
  128,128,881 B、2,704 个 `__pycache__`（18,369 文件 / 352,723,968 B）；31 个
  一级松散文件和 2 个 dryrun 日志移入 `~/rcf/archive/20261120`（327 MB）。
  登录节点删除 pip 缓存 1,165,490,904 B、`miniforge3.sh` 128,128,881 B、6 个过期
  `.rcf-push-*.tar.gz`（42,447,041 B）；10 个一级松散文件移入同一归档（2.6 MB）。
  `.local` 保留：其中的 cupy/numpy/scipy 仍被已有项目测试 import；`.npm`、`.codex`、
  HuggingFace/torch 缓存、`models/` 和活跃训练目录均未动。清理后审计：工作站
  loose=0、residue=0、RCF temp=0，约束面外 90,498 文件 / 53.9 GB；登录节点
  loose=0、RCF temp=0，约束面外 127,329 文件 / 99.6 GB；均 `complete=true`、
  `errors=0`。
- CI 修复：`tools/release_check.py` 的 MCP 工具数从 31 更新为 33（与
  `TOOL_SPECS` 一致），同步 README / architecture / agent-guide / status 的当前
  工具数；`test_release_check.py` 的接受/拒绝参数改为 33/32。此前所有 CI 矩阵
  都在 artifact gate 失败。验证：`tools/release_check.py --source . --output
  .tmp/ci-release-local2` 返回 `ok`；完整 CI 单元命令本地 1,172 tests / 0 failed /
  14 skipped；序列 timeout 用例 22 passed。
- 回归：`.venv/Scripts/python.exe -m pytest tests/unit -m "not integration" -n 2`
  → 1,141 tests / 0 failed / 11 skipped；`ruff check src tests/unit/test_home_audit.py tests/unit/test_push_temp_cleanup.py` 通过，`git diff --check` 无空白错误。
- 边界：本次没有扩大 `storage cleanup` 的扫描范围，也没有改全局 `PIP_CACHE_DIR` /
  `PYTHONPYCACHEPREFIX`；审计结果中的 `models/`、旧实验目录和 `wujie-work/` 是
  未登记资产而非自动可删噪音。

## 2026-11-19：版本约束与 MCP apply 超时修复（工作树）

- `python_version = "3.12"` 现在按 3.12 系列匹配（3.12.16 通过）；显式 `==3.12`
  仍是精确匹配，`==`/`!=` 支持 `3.12.*`，排序操作符拒绝通配符。
  验证：`tests/unit/test_config_and_models.py` 版本矩阵与
  `tests/unit/test_environments.py::test_bare_python_version_names_a_series` 通过。
- `compute_apply_environment` 改为先写 `environment_applies` 记录、再启动后台线程，
  MCP 调用立即返回 `apply_id`；新增 `compute_get_environment_apply`、
  `compute_list_environment_applies` 与 CLI `env apply-status` / `env applies` /
  `env apply --background`。作业逐步记录结果、心跳保活，控制进程消失后 5 分钟标记
  `stale_apply`。
  验证：`tests/unit/test_environment_apply_jobs.py`（含 2 秒伪安装在 16 ms 内返回、
  轮询到 succeeded）、相关 MCP/CLI 表面测试通过；
  `tests/unit -m "not integration" -n 2` → **1112 passed / 11 skipped**。
- GPU 调度：SSH 节点上按 `nvidia-smi pmon` 类型与进程名区分桌面/会话进程。桌面独占
  显存 ≤10% 时判 `available`，>10% 判 `unknown` 并要求 `gpu_memory_gb`；真实计算进程仍
  `occupied`。验证：新增 `tests/unit/test_gpu_scheduling.py` 与 pmon 解析用例；
  一次真实 SSH 工作站探测（RTX 4090、392 MB `gnome-remote-desktop`、23 GB 空闲）
  现在报告 `gpu0: available`。
- 未重复真实 MCP 客户端调用；`tests/e2e` 中依赖 lab-hpc 的用例仍因 45 秒 probe 超时
  失败，与本次改动无关。

## 2026-11-13：search-only 祖先目录推送修复（已合入 main）

- 分支 `fix/search-only-ancestors-20261113`；仅修 Linux 安全提取器目录句柄：
  支持 `O_PATH` 时不额外要求祖先目录 list 权限，保留 `O_DIRECTORY|O_NOFOLLOW`、
  `fstat` 目录验证、fd 锚定、归档成员和目标替换校验；Windows 分支不改。
- Windows/Python 3.11.14：
  `.venv/Scripts/python.exe -m pytest tests/unit/test_push_search_only_ancestors.py tests/unit/test_executor_push_security.py tests/unit/test_project_push.py tests/unit/test_push_integrity.py`
  → **72 passed / 2 skipped**（真实非 root Linux 权限测试在 Windows 明确 skip）。
- 经 RCF 在 Linux 非 root 用户 uid1004 下，旧/新内嵌提取器临时目录对照：
  **旧版复现 EACCES，修正版提取及原子替换成功**；root/ancestor/nested/file 链接、
  归档 symlink/hardlink 仍拒绝，实际无写权限仍拒绝。run `run_20261113T142956Z_c91c33`
  succeeded。不是对活动 MCP 已生效或真实 HPC 推送的声明。
- `.venv/Scripts/python.exe -m ruff check src tests tools`：通过；`git diff --check`：通过。
- 扩展 `.venv/Scripts/python.exe -m pytest -m "not integration" -n 2`：
  **1141 passed / 14 skipped / 1 failed**；失败为未修改的 Windows pilot descendant-heartbeat
  用例（generation2/8s）。串行 pilot 模块复验在 generation1/8s 也失败；隔离未修改 HEAD
  ab93527 的 generation1/8s 单测通过，随后修复树该单测也通过。结果与时间敏感性相容，
  但未证明失败原因；**不宣称全量回归通过，不修改/弱化该测试**。
- 活动 MCP 重载后真实 HPC managed-push 验收已通过：独立项目推送 42 字节 `proof.txt`，
  目标 SHA-256 `af346ad286a5790bf397ffedb9aa3cc67c8a6f0974c600d420805e6cb121a264`，
  报告 `verified=true`；随后独立 benchmark 132 个代码文件及 4 个数据文件推送亦验证通过。
  未修改共享祖先权限或干预其他任务。

---

> 更新：2026-11-06。**当前工作树离线集成验收通过**，不是已上传/已发布版本。
> 2026-11-07 晚追加：分区容量与 `MaxTime` 校验、`run reconcile`、失败诊断兜底、
> 取消后的退出码修正。全套离线回归重跑：**1050 passed / 12 skipped** + **22 passed**。
> 另在 lab-hpc 完成两项真机验收：GPU 驱动级显存往返（job 267665）与
> PENDING → RUNNING 转换（job 267668）。
> 测试环境：Windows / Python 3.11.14（2026-11-06）；macOS arm64 / Python 3.12.16
> 是 2026-11-04 的真实节点记录，本轮改动未在 macOS 复跑。
> 原生 Linux 与远端 GitHub CI 未在本轮执行。
> 下表命令按本机 Windows 记录；其他平台把 `.venv/Scripts/python.exe` 换成
> `.venv/bin/python`，或使用等价的 `uv run python`。

**一句话结论**：当前工作树的离线回归通过；真实设备已有私域运行样本，但公开版本仍不声明
特定站点兼容性；跨平台 CI 与正式发布未声明。

## 1. 状态定义

- **已有实现/回归入口**：源码包含该能力及测试；不等于当前工作树全套验收通过。
- **离线模拟**：本机子进程、临时目录、假 SSH/Slurm，不连接真实设备。
- **待验收**：最终集成、构建或跨平台执行尚未在此记录。
- **真实设备验证**：需要独立授权与脱敏证据；公开版本目前不声明特定设备兼容性。

## 2. 能力与可定位回归

| 能力 | 实现/测试入口 | 当前声明边界 |
| --- | --- | --- |
| 配置、交叉引用与安全策略 | `core/config.py`、`core/models.py`、`test_config_and_models.py`、`test_security.py` | 本轮离线回归通过；`doctor` 新增本地项目路径存在性检查，会话目录被清理后能立即暴露 |
| 资源探测与 Slurm 解析 | `resources/`、`test_parsers.py`、`test_status_probe.py`、`test_real_slurm_outputs.py` | 已加入真实 CentOS 7 / Slurm 20.11 的 `sinfo`/`sacct` 夹具（脱敏）；`%F` 可用节点改按 idle 计算；`squeue` 空样本待有作业时采集 |
| 本机任务生命周期 | `executors/local_exec.py`、`test_local_workflow.py` | 真实本机子进程，不等于远程验收 |
| SSH / Slurm 执行器 | `executors/ssh_exec.py`、`executors/slurm_exec.py`、`test_ssh_slurm_workflow.py` | 假主机/调度器 + 真 Bash；真实权限/配额待授权测试 |
| Windows Task Scheduler | `executors/windows_task.py`、`test_windows_task_executor.py`、`test_windows_task_safety.py` | 登录会话、WSL、取消证据等设备行为待验收 |
| CLI / MCP | `cli/main.py`、`mcp/server.py`、`test_cli_and_mcp.py` | 工具数量与入口以当前 `rcf mcp tools` 为准 |
| 提交、租约与不确定状态 | `runs/`、`test_submission_safety.py`、`test_submission_preflight.py` | unknown 不等于失败；先恢复核查再考虑新计划 |
| 观测语义（新鲜度、错误生命周期、ssh 诊断） | `runs/manager.py`、`runs/store.py`、`core/runner.py`、`test_observation_truthfulness.py` | 2026-11-04 新增：每次探测确认写 `state_observed_at`，`run list/status` 返回 `observed_age_seconds` 与 `stale`；成功探测清掉旧 `error` 并记 `observe_recovered`；`get_run`/`run status` 顶层暴露最近一条 `diagnosis`，`run list` 也批量返回（单次 SQL，无 N+1）；ssh 255 的 detail 保留 stderr；旧库中 `succeeded` 行的陈旧观测错误一次性清除。2026-11-07 追加：`rcf run reconcile` 按 `--older-than-minutes` 重新探测陈旧的未终态 run（`--limit` 限流，CLI-only）；无匹配模式的失败记 `exit N: no known failure pattern; last log line: ...`，不再留空 |
| 失败分类（谁是责任方） | `runs/failure.py`、`runs/manager.py`、`test_failure_classification.py` | 2026-11-08 新增：终态时按日志与退出码判 `domain` / `environment` / `input` / `parameter` / `code` / `unknown`，写入 run 的 `failure_kind` 列；`run list --kind` 可筛，`run status` 显示 `verdict`，事件 data 带 `kind`。规则只看证据：结构化 verdict JSON、缺失模块/命令/GLIBC、参数被拒、traceback、测试套件汇总；都没有就是 `unknown`，不猜。历史 run 用 `rcf run classify` 从节点上仍存在的日志补判，事件标 `retrospective: true`，状态与时间戳一律不动 |
| 存储锁可视与释放（`rcf storage guards` / `unguard`） | `storage/ledger.py`、`storage/manager.py`、`security/policy.py`、`test_storage_guards.py` | 2026-11-08 新增：guard 无过期时间，中断的 fetch/cleanup 会永久锁住根目录。`guards` 列出持有者与年龄，`unguard` 需 `--yes` 并写审计。冲突消息改为「谁持有 + 怎么放」。真机：killed fetch 留下 2 个 guard，释放后重试成功 |
| 大文件 / 断线取回 | `runs/fetch.py`、`executors/ssh.py`、`test_storage_fetch.py` | 2026-11-08 真机验收：269 MB / 204 文件，fetch 52–63 s（裸 scp 30 s，节点打包 10 s），sha256 逐文件校验通过。杀 scp → 「was interrupted」；杀进程 → guard 遗留 + 节点 269 MB 归档 + 本地 97 MB 临时目录；已自愈（下次 fetch 回收归档、清理本 run 的临时目录） |
| 报告的时间维度 | `service.failure_trend`、`report._trend_section`、`test_report.py` | 2026-11-08 新增「When each kind appeared」：失败类别 × 日/周矩阵。跨度 >14 天自动转周；每列带该桶完成 run 数作分母；超过 12 桶把更早的历史折叠成 `earlier` 一列而不是丢弃。不画折线——40 条失败不足以支撑斜率 |
| 运行交付件（`rcf run manifest`） | `runs/manifest.py`、`service.run_manifest`、`test_manifest_and_diff.py` | 2026-11-08 新增：单 JSON，含 run/command/params/code/environment/inputs/outputs；输出清单实时读取，读不到写 `listed: false` + `error`，不写成空列表；默认算 sha256。2026-11-08 真机：lab-hpc run 产出 `result.txt` 32 字节 + sha256 |
| 运行对比（`rcf run diff`） | `runs/diff.py`、`service.diff_runs`、`test_manifest_and_diff.py` | 2026-11-08 新增：参数逐键（changed / only left / only right / same）、provenance、outcome、command 按 argv 比较；`--artifacts` 才比产物且两侧都算 hash——同尺寸不同内容必须报 changed。真机：两条 `hello` run 的 `result.txt` 同为 32 字节但 sha256 不同，正确判为 changed |
| 参数扫描（`rcf run sweep`） | `runs/sweep.py`、`service.plan_sweep`、`test_sweep.py` | 2026-11-08 新增：`--grid name=v1,v2` 笛卡尔展开，`--param` 固定值；整张网格先全部 plan，任一点有 fail 检查则整体拒绝，不下单。run 记 `sweep_id`，`run list --sweep` 取回同一批；`--yes` 才提交。2026-11-08 真机：sweep `sweep_20261108T043757Z_ab5647` 的 2 个组合（seed 11/12）均 succeeded、exit 0 |
| 只读报告（`rcf report`） | `report.py`、`service.build_report`、`test_report.py` | 2026-11-08 新增：单文件 HTML 汇总本地库中已保存的本机、SSH 和 Slurm 托管运行，生成时刻写在页头。未重新观测的状态显示为 `unverified <age>`，未分类失败显示 `unknown`，不空白、不绿灯。`--project` / `--since` 先过滤再取 `--limit` |
| 产物契约语义 | `runs/manager.py`、`test_planner_and_manager.py` | `command_override` 的 run 不再误报 `contract_violation`，改记 `output_contract_unchecked`；`output_contract=none` 记 `output_contract_unmanaged`；真正的空产物仍标记违规 |
| 复现元数据传递 | `runs/manager.py`、`test_conventions.py`、`test_planner_and_manager.py` | plan 的 git/inputs 完整写入 run；新增 inputs 摘要传递契约测试；未声明 inputs 或非 git 项目保持 warn，不伪造字段 |
| plan 期资源校验 | `resources/inspector.py`、`runs/planner.py`、`test_parsers.py`、`test_planner_and_manager.py` | 2026-11-06 修正：Slurm 的 `cpu_capacity` / `memory_capacity` 改用目标分区每节点 `%c` / `%m`，不再拿登录节点冒充计算节点（此前 64 核请求被判 fail、300 GB 请求被判 ok）；分区信息缺失时降为 warn 并在 detail 写明 `login node`。新增 `partition_time_limit` 比对 `MaxTime`，`infinite` / `PARTITION_LIMIT` 不当作上限 |
| 代码同步与内容校验 | `projects/push.py`、`test_push_integrity.py` | 不宣称消除恶意共享目录并发 TOCTOU |
| 结果回收与存储治理 | `runs/fetch.py`、`storage/`、`test_storage_*.py` | 有界扫描/归属/指纹/守卫；fetch 目标不得与其他 run 的 result/work/run 目录重叠（同物理节点，含本地别名与 macOS 大小写）；保留副本按登记归属验证；不可当通用备份或垃圾回收器 |
| 进度、ETA、试跑、预算 | `progress/`、`test_progress_*.py`、`test_pilot_*.py` | reporter 是项目证据，不保证工作量或 ETA 真实性/精确性 |
| 源码交付与构建 | `test_delivery.py`、`test_release_check.py`、`tools/release_check.py` | 离线预检已通过，最终候选以 evidence.json 为准 |
| 真实路径集成（opt-in） | `tests/integration/`、`test_readonly_smoke.py`、`test_local_submit.py`、`test_remote_submit.py` | 默认 skip；2026-11-04 只读 smoke 已在两个真实节点通过，隔离 home 的真实本机 60 秒全链路通过；2026-11-07 远端 cancel（运行中与排队中各一次）在 lab-hpc 真机通过；集成模板改为轮询终态 |
| 公开材料隐私 | `tools/publication_check.py`、`test_publication_hygiene.py` | 启发式，不扫描 Git 历史，不证明无秘密 |

### 2.1 2026-12-14 lab-hpc gpu1 单卡临时保护

基于 `5408927` 的独立分支，使用 [专用配置](gpu1-guard.md)。生产配置、长驻 MCP、项目脚本和 Slurm/GRES 均未改动。控制端为 Windows / CPython 3.11.14，设置 `RCF_IT=0`，`PYTHONPATH` 指向本工作树的 src。

```powershell
python -B -m pytest tests/unit/test_gpu1_policy.py tests/unit/test_progress_surfaces.py tests/e2e/test_gpu1_guard.py -p no:cacheprovider --tb=short -ra
python -B -m pytest -p no:cacheprovider -m "not integration" -n 2 --ignore=tests/integration --ignore=tests/e2e/test_pilot_workflow.py --ignore=tests/unit/test_runner.py --tb=short -ra
python -B -m pytest -p no:cacheprovider -m "not integration" tests/e2e/test_pilot_workflow.py tests/unit/test_runner.py --tb=short -ra
ruff check --no-cache src tests tools examples
git diff --cached --check
python -B -X utf8 tools/publication_check.py --source . --include-code --json
python -B -X utf8 tools/release_check.py --source .
```

- 主套件 1190 通过、20 项平台跳过（224.69 秒），加上独立计时组共 **1212 通过、20 跳过、0 失败**。Ruff、Git 空白检查、公开材料扫描和离线 wheel/sdist 构建及隔离安装均通过，安装后列出 33 个 MCP 工具。未发布。
- 专项 85 项通过，包含 CLI/MCP 既有参数回归。mock Slurm 运行真实 Bash 包装脚本和独立进程，模拟 CUDA 结果，另用驱动桩覆盖可见数、UUID 和错误码。覆盖好卡先到、坏卡先到、双好卡并发、探针失败、排队截止、占卡超时、拒绝第二次提交、回执丢失、取消与重启、单候选。断言正式目录进入次数和求解启动次数，复查终态、回传及证据不全时的 unknown。
- 本机计时组 22 项串行通过。早期运行有一次本机 pilot 的状态时序失败、一次心跳文件为空，使用独立临时目录复跑通过，未修改该测试或本机执行器。主套件运行期间调整了恢复指针的赋值位置和条件判断顺序，调整后在单独临时目录复跑 85 项专项全部通过，未重复计入总数。
- **现场只做一次双候选空作业**。Slurm 20.11.8，确认 gpu1 空闲，GPU 分区无排队作业，已有 gpu2 作业。隔离 home 通过 `RcfService.plan_run`、`submit_run(confirm=True)`、重新打开服务后 `get_run`、`run_manifest`、`fetch_results(confirm=True)` 验收。计划无阻塞，run 为 `run_20261214T142219Z_8c0424`。每份 1 CPU、1 GiB、1 GPU、墙钟 1 分钟，排队 40 秒、占卡等待 8 秒，使用共享 Python 3.14.10。入口仅将 Slurm ID 写入 `winner.txt`。
- `sacct -P -n -j 272702,272703 -o JobID,State,ExitCode,NodeList,Elapsed,AllocTRES%80` 确认两个分配均在 gpu1，各 1 GPU，分配行各 3 秒。**272702** 经 CUDA 核验通过，COMPLETED 0:0。**272703** 在 UUID 返回前因 lost_race 被取消，CANCELLED，batch 步 0:15。保留 UUID 未知，未把败者当成坏卡。收尾 `squeue -h -p gpu -o '%T|%N'` 只剩原有 gpu2 作业。
- 回传一个 7 字节文件，内容为胜者 ID 和换行。manifest、拷贝收据、独立远端与本地复核的 SHA-256 均为 `deb5b18b5d6adc68a447cbf18b77571f021be152562f5cd348ea717fec0e4b44`。现场收据保留败者最后阶段 probing 和 CANCELLED，随后细化控制端显示并对同一对作业只读复查为 probe_interrupted。远端 helper 与分支源码 SHA-256 相同。
- **边界**。现场没有确认命中坏卡，坏卡分支、同时验证两张好卡、排队和部分提交失败、父任务取消及单候选为 mock 证据。未做科研求解、长时稳定性或其他集群验收。管理员隔离后将 `mode` 改为 `verify` 并重新计划。

## 3. 最终验收记录

修复涵盖清理副本/真实归属/声明输入、路径链接写入、取消身份、环境权限与路径、试跑后代、
工作量校准与心跳速率、参数保留名、Windows shell 与 Runner 超时；独立复核追加的同 SSH endpoint
别名与原地 reparse 写入也已补回归。2026-11-06 追加 fetch 目标守卫、副本归属证据与 POSIX
私有权限；Windows 离线回归重新通过，macOS/Linux 未复跑。当前 MCP 工具数为 33，校准证据版本为 2。

| 项目 | 命令/证据 | 结果 |
| --- | --- | --- |
| 离线全套（Windows） | `uv run --frozen --offline pytest -m "not integration" -n auto --ignore=tests/e2e/test_pilot_workflow.py --ignore=tests/unit/test_runner.py`；`uv run --frozen --offline pytest tests/e2e/test_pilot_workflow.py tests/unit/test_runner.py` | **1034 passed / 12 skipped**，85.56 秒 + **22 passed**，44.72 秒（2026-11-06，Python 3.11.14） |
| 离线全套（Windows，本轮） | 同上两条命令 | **1050 passed / 12 skipped**，79.40 秒 + **22 passed**，45.72 秒（2026-11-07，Python 3.11.14） |
| 离线全套（macOS arm64） | `.venv/bin/python -m pytest -m "not integration" -o addopts="--strict-markers" -q -p no:cacheprovider` | **994 passed / 43 skipped**，114.78 秒（2026-11-04 记录；本轮未复跑） |
| POSIX 私有权限（WSL Ubuntu 24.04） | `PYTHONPATH=src pytest -q tests/unit/test_store.py::test_state_database_is_private tests/unit/test_config_and_models.py::test_starter_home_is_private` | **2 passed**（2026-11-06，Python 3.12.3）；只覆盖两个权限断言，不是 Linux 全套 |
| 公开材料扫描 | `uv run --frozen --offline python tools/publication_check.py --source . --include-code` | **通过，0 findings**；启发式，不扫描历史 |
| 源码/测试扫描 | 覆盖 src/tests/tools，合成安全测试使用运行时构造数据 | **通过，0 findings** |
| 外部可用示例 | `uv run --frozen --offline python examples/quickstart.py` | **通过**；临时独立 home、本机 CPU 作业，确定性结果核对成功 |
| Ruff | `uv run --frozen --offline ruff check --no-respect-gitignore src tests tools` | **通过** |
| 真实路径集成（2026-11-04） | `RCF_IT=1 ... pytest tests/integration/test_readonly_smoke.py`；`RCF_IT=1 RCF_IT_JOB_SECONDS=60 ... test_local_submit.py` | **通过**；只读 smoke 覆盖两个真实节点；本机 60 秒 plan → submit → observe → results → fetch 全链路通过；远端提交/cancel 默认 skip |
| 真实 Slurm 夹具（2026-11-04） | `tests/fixtures/slurm/`、`test_real_slurm_outputs.py` | **通过**；真实 `sinfo` 的 `%F`/`+` 内存后缀/`(null)`/`infinite` 与 `sacct` 的 `.batch`/`.extern` 行均被覆盖 |
| 离线候选构建 | `uv run --frozen --offline python tools/release_check.py --source . --output .tmp/release-candidate-*` | **通过**；源码清单、wheel/sdist、隔离安装与 31 工具验证；evidence.json 留在本机，不纳入公开源码 |
| 三平台 CI | Windows/Linux/macOS × Python 3.11/3.12 workflow | 已配置不等于已执行；远端结果未声明 |
| 真实取消（2026-11-07） | lab-hpc，CLI `run plan/submit/cancel`：job 267660（运行中）与 267662（排队中）均在 2 秒内得到终态与 `scancel` 回执；修正退出码后 job 267664（运行中）复验 | **通过**；同时发现并修正「取消后记 exit 0」：现在只取 `.batch` 行的信号，该行尚未落盘时记无退出码，不再伪造 0 |
| GPU 驱动级（2026-11-07） | lab-hpc `gpu` 分区，job 267665，`tests/integration/assets/gpu_cuda_smoke.py`：`cuInit` → `cuCtxCreate` → 64 MiB `cuMemAlloc` → H2D/D2H 往返 | **通过**；RTX 3090 24259.7 MB，`CUDA_VISIBLE_DEVICES=0`，mismatches 0；不声明 CUDA 内核或数值正确性 |
| PENDING → RUNNING（2026-11-07） | 3 个 @8 GPU 作业争用 2 节点 `gpu` 分区：第 3 个 16:20:07 提交为 pending → 16:20:46 running（gpu1）→ 16:21:34 succeeded | **通过**；首次拿到真实非空 `squeue` 夹具与排队时长（39 秒） |
| 长作业 + 观测断线（2026-11-07） | lab-hpc `debug` 分区，job 267670：`sleep_heartbeat.py --seconds 3900`，16:26:44 提交 → 17:33:03 成功（66.3 分钟，exit 0，131 条心跳）；16:26:47 后 14 分钟无观测 | **通过**；`run status --no-refresh` 显示 `running` + `14m STALE`，日志仍在增长；一次 `run reconcile` 恢复为 `running` 并刷新年龄；终态 `succeeded`，`active_leases` 为空，全程无 `observe_failed` |
| 真实设备 | 私域多节点运行样本（Slurm / SSH / WSL / macOS） | 已有运行证据；公开版本不声明特定站点兼容性；存储清理、进度校准仍待真机验收 |

Windows Bash 用例通过 `tests/bash_support.py` 选择 Git Bash；缺少平台能力的 skip 必须保留
具体原因。测试禁止连接真实服务器，不为通过而放宽断言，不安装依赖、不清空用户工作树。
2026-11-06 的改动只在 Windows 复跑；macOS/Linux 行保留 11-04 证据，不代表本轮代码。
`test_pilot_workflow.py` 与 `test_runner.py` 断言亚秒/5 秒墙钟终止，CI 将它们单独串行
执行，避免并行竞争把解释器启动延迟误判成看门狗或超时逻辑失败。

## 3.1 失败分类的实测分布（2026-11-08）

对已有 40 条失败 run 用 `rcf run classify --refresh` 从真实日志补判，结果：

| 类别 | 数量 | 典型证据 |
| --- | --- | --- |
| `domain` | 20 | 作业跑完并打印完整 JSON 报告后按设计非零退出（lc3d 物理审计 `accepted=false`） |
| `environment` | 7 | `No module named`、`command not found`、`GLIBC_2.38 not found` |
| `code` | 3 | `TypeError: StructuredP1Sampler.__call__`、测试套件 `1 failed, 69 passed` |
| `input` | 3 | `FileNotFoundError: Stage 2A solver_data.npz not found`（上游没跑）、`KeyError: 'anchor_pretilt_deg'`（数据缺字段） |
| `parameter` | 2 | `argument --seed: invalid int value`、`wallSeconds must be <=240` |
| `unknown` | 5 | 无退出码或日志末尾无判定性证据；保持 `unknown`，不回填猜测 |

结论：「失败率」不能直接当健康度读——一半的失败是仿真按设计拒绝了配置，不是工具或环境故障。
这条分布也是 `rcf report` 与批量扫描顺序的依据。

## 4. 通用技术经验与验证边界

- SSH 脚本显式交给 bash，不能假设远端登录 shell 是 POSIX shell。
- Slurm 终态不能仅靠查询命令失败或作业从队列消失判定；应结合持久状态与可信回执。
- WSL/Windows 的进程分离、文件映射、编码、登录会话行为需分别验证；模拟不覆盖全部系统配置。
- MPI 启动器需要匹配实际 MPI/PMI/PMIx；在分配到的计算资源里核对 communicator size，
  不能用“启动了多个进程”证明并行正确性。见 [HPC 兼容性说明](hpc-lammps.md)。
- 进度读取必须有界、不跟随链接。Unix 祖先目录可能只有 execute 权限，兼容性回退仍须保留
  no-follow 与根身份约束。时钟差、reporter 重启和截断都不能被当作真实推进。
- 运行态状态、日志和产物用于恢复；不应为整理仓库而删除真实 run 目录或数据库。

## 5. 明确未承诺的能力

- 多用户隔离、沙箱、恶意作业防护、远程文件防篡改、全局 GPU 调度与公平队列；
- 自动后台清理、跨机备份、断点续传、多节点 MPI 普适兼容性；
- 超长运行/长时间排队的稳定性、未登录 Windows 会话、全部 HPC module 组合；
- 任何站点特定软件版本、性能数字、科研数值结果或 CUDA 计算正确性。

进一步边界见 [security.md](security.md)，后续验证建议见 [roadmap.md](roadmap.md)。
本轮没有上传或发布；真实设备验证仍需单独授权，且不把私域运行样本等同于公开兼容性声明。
