# curseforge-get-mods

自动获取 CurseForge Minecraft（gameId=432）Mod 元数据，并将数据集作为 GitHub Release 资产发布。数据文件不提交到 Git。

## 首次配置

1. 在仓库 Settings → Secrets and variables → Actions → New repository secret 中添加：
   - Name: `CF_API_KEY`
   - Value: 你的 CurseForge API Key
2. 在 Settings → Actions → General → Workflow permissions 中允许 `Read and write permissions`。
3. 在 Actions 中手动运行 `CurseForge Mods Sync`，选择 `full`。
4. 后续工作流每小时运行一次；增量任务只查询 `dateReleased` 晚于上次水位线的记录。

不需要额外填写 GitHub Token。GitHub Actions 自动提供的 `GITHUB_TOKEN` 用于 Release 操作。

## 发布结构

Release tag 固定为 `mods-data`。Release 描述中会写入：

`CURSEFORGE_DATA_MANIFEST=manifest-v<version>.json`

资产包含版本化 manifest、索引和 JSON 数据分片。发布顺序为：上传新资产 → 验证资产 → 更新 Release 描述中的 manifest 指针 → 清理旧的受管理资产。指针更新不是 GitHub 事务，因此不能称为原子事务。

## 重要限制

CurseForge Search Mods API 的 offset 搜索存在 10,000 条窗口限制，单次完整搜索超过该上限时本程序会停止并报错，不会伪称已抓取完整数据，也不会推进增量水位线。需要覆盖超过窗口的数据时，必须另行实现并验证分区抓取策略。

增量查询按 ReleasedDate 降序分页，并要求遇到严格早于旧水位线的记录才能确认边界。如果达到 API 搜索窗口仍未遇到边界，或记录缺少有效 `dateReleased`，任务会失败且不会发布。

## 运行

本地安装依赖后设置环境变量 `CF_API_KEY`，可运行：

```bash
python fetch_full.py
python compact_data.py
python build_index.py
python publish_release.py
```

增量任务需要先恢复当前 Release 数据：

```bash
python restore_release.py
python fetch_incremental.py
python compact_data.py
python build_index.py
python publish_release.py
```

## 与 mc-mod-integrator 集成

Integrator 只需要读取公开 Release 的 `mods-data` 描述中的 manifest 指针，再下载 manifest、索引或所需数据分片。`CF_API_KEY` 绝不能传给 Integrator。
