[![English](https://img.shields.io/badge/lang-English-blue)](README.md)
[![中文](https://img.shields.io/badge/语言-中文-red)](README_zh.md)
中文说明
CurseForge 模组数据同步系统
一个用于自动抓取、更新、索引并发布 CurseForge 模组元数据 的完整自动化系统。
支持 全量同步、增量同步、数据分片、索引构建 和 版本化发布，并具备强大的数据完整性保障。

适用于构建大型模组数据库、镜像站、搜索引擎或分析平台。

功能特性
✔ 全量抓取
获取最多 10,000 个模组

自动处理分页、限流、重试

生成完整数据集与索引

✔ 增量更新
根据上次发布的时间戳抓取新模组

与旧数据合并

若无法找到旧 watermark，则增量同步中止

✔ 稳健 API 处理
自动节流

指数退避重试

严格验证数据结构

使用 UTC 时间戳

✔ 数据分片
将数据拆分为多个 JSON 分片

目标大小约 1.8 GiB

最大限制 2 GiB

每个分片包含名称、大小、数量、SHA‑256

✔ 索引构建
生成 mods_index.json

用于快速查找模组信息

✔ GitHub Release 发布
上传所有分片、索引、manifest

校验远端文件大小与 SHA‑256

在 Release body 中维护 manifest 指针

自动清理旧版本文件

✔ 每小时自动同步
自动判断全量/增量模式

恢复旧数据

执行抓取 → 压缩 → 索引 → 发布

仓库结构
Code

Copy
.
├── fetch_full.py
├── fetch_incremental.py
├── restore_release.py
├── compact_data.py
├── build_index.py
├── publish_release.py
├── sync_common.py
├── data/
├── work/new_data/
├── work/release/
└── .github/workflows/sync.yml
环境变量
必需
变量	
说明

CF_API_KEY	
CurseForge API 密钥

GITHUB_TOKEN	
GitHub API Token

GITHUB_REPOSITORY	
仓库名称

可选
变量	
说明

RELEASE_TAG	
Release 标签（默认：mods-data）

GITHUB_RUN_ID	
用于版本号生成

同步模式
全量同步
触发条件：

Release 不存在

Release 无效

步骤：

抓取全部模组

分片

生成 manifest

构建索引

发布

增量同步
触发条件：

Release 存在

manifest 指针存在

manifest 文件存在

步骤：

恢复旧数据

抓取新模组

合并数据

分片

生成新 manifest

构建索引

发布

Manifest 示例
（同英文版）

适用场景
模组搜索引擎

模组元数据镜像

数据分析平台

离线数据库

模组包自动化工具

学术研究

