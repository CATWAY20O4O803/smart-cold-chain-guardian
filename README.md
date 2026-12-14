# Smart Cold-Chain Guardian

**基於雲端運算與 Skilled AI 的智慧冷鏈倉儲異常診斷與自動化控制系統**

免實體硬體、免本地顯卡：Wokwi 線上模擬 ESP32 邊緣設備，透過 MQTT 上傳冷鏈溫濕度至雲端；Python + Streamlit 儀表板即時監控，Gemini 載入 Agent Skill（`skills/cold-chain-guardian/SKILL.md`）後，透過 Function Calling 自主檢索 SOP、控制邊緣設備、開立緊急工單，形成「感測 → 上傳 → 診斷 → 控制 → 回饋」閉環。

> A cloud + IoT cold-chain monitoring system. A simulated ESP32 (Wokwi) publishes temperature/humidity over MQTT; a Streamlit dashboard visualizes telemetry while Gemini, loaded with an Agent Skill defining the cold-chain SOP, autonomously calls tools to query the SOP, control the edge device, and dispatch emergency tickets. A deterministic guardrail verifies every AI tool call against the SOP.

## 系統架構

```mermaid
flowchart LR
    subgraph Edge["邊緣感知層（Wokwi 模擬）"]
        DHT["DHT22 溫濕度"] --> ESP["ESP32 MicroPython"]
        ESP --> LED["LED 製冷指示"]
        ESP --> OLED["OLED 狀態顯示"]
    end
    MQTT["HiveMQ Public Broker<br/>MQTT"]
    subgraph Cloud["雲端決策層"]
        DASH["Streamlit 儀表板"] --> AI["Gemini + Agent Skill<br/>Function Calling"]
        AI --> GUARD["安全護欄<br/>規則驗證"]
    end
    ESP -- "telemetry（每 3 秒）" --> MQTT
    MQTT -- "訂閱遙測" --> DASH
    GUARD -- "command" --> MQTT
    MQTT -- "訂閱指令" --> ESP
```

| 狀態 | 溫度 | AI 處置 |
|---|---|---|
| NORMAL | ≤ 4.0°C | 標準節能模式（`NORMAL`） |
| WARNING | 4.0–8.0°C | 強力製冷（`BOOST_COOLING`），持續觀察 |
| CRITICAL | > 8.0°C | 強力製冷 + 緊急維運工單 |

AI 僅在狀態等級改變時觸發推論，節省 API 額度；AI 漏呼叫或下錯指令時，確定性護欄會依 SOP 自動補正；未設定 API Key 或 API 失敗時自動退回規則模式，閉環不中斷。

## 快速開始（復現步驟）

### 1. 雲端儀表板

需求：Python 3.10+

```bash
git clone https://github.com/CATWAY20O4O803/smart-cold-chain-guardian.git
cd smart-cold-chain-guardian
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

> Windows 若直接打 `streamlit` 出現無法辨識，請用上面的 `python -m streamlit` 形式。

### 2. 設定 Gemini API Key

到 [Google AI Studio](https://aistudio.google.com/) 免費申請 API Key，二選一設定（**切勿把 Key 寫進程式碼或提交到 Git**）：

- 在儀表板左側欄貼上（僅存在本次瀏覽器工作階段），或
- 設定環境變數 `GEMINI_API_KEY` 後再啟動。

預設模型 `gemini-3.5-flash-lite`，可在側欄修改。未設定 Key 時系統以規則模式運行，流程相同但決策由確定性規則執行。

### 3. 邊緣端（Wokwi 模擬）

1. 開 [Wokwi](https://wokwi.com/) → New Project → ESP32 → MicroPython。
2. `diagram.json` 分頁全選刪除，貼上本專案 `wokwi/diagram.json`。
3. `main.py` 分頁全選刪除，貼上 `wokwi/main.py`。
4. **新增檔案 `ssd1306.py`**（Wokwi 範本未內建此模組，缺了會 `ImportError`），貼上 `wokwi/ssd1306.py`。
5. 按綠色播放鍵，OLED 顯示 Cloud Connected、儀表板出現折線圖即成功。

### 4. 觸發異常

點 Wokwi 中的 DHT22 感測器，將溫度滑桿拉到 **12.5°C**：儀表板 Log 會依序出現載入 Skill → 檢索 SOP → `BOOST_COOLING` → 緊急工單 → AI 結論，Wokwi 紅色 LED 亮起、OLED 顯示警報。拉回 **3.5°C** 後 AI 發送 `NORMAL`，LED 熄滅。

沒有 Wokwi 時，也可用儀表板側欄的「模擬遙測」按鈕（3.5 / 6.0 / 12.5°C）驗證決策流程。

## 專案結構

```text
smart-cold-chain-guardian/
├── README.md                        # 本文件
├── 專題說明_5頁.md                   # 專題說明（架構、實作、測試、限制）
├── README_操作步驟.md                # 操作步驟與 Demo 腳本
├── app.py                           # Streamlit 儀表板 + Skilled AI 決策中心
├── coldchain_core.py                # SOP 分級、規則模式、安全護欄（可獨立測試）
├── skills/cold-chain-guardian/
│   └── SKILL.md                     # Agent Skill：技能描述、SOP、工具、流程
├── wokwi/
│   ├── main.py                      # ESP32 MicroPython 韌體
│   ├── diagram.json                 # Wokwi 電路設定
│   └── ssd1306.py                   # OLED 驅動（範本未內建）
├── tests/test_core.py               # 決策核心單元測試
└── requirements.txt
```

## 測試

```bash
python -m unittest discover -s tests -v
```

7 項測試涵蓋溫度分級邊界（4.0 / 8.0 / 8.1°C）、三種情境的工具呼叫順序，以及護欄在 AI 漏呼叫、呼叫錯誤、完全合規時的行為。

## 設定（環境變數）

| 變數 | 預設 | 說明 |
|---|---|---|
| `GEMINI_API_KEY` | （無） | Gemini API Key；未設定時使用規則模式 |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini 模型名稱 |
| `MQTT_BROKER` | `broker.hivemq.com` | MQTT Broker 位址 |
| `MQTT_TOPIC_PREFIX` | `yunlin_iot/coldchain_catway54` | Topic 前綴；修改時 `wokwi/main.py` 的 Topic 須同步 |

## 安全與限制

- **API Key 不進程式碼、不進 Git**：僅透過環境變數或儀表板側欄輸入；`.gitignore` 已排除 `.env` 與 Streamlit secrets。
- HiveMQ 公開 Broker 無身分驗證與 TLS，僅適合教學展示；正式部署應改用私有 Broker 並啟用帳密與 TLS。Topic 後綴只是降低干擾，不是安全防護。
- `query_sop_manual` 目前讀取 Skill 文件全文，尚非向量資料庫 RAG；規模擴大後可升級。
- 單一感測器有單點故障風險，實務上應多點佈署並做一致性檢查。

## 授權

本專案為課程專題作品，僅供學習與展示使用。
