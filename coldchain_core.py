"""Smart Cold-Chain Guardian — 決策核心（與 Streamlit / MQTT 解耦，可獨立測試）。

設計原則：
1. 溫度分級與 SOP 處置是「確定性規則」，不交給 LLM 猜。
2. Skilled AI（Gemini）負責檢索 SOP、推理並呼叫工具；
   但系統在 AI 執行後會用規則驗證結果，AI 漏呼叫或呼叫錯誤時，
   由安全護欄（guardrail）補上正確指令，確保冷鏈安全不依賴模型自律。
3. 沒有 API Key 或 API 失敗時，自動退回規則模式，Demo 不會中斷。
"""

from __future__ import annotations

import os

# ---------------------------------------------------------------- AI Skill 知識庫
# SOP 以 Agent Skill 格式封裝於 skills/cold-chain-guardian/SKILL.md，
# 啟動時載入供 query_sop_manual 檢索；檔案缺失時退回下方內嵌備援文字。
SKILL_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "skills", "cold-chain-guardian", "SKILL.md",
)

_FALLBACK_SOP = """
【冷鏈倉儲標準作業程序 SOP v2.4】
1. 生鮮水產與海膽標準保存溫度：0°C ~ 4°C，濕度 60% ~ 80%。
2. 輕度異常 (4.1°C ~ 8.0°C)：
   - 處置：立即啟動「強力製冷模式 (BOOST_COOLING)」，無需人工介入，持續觀察。
3. 嚴重異常 (> 8.0°C)：
   - 處置：立即啟動「強力製冷模式 (BOOST_COOLING)」，並同步發送
     「緊急維運工單 (DISPATCH_ALERT)」給值班工程師，評估轉移貨櫃。
4. 溫度恢復正常 (<= 4.0°C)：
   - 處置：切換回「標準節能模式 (NORMAL)」，解除警報。
""".strip()


def _load_skill() -> str:
    try:
        with open(SKILL_PATH, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return _FALLBACK_SOP


COLD_CHAIN_SOP = _load_skill()
SKILL_LOADED = os.path.exists(SKILL_PATH)

NORMAL_MAX = 4.0    # <= 4.0°C 正常
WARNING_MAX = 8.0   # 4.0 < T <= 8.0 輕度異常；> 8.0 嚴重異常


def classify(temperature: float) -> str:
    """依 SOP 將溫度分級：NORMAL / WARNING / CRITICAL。"""
    t = float(temperature)
    if t > WARNING_MAX:
        return "CRITICAL"
    if t > NORMAL_MAX:
        return "WARNING"
    return "NORMAL"


def expected_action(state: str) -> str:
    """該狀態下 SOP 規定的邊緣端控制指令。"""
    return "NORMAL" if state == "NORMAL" else "BOOST_COOLING"


def expected_note(state: str, temperature: float) -> str:
    """OLED 顯示文字（SSD1306 每行 16 字元，取 15 字元內）。"""
    if state == "CRITICAL":
        return f"CRIT {temperature:.1f}C!"[:15]
    if state == "WARNING":
        return f"WARN {temperature:.1f}C"[:15]
    return f"OK {temperature:.1f}C"[:15]


def run_rule_agent(telemetry: dict, tools: dict) -> str:
    """規則模式：依序呼叫與 AI 相同的三個工具（離線備援 / 對照組）。

    tools 需提供 query_sop_manual / control_edge_device / send_emergency_ticket。
    回傳繁體中文診斷摘要。
    """
    temp = float(telemetry["temperature"])
    state = classify(temp)

    tools["query_sop_manual"](symptom=f"貨櫃溫度 {temp}°C，查詢處置標準")
    action = expected_action(state)
    tools["control_edge_device"](action=action, oled_note=expected_note(state, temp))

    if state == "CRITICAL":
        tools["send_emergency_ticket"](
            device_id=str(telemetry.get("device_id", "Container-A01")),
            current_temp=temp,
            reason="溫度超過 SOP 嚴重異常門檻 8.0°C",
        )
        return (f"嚴重異常：{temp}°C 已超過 8.0°C 門檻，已啟動強力製冷"
                f"並開立緊急維運工單，建議評估轉移貨櫃。")
    if state == "WARNING":
        return (f"輕度異常：{temp}°C 超出 0~4°C 保存範圍，"
                f"已啟動強力製冷並持續觀察，無需人工介入。")
    return f"溫度正常：{temp}°C 位於保存範圍內，維持標準節能模式。"


def verify_and_guard(telemetry: dict, executed: list[dict], tools: dict) -> list[str]:
    """安全護欄：檢查 AI 實際呼叫的工具是否符合 SOP，不符則補正。

    executed: 本次 AI 執行期間工具呼叫紀錄，元素如
              {"tool": "control_edge_device", "action": "BOOST_COOLING"}
    回傳護欄介入說明（空 list 代表 AI 完全合規）。
    """
    temp = float(telemetry["temperature"])
    state = classify(temp)
    notes: list[str] = []

    control_calls = [e for e in executed if e.get("tool") == "control_edge_device"]
    if not control_calls or control_calls[-1].get("action") != expected_action(state):
        tools["control_edge_device"](
            action=expected_action(state),
            oled_note=expected_note(state, temp),
        )
        notes.append(
            f"護欄介入：AI 未下達正確控制指令，已依 SOP 補送 "
            f"{expected_action(state)}。"
        )

    if state == "CRITICAL" and not any(
        e.get("tool") == "send_emergency_ticket" for e in executed
    ):
        tools["send_emergency_ticket"](
            device_id=str(telemetry.get("device_id", "Container-A01")),
            current_temp=temp,
            reason="溫度超過 SOP 嚴重異常門檻 8.0°C（護欄補發）",
        )
        notes.append("護欄介入：AI 未開立緊急工單，已依 SOP 補發。")

    return notes
