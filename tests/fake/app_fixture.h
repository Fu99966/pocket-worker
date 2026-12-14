#pragma once
// Strict USB, GPIO and modem stand-ins for complete app.h tests.
#define Serial unusedConsole
#define cell unusedCell
#define uiTick unusedTick
#include <Arduino.h>
#undef uiTick
#undef Serial
#undef cell

using std::string;
struct Usb : Console {
  std::deque<unsigned char> input;
  int read(){int c=input.front();input.pop_front();return c;}
  bool available() const {return !input.empty();}
  void begin(int){}
} Serial;
struct HardwareSerial : Modem {
  HardwareSerial(int,int){}
  void begin(int){}
};
#define STM32F413xx 1
enum {PC0=1, A1=PC0, PC13, USER_BTN=PC13, PG9, D0=PG9, PG14, D1=PG14,
      LED_BUILTIN, LED_BLUE, LED_RED, INPUT_PULLDOWN, INPUT_ANALOG, OUTPUT,
      GPIO_MODE_OUTPUT_OD, GPIO_PULLUP, GPIO_SPEED_FREQ_LOW, FLASH_TYPEPROGRAM_WORD,
      FLASH_ACR_DCEN, HAL_OK, GPIO_PIN_8=256, GPIO_PIN_9=512};
struct GPIO_InitTypeDef {int Pin,Mode,Pull,Speed;};
struct Registers {unsigned BSRR,IDR,ACR;} regs={}, *GPIOB=&regs, *FLASH=&regs;
void HAL_GPIO_Init(Registers*,GPIO_InitTypeDef*){assert(false);}
void __HAL_RCC_GPIOB_CLK_ENABLE(){assert(false);}
void __HAL_FLASH_DATA_CACHE_DISABLE(){assert(false);}
void __HAL_FLASH_DATA_CACHE_RESET(){assert(false);}
void __HAL_FLASH_DATA_CACHE_ENABLE(){assert(false);}
int HAL_FLASH_Unlock(){abort();}
int HAL_FLASH_Program(int,uint32_t,uint32_t){abort();}
int HAL_FLASH_Lock(){abort();}
unsigned micros(){abort();}
void delayMicroseconds(int){abort();}
void analogReadResolution(int){abort();}
void pinMode(int,int){abort();}
static int level=0, key=0;
static bool led[32]={};
int analogRead(int pin){assert(pin==PC0);return level;}
int digitalRead(int pin){assert(pin==USER_BTN);return key;}
void digitalWrite(int pin,bool v){led[pin]=v;}
int constrain(int x,int lo,int hi){return x<lo?lo:x>hi?hi:x;}
#ifdef __APPLE__
#define section(name) section("__DATA,__pw_test")
#endif
#include "../../pocket/app.h"
#ifdef __APPLE__
#undef section
#endif

static void feed(const string &s) {
  Serial.input.insert(Serial.input.end(),s.begin(),s.end());
  while(Serial.available())worker::usb();
}
static void pressure(int raw,int ms) {
  level=raw;
  for(int i=0;i<ms;i+=10){nowMs+=10;worker::sample();}
}
static void tap() {pressure(3400,170);pressure(80,260);}
