#pragma once
#include <Arduino.h>
#include <stdio.h>
#include <string.h>

// NUCLEO-F413ZH: D15/PB8=SCL, D14/PB9=SDA. Only probe OLED addresses.
// Address means that the display acknowledged writes, not a controller ID.
class PagerPanel {
 public:
  void begin() {
    __HAL_RCC_GPIOB_CLK_ENABLE();
    GPIOB->BSRR = GPIO_PIN_8 | GPIO_PIN_9;
    GPIO_InitTypeDef pins = {};
    pins.Pin = GPIO_PIN_8 | GPIO_PIN_9;
    pins.Mode = GPIO_MODE_OUTPUT_OD;
    pins.Pull = GPIO_PULLUP;
    pins.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOB, &pins);
  }
  // Share the proven on-wire timings with guardian/oled.h. Keep the old
  // recovery sketch independent of this demo. Only probe the known panel.
  bool connect() {
    if (highClock() && !(GPIOB->IDR & GPIO_PIN_9)) clearBus();
      static const uint8_t init[] = {
        0xae,0xd5,0x80,0xa8,0x3f,0xd3,0,0x40,0x8d,0x14,0x20,2,
        0xa1,0xc8,0xda,0x12,0x81,0x78,0xd9,0xf1,0xdb,0x40,0xa4,0xa6,0xaf
      };
    full = true;
    return send(0x3c, 0, init, sizeof(init));
  }
  // Changed spans only. A periodic full frame also recovers display RAM
  // and acknowledges the static page. Never acknowledge a failed page.
  bool write(const uint8_t *frame, bool refresh, void (*service)()) {
    for (int page=0;page<8;++page) {
      int base=page*128, x=0, end=128;
      if (!(full || refresh)) {
        while (x<end && frame[base+x]==last[base+x]) ++x;
        while (end>x && frame[base+end-1]==last[base+end-1]) --end;
      }
      if (x>=end) continue;
      const uint8_t pos[]={uint8_t(0xb0+page),uint8_t(x&15),uint8_t(0x10+(x>>4))};
      if (!send(0x3c,0,pos,3)) return false;
      while (x<end) {
        int count=end-x>32?32:end-x;
        if (!send(0x3c,0x40,frame+base+x,count)) return false;
        x+=count;
        service();
      }
    }
    memcpy(last,frame,sizeof last);
    full=false;
    return true;
  }
 private:
  uint8_t last[1024];
  bool full=true;
  static void sda(bool high) { GPIOB->BSRR = high ? GPIO_PIN_9 : (1UL << 25); }
  static void low() { GPIOB->BSRR = 1UL << 24; }
  static bool highClock() {
    GPIOB->BSRR = GPIO_PIN_8;
    const uint32_t start = micros();
    while (!(GPIOB->IDR & GPIO_PIN_8)) {
      if (micros() - start > 100) return false;
    }
    delayMicroseconds(3);
    return true;
  }
  static void clearBus() {
    sda(true);
    for (unsigned i=0; i<9; ++i) {
      low();
      delayMicroseconds(6);
      if (!highClock()) return;
      delayMicroseconds(4);
      if (GPIOB->IDR & GPIO_PIN_9) break;
    }
    if (!(GPIOB->IDR & GPIO_PIN_9)) return;
    low();
    sda(false);
    delayMicroseconds(6);
    highClock();
    sda(true);
    delayMicroseconds(6);
  }
  static bool put(uint8_t byte) {
    for (uint8_t mask = 0x80; mask; mask >>= 1) {
      sda((byte & mask) != 0);
      delayMicroseconds(3);
      if (!highClock()) return false;
      low();
    }
    sda(true);
    delayMicroseconds(3);
    if (!highClock()) return false;
    bool ack = !(GPIOB->IDR & GPIO_PIN_9);
    low();
    return ack;
  }
  static bool send(uint8_t addr, uint8_t control, const uint8_t *data, unsigned len) {
    sda(true);
    if (!highClock() || !(GPIOB->IDR & GPIO_PIN_9)) return false;
    sda(false);
    delayMicroseconds(3);
    low();
    bool ok = put(addr << 1) && put(control);
    for (unsigned i = 0; i < len && ok; i++) ok = put(data[i]);
    low();
    sda(false);
    delayMicroseconds(3);
    bool stop = highClock();
    sda(true);
    delayMicroseconds(3);
    return ok && stop && (GPIOB->IDR & GPIO_PIN_9);
  }

};
