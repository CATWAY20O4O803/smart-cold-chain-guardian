"""Smart Cold-Chain Guardian — 雲端監控與 Skilled AI 決策中心。

執行： streamlit run app.py
Gemini API Key 設定（二選一，勿把 Key 寫進程式碼或上傳 GitHub）：
  1. 環境變數 GEMINI_API_KEY
  2. 啟動後在左側欄位貼上（僅存在本次瀏覽器工作階段）
未設定 Key 時自動使用規則模式，Demo 仍可完整跑完閉環。

架構重點（修正常見錯誤）：
- MQTT callback 在背景執行緒執行，不能直接碰 st.session_state；
  callback 只把訊息丟進 thread-safe queue，由主執行緒在每次 rerun 時取出處理。
- 共用狀態（MQTT 連線、佇列、歷史、log）放在 st.cache_resource，
  整個 server process 只建立一份，不會因 rerun 重複連線。
- AI 呼叫工具後由 coldchain_core.verify_and_guard 依 SOP 驗證，
  AI 漏呼叫時護欄自動補正。
"""

from __future__ import annotations

import json
import os
import queue
import threading
import uuid
import time
from collections import deque
from datetime import datetime

import pandas as pd
import paho.mqtt.client as mqtt
import streamlit as st

from coldchain_core import (
    COLD_CHAIN_SOP,
    SKILL_LOADED,
    classify,
    run_rule_agent,
    verify_and_guard,
)

# ------------------------------------------------------------------ 基本設定
MQTT_BROKER = os.getenv("MQTT_BROKER", "broker.hivemq.com")
# Topic 加上個人後綴，避免與其他同學/公開範例在公開 Broker 上互相干擾。
# 若要改名，Wokwi main.py 的 TOPIC_PUB / TOPIC_SUB 必須同步修改。
TOPIC_PREFIX = os.getenv("MQTT_TOPIC_PREFIX", "yunlin_iot/coldchain_catway54")
TOPIC_TELEMETRY = f"{TOPIC_PREFIX}/telemetry"   # 邊緣端 -> 雲端
TOPIC_COMMAND = f"{TOPIC_PREFIX}/command"       # 雲端 -> 邊緣端
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


# ------------------------------------------------------------------ 共用狀態
class Hub:
    """整個 process 共用一份的狀態（MQTT 連線 + 佇列 + 歷史 + log）。"""

    def __init__(self) -> None:
        self.inbox: queue.Queue[dict] = queue.Queue()
        self.history: deque[dict] = deque(maxlen=60)
        self.logs: deque[str] = deque(maxlen=200)
        self.last_state = "UNKNOWN"
        self.connected = False
        self.lock = threading.Lock()
        self.client = self._connect_mqtt()
        self.log("系統初始化完成，等待 Wokwi 邊緣節點連線…")

    def log(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        with self.lock:
            self.logs.append(f"[{stamp}] {message}")

    # ---- MQTT（callback 在背景執行緒，只做 queue.put，不碰 Streamlit）----
    def _connect_mqtt(self) -> mqtt.Client:
        # client_id 必須唯一：兩個相同 ID 連同一 Broker 會互相踢下線、無限重連
        client_id = f"coldchain_cloud_{uuid.uuid4().hex[:8]}"
        try:  # paho-mqtt >= 2.0
            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
            )
        except (AttributeError, TypeError):  # paho-mqtt 1.x
            client = mqtt.Client(client_id=client_id)

        def on_connect(c, userdata, flags, reason_code=None, properties=None):
            self.connected = True
            c.subscribe(TOPIC_TELEMETRY)
            self.log(f"MQTT 已連線 {MQTT_BROKER}，訂閱 {TOPIC_TELEMETRY}")

        def on_disconnect(c, userdata, *args):
            self.connected = False
            self.log("MQTT 連線中斷，背景自動重連中…")

        def on_message(c, userdata, msg):
            try:
                data = json.loads(msg.payload.decode("utf-8"))
                data["time"] = datetime.now().strftime("%H:%M:%S")
                self.inbox.put(data)
            except Exception as exc:  # 壞封包直接丟棄，不讓背景執行緒崩潰
                self.log(f"收到無法解析的封包，已丟棄：{exc}")

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.connect_async(MQTT_BROKER, 1883, keepalive=60)
        client.loop_start()
        return client

    def publish_command(self, action: str, note: str) -> str:
        payload = json.dumps({"action": action, "note": note[:15]})
        try:
            info = self.client.publish(TOPIC_COMMAND, payload)
            info.wait_for_publish(timeout=5)
        except Exception as exc:
            # MQTT 尚未連上時不讓決策流程崩潰；指令內容仍記錄在 log 供 Demo 說明
            self.log(f"⚠️ MQTT 指令暫未送出（{exc}），連線恢復後請重新觸發狀態變化")
        return payload


