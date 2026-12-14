# lab-hpc 的 gpu1 单卡 UUID 核验与临时双候选

## 启用前

仅在站点允许同一任务短暂申请两个独占单卡作业、且不会挤占其他作业时使用双候选。每个候选都占用一份 CPU、内存和 GPU 配额，排队和实际计费遵循站点规则。每次提交最多两个作业，不补投。管理员隔离故障卡后应改为单候选。

把 [配置示例](../examples/gpu1-guard.toml) 中的表加入私有 RCF home 的 `nodes.toml`，沿用已有的 `nodes.lab-hpc`、SSH 别名和 Slurm 账户。无此表时默认关闭。只在支持本功能的 CLI 或 MCP 中使用该 home，旧服务不会自动加载新代码。

- `race` 要求非空的完整物理 GPU UUID 黑名单。UUID 的十六进制部分忽略大小写。增删坏卡只改该表。
- `verify` 仍在 gpu1 上检查可见数量和 UUID，只申请一次。保留黑名单能防止隔离失效。改完后重新 plan，仍给任务传 `--gpu1-guard`。
- `off` 关闭该能力。普通计划省略开关即走原流程，包含多卡、其他节点和集群。显式请求与条件冲突时阻塞计划，避免静默跳过检查。旧任务按原记录恢复，切换只影响新计划。
- 登录节点与计算节点都需要同一个可用的 Python 3.6+ 命令或共享绝对路径，标准库需支持 ctypes。探针先于项目环境加载。要求共享目录支持原子硬链接与重命名，计算节点可用 scancel，Slurm 支持 --parsable、--deadline、--no-requeue、完整 GPU GRES 及 sacct 记账。仅适用于提供完整物理卡的 gpu1。不要在项目或环境里重设 CUDA_VISIBLE_DEVICES、改变可见设备顺序或另行申请 GPU。
- 分区名是 `gpu`。RCF 对选中的任务固定 `--nodes=1 --nodelist=gpu1 --gres=gpu:1`，沿用账户、QoS 和资源参数。单卡独占依赖站点的物理 GRES 分配，未请求整节点独占。Slurm 墙钟包含探针及等待。原有进度、试跑、授权和复现检查继续生效。

## 使用

将 PROJECT、PLAN_ID、RUN_ID 和 RETURN_DIR 换成实际值，并保留项目的参数与时限。下例是一分钟短任务。

```bash
rcf run plan --project PROJECT --node lab-hpc --partition gpu --gpus 1 --gpu1-guard --minutes 1
rcf run submit PLAN_ID --yes
rcf --json run status RUN_ID
rcf run logs RUN_ID
rcf run manifest RUN_ID
rcf run fetch RUN_ID --dest RETURN_DIR --yes
```

请先审阅计划中的 `gpu1_guard`、候选数量、黑名单及命令，确认无阻塞后再提交。必须显式给墙钟，不能传 `--allow-shared-gpu`。CLI 的 `run sweep` 也接受同一开关，每个计划分别计算资源。MCP 调用 `compute_plan_run` 时传顶层 `node_id="lab-hpc", partition="gpu", gpus=1, gpu1_guard=true, time_minutes=1` 及项目字段。Python API 将后四项放入 `requirements`。后续仍按单个 plan 和 run 操作。

取消用 `rcf run cancel RUN_ID --yes` 或 `compute_cancel_run`。查询直到两项都有终态证据。重启后使用同一个 RCF home、同一 SSH 目标和本版本代码，直接 status 或 cancel。切勿用重建计划的方式恢复。

## 执行与证据

1. 提交前保存 SQLite 恢复指针。登录端新建与正式目录同级的 `<run_dir>.gpu1/`，逐个把 ID 写入 `journal`，全部提交成功才置 `armed`。部分失败则封闭执行权，按作业名及已知 ID 请求取消。无法确认 ID 时保留 unknown。
2. 两个作业各自从 `a/`、`b/` 启动，Slurm 输出留在对应目录。独立 CUDA 驱动探针要求 `cuDeviceGetCount == 1`，再通过 `cuDeviceGet` 和 `cuDeviceGetUuid` 读取实际 UUID。探针限时 15 秒。可见性异常、查询失败、节点不符都不会执行项目。黑名单命中只等待胜者或超时。见 [CUDA 设备接口](https://docs.nvidia.com/cuda/cuda-driver-api/group__CUDA__DEVICE.html)。
3. 候选与终止请求通过原子创建 `decision` 竞争。胜者立即请求取消另一作业，随后创建正式目录，带入原有参数和脚本。只有胜者运行项目环境、试跑监督程序或求解器。重入也不能再次取得执行权。
4. `queue_seconds` 从登录端开始提交时算，两作业共用截止时间。按 [sbatch 的 deadline 语义](https://slurm.schedmd.com/sbatch.html#OPT_deadline)，截止时间为最迟启动时刻加墙钟。过期才启动的候选也会自行拒绝。黑名单等待上限为 `hold_seconds` 与剩余排队时间的较小值，超时封闭仲裁并请求取消对方。单次 sbatch 限时最多 30 秒，scancel 最多 8 秒。即使控制端断开，排队截止和墙钟仍由 Slurm 执行，清理可有调度周期延迟。
5. JSON status 的 `handle.extra.gpu1_guard` 和 manifest 的 `run.gpu1_guard` 记录候选、UUID、探针结果、胜者、取消请求及记账退出原因。先刷新 status，再读取 manifest。只有决出胜者后 `handle.job_id` 才有值。回传要求已确认的终态及胜者，只取声明的输出目录，不回退扫描项目目录。SHA-256 回传收据的 `copy_receipt.gpu1_guard` 附同一份记录。检查点与科学结果仍需项目自行验收。

## 排查

- **pending** 可能正在核卡、等待另一张卡或等待取消结束。查看 `candidates` 的 `scheduler`、`reason`、`uuid` 和 `cancel`，对照两个 ID 的 `squeue` 与 `sacct -j ID1,ID2 -P -o JobID,JobName%80,State,ExitCode`。取消命令成功不代表已退出。
- **failed** 查看 `submission_error`、`decision.reason`、每个槽位下的 `probe` 和 `slurm-<ID>.out`。检查 Python、驱动库、共享文件系统及 Slurm 命令可用性。不要用登录节点的显卡列表替代核验。
- **unknown** 表示证据不全或矛盾，例如记账延迟、ID 不可信、缺失决定文件或多个作业报告成功。保留诊断目录和数据库，先复查原 run。必要时只取消原 run，并请管理员按收据中的唯一作业名和 ID 核对。不要手动删除锁、改写 journal、重跑脚本或补投。无可靠记账时不会自动宣布成功或取消完成。
