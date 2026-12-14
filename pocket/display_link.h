#pragma once
#include <stdint.h>
#include <string.h>

namespace pwoled {
enum Model : uint8_t { CODEX, OLLAMA, CUSTOM, LOCAL };
enum Stage : uint8_t { READY, THINK, SPEAK, ANSWER, ERROR_STATE, OFFLINE, OFF };

// This heartbeat describes the Mac, not the microphone. Only enum values
// survive parsing. In particular no question, answer or command is stored.
class Link {
  Model provider=LOCAL;
  Stage phase=OFFLINE;
  bool live=false;
  uint32_t seen=0, since=0;
  bool fresh(uint32_t now) const { return live && now-seen<5000; }
public:
  // USB has removed "PW OLED " and the line ending. Reject malformed frames
  // before touching either timer, so garbage cannot keep a stale state alive.
  bool control(const char *p,uint32_t now) {
    if(!p)return false;
    Model next;
    if(!strncmp(p,"CODEX ",6)){next=CODEX;p+=6;}
    else if(!strncmp(p,"OLLAMA ",7)){next=OLLAMA;p+=7;}
    else if(!strncmp(p,"CUSTOM ",7)){next=CUSTOM;p+=7;}
    else if(!strncmp(p,"LOCAL ",6)){next=LOCAL;p+=6;}
    else return false;

    Stage state;
    if(!strcmp(p,"READY"))state=READY;
    else if(!strcmp(p,"THINK"))state=THINK;
    else if(!strcmp(p,"SPEAK"))state=SPEAK;
    else if(!strcmp(p,"ANSWER"))state=ANSWER;
    else if(!strcmp(p,"ERROR"))state=ERROR_STATE;
    else if(!strcmp(p,"OFFLINE"))state=OFFLINE;
    else if(!strcmp(p,"OFF"))state=OFF;
    else return false;

    if(!fresh(now) || provider!=next || phase!=state)since=now;
    provider=next;
    phase=state;
    seen=now;
    live=true;
    return true;
  }
  // A valid OFFLINE/OFF still means the Mac is sending status updates.
  bool online(uint32_t now) {
    if(!fresh(now)){
      live=false;
      provider=LOCAL;
      phase=OFFLINE;
    }
    return live;
  }
  Model model() const { return provider; }
  Stage stage() const { return phase; }
  uint32_t elapsed(uint32_t now) const { return fresh(now)?now-since:0; }
};
} // namespace pwoled