@st.cache_resource
def get_hub() -> Hub:
    return Hub()


# ------------------------------------------------------------------ AI 工具
def build_tools(hub: Hub, executed: list[dict]) -> dict:
    """建立 Skilled AI 的三個工具；每次呼叫都記錄到 executed 供護欄驗證。"""

    def query_sop_manual(symptom: str) -> str:
        """查詢冷鏈異常處理標準作業程序 (SOP) 知識庫，取得規範與處置標準。

        Args:
            symptom: 目前症狀描述，例如「貨櫃溫度 12.5°C」。
        """
        executed.append({"tool": "query_sop_manual"})
        hub.log(f"🔍 [Tool] query_sop_manual(symptom='{symptom}')")
        return COLD_CHAIN_SOP

    def control_edge_device(action: str, oled_note: str) -> str:
        """發送 MQTT 控制指令給邊緣端 ESP32 設備。

        Args:
            action: 僅能為 'BOOST_COOLING'（強力製冷）或 'NORMAL'（節能模式）。
            oled_note: 顯示在設備 OLED 上的英文簡短狀態（15 字元內）。
        """
        if action not in ("BOOST_COOLING", "NORMAL"):
            hub.log(f"⚠️ [Tool] control_edge_device 收到非法 action='{action}'，已拒絕")
            return f"錯誤：action 僅能為 BOOST_COOLING 或 NORMAL，收到 '{action}'"
        executed.append({"tool": "control_edge_device", "action": action})
        payload = hub.publish_command(action, oled_note)
        hub.log(f"⚡ [Tool] control_edge_device(action='{action}', note='{oled_note}') → {payload}")
        return f"已成功發送指令至 ESP32: {payload}"

    def send_emergency_ticket(device_id: str, current_temp: float, reason: str) -> str:
        """當發生嚴重超溫 (>8°C) 時，自動開立緊急維運工單並通知管理員。

        Args:
            device_id: 貨櫃編號。
            current_temp: 目前溫度（°C）。
            reason: 開單原因。
        """
        executed.append({"tool": "send_emergency_ticket"})
        msg = f"🚨 緊急工單已建立｜貨櫃 {device_id}｜{current_temp}°C｜{reason}"
        hub.log(f"📩 [Tool] send_emergency_ticket → {msg}")
        return msg

    return {
        "query_sop_manual": query_sop_manual,
        "control_edge_device": control_edge_device,
        "send_emergency_ticket": send_emergency_ticket,
    }


def run_ai_agent(hub: Hub, telemetry: dict, api_key: str, model: str) -> None:
    """狀態變化時觸發一次 Skilled AI 推論（在 Streamlit 主執行緒執行）。"""
    temp = float(telemetry["temperature"])
    state = classify(temp)
    hub.log(f"🧠 [AI 啟動] 載入 Skill: cold-chain-guardian，溫度 {temp}°C（{state}），開始自主分析…")

    executed: list[dict] = []
    tools = build_tools(hub, executed)

    if not api_key:
        hub.log("ℹ️ 未設定 GEMINI_API_KEY，使用規則模式（工具與流程相同）")
        summary = run_rule_agent(telemetry, tools)
        hub.log(f"✅ [規則模式結論] {summary}")
        return

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        prompt = f"""
你是一位具備專業冷鏈管理技能的雲端 AI Agent。
目前收到 IoT 感測器回傳數據：{json.dumps(telemetry, ensure_ascii=False)}

請嚴格執行以下步驟：
1. 先呼叫 query_sop_manual 查詢該貨物的溫度規範。
2. 根據 SOP 與當前溫度，呼叫 control_edge_device 調整邊緣端製冷狀態。
3. 若達到嚴重異常標準（>8°C），務必呼叫 send_emergency_ticket。
4. 最後用繁體中文簡短總結診斷結果與已執行的動作。
"""
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                # Agent Skill：將 SKILL.md 內容作為系統指令載入，
                # 使 Gemini 依技能定義的 SOP、工具與流程執行。
                system_instruction=COLD_CHAIN_SOP,
                tools=list(tools.values()),
                temperature=0.1,
            ),
        )
        hub.log(f"✅ [AI 結論] {response.text}")
    except Exception as exc:
        hub.log(f"⚠️ Gemini API 呼叫失敗（{exc}），退回規則模式確保處置不中斷")
        summary = run_rule_agent(telemetry, tools)
        hub.log(f"✅ [規則模式結論] {summary}")
        return

    # 安全護欄：驗證 AI 的工具呼叫是否符合 SOP，不符自動補正
    for note in verify_and_guard(telemetry, executed, tools):
        hub.log(f"🛡️ {note}")


