# Smart Cold-Chain Guardian — Wokwi 邊緣端韌體 (ESP32 + MicroPython)
# 貼到 Wokwi 專案的 main.py；diagram.json 貼到同名分頁後按綠色播放鍵。
# 啟動後點 DHT22 感測器，用滑桿調整溫度即可觸發雲端 AI 決策。
import network
import machine
import ubinascii
import time
import ujson
from machine import Pin, I2C
import dht
from umqtt.simple import MQTTClient
import ssd1306

# === 1. 參數設定（TOPIC 必須與雲端 app.py 一致）===
WIFI_SSID = "Wokwi-GUEST"
WIFI_PASS = ""
MQTT_BROKER = "broker.hivemq.com"
# client_id 加上晶片唯一碼後綴，避免兩個模擬/設備同 ID 互相踢下線
CLIENT_ID = "esp32_coldchain_" + ubinascii.hexlify(machine.unique_id()).decode()
TOPIC_PUB = b"yunlin_iot/coldchain_catway54/telemetry"
TOPIC_SUB = b"yunlin_iot/coldchain_catway54/command"

# === 2. 初始化硬體元件 ===
sensor = dht.DHT22(Pin(15))
cooler_led = Pin(2, Pin.OUT)
i2c = I2C(0, scl=Pin(22), sda=Pin(21))
oled = ssd1306.SSD1306_I2C(128, 64, i2c)


def update_oled(line1, line2="", line3=""):
    oled.fill(0)
    oled.text("Smart ColdChain", 0, 0)
    oled.text("-" * 16, 0, 10)
    oled.text(line1[:16], 0, 24)
    oled.text(line2[:16], 0, 38)
    oled.text(line3[:16], 0, 52)
    oled.show()


# === 3. 接收雲端 Skilled AI 指令 ===
def on_message(topic, msg):
    print("收到雲端指令:", msg)
    try:
        data = ujson.loads(msg)
        action = data.get("action", "NORMAL")
        note = data.get("note", "OK")
        if action == "BOOST_COOLING":
            cooler_led.value(1)
            update_oled("ALERT: BOOST ON", note, "Fan: 100%")
        elif action == "NORMAL":
            cooler_led.value(0)
            update_oled("STATUS: NORMAL", note, "Fan: Auto")
        else:
            print("未知指令，忽略:", action)
    except Exception as e:
        print("解析指令錯誤:", e)


# === 4. 連線 WiFi 與 MQTT（斷線自動重連，Demo 不中斷）===
def connect_wifi():
    update_oled("Connecting WiFi")
    wifi = network.WLAN(network.STA_IF)
    wifi.active(True)
    if not wifi.isconnected():
        wifi.connect(WIFI_SSID, WIFI_PASS)
        while not wifi.isconnected():
            time.sleep(0.5)
    print("WiFi 已連線:", wifi.ifconfig())


def connect_mqtt():
    client = MQTTClient(CLIENT_ID, MQTT_BROKER, keepalive=60)
    client.set_callback(on_message)
    client.connect()
    client.subscribe(TOPIC_SUB)
    update_oled("Cloud Connected", "Monitoring...")
    print("系統已連線至雲端 MQTT Broker！")
    return client


connect_wifi()
client = connect_mqtt()

# === 5. 主迴圈：每 3 秒上傳一次感測數據，持續監聽控制指令 ===
last_pub = 0
while True:
    try:
        client.check_msg()
        if time.time() - last_pub >= 3:
            sensor.measure()
            payload = ujson.dumps({
                "device_id": "Container-A01",
                "cargo_type": "seafood",
                "temperature": sensor.temperature(),
                "humidity": sensor.humidity(),
            })
            client.publish(TOPIC_PUB, payload)
            print("已上傳數據:", payload)
            last_pub = time.time()
    except Exception as e:
        # 感測器讀取失敗或 MQTT 斷線：重連後繼續，不讓韌體停擺
        print("主迴圈異常，嘗試重連:", e)
        update_oled("Reconnecting...")
        time.sleep(2)
        try:
            connect_wifi()
            client = connect_mqtt()
        except Exception as e2:
            print("重連失敗，稍後再試:", e2)
            time.sleep(3)
    time.sleep(0.2)
