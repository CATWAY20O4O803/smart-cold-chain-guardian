# Smart Cold-Chain Guardian — 操作步驟（照著做就好）

## 你要交的東西

- `專題說明_5頁.md`：5 頁說明文件，直接繳交這份（記得補學號，如果老師有要求）。
- 程式碼：`app.py`、`coldchain_core.py`、`skills/cold-chain-guardian/SKILL.md`、`wokwi/` 三個檔案、`requirements.txt`。
- Demo 影片：照最下面腳本錄，約 3 分鐘。

## 第一次執行（約 10 分鐘）

### 1. 申請免費 Gemini API Key（2 分鐘）

1. 開 https://aistudio.google.com/ ，用 Google 帳號登入。
2. 左側「Get API key」→「Create API key」，複製那串 Key。
3. **Key 不要貼給任何人、不要上傳 GitHub。** 等一下貼在儀表板側欄就好。

### 2. 跑雲端儀表板（筆電）

```bash
cd smart-cold-chain-guardian
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

瀏覽器會自動開儀表板。左側欄貼上 API Key（不貼也能跑，會用規則模式，流程一樣但 Log 會寫「規則模式」而不是 AI 結論——錄影時建議貼 Key 才看得到 AI 自主呼叫工具）。

先按側欄「嚴重異常 12.5°C」模擬按鈕，確認右側 Log 依序出現 query_sop_manual → BOOST_COOLING → 緊急工單。這一步過了，代表雲端決策沒問題。

### 3. 跑 Wokwi 邊緣端（瀏覽器）

1. 開 https://wokwi.com/ → New Project → 選 **ESP32** → **MicroPython**。
2. 切到 `diagram.json` 分頁，全選刪除，貼上本專案 `wokwi/diagram.json` 全部內容。
3. 切回 `main.py` 分頁，全選刪除，貼上 `wokwi/main.py` 全部內容。
4. **新增檔案 `ssd1306.py`**（Wokwi 範本未內建此模組，缺了會 ImportError）：點檔案區的 + 新增檔案，檔名填 `ssd1306.py`，貼上 `wokwi/ssd1306.py` 全部內容。
5. 按綠色播放鍵。OLED 顯示 Cloud Connected、儀表板開始出現溫度折線圖 = 成功。

### 4. 觸發異常

點 Wokwi 畫面上的 DHT22 感測器，溫度滑桿拉到 **12.5°C**：
- 儀表板右側 Log：AI 啟動 → 檢索 SOP → 下達 BOOST_COOLING → 開緊急工單 → AI 結論。
- Wokwi：紅色 LED 亮起，OLED 顯示 ALERT: BOOST ON。
- 滑桿拉回 **3.5°C**：AI 發 NORMAL，LED 熄滅。閉環完成。

## Demo 影片腳本（3 分鐘）

錄影前先確認四件事：側欄模型是 `gemini-3.5-flash-lite`；API Key 已貼上（密碼欄位不要點眼睛顯示）；溫度先停在正常狀態，否則同等級不會重新觸發 AI；只留一個儀表板分頁。拉滑桿時直接拉到目標溫度並停住等 Log 跑完（AI 約需數秒），中途停在其他等級會多觸發一輪。錄到 Log 出現「載入 Skill: cold-chain-guardian」與「[AI 結論]」，就是 AI Skill 真正上場的證據；若寫「規則模式」，先檢查 Key 與模型再重錄。

螢幕左右分割：左 Wokwi、右儀表板。

| 時間 | 做什麼 | 說什麼（大意） |
|---|---|---|
| 0:00–0:45 | 兩邊都啟動，溫度 4.0°C | 邊緣 ESP32 每 3 秒透過 MQTT 上傳溫濕度，雲端即時畫折線圖 |
| 0:45–2:00 | 滑桿拉到 12.5°C | AI 不是亂回答：先檢索 SOP、再呼叫控制工具、嚴重超溫自動開工單；同時 LED 亮、OLED 顯示警報 |
| 2:00–2:30 | 滑桿拉回 3.5°C | AI 再次檢索 SOP 發 NORMAL，LED 熄滅，完整閉環恢復 |
| 2:30–3:00 | 指 Trace Log | 決策過程全程可稽核；另有安全護欄，AI 漏呼叫會自動補正 |

## 卡住時檢查清單

- **儀表板沒數據**：Wokwi 按播放了嗎？OLED 有顯示 Cloud Connected 嗎？側欄 MQTT 狀態是綠燈嗎？
- **溫度拉了 AI 沒反應**：AI 只在「狀態等級改變」時觸發（正常→異常→嚴重）。同等級內拉動不會重複觸發，這是故意的（省額度）。要再觸發，先拉回正常再拉上去。
- **Log 寫規則模式**：側欄 API Key 沒貼或貼錯。貼好後重新觸發一次狀態變化。
- **Serial 出現 ImportError: no module named 'ssd1306'**：Wokwi 專案少了 `ssd1306.py` 檔案，照上面步驟 4 新增後重跑。
- **LED 不亮但 Log 有 BOOST_COOLING**：檢查 Wokwi 的 main.py / diagram.json 是否貼完整；Topic 兩邊必須一致（都是 `yunlin_iot/coldchain_catway54/...`）。
- **現場網路擋 MQTT（1883 port）**：學校網路偶爾會擋。這時用側欄「模擬遙測」三個按鈕照樣能展示 AI 決策與工單，Wokwi 部分改用預錄畫面或口頭說明。
- **改 Topic 名稱**：`app.py` 的 TOPIC_PREFIX 與 `wokwi/main.py` 的 TOPIC_PUB/TOPIC_SUB 要一起改。

## 檔案一覽

```text
smart-cold-chain-guardian/
├── 專題說明_5頁.md      ← 繳交文件
├── README_操作步驟.md   ← 本文件
├── app.py               ← 雲端儀表板 + Skilled AI
├── coldchain_core.py    ← SOP / 分級 / 護欄（決策核心）
├── skills/cold-chain-guardian/SKILL.md  ← AI Skill（SOP 知識封裝）
├── requirements.txt
├── wokwi/
│   ├── main.py          ← 貼到 Wokwi main.py
│   ├── ssd1306.py       ← Wokwi 新增檔案貼上（缺了會 ImportError）
│   └── diagram.json     ← 貼到 Wokwi diagram.json
└── tests/
    └── test_core.py     ← python -m unittest discover -s tests -v
```
