# 作者与出处 / Authors & Provenance

- **作者 / 维护者**：mangbo-min
- **开发方式**：与 DeepSeek Harness（DSH）编码 agent 协作完成；每项能力都以仓库内
  可复跑的测试与验收脚本为准（`tests/`、`scripts/accept*.sh`）。
- **生成物水印**：每个由 NLZ 展开的文件首行带「模板锁 <sha256 前 12 位>」；
  `manifest.json` 记录宏名/版本与锁指纹，`map.json` 记录逐行来源
  （生成行 → 模板行 → 说明书行 → 槽位决策）。水印只标出处，**不限制使用**。
- **许可**：MIT（见 [LICENSE](LICENSE)）。可自由使用、修改、再分发，保留版权与许可声明即可。

> 说明：仓库里 `experiments/model/` 保留的是当时的真实测量记录，里面的本机路径
> （如 `D:/mangbo/...`）是历史快照，用于复现当时的实验条件，不影响项目本身的可移植性。
