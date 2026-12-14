#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "face.h"

namespace pwroom {
// Read-only counters. No names, task content or executable commands cross this link.
struct Counts {
  unsigned online, total, running, queued, review, blocked, accepted;
};

enum PadAction { NONE, HISTORY, REPORT };

class Room {
  Counts counts={};
  uint32_t last=0, opened=0, pressed=0, released=0, reported=0;
  bool live=false, down=false, waitRelease=true, first=false, cooldown=false;
  void disconnect() {
    live=false;
    counts={};
    first=down=false;
    waitRelease=true;
  }
  static bool number(const char *&p,unsigned &value,char end) {
    value=0;
    unsigned digits=0;
    while(*p>='0' && *p<='9'){
      if(++digits>3)return false;
      value=value*10+unsigned(*p++-'0');
    }
    if(!digits || *p!=end)return false;
    if(end)++p;
    return true;
  }
public:
  const Counts &totals() const { return counts; }
  bool online(uint32_t now) {
    if(live && now-last>=7000)disconnect();
    return live;
  }
  bool visible(uint32_t now) {
    return online(now) && ((now-opened)/5000)%2==0;
  }
  // Caller strips the exact "PW ROOM " prefix and terminator. Malformed
  // packets cannot change the display, restart its cycle or renew the lease.
  bool control(const char *p,uint32_t now) {
    if(!strcmp(p,"OFF")){disconnect();return true;}
    Counts c;
    if(!number(p,c.online,' ') || !number(p,c.total,' ') || c.online>c.total ||
       !number(p,c.running,' ') || !number(p,c.queued,' ') ||
       !number(p,c.review,' ') || !number(p,c.blocked,' ') ||
       !number(p,c.accepted,0))return false;
    if(!online(now))opened=now;
    counts=c;
    live=true;
    last=now;
    return true;
  }
  // Input is Pressure::held, already median filtered, debounced and hysteretic.
  // Require two whole press/release cycles while connected and unoccupied.
  // Any key press, voice activity or reconnect cancels a half-complete gesture.
  PadAction sample(uint32_t now,bool held,bool available) {
    if(!online(now) || !available){
      first=down=false;
      waitRelease=held;
      return held?HISTORY:NONE;
    }
    if(waitRelease){
      waitRelease=held;
      return held?HISTORY:NONE;
    }
    if(cooldown && now-reported>=3000)cooldown=false;
    if(held){
      if(!down){
        down=true;
        pressed=now;
        if(first && (now-released<80 || now-released>650))first=false;
      }
      if(now-pressed<420)return NONE;
      first=false;
      return HISTORY;
    }
    if(!down){
      if(first && now-released>650)first=false;
      return NONE;
    }
    down=false;
    const uint32_t length=now-pressed;
    if(length<70 || length>=420 || cooldown){
      first=false;
      return NONE;
    }
    if(!first){first=true;released=now;return NONE;}
    first=false;
    cooldown=true;
    reported=now;
    return REPORT;
  }
  void draw(uint8_t *frame,uint32_t now,bool talk,bool pad) const {
    const Counts &c=counts;
    char line[24];
    memset(frame,0,1024);
    pocket_face::Screen s={frame};
    s.box(0,0,128,11);
    snprintf(line,sizeof line,"POCKET / AI %u/%u",c.online,c.total);
    s.text(1,2,line,false);
    // The terminal types while running, sleeps when idle and holds up a
    // placard for blockers (!) or work awaiting human review (R).
    s.cat(now,c.blocked?3:c.review?2:c.running?1:4);
    if(c.blocked || c.review){
      int y=14+int((now/500)%2);
      s.box(33,13,13,16,false);
      s.box(33,y,13,11);
      s.text(37,y+2,c.blocked?"!":"R",false);
      s.box(39,y+11,1,7);
      s.box(37,y+15,5,2);
    }
    snprintf(line,sizeof line,"RUN %u Q %u",c.running,c.queued);
    s.text(49,13,line);
    snprintf(line,sizeof line,"REVIEW %u",c.review);
    s.text(49,23,line);
    snprintf(line,sizeof line,"BLOCKED %u",c.blocked);
    s.text(49,33,line);
    snprintf(line,sizeof line,"ACCEPTED %u",c.accepted);
    s.text(49,43,line);
    s.box(0,54,128,1);
    s.text(1,57,talk?(pad?"HOLD B1 TALK / PAD x2":"HOLD B1 TO TALK"):
                     (pad?"PAD x2 FOR REPORT":"B1 CHECK / HOLD PAGE"));
  }
};
} // namespace pwroom
