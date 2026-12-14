# SSD1306 OLED I2C 驅動（MicroPython framebuf 版）
# Wokwi 的 ESP32 MicroPython 範本未內建 ssd1306 模組，
# 需在 Wokwi 專案新增一個名為 ssd1306.py 的檔案並貼上本內容，
# 否則 main.py 會出現 ImportError: no module named 'ssd1306'。
import framebuf


class SSD1306(framebuf.FrameBuffer):
    def __init__(self, width, height, external_vcc):
        self.width = width
        self.height = height
        self.external_vcc = external_vcc
        self.pages = self.height // 8
        self.buffer = bytearray(self.pages * self.width)
        super().__init__(self.buffer, self.width, self.height, framebuf.MONO_VLSB)
        self.init_display()

    def init_display(self):
        for cmd in (
            0xAE,                    # display off
            0xD5, 0x80,              # clock divide ratio
            0xA8, self.height - 1,   # multiplex ratio
            0xD3, 0x00,              # display offset
            0x40,                    # start line 0
            0x8D, 0x10 if self.external_vcc else 0x14,  # charge pump
            0x20, 0x00,              # horizontal addressing mode
            0xA1,                    # segment remap
            0xC8,                    # COM scan direction reversed
            0xDA, 0x02 if self.width > 2 * self.height else 0x12,  # COM pins
            0x81, 0xFF if self.external_vcc else 0xCF,  # contrast
            0xD9, 0x22 if self.external_vcc else 0xF1,  # pre-charge period
            0xDB, 0x30,              # VCOMH deselect level
            0xA4,                    # resume to RAM content
            0xA6,                    # normal (non-inverted) display
            0xAF,                    # display on
        ):
            self.write_cmd(cmd)
        self.fill(0)
        self.show()

    def poweroff(self):
        self.write_cmd(0xAE)

    def poweron(self):
        self.write_cmd(0xAF)

    def contrast(self, contrast):
        self.write_cmd(0x81)
        self.write_cmd(contrast)

    def invert(self, invert):
        self.write_cmd(0xA7 if invert else 0xA6)

    def show(self):
        self.write_cmd(0x21)  # column address
        self.write_cmd(0)
        self.write_cmd(self.width - 1)
        self.write_cmd(0x22)  # page address
        self.write_cmd(0)
        self.write_cmd(self.pages - 1)
        self.write_data(self.buffer)


class SSD1306_I2C(SSD1306):
    def __init__(self, width, height, i2c, addr=0x3C, external_vcc=False):
        self.i2c = i2c
        self.addr = addr
        self.temp = bytearray(2)
        super().__init__(width, height, external_vcc)

    def write_cmd(self, cmd):
        self.temp[0] = 0x80  # Co=1, D/C#=0
        self.temp[1] = cmd
        self.i2c.writeto(self.addr, self.temp)

    def write_data(self, buf):
        self.i2c.writeto(self.addr, b"\x40" + buf)  # Co=0, D/C#=1
