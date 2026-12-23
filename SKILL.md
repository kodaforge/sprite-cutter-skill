---
name: sprite-cutter
description: 单色底多元素 sprite sheet 的软色键抠图、邻图隔离和真实裁剪坐标输出。适用于 UI 图标合集；带语义网格的游戏素材、换皮尺寸适配和九宫格交给 ai-ui-asset-generator 主流程。
---

# Sprite Cutter

对单色饱和底、多元素且互不重叠的图片执行软色键与独立 PNG 输出。
先看源图，检查角/边采样与前景调色盘。#FF00FF 适合无粉紫前景的图；
它不是所有素材都安全的默认色。透明图保留原 alpha；白底/棋盘格走专门去底流程。

## 职责与选择

- 完整 UI 工作流、换皮适配、语义分组、九宫格和边缘修复由 ai-ui-asset-generator 主导。
  涉及完整换皮或九宫格边距验收时，请结合项目的 UI 回归清单与九宫格边界校验规则。
- 只有每个独立连通主体就是一个完整素材时，才直接运行本脚本。
- 麻将多筒/多条、分离文字、按钮加挂件不等于多个 sprite。
  已知网格用 AI UI 的 --grid-content-aware；质心归属有歧义则显式分组/人工框选。
- 不按固定格尺寸盲切，不用放大或 stretch 补救误切。
- 前景重叠缺失无法从单图还原，需独立出图或人工补全。
- 色键不能可靠恢复所有阴影和发光，优先独立层；算法说明见 references/algorithm.md。

## 执行

脚本路径相对本 skill：scripts/extract.py。默认输出必须为空，旧结果不删除。

```bash
python3 scripts/extract.py sheet.png --out staging/cut-v2 --key auto
python3 scripts/test_extract.py
```

输出 manifest.json、透明 PNG 和 _contact_sheet.png。
source_asset_bounds 为最终裁剪画布在母图上的 xywh，output_size 为导出像素尺寸；
bbox_in_sheet 是旧版种子框（inclusive xyxy），不可用来替代最终裁剪位置。
alpha_edge_contact 表示可见内容碰物理边，需要检查完整性/过滤风险，不代表已确认截断。

## 参数与检查

- --lo/--hi 控制色键，必须 hi > lo；过度调低 lo 会吃掉前景同色细节。
- --mask-thresh 默认 0.55；提高可断开软边搭桥，也可能切碎图案。
- --min-pixels 默认 400；不应通过调高它删除合法细字/小装饰。
- --pad 默认 4；邻域 alpha 按最近标记归属，其他素材的标签不会被膨胀带入。
- 非饱和背景、零素材和非空输出目录会明确报错，改用合适流程/新目录。
- worst edge residual 只是染色线索。残留为 0 不能证明轮廓完整或白边消失；
  白/金色高光也不能被颜色阈值直接判成错误。

查看联系表后才能说明每张图的内容。进一步在黑、白和实际游戏背景上按运行尺寸比较，
检查邻图残留、缺角/白边、透明留白和多组件完整性。需 resize 时只预乘一次 alpha，
并保留原始裁剪到引擎槽位的偏移。最后给出素材目录、manifest、验证结果与未通过项。

## 九宫格

不要用 binary_closing 把相邻部件粘成一张框。先确认它们是同一语义资源，按原坐标
重组完整底图，再确认中心/边条可伸缩、装饰拆层，记录 insets 和运行时尺寸。
原子完整性和 9-slice 安全性是独立检查；详细流程交给 ai-ui-asset-generator。

## 依赖

Python、Pillow、numpy、scipy。缺依赖时优先使用项目现有虚拟环境。
