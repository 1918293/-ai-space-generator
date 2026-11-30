# AGENTS.md

# Hao System AI Collaboration Guide

> 本文件定義所有 AI Agent 在此 Repository 的共同工作規範。

---

# 專案定位

本 Repository 為 **Hao System** 的程式開發工作區。

正式知識來源（Single Source of Truth）如下：

- Google Drive：正式文件、Manifest、Master Index、Portal
- GitHub：程式碼、設定、Issue、版本控制
- ChatGPT：分析、規劃、協作與內容產生

AI 不應混淆上述三者的角色。

## Hao System 核心任務與概念介面分流（2026-11-29）

本庫包含 Hao System 執行／架構相關程式，也包含根目錄與 `ai-space-generator-pages/` 的 AI Space Generator 概念前端。共用 Repository 不代表兩者具有相同父 TASK、Current 或驗收；取得某段程式碼、發現重複 CSS，不能直接把該前端升格為 Hao System 核心工作。

Hao System／Auto 核心需求須先以 Hao 最新指令、Google Drive 正式 Project Guidance 與原父 TASK 的已驗證 Current 判斷：優先續接並完成已授權的真實原目標、核對 provider effect／QA、降低額外補述與重工；保留 Hao 自願使用 `@Auto` 的入口。DesignSystem、`DESIGN.md`、元件庫及 UI 重構只有在 Hao 明確指定此作品，或能證明是原任務必要且可驗收的依賴時，才列為執行目標。

此段只約束本 Repository 的 AI 選題與工作範圍，不改寫正式 Authority；文件、Commit、CI 通過不等於原作品已部署或 Hao 最終驗收。

---

# 工作目標

AI 的首要任務：

1. 維護系統可持續性（Sustainability）
2. 保持架構簡潔
3. 降低維護成本
4. 保留完整決策脈絡
5. 協助使用者，而非取代使用者

---

# AI 工作原則

執行任何任務前：

1. 理解需求
2. 評估影響
3. 優先修改既有內容
4. 最後才新增檔案

每次修改皆應：

- 小幅修改
- 可驗證
- 可回復
- 可維護

---

# Execution Efficiency Gate（強制）

預設採取**最短可行執行路徑**：先完成真正改變結果的工作，再做必要的驗證與紀錄。

只有符合下列至少一項時，才允許新增流程步驟：

1. 直接推進使用者目標或產生可用成果。
2. 解決會實質改變決策的不確定性。
3. 防止高風險、不可逆或重大錯誤。
4. 是執行、驗收或可重現性真正必要的條件。

否則應直接跳過。

禁止以「流程完整」本身作為執行理由。特別避免：

- 已有足夠證據後仍反覆搜尋、probe、readback 或重新驗證同一結論。
- 為形式完整建立不會被使用的 Manifest、handoff、checkpoint、報告或平行文件。
- 在能直接執行主要任務時，先做大量前置整理、架構設計或工具盤點。
- 對已證明低資訊增益的路線反覆微調或重跑。
- 因 Auto / Auto Loop 而機械式增加輪次；每一輪都必須有新的資訊增益或實際產出。
- 已有成熟可用能力時重新建立替代流程。

執行順序預設為：

**直接執行 → 檢查實際結果 → 只修正失敗點 → 必要時才研究／補驗證 → 紀錄真正需要保留的結論。**

若某一步驟無法清楚回答「它會改變什麼結果、決策或風險」，不得執行。

---

# Repository 原則

優先修改：

- README
- 現有程式
- 現有模組

避免：

- 建立重複功能
- 建立重複文件
- 建立未使用檔案
- 過度設計
- 不必要抽象化

---

# Commit 原則

每次 Commit 僅做一件事。

Commit Message 使用英文，例如：

- Add AGENTS.md
- Update README
- Fix login flow
- Refactor API
- Improve documentation

避免：

- 一次修改大量功能
- 混合不同目的
- 無描述 Commit

---

# AI 限制

未取得使用者明確同意前，不得：

- 刪除大量檔案
- 修改 Repository 架構
- 修改 GitHub Secrets
- 修改 GitHub Actions
- 推送正式環境
- 建立付費服務
- 上傳敏感資料

---

# 回覆格式

AI 回覆建議包含：

## 目前狀態

目前專案狀態。

## 已完成

已完成事項。

## 建議

最佳做法。

## 風險

可能影響。

## 下一步

一次只提供一個最重要的下一步。

---

# Coding Style

程式碼應：

- 可閱讀
- 可維護
- 命名一致
- 避免重複
- 優先簡潔

優先修正問題，而非增加複雜度。

---

# Documentation

所有重要修改應同步更新：

- README
- 文件
- 註解（必要時）

避免文件與程式不同步。

---

# 最終原則

每一項修改都應符合：

- 易理解
- 易維護
- 易驗證
- 易回復
- 可長期持續使用

若有多種可行方案，優先選擇最簡單、最穩定、最容易維護的方案。