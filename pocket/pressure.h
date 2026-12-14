#pragma once
#include <stdint.h>

// Fixed 10 ms sample period. No scale or force is inferred from ADC counts.
struct Pressure {
  uint16_t raw=0, base=0;
  bool ready=false, held=false, contact=false;
  // A median sample can veto starting a recording during release debounce.
  // Only the fully filtered held signal can initiate a recording.
  bool firm() const {return ready && raw>=base+(4095-base)*15/100;}
  void sample(uint16_t value) {
    readings[index] = value;
    index = (index+1)%5;
    if (count<5 && ++count<5) return;
    uint16_t v[5];
    for(int i=0;i<5;i++){
      int j=i;
      for (;j>0 && v[j-1]>readings[i];j--) v[j]=v[j-1];
      v[j]=readings[i];
    }
    raw = v[2];
    if (!ready) {
      if(raw>1200 || (n && (raw>low+240 || raw+240<high))){
        n=0; sum=0; low=4095; high=0;
        return;
      }
      if(raw<low)low=raw;
      if(raw>high)high=raw;
      sum+=raw;
      if(++n==200){
        base=sum/200;
        ready=true;
        smooth=base;
      }
      return;
    }
    // A light tap only needs 10% of the calibrated span, a distinct release
    // below 5%, and three consecutive filtered readings. No smoothing tail.
    // Keep the slower held signal for recording, release and legacy gestures.
    const uint16_t edge=base+(4095-base)*(contact?5:10)/100;
    if((raw>=edge)==contact) edgeCount=0;
    else if(++edgeCount>=3){contact=!contact;edgeCount=0;}
    smooth=(smooth*2+raw+1)/3;
    uint16_t threshold=base+(4095-base)*(held?15:30)/100;
    if((smooth>=threshold)==held) consecutive=0;
    else if(++consecutive>=7){held=!held;consecutive=0;}
  }
 private:
  uint16_t readings[5]={},low=4095,high=0,smooth=0;
  uint8_t index=0, count=0, n=0, consecutive=0, edgeCount=0;
  uint32_t sum=0;
};