def drain_inbox(hub: Hub, api_key: str, model: str) -> None:
    """主執行緒取出佇列中的遙測資料；僅在狀態變化時觸發 AI，避免浪費額度。"""
    latest_transition: dict | None = None
    while True:
        try:
            data = hub.inbox.get_nowait()
        except queue.Empty:
            break
        hub.history.append(data)
        state = classify(float(data["temperature"]))
        if state != hub.last_state:
            hub.last_state = state
            latest_transition = data  # 同一批只處理最後一次狀態變化
    if latest_transition is not None:
        with st.spinner("Skilled AI 分析中…"):
            run_ai_agent(hub, latest_transition, api_key, model)


# ------------------------------------------------------------------ 介面
st.set_page_config(page_title="Smart Cold-Chain Guardian", layout="wide")
st.title("❄️ 雲端運算與物聯網：Skilled AI 冷鏈自治系統")
hub = get_hub()

with st.sidebar:
    st.subheader("設定")
    api_key = st.text_input(
        "Gemini API Key（留空 = 規則模式）",
        type="password",
        value=os.getenv("GEMINI_API_KEY", ""),
        help="僅存在本次工作階段，不會寫入檔案。免費申請：aistudio.google.com",
    )
    model = st.text_input("模型", value=DEFAULT_MODEL)
    auto_refresh = st.toggle("自動刷新（每 2 秒）", value=True)
    st.caption(f"Broker：{MQTT_BROKER}")
    st.caption(f"Telemetry：{TOPIC_TELEMETRY}")
    st.caption(f"Command：{TOPIC_COMMAND}")
    st.caption("AI Skill：cold-chain-guardian "
               + ("🟢 已載入" if SKILL_LOADED else "🟡 使用內嵌 SOP"))
    st.caption("MQTT 狀態：" + ("🟢 已連線" if hub.connected else "🟡 連線中/重連中"))

    st.divider()
    st.subheader("模擬遙測（無 Wokwi 時備用）")
    st.caption("直接注入一筆感測資料，驗證 AI 決策與控制閉環。")
    for label, temp in [("正常 3.5°C", 3.5), ("輕度異常 6.0°C", 6.0),
                        ("嚴重異常 12.5°C", 12.5)]:
        if st.button(label, use_container_width=True):
            hub.inbox.put({
                "device_id": "Container-A01",
                "cargo_type": "新鮮海膽與生鮮水產",
                "temperature": temp,
                "humidity": 65.0,
                "time": datetime.now().strftime("%H:%M:%S"),
            })

drain_inbox(hub, api_key.strip(), model.strip() or DEFAULT_MODEL)

col1, col2 = st.columns([1.2, 1])
with col1:
    st.subheader("📈 雲端即時感測數據流 (Telemetry)")
    if hub.history:
        df = pd.DataFrame(list(hub.history))
        latest = df.iloc[-1]
        state = classify(float(latest["temperature"]))
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("貨櫃編號", latest.get("device_id", "-"))
        m2.metric("即時溫度", f"{latest['temperature']} °C")
        m3.metric("相對濕度", f"{latest['humidity']} %")
        m4.metric("SOP 狀態", state)
        st.line_chart(df.set_index("time")[["temperature", "humidity"]])
    else:
        st.info("尚未收到數據：請確認 Wokwi 模擬器已按下綠色啟動鍵，"
                "或用左側「模擬遙測」先驗證決策流程。")

with col2:
    st.subheader("🤖 Skilled AI 決策與工具調用軌跡 (Trace Log)")
    with st.container(height=460):
        for entry in reversed(list(hub.logs)):
            st.markdown(f"- {entry}")

if auto_refresh:
    time.sleep(2)
    st.rerun()
